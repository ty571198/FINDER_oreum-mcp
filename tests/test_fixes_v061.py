"""v0.6.1 테스트에서 나온 버그 수정 확인."""
from datetime import date, datetime

from oreum_mcp import alerts, recommend, server, weather
from oreum_mcp.data import KST, find_oreum, needs_ferry, trip

NOW = datetime(2026, 12, 7, 21, 0, tzinfo=KST)
TODAY = date(2026, 12, 7)
BODY = {"response": {"body": {"items": {"item": [{
    "tmFc": 202612072000, "t6": "o 강풍주의보 : 제주도(제주도산지, 추자도)"}]}}}}


def _plan(start, finish, dawn="06:56", dusk="17:54"):
    return {"timeline": [{"time": "x"}, {"time": start}, {"time": finish}],
            "sun": {"civil_dawn": dawn, "civil_dusk": dusk}}


def test_dark_minutes_capped_by_walk():
    assert recommend.dark_minutes(_plan("00:26", "01:11")) == 45  # 탐방 시간보다 길 수 없음(예전 392분)
    assert recommend.dark_minutes(_plan("06:30", "08:00")) == 26
    assert recommend.dark_minutes(_plan("17:30", "18:30")) == 36
    assert recommend.dark_minutes(_plan("23:30", "00:30")) == 60  # 자정 넘김
    assert recommend.dark_minutes(_plan("09:00", "10:00")) == 0


def test_ferry():
    assert needs_ferry(find_oreum("비양봉")) and needs_ferry(find_oreum("소머리오름"))
    assert not needs_ferry(find_oreum("새별오름"))
    assert trip(find_oreum("금오름"), find_oreum("비양봉"))["ferry_required"]
    assert "ferry_required" not in trip(find_oreum("금오름"), find_oreum("새별오름"))


def test_recommend_marks_ferry(monkeypatch):
    monkeypatch.setattr(weather, "risk_for_many", lambda *a, **k: {})
    r = recommend.recommend(TODAY, near="협재해수욕장", use_vegetation=False, use_fire=False, now=NOW, limit=5)
    items = r["recommendations"]
    assert all(("ferry_required" in x) == (x["oreum"] in ("비양봉",)) for x in items if x["oreum"] in ("비양봉", "금오름"))
    by = {x["oreum"]: x for x in items}
    if "비양봉" in by:
        assert any("배편" in why for why in by["비양봉"]["reasons"])


def test_alternatives_skip_alert_zone(monkeypatch):
    monkeypatch.setattr(alerts, "fetch_status", lambda: alerts.parse_status(BODY))
    o = find_oreum("큰노꼬메")
    names = [a["oreum"] for a in recommend.calm_alternatives(o, TODAY, now=NOW)]
    assert names and not any(n in names for n in ("족은노꼬메오름", "한대오름", "궷물오름"))
    st = alerts.parse_status(BODY)
    for n in names:
        assert not alerts.blocked(find_oreum(n), TODAY, NOW, st)
    alts = recommend.alternatives(o, TODAY, now=NOW)
    assert alts and all(not alerts.blocked(find_oreum(a["oreum"]), TODAY, NOW, st) for a in alts)
    assert all(a["map_url"].startswith("https://map.kakao.com/") for a in alts)


def test_compact_groups_alerts():
    r = {"others": [f"o{i}" for i in range(25)], "recommendations": [], "basis": [],
         "excluded": [{"oreum": "A", "reason": "기상특보 발효: 강풍주의보(제주도산지)"},
                      {"oreum": "B", "reason": "기상특보 발효: 강풍주의보(제주도산지)"},
                      {"oreum": "C", "reason": "매주 화요일 휴무"}]}
    c = server._compact(r)
    assert len(c["others"]) == 10 and c["others_count"] == 25
    assert {"oreum": "C", "reason": "매주 화요일 휴무"} in c["excluded"]
    assert {"oreums": ["A", "B"], "count": 2, "reason": "기상특보 발효: 강풍주의보(제주도산지)"} in c["excluded"]


def test_same_name_split():
    a, b = find_oreum("갯거리오름"), find_oreum("갯거리오름(대포동)")
    assert a["area"] == "서부" and "한림" in a["town"]
    assert b["id"] != a["id"] and "대포동" in b["town"]
