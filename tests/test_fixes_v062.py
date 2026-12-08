"""v0.6.2: 근처 거리, 강풍 대안, 요금 표시, 목적 태그 보완."""
from datetime import date, datetime

from oreum_mcp import alerts, recommend, weather
from oreum_mcp.data import KST, find_oreum

NOW = datetime(2026, 12, 7, 21, 0, tzinfo=KST)
TODAY = date(2026, 12, 7)
BODY = {"response": {"body": {"items": {"item": [{
    "tmFc": 202612072000, "t6": "o 강풍주의보 : 제주도(제주도산지, 추자도)"}]}}}}


def _rec(monkeypatch, **kw):
    monkeypatch.setattr(weather, "risk_for_many", lambda *a, **k: {})
    return recommend.recommend(TODAY, use_vegetation=False, use_fire=False, now=NOW, **kw)


def test_near_excludes_far(monkeypatch):
    r = _rec(monkeypatch, purpose="가볍게", near="협재해수욕장", limit=3)
    assert all(x["drive_min_from_origin"] <= recommend.NEAR_MAX_MIN for x in r["recommendations"])


def test_short_easy_extra_counts_as_light(monkeypatch):
    r = _rec(monkeypatch, purpose="가볍게", near="협재해수욕장", limit=5)
    assert any("짧은 코스" in " ".join(x["reasons"]) and x["total_min"] <= 40 for x in r["recommendations"])


def test_calm_alternatives_skip_steep_and_alert(monkeypatch):
    monkeypatch.setattr(alerts, "fetch_status", lambda: alerts.parse_status(BODY))
    alts = recommend.calm_alternatives(find_oreum("큰노꼬메"), TODAY, now=NOW)
    names = [a["oreum"] for a in alts]
    assert "바리메오름" not in names and "족은노꼬메오름" not in names
    for n in names:
        o = find_oreum(n)
        assert o["courses"][0]["difficulty"] != "상" and (o.get("elevation_m") or 0) < 600


def test_paid_oreum_shows_fee(monkeypatch):
    r = _rec(monkeypatch, near="산굼부리", limit=5)
    item = next(x for x in r["recommendations"] if x["oreum"] == "산굼부리")
    assert item["fee"].startswith("성인") and item["hours"].startswith("09:00")
