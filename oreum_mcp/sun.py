"""천문 일출·일몰과 박명, 등록 전망점의 지형 보정 관측 시각을 계산한다."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from math import cos, radians, sqrt

from astral import LocationInfo, Observer, refraction_at_zenith
from astral.sun import azimuth, elevation, sun

from .data import DATA_DIR, KST, config


def sun_times(lat: float, lon: float, d: date) -> dict[str, datetime]:
    loc = LocationInfo(latitude=lat, longitude=lon, timezone="Asia/Seoul")
    s = sun(loc.observer, date=d, tzinfo=KST)
    return {"dawn": s["dawn"], "sunrise": s["sunrise"], "sunset": s["sunset"], "dusk": s["dusk"]}


def sun_summary(oreum: dict, d: date) -> dict:
    s = sun_times(oreum["lat"], oreum["lon"], d)
    fmt = lambda t: t.strftime("%H:%M")  # noqa: E731
    return {
        "oreum": oreum["name"],
        "date": d.isoformat(),
        "civil_dawn": fmt(s["dawn"]),
        "sunrise": fmt(s["sunrise"]),
        "sunset": fmt(s["sunset"]),
        "civil_dusk": fmt(s["dusk"]),
        "daylight": f"{int((s['sunset'] - s['sunrise']).total_seconds() // 3600)}시간 "
                    f"{int((s['sunset'] - s['sunrise']).total_seconds() % 3600 // 60)}분",
        "note": "해발 0m·평평한 지평선 기준 천문 시각입니다. 전망점 높이, 주변 지형과 구름에 따라 실제 관측 시각이 달라질 수 있습니다.",
    }


@lru_cache(maxsize=1)
def _viewpoints() -> dict:
    path = DATA_DIR / "sun_viewpoints.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _horizon_at(viewpoint: dict, bearing: float) -> float:
    entries = viewpoint["horizon_deg"]
    index = (bearing % 360) / viewpoint["azimuth_step_deg"]
    lo = int(index)
    fraction = index - lo
    return entries[lo] * (1 - fraction) + entries[(lo + 1) % len(entries)] * fraction


def _terrain_crossing(viewpoint: dict, start: datetime, end: datetime) -> datetime | None:
    observer = Observer(viewpoint["lat"], viewpoint["lon"])
    solar_radius_deg = 0.26667

    def visible(moment: datetime) -> bool:
        center = elevation(observer, moment, with_refraction=False)
        bearing = azimuth(observer, moment)
        # 태양 원반 상단을 가로로 샘플링해 능선 위로 일부라도 보이는지 확인한다.
        for fraction in (0.0, -0.5, 0.5, -0.9, 0.9):
            upper = center + solar_radius_deg * sqrt(1 - fraction * fraction)
            apparent = upper + refraction_at_zenith(90 - upper)
            offset = fraction * solar_radius_deg / cos(radians(center))
            if apparent > _horizon_at(viewpoint, bearing + offset):
                return True
        return False

    # 새벽 쪽에서 첫 관측을, 저녁 쪽에서 마지막 관측을 찾는다.
    # 가까운 능선에 가려진 경우를 위해 탐색 범위는 낮 전체를 포함한다.
    step = timedelta(seconds=20)
    forward = start < end
    outside = start
    while outside != end:
        candidate = min(outside + step, end) if forward else max(outside - step, end)
        if visible(candidate):
            inside = candidate
            for _ in range(8):
                middle = outside + (inside - outside) / 2
                if visible(middle):
                    inside = middle
                else:
                    outside = middle
            return inside
        outside = candidate
    return None


def terrain_summary(oreum: dict, d: date) -> dict | None:
    viewpoint = _viewpoints().get(oreum["id"])
    coordinates = [oreum["lat"], oreum["lon"]]
    if viewpoint is None or [viewpoint["lat"], viewpoint["lon"]] != coordinates:
        return None

    reference = sun_times(*coordinates, d)
    morning = reference["dawn"] - timedelta(minutes=30)
    evening = reference["dusk"] + timedelta(minutes=30)
    settings = config()
    events = {}
    for event, start, end in (("sunrise", morning, evening), ("sunset", evening, morning)):
        lead = settings[f"{event}_arrive_before_min"]
        crossing = _terrain_crossing(viewpoint, start, end)
        # 관측 시각은 반올림하고 도착 목표는 늦어지지 않도록 내림한다.
        events[event] = {
            "visible_time": (crossing + timedelta(seconds=30)).strftime("%H:%M") if crossing else None,
            "arrive_by": (crossing - timedelta(minutes=lead)).strftime("%H:%M") if crossing else None,
            "lead_minutes": lead,
        }
    return {
        "viewpoint": f"{oreum['name']} 등록 지점",
        "coordinates": coordinates,
        "surface_elevation_m": viewpoint["surface_elevation_m"],
        "sun_visible": any(event["visible_time"] is not None for event in events.values()),
        "data": "Copernicus GLO-30 제주 타일 내 반경 50km 지표면과 해수면 지평선",
        "notes": "도착 목표는 표시된 등록 좌표 기준입니다. 등록 지점은 오름에 따라 분화구, 입구 또는 산기슭일 수 있습니다. 구름과 출입 조건은 따로 확인하세요.",
        "events": events,
    }
