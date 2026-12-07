"""산불 위험: 국립산림과학원 산불위험예보(V2) + 산불조심기간 규칙.

키: FOREST_SERVICE_KEY(없으면 KMA_SERVICE_KEY 재사용). 공공데이터포털 인증키는 계정 단위라
'산림청 국립산림과학원_산불위험예보정보'를 활용신청만 하면 기상청 키로 그대로 호출된다.
"""
from __future__ import annotations

import os
import time
from datetime import date, datetime

import httpx

from .data import KST

FIRE_URL = "https://apis.data.go.kr/1400377/forestPointV2/forestPointListSigunguSearchV2"
TIMEOUT = 8.0
CACHE_SEC = 1800
SGG = {"제주시": "50110", "서귀포시": "50130"}
# 국립산림과학원 등급 기준: 낮음 <51, 다소높음 51~66, 높음 66~86, 매우높음 86 이상
LEVELS = [(86, "매우높음"), (66, "높음"), (51, "다소높음"), (0, "낮음")]
_cache: dict[str, tuple[float, dict]] = {}


def level_of(index: float) -> str:
    for th, name in LEVELS:
        if index >= th:
            return name
    return "낮음"


def season_of(d: date) -> str | None:
    """통상 산불조심기간: 봄 2/1~5/15, 가을 11/1~12/15 (지자체 공고로 조정될 수 있음)."""
    md = (d.month, d.day)
    if (2, 1) <= md <= (5, 15):
        return "봄철 산불조심기간(2/1~5/15)"
    if (11, 1) <= md <= (12, 15):
        return "가을철 산불조심기간(11/1~12/15)"
    return None


def city_of(oreum: dict) -> str:
    return "서귀포시" if oreum["town"].startswith("서귀포시") else "제주시"


def _key() -> str | None:
    return os.environ.get("FOREST_SERVICE_KEY") or os.environ.get("KMA_SERVICE_KEY")


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_items(body: dict) -> list[dict]:
    """응답 → 시각별 목록. analdate('YYYY-MM-DD HH')는 3시간 간격 예보 시각,
    meanavg/maxi/mini는 시 전체 평균·최대·최소 지수, d1~d4는 등급별(낮음~매우높음) 면적 비율(%)."""
    items = (((body.get("response") or {}).get("body") or {}).get("items") or {}).get("item")
    if not items:
        return []
    if isinstance(items, dict):
        items = [items]
    out = []
    for it in items:
        try:
            t = datetime.strptime(str(it.get("analdate", "")).strip(), "%Y-%m-%d %H")
        except ValueError:
            continue
        mean = _num(it.get("meanavg", it.get("meanAvg")))
        if mean is None:
            continue
        out.append({"time": t, "mean": mean, "max": _num(it.get("maxi")), "min": _num(it.get("mini")),
                    "share": [_num(it.get(f"d{i}")) or 0 for i in range(1, 5)]})
    return sorted(out, key=lambda x: x["time"])


def fetch_city(city: str) -> list[dict]:
    hit = _cache.get(city)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    key = _key()
    if not key:
        raise RuntimeError("산림청 API 키 미설정")
    params = {"ServiceKey": key, "_type": "json", "numOfRows": 60, "pageNo": 1,
              "localAreas": SGG[city], "excludeForecast": 0}
    r = httpx.get(FIRE_URL, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    rows = parse_items(r.json())
    if not rows:
        raise RuntimeError("응답에 자료 없음")
    _cache[city] = (time.time(), rows)
    return rows


def _hm(v) -> float | None:
    if v in (None, ""):
        return None
    h, m = str(v).strip().split(":")[:2]
    return int(h) + int(m) / 60


def summarize_day(rows: list[dict], d: date, start: str | None = None, end: str | None = None) -> dict | None:
    """방문일 탐방 시간대(start~end, 'HH:MM')에 걸친 3시간 예보 중 가장 위험한 값.
    시간을 모르면 그날 전체 중 최고값(보수적)."""
    day = [r for r in rows if r["time"].date() == d]
    if not day:
        return None
    s_h, e_h = _hm(start), _hm(end)
    if s_h is not None and e_h is None:
        e_h = s_h + 2
    if s_h is not None:
        if e_h < s_h:
            e_h = 24
        pick = [r for r in day if s_h - 1.5 <= r["time"].hour <= e_h + 1.5]
        if not pick:
            mid = (s_h + e_h) / 2
            pick = [min(day, key=lambda r: abs(r["time"].hour - mid))]
        basis = f"탐방 시간({start}~{end or ''}) 전후 예보 중 시 평균지수 최고값"
    else:
        pick = day
        basis = "탐방 시간 미지정: 방문일 전체 예보 중 시 평균지수 최고값"
    peak = max(pick, key=lambda r: r["mean"])
    names = ["낮음", "다소높음", "높음", "매우높음"]
    return {"index": round(peak["mean"], 1), "level": level_of(peak["mean"]),
            "peak_time": peak["time"].strftime("%H시"),
            "max_in_city": max((r["max"] for r in pick if r["max"] is not None), default=None),
            "area_share": {n: v for n, v in zip(names, peak["share"])},
            "basis": basis,
            "hours": [f"{r['time']:%H}시 {r['mean']:g}" for r in day]}


def _safe(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return type(exc).__name__
    msg = str(exc)
    k = _key()
    return msg.replace(k, "***") if k else msg


def get_fire_risk(oreum: dict, d: date, now: datetime | None = None,
                  start_time: str | None = None, end_time: str | None = None) -> dict:
    now = now or datetime.now(KST)
    city = city_of(oreum)
    season = season_of(d)
    out: dict = {"oreum": oreum["name"], "date": d.isoformat(), "city": city,
                 "fire_season": season, "cautions": []}
    if season:
        out["cautions"] += ["산불조심기간입니다. 라이터·버너 등 화기 소지와 흡연을 하지 마세요.",
                            "산림 인접 지역 입산통제 구간이 지정될 수 있으니 현장 안내판을 확인하세요."]
    days_ahead = (d - now.date()).days
    if days_ahead < 0 or days_ahead > 3:
        out.update(available=False, message="산불위험지수는 오늘~3일 뒤까지만 제공돼요. 기간 안내만 참고하세요.")
        return out
    try:
        rows = fetch_city(city)
    except Exception as exc:  # noqa: BLE001
        out.update(available=False, message="지금은 산불위험지수를 불러오지 못했습니다.", error=_safe(exc))
        return out
    res = summarize_day(rows, d, start_time, end_time)
    if res is None:
        out.update(available=False, message="해당 날짜의 산불위험 예보가 아직 없습니다.")
        return out
    out.update(available=True, **res,
               source=f"국립산림과학원 산불위험예보 ({city}, {rows[0]['time']:%m-%d %H}시 발표분부터)",
               checked_at=now.strftime("%Y-%m-%d %H:%M"),
               scale="낮음 <51 · 다소높음 51~66 · 높음 66~86 · 매우높음 86 이상")
    if res["level"] in ("높음", "매우높음"):
        out["cautions"].insert(0, f"산불위험 {res['level']}: 숲이 우거진 코스보다 짧은 코스를 고르고, 연기·불씨를 보면 119에 신고하세요.")
    return out


def risk_for_cities(oreums: list[dict], d: date, now: datetime | None = None,
                    windows: dict[str, tuple[str, str]] | None = None) -> dict[str, dict]:
    """추천용: 오름별 산불 위험. API는 시 단위라 최대 2번 호출(캐시), 시간대는 오름별로 따로 본다."""
    windows = windows or {}
    out = {}
    for o in oreums:
        st, en = windows.get(o["id"], (None, None))
        out[o["id"]] = get_fire_risk(o, d, now, st, en)
    return out
