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
INDEX_FIELDS = ("meanavg", "meanAvg", "d0", "today", "maxi", "maxAvg")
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


def parse_items(body: dict) -> dict | None:
    """응답에서 지수 하나를 고른다. 필드명이 바뀌어도 후보 필드를 차례로 본다."""
    items = (((body.get("response") or {}).get("body") or {}).get("items") or {}).get("item")
    if not items:
        return None
    if isinstance(items, dict):
        items = [items]
    first = items[0]
    for f in INDEX_FIELDS:
        v = first.get(f)
        try:
            if v not in (None, ""):
                idx = float(v)
                out = {"index": round(idx, 1), "field": f, "level": level_of(idx)}
                for extra in ("maxi", "mini", "analdate", "analDate", "doname", "sigun"):
                    if first.get(extra) not in (None, ""):
                        out[extra] = first[extra]
                return out
        except (TypeError, ValueError):
            continue
    return {"index": None, "fields_seen": sorted(first.keys())[:20]}


def fetch_city(city: str) -> dict:
    hit = _cache.get(city)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    key = _key()
    if not key:
        raise RuntimeError("산림청 API 키 미설정")
    params = {"ServiceKey": key, "_type": "json", "numOfRows": 10, "pageNo": 1,
              "localAreas": SGG[city], "excludeForecast": 0}
    r = httpx.get(FIRE_URL, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    parsed = parse_items(r.json())
    if parsed is None:
        raise RuntimeError("응답에 자료 없음")
    _cache[city] = (time.time(), parsed)
    return parsed


def _safe(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return type(exc).__name__
    msg = str(exc)
    k = _key()
    return msg.replace(k, "***") if k else msg


def get_fire_risk(oreum: dict, d: date, now: datetime | None = None) -> dict:
    now = now or datetime.now(KST)
    city = city_of(oreum)
    season = season_of(d)
    out: dict = {"oreum": oreum["name"], "date": d.isoformat(), "city": city,
                 "fire_season": season, "cautions": []}
    if season:
        out["cautions"] += ["산불조심기간입니다. 라이터·버너 등 화기 소지와 흡연을 하지 마세요.",
                            "산림 인접 지역 입산통제 구간이 지정될 수 있으니 현장 안내판을 확인하세요."]
    days_ahead = (d - now.date()).days
    if days_ahead < 0 or days_ahead > 2:
        out.update(available=False, message="산불위험지수는 오늘~2일 뒤까지만 제공돼요. 기간 안내만 참고하세요.")
        return out
    try:
        res = fetch_city(city)
    except Exception as exc:  # noqa: BLE001
        out.update(available=False, message="지금은 산불위험지수를 불러오지 못했습니다.", error=_safe(exc))
        return out
    if res.get("index") is None:
        out.update(available=False, message="산불위험지수 응답 형식을 해석하지 못했습니다.",
                   fields_seen=res.get("fields_seen"))
        return out
    out.update(available=True, index=res["index"], level=res["level"],
               source=f"국립산림과학원 산불위험예보 ({city}, {res['field']})",
               checked_at=now.strftime("%Y-%m-%d %H:%M"),
               scale="낮음 <51 · 다소높음 51~66 · 높음 66~86 · 매우높음 86 이상")
    if res["level"] in ("높음", "매우높음"):
        out["cautions"].insert(0, f"산불위험 {res['level']}: 숲이 우거진 코스보다 짧은 코스를 고르고, 연기·불씨를 보면 119에 신고하세요.")
    return out


def risk_for_cities(oreums: list[dict], d: date, now: datetime | None = None) -> dict[str, dict]:
    """추천용: 오름별 산불 위험(시 단위라 최대 2번 호출)."""
    by_city: dict[str, dict] = {}
    out = {}
    for o in oreums:
        c = city_of(o)
        if c not in by_city:
            by_city[c] = get_fire_risk(o, d, now)
        out[o["id"]] = by_city[c]
    return out
