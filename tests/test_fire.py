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


def _row(t, mean, d=(100, 0, 0, 0)):
    return {"analdate": t, "meanavg": mean, "maxi": mean + 10, "mini": 4,
            "d1": d[0], "d2": d[1], "d3": d[2], "d4": d[3], "area": "97,748"}


BODY = {"response": {"body": {"items": {"item": [
    _row("2026-12-07 19", 15), _row("2026-12-08 03", 70, (20, 30, 50, 0)), _row("2026-12-08 09", 40),
    _row("2026-12-08 15", 55, (50, 50, 0, 0)), _row("2026-12-09 00", 20)]}}}}


def test_parse_rows():
    rows = fire.parse_items(BODY)
    assert len(rows) == 5 and rows[0]["mean"] == 15 and rows[1]["share"] == [20, 30, 50, 0]


def test_no_window_uses_whole_day_max():
    s = fire.summarize_day(fire.parse_items(BODY), date(2026, 12, 8))
    assert s["index"] == 70 and s["peak_time"] == "03시" and "미지정" in s["basis"]


def test_window_uses_trip_hours():
    rows = fire.parse_items(BODY)
    s = fire.summarize_day(rows, date(2026, 12, 8), "14:00", "16:30")
    assert s["index"] == 55 and s["level"] == "다소높음" and s["area_share"]["다소높음"] == 50
    s2 = fire.summarize_day(rows, date(2026, 12, 8), "08:30", "10:00")
    assert s2["index"] == 40


def test_window_without_slot_takes_nearest():
    s = fire.summarize_day(fire.parse_items(BODY), date(2026, 12, 8), "20:00", "20:40")
    assert s["peak_time"] == "15시" and s["index"] == 55


def test_summarize_missing_day():
    assert fire.summarize_day(fire.parse_items(BODY), date(2026, 12, 12)) is None


def test_out_of_range_gives_season_only():
    r = fire.get_fire_risk(find_oreum("새별"), date(2026, 12, 13), now=NOW)
    assert r["available"] is False and r["fire_season"] and r["cautions"]


def test_recommend_penalizes_high_fire(monkeypatch):
    def fake(os_, d, now=None, windows=None):
        return {o["id"]: {"available": True, "level": "매우높음" if o["town"].startswith("제주시") else "낮음",
                          "index": 90 if o["town"].startswith("제주시") else 20, "peak_time": "15시",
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
