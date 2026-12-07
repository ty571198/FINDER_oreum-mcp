"""관광공사·공식 CSV로 추가한 오름."""
from datetime import date, datetime

from oreum_mcp import plan, recommend
from oreum_mcp.access import check_access
from oreum_mcp.data import KST, all_oreums, find_oreum

NOW = datetime(2026, 12, 7, 21, 0, tzinfo=KST)


def test_closure_until_date():
    o = find_oreum("도너리오름")
    assert check_access(o, date(2026, 12, 20), now=NOW)["closed_reasons"]
    later = check_access(o, date(2027, 1, 5), now=NOW)
    assert not later["closed_reasons"] and any("종료 예정일" in w for w in later["warnings"])


def test_unknown_access_warns():
    a = check_access(find_oreum("알밤오름"), date(2026, 12, 8), now=NOW)
    assert a["access_kind"] == "운영 정보 미확인" and a["fee"] == "확인 안 됨"
    assert any("확인되지 않은" in w for w in a["warnings"])


def test_open_tour_oreum():
    a = check_access(find_oreum("사라봉"), date(2026, 12, 8), now=NOW)
    assert "상시 개방" in a["hours"] and a["status"] == "탐방 가능"


def test_seasonal_hours_parsed():
    o = find_oreum("산굼부리")
    months = sorted(m for h in o["access"]["hours"] for m in h["months"])
    assert months == list(range(1, 13))
    p = plan.plan_visit("산굼부리", date(2026, 12, 8), start_time="17:30", now=NOW, with_alternatives=False)
    assert not p["possible"]


def test_plan_estimate_warning():
    p = plan.plan_visit("사라봉", date(2026, 12, 8), now=NOW, with_alternatives=False)
    assert p["possible"] and any("추정" in w for w in p["warnings"])


def test_recommend_prefers_verified():
    r = recommend.recommend(date(2026, 12, 8), use_weather=False, use_vegetation=False, use_fire=False,
                            now=NOW, limit=5)
    lv = {o["name"]: o["data_level"] for o in all_oreums()}
    assert all(lv[x["oreum"]] != "official_csv" for x in r["recommendations"][:3])
    assert any("도너리" in e["oreum"] for e in r["excluded"])


def test_area_north():
    r = recommend.recommend(date(2026, 12, 8), area="북부", use_weather=False, use_vegetation=False,
                            use_fire=False, now=NOW)
    assert r["recommendations"] and all(x["area"] == "북부" for x in r["recommendations"])
