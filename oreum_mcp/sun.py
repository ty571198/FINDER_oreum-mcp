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


def _terrain_crossing(viewpoint: dict, reference: datetime, rising: bool) -> datetime | None:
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

    window = timedelta(minutes=65)
    step = timedelta(seconds=20)
    left, end = reference - window, reference + window
    previous = visible(left)
    crossing = None
    while left < end:
        right = min(left + step, end)
        current = visible(right)
        if current != previous and current == rising:
            low, high = left, right
            for _ in range(8):
                middle = low + (high - low) / 2
                if visible(middle) == rising:
                    high = middle
                else:
                    low = middle
            crossing = high
            if rising:
                break
        left, previous = right, current
    return crossing


def terrain_summary(oreum: dict, d: date) -> dict | None:
    viewpoint = _viewpoints().get(oreum["id"])
    if viewpoint is None:
        return None
    reference = sun_times(viewpoint["lat"], viewpoint["lon"], d)
    settings = config()
    result = {}
    for event in ("sunrise", "sunset"):
        crossing = _terrain_crossing(viewpoint, reference[event], rising=event == "sunrise")
        if crossing is not None:
            lead = settings[f"{event}_arrive_before_min"]
            # 관측 시각은 반올림하고 도착 목표는 늦어지지 않도록 내림한다.
            result[event] = {
                "visible_time": (crossing + timedelta(seconds=30)).strftime("%H:%M"),
                "arrive_by": (crossing - timedelta(minutes=lead)).strftime("%H:%M"),
                "lead_minutes": lead,
            }
    return {
        "viewpoint": viewpoint["label"],
        "coordinates": [viewpoint["lat"], viewpoint["lon"]],
        "data": "Copernicus GLO-30 제주 타일 내 반경 40km 지표면과 해수면 지평선",
        "notes": "관광 등록 좌표에서의 지형 기반 추정값입니다. 구름과 현장 출입 조건은 따로 확인하세요.",
        "events": result,
    }
