"""관광공사 수집본(tour_oreums.json) + 제주도 공식 오름 요약(CSV)으로 추가 오름 데이터를 만든다.

출력: data/oreums_extra.json (상세 오름 10곳과 같은 형식, 소요시간은 비고 높이 기반 추정)
원칙: 출처에 있는 값만 넣는다. 없는 항목은 비우고 '현장 확인'으로 안내한다.
실행: python scripts/build_extra.py  (네트워크 불필요)
"""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
CHECKED_ON = "2026-12-07"
CSV_URL = "https://www.data.go.kr/data/15096996/fileData.do"
KTO = "한국관광공사 국문 관광정보(KorService2)"
VJ_PHONE = "064-740-6000"

# 오름이 아니거나 범위 밖(한라산국립공원 탐방로·시설)
EXCLUDE_TITLES = {
    "동백동산", "맛동산 감귤체험농장", "사라봉(모충사) 의병항쟁기념탑", "산방산 유람선", "새미은총의동산",
    "성판악", "송악산 진지동굴", "오백나한", "윗세오름", "사라오름", "어승생", "제주허브동산", "조천만세동산",
    "제주 서귀포 산방산",
}
# 공식 공고·보도로 확인한 출입 금지(자연휴식년제·사유지)
CLOSURES = {
    "도너리": [{"reason": "자연휴식년제(전 구역 출입 금지, 무단 출입 시 과태료 최대 200만원)", "until": "2026-12-31",
              "source": "https://www.seoul.co.kr/news/society/enviroment/2024/12/26/20241226500035"}],
}
# 출처로 확인한 소요시간(높이 정보가 없는 오름 보정)
COURSE_OVERRIDES = {
    "큰노꼬메오름": {"elevation_m": 833.8, "up_min": 60, "total_min": 110, "difficulty": "상",
                 "estimate_basis": "정상까지 약 1시간(놀 여행정보), 가파른 사면·돌계단(비짓제주) 기준 추정",
                 "source": "https://world.nol.com/en/content/pois/3d1ce1bf-a76e-4d8f-85c5-3af7a80b32d8"},
}
AREA_BY_TOWN = {"구좌읍": "동부", "조천읍": "동부", "성산읍": "동부", "표선면": "동부", "남원읍": "동부",
                "애월읍": "서부", "한림읍": "서부", "한경면": "서부", "대정읍": "서남부", "안덕면": "서남부"}
TAG_WORDS = {"억새": "억새", "숲": "숲길", "삼나무": "숲길", "편백": "숲길", "바다": "바다 조망", "해안": "바다 조망",
             "굼부리": "분화구", "분화구": "분화구", "화구호": "분화구", "일출": "일출", "해돋이": "일출",
             "일몰": "노을", "노을": "노을", "낙조": "노을", "한라산": "한라산 조망", "전망": "조망", "조망": "조망",
             "올레": "올레길", "봉수": "봉수대", "산책로": "산책로 정비", "탐방로 정비": "산책로 정비"}


def norm(s: str) -> str:
    s = re.sub(r"\(.*?\)|\[.*?\]", "", s)
    s = s.replace(" ", "").replace("제주서귀포", "")
    return s[:-2] if s.endswith("오름") and len(s) > 3 else s


def clean_title(t: str) -> tuple[str, list[str]]:
    m = re.match(r"^(.*?)\s*\((.*?)\)\s*$", t)
    if not m:
        return t.replace(" 오름", "오름").strip(), []
    base, extra = m.group(1).strip(), m.group(2)
    return base, [a.strip() for a in re.split(r"[,·]", extra) if a.strip() and not a.strip().endswith("동")]


def _addr(addr: str) -> str:
    a = addr.replace("제주특별자치도", "").strip()
    return a[3:] if a.startswith("제주 제주시") or a.startswith("제주 서귀포시") else a


# 관광공사 좌표가 공식 위치와 멀지만 설명상 같은 오름(관광공사 주소가 진입로 기준)
SAME_DESPITE_COORDS = {"가세오름"}


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def area_of(addr: str) -> str:
    parts = _addr(addr).split()
    town = parts[1] if len(parts) > 1 else ""
    if town in AREA_BY_TOWN:
        return AREA_BY_TOWN[town]
    return "북부" if _addr(addr).startswith("제주시") else "남부"


def town_of(addr: str) -> str:
    a = _addr(addr)
    return " ".join(a.split()[:3]) if a else ""


def strip_html(s: str | None) -> str:
    return re.sub(r"<[^>]+>", " ", s or "").replace("&nbsp;", " ").strip()


def rel_from_text(text: str) -> float | None:
    m = re.search(r"비고\s*(?:는|가)?\s*(?:약\s*)?(\d{2,3}(?:\.\d+)?)\s*m", text)
    return float(m.group(1)) if m else None


def course_from_rel(rel: float | None) -> dict:
    known = rel is not None
    r = rel if known else 100.0
    up = max(10, round((8 + r * 0.13) / 5) * 5)
    total = max(25, round((up * 1.8 + 5) / 5) * 5)
    diff = "하" if r < 90 else ("중" if r < 180 else "상")
    return {"id": "main", "name": "정상 왕복(추정)", "distance_km": None, "up_min": up, "total_min": total,
            "difficulty": diff, "loop": False, "estimate": True,
            "estimate_basis": (f"비고 {r:g}m 기준 추정" if known else "높이 정보 없음 — 일반 오름 기준 추정"),
            "height_unknown": not known}


def tags_from(*texts: str) -> list[str]:
    t = " ".join(texts)
    return sorted({tag for w, tag in TAG_WORDS.items() if w in t})


def parse_fee(info: list | None) -> dict | str:
    for x in info or []:
        if x.get("name") == "입장료":
            text = strip_html(x.get("text"))
            if not text or text in ("무료", "없음"):
                return {}
            return text
    return {}


def access_from(intro: dict | None, info: list | None, closures: list) -> dict:
    intro = intro or {}
    use = strip_html(intro.get("usetime"))
    rest = strip_html(intro.get("restdate"))
    rules, hours, kind, always = [], [], "unknown", False
    if "상시 개방" in use:
        kind, always = "open", True
    elif re.search(r"\d{1,2}:\d{2}\s*~\s*\d{1,2}:\d{2}", use):
        kind = "hours"
    elif "통제" in use or "문의" in use:
        kind = "limited"
    if "통제" in use or "제한" in use or "사유지" in use:
        rules.append("관광공사 안내: " + re.sub(r"\s+", " ", use.replace("상시 개방", "").strip(" ※")) if use else "")
        if kind == "open":
            kind = "open_limited"
    if kind == "hours":
        seasonal = re.findall(r"\[(.*?)\]\s*-?\s*(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})\s*(?:\(입장\s*마감\s*(\d{1,2}:\d{2})\))?", use)
        if seasonal:
            for label, o, c, last in seasonal:
                months = months_from(label)
                hours.append({"months": months, "open": o, "close": c, "last_entry": last or c})
        else:
            m = re.search(r"(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})(?:\s*\(입장\s*마감\s*(\d{1,2}:\d{2})\))?", use)
            hours.append({"months": list(range(1, 13)), "open": m.group(1), "close": m.group(2),
                          "last_entry": m.group(3) or m.group(2)})
    if closures:
        kind = "closed"
    return {"kind": kind, "always_open": always, "hours": hours, "weekly_closed": [], "monthly_closed": None,
            "holiday_closed": [], "fee": parse_fee(info), "reservation": None, "restrictions": [],
            "closures": closures, "rules": [r for r in rules if r],
            "usetime_text": use or None, "restdate_text": rest or None,
            "parking": strip_html(intro.get("parking")) or None,
            "phone": strip_html(intro.get("infocenter")) or None, "verified": kind != "unknown"}


def months_from(label: str) -> list[int]:
    out: set[int] = set()
    for a, b in re.findall(r"(\d{1,2})\s*~\s*(\d{1,2})\s*월", label + "월"):
        a, b = int(a), int(b)
        rng = range(a, b + 1) if a <= b else list(range(a, 13)) + list(range(1, b + 1))
        out |= set(rng)
    for a, b in re.findall(r"(\d{1,2})월\s*~\s*(\d{1,2})월", label):
        a, b = int(a), int(b)
        out |= set(range(a, b + 1) if a <= b else list(range(a, 13)) + list(range(1, b + 1)))
    for a in re.findall(r"(?<![~\d])(\d{1,2})\s*월(?!\s*~)", label):
        out.add(int(a))
    return sorted(out) or list(range(1, 13))


def main() -> None:
    detail = json.loads((DATA / "oreums.json").read_text(encoding="utf-8"))["oreums"]
    detail_keys = {norm(n) for o in detail for n in [o["name"], *o.get("aliases", [])]}
    detail_keys |= {o["ndvi_id"] for o in detail if o.get("ndvi_id")}
    rows = list(csv.DictReader(open(DATA / "jeju_oreum_summary_20211130.csv", encoding="utf-8-sig")))
    csv_by = {norm(r["오름명"]): r for r in rows}
    tour = json.loads((DATA / "tour_oreums.json").read_text(encoding="utf-8"))["oreums"]

    out, used_csv, mismatched = [], set(), []
    for t in tour:
        if t["title"] in EXCLUDE_TITLES:
            continue
        name, aliases = clean_title(t["title"])
        key = norm(t["title"])
        if key in detail_keys or norm(name) in detail_keys:
            continue
        r = csv_by.get(key) or csv_by.get(norm(name))
        if r and r["오름영문명"] in used_csv:
            r = None
        if r and t.get("mapx") and name not in SAME_DESPITE_COORDS and _km(float(t["mapy"]), float(t["mapx"]), float(r["위도"]), float(r["경도"])) > 3:
            mismatched.append(f"{t['title']}: 관광공사 {(t.get('addr1') or '').strip()} ↔ 공식 {r['위치']}")
            r = None  # 이름만 같은 다른 오름(예: 갯거리오름 대포동 vs 한림 명월리)
            place = re.search(r"(\S+?)(?:동|읍|면)\b", _addr(t.get("addr1") or "").split(" ", 1)[-1])
            name = f"{name}({place.group(0) if place.group(0).endswith('동') else place.group(1)})" if place else name
        dong = re.search(r"\((\S+동)\)", t["title"])
        if any(o["name"] == name for o in out) and dong:
            name = f"{name}({dong.group(1)})"
        if r:
            used_csv.add(r["오름영문명"])
            if r["오름영문명"] in detail_keys:
                continue
        overview = strip_html(t.get("overview"))
        rel = float(r["비고(m)"]) if r else rel_from_text(overview)
        closures = next((v for k, v in CLOSURES.items() if k in name), [])
        oid = r["오름영문명"] if r else f"kto{t['contentid']}"
        addr = (t.get("addr1") or "").strip()
        acc = access_from(t.get("intro"), t.get("info"), closures)
        course = course_from_rel(rel)
        ov = COURSE_OVERRIDES.get(name)
        if ov:
            course.update({k: v for k, v in ov.items() if k not in ("source", "elevation_m")}, height_unknown=False)
        if "우도면" in addr or name == "비양봉":
            acc["rules"].append("섬에 있어 배편이 필요해요. 운항 시간과 기상 결항 여부를 먼저 확인하세요.")
        out.append({
            "id": oid, "name": name,
            "aliases": sorted(set(aliases + ([r["오름명"]] if r and r["오름명"] != name else []))),
            "address": _addr(addr), "area": area_of(addr), "town": town_of(addr),
            "lat": float(r["위도"]) if r else float(t["mapy"]), "lon": float(r["경도"]) if r else float(t["mapx"]),
            "elevation_m": float(r["표고(m)"]) if r else (ov or {}).get("elevation_m"), "relative_height_m": rel,
            "ndvi_id": oid if r else None,
            "tags": tags_from(overview, r["설명"] if r else ""),
            "summary": (r["설명"] if r else re.split(r"(?<=다\.)\s", overview)[0])[:160],
            "courses": [course],
            "access": acc,
            "sources": [f"{KTO} contentId={t['contentid']} ({CHECKED_ON} 수집)"] + ([CSV_URL] if r else [])
                       + [c["source"] for c in closures] + ([ov["source"]] if ov else []),
            "data_level": "tour", "checked_on": CHECKED_ON,
        })
    for r in rows:
        oid = r["오름영문명"]
        if oid in used_csv or oid in detail_keys or norm(r["오름명"]) in detail_keys:
            continue
        rel = float(r["비고(m)"])
        name = r["오름명"]
        closures = next((v for k, v in CLOSURES.items() if k in name), [])
        out.append({
            "id": oid, "name": name.split("(")[0], "aliases": [name] if "(" in name else [],
            "address": r["위치"], "area": area_of(r["위치"]), "town": r["위치"],
            "lat": float(r["위도"]), "lon": float(r["경도"]), "elevation_m": float(r["표고(m)"]),
            "relative_height_m": rel, "ndvi_id": oid, "tags": tags_from(r["설명"]), "summary": r["설명"],
            "courses": [course_from_rel(rel)],
            "access": access_from(None, None, closures),
            "sources": [CSV_URL] + [c["source"] for c in closures],
            "data_level": "official_csv", "checked_on": CHECKED_ON,
        })
    out.sort(key=lambda o: o["name"])
    (DATA / "oreums_extra.json").write_text(json.dumps(
        {"checked_on": CHECKED_ON,
         "note": "운영 정보는 한국관광공사 관광정보, 위치·높이는 제주도 공식 오름 요약 데이터 기준. 소요시간은 비고 높이로 추정.",
         "oreums": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds: dict[str, int] = {}
    for o in out:
        kinds[o["access"]["kind"]] = kinds.get(o["access"]["kind"], 0) + 1
    print(len(out), "곳", kinds)
    for m in mismatched:
        print("이름 같은 다른 오름 분리:", m)


if __name__ == "__main__":
    main()
