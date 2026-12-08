"""오름 데이터와 기준값을 읽고 이름으로 오름을 찾는다.

상세 오름(oreums.json): 운영규칙·코스까지 직접 조사한 오름(data_level=full).
추가 오름(oreums_extra.json): 관광공사 운영정보 + 제주도 공식 위치·비고, 소요시간은 추정(data_level=tour/official_csv).
기본 오름(oreums_basic.csv): 위 둘에 없는 오름의 위치·높이만.
"""
from __future__ import annotations

import csv
import json
import math
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
KST = ZoneInfo("Asia/Seoul")

AREA_BY_TOWN = {
    "구좌읍": "동부", "조천읍": "동부", "성산읍": "동부", "표선면": "동부", "남원읍": "동부",
    "애월읍": "서부", "한림읍": "서부", "한경면": "서부",
    "대정읍": "서남부", "안덕면": "서남부",
}


class OreumNotFound(ValueError):
    """등록되지 않은 오름 이름."""


class DetailMissing(ValueError):
    """기본 정보만 있고 운영규칙·코스가 없는 오름."""


@lru_cache(maxsize=1)
def _raw() -> dict:
    return json.loads((DATA_DIR / "oreums.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def config() -> dict:
    return json.loads((DATA_DIR / "config.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _extra() -> dict:
    path = DATA_DIR / "oreums_extra.json"
    if not path.exists():
        return {"checked_on": None, "oreums": []}
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def full_oreums() -> list[dict]:
    """직접 조사한 상세 오름 10곳."""
    return [{**o, "data_level": "full"} for o in _raw()["oreums"]]


@lru_cache(maxsize=1)
def all_oreums() -> list[dict]:
    """추천·일정·출입 확인에 쓰는 오름 전체(상세 + 추가)."""
    return full_oreums() + _extra()["oreums"]


def area_of(location: str) -> str:
    parts = location.split()
    town = parts[1] if len(parts) > 1 else ""
    if town in AREA_BY_TOWN:
        return AREA_BY_TOWN[town]
    return "북부" if location.startswith("제주시") else "남부"


@lru_cache(maxsize=1)
def basic_oreums() -> list[dict]:
    """상세 오름과 겹치지 않는 기본 오름."""
    detailed = {o["id"] for o in all_oreums()} | {o["ndvi_id"] for o in all_oreums() if o.get("ndvi_id")}
    names = {_norm(n) for o in all_oreums() for n in [o["name"], *o.get("aliases", [])]}
    out = []
    with open(DATA_DIR / "oreums_basic.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["oreum_id"] in detailed or _norm(r["name_ko"]) in names:
                continue
            name = r["name_ko"]
            aliases = []
            if "(" in name:
                base, extra = name.split("(", 1)
                aliases = [base.strip(), extra.rstrip(")").strip()]
            out.append({
                "id": r["oreum_id"], "name": name, "aliases": aliases, "area": area_of(r["location"]),
                "town": r["location"], "lat": float(r["latitude"]), "lon": float(r["longitude"]),
                "elevation_m": float(r["elevation_m"]) if r["elevation_m"] else None,
                "relative_height_m": None, "area_m2": int(r["area_m2"]) if r["area_m2"] else None,
                "ndvi_id": r["oreum_id"], "tags": [], "summary": "", "courses": [], "access": None,
                "sources": [r["source_url"]] if r["source_url"] else [], "detail": False,
            })
    return out


def every_oreum() -> list[dict]:
    return [{**o, "detail": True} for o in all_oreums()] + basic_oreums()


def checked_on(o: dict | None = None) -> str:
    if o and o.get("checked_on"):
        return o["checked_on"]
    return _raw()["checked_on"]


def data_counts() -> dict:
    lv: dict[str, int] = {}
    for o in all_oreums():
        lv[o["data_level"]] = lv.get(o["data_level"], 0) + 1
    return lv


def data_note() -> str:
    return _raw()["note"]


def _norm(text: str) -> str:
    text = text.strip().lower().replace(" ", "")
    for suffix in ("오름", "봉", "악"):
        if text.endswith(suffix) and len(text) > len(suffix) + 1:
            text = text[: -len(suffix)]
    return text


def _names(o: dict) -> list[str]:
    return [o["id"], o["name"], *o.get("aliases", [])]


def find_oreum(name: str, *, require_unique: bool = False) -> dict:
    """이름·별칭·ID로 오름을 찾는다. require_unique이면 동명 후보를 안내한다."""
    key = _norm(name)
    if not key:
        raise OreumNotFound("오름 이름이 비어 있습니다.")
    pool = every_oreum()
    if require_unique:
        by_id = next((o for o in pool if o["id"] == name.strip().lower()), None)
        if by_id is not None:
            return by_id

    exact = [
        o for o in pool
        if any(_norm(n) == key for n in _names(o))
        or (require_unique and _norm(o["name"].partition("(")[0]) == key)
    ]
    if exact and (not require_unique or len(exact) == 1):
        return exact[0]
    candidates = exact or [o for o in pool if any(key in _norm(n) for n in _names(o)[1:])]
    detailed = [o for o in candidates if o["detail"]]
    if not require_unique and len(detailed) == 1:
        return detailed[0]
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        if require_unique:
            options = ", ".join(f"{o['name']} ({o['town']}, ID: {o['id']})" for o in candidates[:6])
            raise OreumNotFound(f"'{name}'에 해당하는 오름이 여러 개입니다: {options}. 지역을 확인한 뒤 ID로 조회하세요.")
        options = ", ".join(o["name"] for o in candidates[:6])
        raise OreumNotFound(f"'{name}'에 해당하는 오름이 여러 개입니다: {options}. 정확한 이름으로 다시 물어보세요.")
    raise OreumNotFound(f"'{name}'은(는) 등록된 오름 {len(pool)}곳에 없습니다. search_oreum으로 비슷한 이름을 찾아보세요.")


def require_detail(o: dict) -> dict:
    if not o.get("detail", True):
        raise DetailMissing(
            f"{o['name']}은(는) 위치·높이 정보만 있고 운영규칙·코스 정보는 아직 없습니다. "
            "일출·일몰(get_sun_times), 날씨(get_weather), 식생(get_vegetation)은 조회할 수 있어요. "
            "출입 통제 여부는 제주특별자치도 오름 안내나 현장 안내판을 확인하세요.")
    return o


def find_course(oreum: dict, course: str | None) -> dict:
    courses = oreum["courses"]
    if not course:
        return courses[0]
    key = course.strip().replace(" ", "")
    for c in courses:
        if key in (c["id"], c["name"].replace(" ", "")) or key in c["name"].replace(" ", ""):
            return c
    names = ", ".join(c["name"] for c in courses)
    raise ValueError(f"{oreum['name']}에는 '{course}' 코스가 없습니다. 가능한 코스: {names}")


def parse_date(value: str | None) -> date:
    if not value:
        return datetime.now(KST).date()
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError("날짜는 YYYY-MM-DD 형식으로 입력하세요. 예: 2026-12-20") from exc


def parse_hhmm(value: str) -> tuple[int, int]:
    h, m = value.strip().split(":")
    return int(h), int(m)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def drive_minutes(a: dict, b: dict) -> int:
    """두 오름 사이 차량 이동시간 추정(직선거리 × 도로계수 ÷ 평균속도)."""
    cfg = config()
    km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) * cfg["road_factor"]
    return max(5, round(km / cfg["drive_speed_kmh"] * 60))


def needs_ferry(o: dict) -> bool:
    """섬(우도·비양도)에 있어 배편이 필요한 오름."""
    return any("배편" in r for r in (o.get("access") or {}).get("rules", []))


def trip(a: dict, b: dict) -> dict:
    """a→b 이동 추정. 섬 오름이면 배편이 필요해 차량 시간만으로는 갈 수 없음을 표시."""
    out = {"drive_min": drive_minutes(a, b)}
    if needs_ferry(b) != needs_ferry(a):
        out["ferry_required"] = True
        out["note"] = "배편 필요: 차량 이동시간에 배 시간·대기는 빠져 있어요"
    return out
