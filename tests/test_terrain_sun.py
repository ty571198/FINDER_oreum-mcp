"""등록 오름의 지형 보정 관측 시각과 도착 목표."""
from datetime import date
from math import isfinite

from oreum_mcp.data import every_oreum, find_oreum
from oreum_mcp.server import get_sun_times
from oreum_mcp.sun import _viewpoints, terrain_summary


def test_suwolbong_returns_terrain_times_with_arrival_targets():
    result = get_sun_times("수월봉", "2026-12-08")
    assert (result["sunrise"], result["sunset"]) == ("07:26", "17:27")
    terrain = result["terrain_viewpoint"]
    assert terrain["coordinates"] == [33.2947589554, 126.1634097074]
    assert terrain["sun_visible"] is True
    assert terrain["events"] == {
        "sunrise": {"visible_time": "07:27", "arrive_by": "07:12", "lead_minutes": 15},
        "sunset": {"visible_time": "17:29", "arrive_by": "16:58", "lead_minutes": 30},
    }


def test_all_registered_oreums_have_current_terrain_predictions():
    profiles = _viewpoints()
    oreums = every_oreum()
    assert profiles.keys() == {oreum["id"] for oreum in oreums}
    for oreum in oreums:
        result = get_sun_times(oreum["id"], "2026-12-08")
        terrain = result["terrain_viewpoint"]
        assert terrain["coordinates"] == [oreum["lat"], oreum["lon"]], oreum["id"]
        assert isfinite(terrain["surface_elevation_m"]), oreum["id"]
        assert terrain["sun_visible"] is True, oreum["id"]
        for event in terrain["events"].values():
            assert event["arrive_by"] < event["visible_time"], oreum["id"]


def test_solar_search_includes_late_exposure_and_early_obstruction():
    result = get_sun_times("산굼부리", "2026-12-08")
    terrain = result["terrain_viewpoint"]
    assert terrain["events"]["sunrise"]["visible_time"] == "09:11"
    assert terrain["events"]["sunset"]["visible_time"] == "14:11"


def test_changed_coordinate_does_not_use_a_stale_horizon():
    changed = {**find_oreum("금오름"), "lat": 33.36}
    assert terrain_summary(changed, date(2026, 12, 8)) is None


def test_csv_corrections_reach_the_catalog():
    albam = find_oreum("albam")
    al = find_oreum("al")
    assert (albam["lat"], albam["lon"]) == (33.49113, 126.7125)
    assert (al["lat"], al["lon"]) == (33.48137, 126.8855)
    assert find_oreum("sesin")["town"] == "제주시 한경면 청수리"
    assert find_oreum("docheong")["elevation_m"] == 100.5
    assert "비고 98m" in find_oreum("wonmul")["summary"]
