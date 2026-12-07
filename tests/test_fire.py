"""산불 위험·목적 동의어."""
from datetime import date, datetime

import pytest

from oreum_mcp import checklist, fire, recommend
from oreum_mcp.data import KST, find_oreum

NOW = datetime(2026, 12, 6, 16, 30, tzinfo=KST)


@pytest.mark.parametrize("idx,level", [(12, "낮음"), (50.9, "낮음"), (51, "다소높음"), (66, "높음"), (86, "매우높음")])
def test_level_thresholds(idx, level):
    assert fire.level_of(idx) == level


def test_season():
    assert "가을" in fire.season_of(date(2026, 12, 6))
    assert "봄" in fire.season_of(date(2027, 3, 10))
    assert fire.season_of(date(2026, 12, 20)) is None


def test_city_mapping():
    assert fire.city_of(find_oreum("새별")) == "제주시"
    assert fire.city_of(find_oreum("따라비")) == "서귀포시"


@pytest.mark.parametrize("item,expected", [
    ({"meanavg": "64", "maxi": "80"}, 64.0),
    ({"d0": "30"}, 30.0),
    ({"meanAvg": 88}, 88.0),
])
def test_parse_variants(item, expected):
    body = {"response": {"body": {"items": {"item": [item]}}}}
    assert fire.parse_items(body)["index"] == expected


def test_parse_unknown_fields_reports_keys():
    body = {"response": {"body": {"items": {"item": {"foo": "1", "bar": "2"}}}}}
    r = fire.parse_items(body)
    assert r["index"] is None and r["fields_seen"] == ["bar", "foo"]


def test_out_of_range_gives_season_only():
    r = fire.get_fire_risk(find_oreum("새별"), date(2026, 12, 12), now=NOW)
    assert r["available"] is False and r["fire_season"] and r["cautions"]


def test_recommend_penalizes_high_fire(monkeypatch):
    def fake(os_, d, now=None):
        return {o["id"]: {"available": True, "level": "매우높음" if o["town"].startswith("제주시") else "낮음",
                          "index": 90 if o["town"].startswith("제주시") else 20,
                          "city": fire.city_of(o), "fire_season": None} for o in os_}
    monkeypatch.setattr(fire, "risk_for_cities", fake)
    r = recommend.recommend(date(2026, 12, 7), purpose="일출", fitness="초보",
                            use_weather=False, use_vegetation=False, use_fire=True, now=NOW)
    by = {x["oreum"]: x for x in r["recommendations"] + [{"oreum": n} for n in r["others"]]}
    jeju = [x for x in r["recommendations"] if any("산불위험 매우높음" in s for s in x["reasons"])]
    assert all("제주시" in find_oreum(x["oreum"])["town"] for x in jeju)
    assert any("산불위험 반영" in b and "매우높음" in b for b in r["basis"])


@pytest.mark.parametrize("text", ["숲이 울창한 곳", "그늘 많은 오름", "녹음 짙은 데"])
def test_forest_synonyms(text):
    assert recommend._purpose(text)[0] == "숲"


def test_checklist_has_fire_season_caution():
    c = checklist.get_checklist(find_oreum("새별"), date(2026, 12, 6))
    assert any("산불조심기간" in x for x in c["cautions"])
