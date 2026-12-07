"""저녁 출발·어두운 구간."""
from datetime import date, datetime

from oreum_mcp import recommend
from oreum_mcp.data import KST

NOW = datetime(2026, 12, 6, 16, 30, tzinfo=KST)
D = date(2026, 12, 8)


def _rec(**kw):
    return recommend.recommend(D, use_weather=False, use_vegetation=False, use_fire=False, now=NOW, limit=5, **kw)


def test_dark_minutes():
    p = {"timeline": [{"time": "17:20"}, {"time": "17:30"}, {"time": "18:40"}],
         "sun": {"civil_dawn": "07:00", "civil_dusk": "18:00"}}
    assert recommend.dark_minutes(p) == 40
    p2 = {"timeline": [{"time": "05:50"}, {"time": "06:00"}, {"time": "08:00"}],
          "sun": {"civil_dawn": "07:00", "civil_dusk": "18:00"}}
    assert recommend.dark_minutes(p2) == 60


def test_morning_has_no_dark_penalty():
    r = _rec()
    assert all(x["dark_walk_min"] == 0 for x in r["recommendations"])
    assert "09:00 가정" in r["basis"][0]


def test_evening_start_penalized_and_easy_preferred():
    r = _rec(start_time="18:30")
    allx = r["recommendations"]
    assert allx and all(x["dark_walk_min"] > 0 for x in allx)
    assert any("어두운 시간 도보" in s for s in allx[0]["reasons"])
    assert "출발 18:30" in r["basis"][0]
    # 입장 마감이 있는 성산일출봉은 저녁 출발 시 제외
    assert any("성산" in e["oreum"] for e in r["excluded"])
