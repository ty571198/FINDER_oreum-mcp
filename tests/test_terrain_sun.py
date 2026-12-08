"""전망점 지형 보정과 기존 천문 시각 응답."""
from datetime import date

from oreum_mcp.data import find_oreum
from oreum_mcp.server import get_sun_times
from oreum_mcp.sun import sun_summary


def test_suwolbong_returns_terrain_times_with_arrival_targets():
    result = get_sun_times("수월봉", "2026-12-08")
    assert (result["sunrise"], result["sunset"]) == ("07:26", "17:27")
    terrain = result["terrain_viewpoint"]
    assert terrain["coordinates"] == [33.2947589554, 126.1634097074]
    assert terrain["events"] == {
        "sunrise": {"visible_time": "07:27", "arrive_by": "07:12", "lead_minutes": 15},
        "sunset": {"visible_time": "17:29", "arrive_by": "16:58", "lead_minutes": 30},
    }


def test_oreum_without_a_terrain_profile_keeps_astronomical_times():
    result = get_sun_times("금오름", "2026-12-08")
    expected = sun_summary(find_oreum("금오름"), date(2026, 12, 8))
    assert result == {**expected, "map_url": result["map_url"]}
