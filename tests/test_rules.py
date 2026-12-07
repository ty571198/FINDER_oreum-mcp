"""규칙·계산이 항상 같은 결과를 내는지 확인한다(재실행 일관성)."""
from datetime import date, datetime

import pytest

from oreum_mcp import access, checklist, plan, weather
from oreum_mcp.data import KST, OreumNotFound, all_oreums, find_oreum

NOW = datetime(2026, 12, 6, 16, 30, tzinfo=KST)


def test_data_integrity():
    ids = [o["id"] for o in all_oreums()]
    assert len(ids) == len(set(ids)) and len(ids) >= 130
    for o in all_oreums():
        assert 33.1 < o["lat"] < 33.6 and 126.1 < o["lon"] < 127.0
        assert o["courses"] and o["sources"]


@pytest.mark.parametrize("name,expected", [
    ("다랑쉬", "다랑쉬오름"), ("월랑봉", "다랑쉬오름"), ("용눈이 오름", "용눈이오름"),
    ("일출봉", "성산일출봉"), ("geomun", "거문오름"),
])
def test_find_oreum(name, expected):
    assert find_oreum(name)["name"] == expected


def test_unknown_oreum_points_to_search():
    with pytest.raises(OreumNotFound, match="search_oreum"):
        find_oreum("한라산")


def test_geomun_tuesday_closed():
    r = access.check_access(find_oreum("거문오름"), date(2026, 12, 22), now=NOW)
    assert r["status"] == "휴무" and "화요일" in r["closed_reasons"][0]


def test_geomun_seollal_closed_and_eve_warning():
    assert access.check_access(find_oreum("거문"), date(2027, 2, 7), now=NOW)["closed_reasons"] == ["설날 휴무"]
    assert access.check_access(find_oreum("거문"), date(2027, 2, 8), now=NOW)["warnings"]


def test_geomun_booking_window():
    r = access.check_access(find_oreum("거문"), date(2027, 1, 8), now=NOW)["reservation"]
    assert r["booking_opens"] == "2026-12-01 09:00"
    assert r["booking_closes"] == "2027-01-07 17:00"
    future = access.check_access(find_oreum("거문"), date(2027, 2, 10), now=NOW)["reservation"]
    assert future["booking_opens"] == "2027-01-01 09:00" and future["booking_state"] == "예약 오픈 전"


def test_seongsan_first_monday_closed():
    assert access.check_access(find_oreum("성산일출봉"), date(2027, 1, 4), now=NOW)["status"] == "휴무"
    assert access.check_access(find_oreum("성산일출봉"), date(2027, 1, 5), now=NOW)["status"] != "휴무"


def test_seongsan_first_monday_shifts_on_holiday():
    # 2027-03-01(월)은 삼일절 → 다음 날 휴무
    assert access.check_access(find_oreum("성산"), date(2027, 3, 1), now=NOW)["status"] != "휴무"
    assert access.check_access(find_oreum("성산"), date(2027, 3, 2), now=NOW)["status"] == "휴무"


def test_songaksan_restriction_expiry_warning():
    before = access.check_access(find_oreum("송악산"), date(2027, 1, 1), now=NOW)
    after = access.check_access(find_oreum("송악산"), date(2027, 9, 1), now=NOW)
    assert before["status"] == "부분 통제" and after["warnings"]


def test_sunrise_plan_is_backward_from_sunrise():
    p = plan.plan_visit("다랑쉬", date(2026, 12, 20), goal="일출", now=NOW)
    steps = {t["step"]: t["time"] for t in p["timeline"]}
    assert p["possible"] and steps["일출"] == p["sun"]["sunrise"]
    assert steps["정상(능선) 도착"] < steps["일출"]
    assert any("헤드랜턴" in w for w in p["warnings"])


def test_fitness_scales_duration():
    a = plan.plan_visit("새별", date(2026, 12, 20), fitness="숙련", now=NOW)["durations_min"]["up"]
    b = plan.plan_visit("새별", date(2026, 12, 20), fitness="초보", now=NOW)["durations_min"]["up"]
    assert a < b


def test_reservation_oreum_snaps_to_slot_and_blocks_late_full_course():
    ok = plan.plan_visit("거문", date(2026, 12, 23), start_time="10:10", now=NOW)
    assert ok["timeline"][1]["time"] == "10:30"
    blocked = plan.plan_visit("거문", date(2026, 12, 23), course_name="전체", start_time="13:20", now=NOW)
    assert not blocked["possible"] and "13:30" in blocked["reason"]
    assert not plan.plan_visit("거문", date(2026, 12, 23), goal="일출", now=NOW)["possible"]


def test_seongsan_sunrise_respects_opening_time():
    p = plan.plan_visit("성산일출봉", date(2027, 1, 10), goal="일출", now=NOW)
    assert p["timeline"][1]["time"] >= "06:00"


def test_plan_is_deterministic():
    args = ("따라비", date(2026, 12, 27))
    assert plan.plan_visit(*args, goal="일몰", now=NOW) == plan.plan_visit(*args, goal="일몰", now=NOW)


def test_day_route_skips_closed_and_flags_wait():
    r = plan.plan_day_route(["다랑쉬", "거문", "새별"], date(2026, 12, 22), start_time="07:00",
                            end_with_sunset=True, now=NOW)
    assert [s["oreum"] for s in r["stops"]] == ["다랑쉬오름", "새별오름"]
    assert r["skipped"][0]["oreum"] == "거문오름"
    assert any("비어요" in w for w in r["warnings"])


def test_checklist_winter_sunset():
    c = checklist.get_checklist(find_oreum("새별"), date(2026, 12, 20), "sunset")
    assert c["season"] == "겨울" and any("헤드랜턴" in i for i in c["items"])


def test_kma_grid_known_points():
    assert weather.latlon_to_grid(37.5665, 126.9780) == (60, 127)  # 서울시청
    assert weather.latlon_to_grid(33.4996, 126.5312) == (53, 38)   # 제주시청


def test_kma_base_time():
    assert weather.latest_base(datetime(2026, 12, 6, 5, 5, tzinfo=KST)).hour == 2
    assert weather.latest_base(datetime(2026, 12, 6, 5, 15, tzinfo=KST)).hour == 5
    assert weather.latest_base(datetime(2026, 12, 6, 1, 0, tzinfo=KST)).day == 5


def test_weather_parse_and_assess():
    items = []
    for hh, tmp, wsd, pop, pcp in [("0900", "3", "15", "70", "2.0mm"), ("1200", "5", "8", "30", "강수없음")]:
        for cat, val in [("TMP", tmp), ("WSD", wsd), ("POP", pop), ("PCP", pcp), ("SKY", "4"), ("PTY", "1")]:
            items.append({"fcstDate": "20261207", "fcstTime": hh, "category": cat, "fcstValue": val})
    hours = weather.parse_kma(items, date(2026, 12, 7))
    risk = weather.assess(hours)
    assert len(hours) == 2 and risk["level"] == "위험" and risk["max_wind_ms"] == 15


def test_weather_out_of_range_has_message():
    r = weather.get_weather(find_oreum("다랑쉬"), date(2026, 12, 20), now=NOW)
    assert r["available"] is False and "3일" in r["message"]
