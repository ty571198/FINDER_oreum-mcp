"""일출·일몰과 박명 시각 계산(천문 계산, 지형·구름 미반영)."""
from __future__ import annotations

from datetime import date, datetime

from astral import LocationInfo
from astral.sun import sun

from .data import KST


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
        "note": "해발 0m·평평한 지평선 기준 계산값입니다. 정상 높이와 구름에 따라 실제 보이는 시각은 몇 분 다를 수 있습니다.",
    }
