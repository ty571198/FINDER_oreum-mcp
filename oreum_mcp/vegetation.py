"""FINDER 식생(NDVI) API를 조회해 오름 식생 상태를 풀어 쓴다.

환경변수: NDVI_API_URL(…/functions/v1/oreum-ndvi), NDVI_READ_API_KEY
"""
from __future__ import annotations

import os
import statistics
import time
from datetime import date, datetime

import httpx

from .data import KST

TIMEOUT = 8.0
CACHE_SEC = 1800
_cache: dict[tuple, tuple[float, list[dict]]] = {}
SCOPE_ORDER = ("mapped_vegetation", "all_land")
SCOPE_LABEL = {"mapped_vegetation": "식생 지도상 식생 구역", "all_land": "오름 육지 전체"}


class VegetationUnavailable(RuntimeError):
    """식생 API를 쓸 수 없음(키 미설정·응답 실패)."""


def configured() -> bool:
    return bool(os.environ.get("NDVI_API_URL") and os.environ.get("NDVI_READ_API_KEY"))


def fetch(params: dict) -> list[dict]:
    if not configured():
        raise VegetationUnavailable("식생 API 주소·키(NDVI_API_URL, NDVI_READ_API_KEY)가 설정되지 않았습니다.")
    key = tuple(sorted(params.items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    try:
        r = httpx.get(os.environ["NDVI_API_URL"], params=params, timeout=TIMEOUT,
                      headers={"X-API-Key": os.environ["NDVI_READ_API_KEY"]})
        r.raise_for_status()
        rows = r.json()
    except httpx.HTTPStatusError as exc:
        raise VegetationUnavailable(f"식생 API 응답 오류(HTTP {exc.response.status_code})") from None
    except (httpx.HTTPError, ValueError):
        raise VegetationUnavailable("식생 API에 연결하지 못했습니다.") from None
    if not isinstance(rows, list):
        raise VegetationUnavailable("식생 API 응답 형식이 예상과 다릅니다.")
    _cache[key] = (time.time(), rows)
    return rows


def describe(ndvi: float) -> str:
    if ndvi >= 0.6:
        return "초록이 짙음"
    if ndvi >= 0.45:
        return "초록 보통"
    if ndvi >= 0.3:
        return "초록이 옅음(마른 풀이 섞인 상태)"
    return "마른 풀·맨땅 위주"


def _ok(rows: list[dict], scope: str) -> list[dict]:
    good = [r for r in rows if r.get("metric_scope") == scope and r.get("quality_status") == "ok"
            and r.get("ndvi") is not None]
    return sorted(good, key=lambda r: r["observed_at"], reverse=True)


def _obs_date(r: dict) -> date:
    return datetime.fromisoformat(r["observed_at"].replace("Z", "+00:00")).astimezone(KST).date()


def summarize(oreum: dict, rows: list[dict], island_latest: dict[str, float] | None = None,
              today: date | None = None) -> dict:
    """관측 이력으로 최신 상태·추이·섬 전체 대비 위치를 만든다(네트워크 없음, 테스트 가능)."""
    today = today or datetime.now(KST).date()
    scope = next((s for s in SCOPE_ORDER if _ok(rows, s)), None)
    base = {"oreum": oreum["name"], "ndvi_id": oreum["ndvi_id"]}
    if scope is None:
        bad = {r.get("quality_status") for r in rows}
        why = "구름 등으로 유효 관측이 부족합니다" if "insufficient_valid_area" in bad else "관측 기록이 없습니다"
        return {**base, "available": False, "message": f"최근 위성 관측에서 {why}."}
    obs = _ok(rows, scope)
    latest = obs[0]
    d0 = _obs_date(latest)
    out = {**base, "available": True, "scope": SCOPE_LABEL[scope],
           "latest": {"observed_on": d0.isoformat(), "days_ago": (today - d0).days,
                      "ndvi": round(latest["ndvi"], 3), "state": describe(latest["ndvi"]),
                      "valid_fraction": round(latest.get("valid_fraction", 0), 2)}}
    prev = next((r for r in obs[1:] if (d0 - _obs_date(r)).days >= 20), None)
    if prev:
        diff = latest["ndvi"] - prev["ndvi"]
        trend = "짙어지는 중" if diff >= 0.05 else "옅어지는 중" if diff <= -0.05 else "비슷함"
        out["trend"] = {"compared_with": _obs_date(prev).isoformat(), "ndvi_before": round(prev["ndvi"], 3),
                        "change": round(diff, 3), "direction": trend}
    else:
        out["trend"] = None
    if island_latest and len(island_latest) >= 10:
        vals = sorted(island_latest.values())
        rank = sum(v <= latest["ndvi"] for v in vals) / len(vals)
        out["island_compare"] = {"oreums_compared": len(vals), "percentile": round(rank * 100),
                                 "island_median": round(statistics.median(vals), 3)}
    if (today - d0).days > 30:
        out["warning"] = "최신 유효 관측이 30일 넘게 지났습니다. 지금 상태와 다를 수 있어요."
    notes = ["위성(Sentinel-2) 관측일 기준값입니다. 구름 낀 날은 값이 없습니다."]
    if 9 <= today.month <= 11 and "억새" in oreum.get("tags", []):
        notes.append("억새철에는 초록이 옅어질수록 억새·마른 풀 비중이 커진 상태로 볼 수 있습니다(추정).")
    out["notes"] = notes
    return out


def island_latest() -> dict[str, float]:
    """오름별 최신 유효 NDVI(식생 구역 기준). 한 번에 받아 캐시한다."""
    rows = fetch({"limit": 1000, "metric_scope": "mapped_vegetation"})
    latest: dict[str, float] = {}
    for r in sorted(rows, key=lambda r: r["observed_at"], reverse=True):
        if r.get("quality_status") == "ok" and r.get("ndvi") is not None and r["oreum_id"] not in latest:
            latest[r["oreum_id"]] = r["ndvi"]
    return latest


def get_vegetation(oreum: dict) -> dict:
    if not oreum.get("ndvi_id"):
        return {"oreum": oreum["name"], "available": False,
                "message": f"{oreum['name']}은(는) 위성 식생 분석 대상(90곳)에 들어 있지 않습니다."}
    try:
        rows = fetch({"oreum_id": oreum["ndvi_id"], "limit": 200})
        try:
            island = island_latest()
        except VegetationUnavailable:
            island = None
        return summarize(oreum, rows, island)
    except VegetationUnavailable as exc:
        return {"oreum": oreum["name"], "available": False, "message": str(exc)}


def latest_for_many(ndvi_ids: list[str]) -> dict[str, float]:
    """추천용: 여러 오름의 최신 NDVI. 실패하면 빈 값."""
    try:
        latest = island_latest()
    except VegetationUnavailable:
        return {}
    return {i: latest[i] for i in ndvi_ids if i in latest}


def green_ranks() -> dict[str, tuple[int, int]]:
    """추천용: 오름별 최신 NDVI 순위(1=가장 초록)와 비교 대상 수. 실패하면 빈 값."""
    try:
        latest = island_latest()
    except VegetationUnavailable:
        return {}
    if len(latest) < 10:
        return {}
    order = sorted(latest, key=lambda k: (-latest[k], k))
    return {k: (i + 1, len(order)) for i, k in enumerate(order)}


def clear_cache() -> None:
    _cache.clear()

