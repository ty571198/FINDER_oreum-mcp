"""한국관광공사 국문 관광정보(KorService2)에서 제주 오름 관광지 정보를 한 번 수집한다.

GitHub Actions에서 실행한다(키는 저장소 Secret TOUR_SERVICE_KEY). 결과:
  data/tour_oreums.json  — 오름별 목록·상세(운영시간·휴무·주차·입장료·좌표·개요)
  data/tour_fetch_log.json — 호출 요약(키는 *** 로 가림)
에이전트 실행 중에는 이 API를 부르지 않는다. 수집은 일회성.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://apis.data.go.kr/B551011/KorService2/"
KEY = os.environ.get("TOUR_SERVICE_KEY", "").strip()
OUT = Path(__file__).resolve().parent.parent / "data"
KEYWORDS = ["오름", "봉", "악", "굼부리", "산"]
TITLE_RE = re.compile(r"(오름|봉|악|굼부리|산)(\s|\(|$)")
EXCLUDE_RE = re.compile(r"(한라산|해수욕장|폭포|사찰|사$|공원묘지|산림욕장|휴양림|산방굴사|산방산 탄산온천)")
MAX_CALLS = 900
log: list[dict] = []
calls = 0


def scrub(text: str) -> str:
    if KEY:
        text = text.replace(KEY, "***").replace(urllib.parse.quote(KEY, safe=""), "***")
    return text


def get(op: str, **params) -> dict:
    global calls
    if calls >= MAX_CALLS:
        raise RuntimeError("호출 상한 도달")
    calls += 1
    q = {"serviceKey": KEY, "MobileOS": "ETC", "MobileApp": "FINDER", "_type": "json", **params}
    url = BASE + op + "?" + urllib.parse.urlencode(q)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                text = r.read().decode("utf-8")
            data = json.loads(text)
            log.append({"op": op, "params": params, "ok": True})
            return data
        except Exception as exc:  # noqa: BLE001
            err = scrub(f"{type(exc).__name__}: {exc}")
            if attempt == 2:
                log.append({"op": op, "params": params, "ok": False, "error": err[:300]})
                return {"error": err[:300]}
            time.sleep(2)
    return {}


def items(data: dict) -> list[dict]:
    body = ((data or {}).get("response") or {}).get("body") or {}
    it = (body.get("items") or {})
    it = it.get("item") if isinstance(it, dict) else None
    if not it:
        return []
    return it if isinstance(it, list) else [it]


def header(data: dict) -> dict:
    return ((data or {}).get("response") or {}).get("header") or {}


def main() -> int:
    if not KEY:
        print("TOUR_SERVICE_KEY 미설정", file=sys.stderr)
        return 1
    found: dict[str, dict] = {}

    def add(row: dict, via: str, need_title: bool) -> None:
        title = str(row.get("title", "")).strip()
        if EXCLUDE_RE.search(title) or (need_title and not TITLE_RE.search(title)):
            return
        cid = str(row["contentid"])
        if cid in found:
            return
        found[cid] = {"contentid": cid, "title": title, "addr1": row.get("addr1"), "addr2": row.get("addr2"),
                      "mapx": row.get("mapx"), "mapy": row.get("mapy"), "cat3": row.get("cat3"),
                      "lclsSystm3": row.get("lclsSystm3"), "modifiedtime": row.get("modifiedtime"), "via": via}

    def paged(op: str, via: str, need_title: bool, **params) -> None:
        page = 1
        while True:
            d = get(op, numOfRows=100, pageNo=page, **params)
            rows = items(d)
            log[-1]["count"] = len(rows)
            log[-1]["header"] = header(d)
            for row in rows:
                add(row, via, need_title)
            total = int((((d or {}).get("response") or {}).get("body") or {}).get("totalCount") or 0)
            log[-1]["total"] = total
            if page * 100 >= total or not rows:
                break
            page += 1

    # 1) 분류 기준: 자연관광지 > 산(오름 포함) — 옛 분류(cat)와 새 분류(lclsSystm) 둘 다
    paged("areaBasedList2", "cat3", False, areaCode=39, contentTypeId=12, cat1="A01", cat2="A0101", cat3="A01010400")
    paged("areaBasedList2", "lcls", False, areaCode=39, contentTypeId=12,
          lclsSystm1="NA", lclsSystm2="NA01", lclsSystm3="NA010100")
    # 1-b) KorService2 새 지역코드(법정동, 제주=50) 기준으로도 수집 — areaCode만으로는 일부만 잡힘
    paged("areaBasedList2", "ldong+cat3", False, lDongRegnCd=50, contentTypeId=12, cat1="A01", cat2="A0101", cat3="A01010400")
    paged("areaBasedList2", "ldong+lcls", False, lDongRegnCd=50, contentTypeId=12,
          lclsSystm1="NA", lclsSystm2="NA01", lclsSystm3="NA010100")
    # 2) 보충: 이름 검색 (다른 분류로 등록된 오름) — 지역 조건 둘 다
    for kw in KEYWORDS:
        paged("searchKeyword2", f"keyword:{kw}", True, keyword=kw, areaCode=39, contentTypeId=12)
        paged("searchKeyword2", f"keyword-ldong:{kw}", True, keyword=kw, lDongRegnCd=50, contentTypeId=12)
    paged("searchKeyword2", "keyword-all:오름", True, keyword="오름", contentTypeId=12)  # '오름'은 사실상 제주 전용
    # 제주 밖 결과 제거
    for cid in [c for c, o in found.items() if "제주" not in str(o.get("addr1") or "")]:
        del found[cid]
    print(f"후보 {len(found)}곳")

    for cid, o in found.items():
        intro = items(get("detailIntro2", contentId=cid, contentTypeId=12))
        if intro:
            i = intro[0]
            o["intro"] = {k: i.get(k) for k in ("usetime", "restdate", "parking", "infocenter", "expguide",
                                                 "chkpet", "chkbabycarriage", "opendate", "useseason",
                                                 "accomcount", "expagerange", "heritage1")}
        common = items(get("detailCommon2", contentId=cid))
        if common:
            c = common[0]
            o["overview"] = c.get("overview")
            o["homepage"] = c.get("homepage")
            o["tel"] = c.get("tel")
        info = items(get("detailInfo2", contentId=cid, contentTypeId=12))
        if info:
            o["info"] = [{"name": x.get("infoname"), "text": x.get("infotext")} for x in info][:10]

    OUT.mkdir(exist_ok=True)
    result = {"source": "한국관광공사 국문 관광정보 서비스(KorService2)",
              "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
              "count": len(found), "oreums": sorted(found.values(), key=lambda x: x["title"])}
    (OUT / "tour_oreums.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "tour_fetch_log.json").write_text(
        scrub(json.dumps({"calls": calls, "log": log[:60], "errors": [x for x in log if not x["ok"]][:30]},
                         ensure_ascii=False, indent=1)), encoding="utf-8")
    print(f"저장 완료: {len(found)}곳, 호출 {calls}회")
    return 0


if __name__ == "__main__":
    sys.exit(main())
