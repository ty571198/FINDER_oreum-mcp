"""추천·대안·기본 오름·식생·걷기 좋은 시간대."""
from datetime import date, datetime

import pytest

from oreum_mcp import plan, recommend, vegetation, weather
from oreum_mcp.data import KST, DetailMissing, every_oreum, find_oreum, require_detail

NOW = datetime(2026, 12, 6, 16, 30, tzinfo=KST)


def rec(**kw):
    kw.setdefault("use_weather", False)
    kw.setdefault("use_vegetation", False)
    return recommend.recommend(kw.pop("d", date(2026, 12, 20)), now=NOW, **kw)


# ③ 기본 오름
def test_basic_oreums_loaded_without_duplicates():
    allo = every_oreum()
    assert len(allo) >= 130  # 상세 10 + 관광공사·공식 CSV 추가분
    assert len({o["id"] for o in allo}) == len(allo)
    assert len({o["name"] for o in allo}) == len(allo)


@pytest.mark.parametrize("name,expected,detail", [
    ("아끈다랑쉬", "아끈다랑쉬오름", True), ("윤드리오름", "은월봉", True),
    ("다랑쉬", "다랑쉬오름", True), ("지미봉", "지미봉", True),
])
def test_find_basic_and_detail(name, expected, detail):
    o = find_oreum(name)
    assert o["name"] == expected and o["detail"] is detail


def test_extra_oreum_levels():
    assert find_oreum("다랑쉬")["data_level"] == "full"
    assert find_oreum("사라봉")["data_level"] == "tour"
    assert find_oreum("알밤오름")["data_level"] == "official_csv"


# ① 추천
def test_recommend_sunrise_beginner_excludes_reservation_and_ranks_easy_first():
    r = rec(purpose="일출", fitness="초보")
    names = [x["oreum"] for x in r["recommendations"]]
    assert "거문오름" in [e["oreum"] for e in r["excluded"]]
    assert "다랑쉬오름" not in names  # 난이도 상 감점
    assert all(x["reasons"] for x in r["recommendations"])


def test_recommend_filters_area_time_and_closed_day():
    r = rec(d=date(2026, 12, 22), purpose="가볍게", area="동부", with_kids=True, max_minutes=60)
    names = [x["oreum"] for x in r["recommendations"]]
    reasons = {e["oreum"]: e["reason"] for e in r["excluded"]}
    assert "화요일" in reasons["거문오름"] and "60분" in reasons["다랑쉬오름"]
    assert names[0] in ("아부오름", "용눈이오름")
    assert all(x["area"] == "동부" for x in r["recommendations"])


def test_recommend_is_deterministic():
    assert rec(purpose="억새", d=date(2026, 10, 25)) == rec(purpose="억새", d=date(2026, 10, 25))


def test_recommend_uses_weather_and_vegetation(monkeypatch):
    def hrs(wind):
        return [{"time": f"{h:02d}:00", "temp_c": 12, "wind_ms": wind, "pop_pct": 0, "rain_mm": 0,
                 "snow_cm": 0, "sky": "맑음"} for h in range(5, 21)]
    danger = {"hours": hrs(16), "risk": {}, "best_window": None, "source": "test"}
    calm = {"hours": hrs(2), "risk": {}, "best_window": None, "source": "test"}
    monkeypatch.setattr(weather, "risk_for_many",
                        lambda os_, d, now=None: {o["id"]: (danger if o["id"] == "geum" else calm) for o in os_})
    monkeypatch.setattr(vegetation, "latest_for_many", lambda ids: {i: 0.7 for i in ids})
    r = recommend.recommend(date(2026, 12, 8), purpose="일몰", now=NOW)
    top = r["recommendations"][0]
    assert top["oreum"] != "금오름" and "weather" in top
    assert any("날씨 양호" in x for x in top["reasons"])
    assert "금오름" in r["others"] or "금오름" not in [x["oreum"] for x in r["recommendations"][:1]]


def test_recommend_rejects_bad_input():
    with pytest.raises(ValueError):
        rec(purpose="수영")
    with pytest.raises(ValueError):
        rec(area="북극")


# ② 대안
def test_closed_plan_gets_nearby_alternatives():
    p = plan.plan_visit("거문", date(2026, 12, 22), now=NOW)
    assert not p["possible"] and len(p["alternatives"]) == 3
    drives = [a["drive_min"] for a in p["alternatives"]]
    assert drives == sorted(drives)


def test_sunrise_alternatives_are_sunrise_feasible():
    p = plan.plan_visit("성산일출봉", date(2027, 1, 4), goal="일출", now=NOW)
    assert all(a["oreum"] != "거문오름" for a in p["alternatives"])


def test_calm_alternatives_prefer_forest_or_short():
    alts = recommend.calm_alternatives(find_oreum("새별"), date(2026, 12, 20), now=NOW)
    assert alts and all(a["why"] for a in alts)


# ④ 식생
def _row(day, ndvi, scope="mapped_vegetation", status="ok"):
    return {"oreum_id": "dalangswi", "observed_at": f"{day}T02:10:00+00:00", "metric_scope": scope,
            "ndvi": ndvi, "quality_status": status, "valid_fraction": 0.9}


def test_vegetation_summary_trend_and_rank():
    rows = [_row("2026-12-02", 0.41), _row("2026-11-27", None, status="insufficient_valid_area"),
            _row("2026-11-07", 0.52), _row("2026-12-02", 0.30, scope="all_land")]
    island = {f"o{i}": 0.3 + i * 0.01 for i in range(30)}
    s = vegetation.summarize(find_oreum("다랑쉬"), rows, island, today=date(2026, 12, 6))
    assert s["available"] and s["scope"] == "식생 지도상 식생 구역"
    assert s["latest"]["ndvi"] == 0.41 and s["latest"]["days_ago"] == 4
    assert s["trend"]["direction"] == "옅어지는 중"
    assert s["island_compare"]["oreums_compared"] == 30


def test_vegetation_no_valid_observation():
    s = vegetation.summarize(find_oreum("다랑쉬"), [_row("2026-12-02", None, status="insufficient_valid_area")])
    assert s["available"] is False and "구름" in s["message"]


def test_vegetation_without_config_is_graceful(monkeypatch):
    monkeypatch.delenv("NDVI_API_URL", raising=False)
    r = vegetation.get_vegetation(find_oreum("다랑쉬"))
    assert r["available"] is False and "NDVI_API_URL" in r["message"]
    assert vegetation.get_vegetation(find_oreum("새별"))["available"] is False


# ⑤ 걷기 좋은 시간대
def test_best_window_picks_calm_hours():
    hours = [{"time": f"{h:02d}:00", "temp_c": 8, "wind_ms": 12 if h < 11 else 3, "pop_pct": 10,
              "rain_mm": 0, "snow_cm": 0, "sky": "맑음"} for h in range(6, 19)]
    w = weather.best_window(hours)
    assert w["from"] == "11:00" and w["to"] == "14:00"


def test_green_purpose_ranks_by_satellite(monkeypatch):
    vals = {"geomun": 0.72, "baeg-yagi": 0.40, "youngnuni": 0.45, "dalangswi": 0.66, "abu": 0.38,
            "ttalabi": 0.50, "geum": 0.61, "songaksan": 0.55, **{f"x{i}": 0.3 + i * 0.01 for i in range(10)}}
    monkeypatch.setattr(vegetation, "island_latest", lambda: vals)
    r = recommend.recommend(date(2026, 12, 8), purpose="숲", use_weather=False, now=NOW)  # 화요일: 거문 휴무
    names = [x["oreum"] for x in r["recommendations"]]
    assert names[0] == "다랑쉬오름"  # 열린 오름 중 NDVI 최고
    assert "새별오름" not in names and "성산일출봉" not in names  # 위성 정보 없는 곳은 밀림


def test_sunrise_trip_ignores_afternoon_rain(monkeypatch):
    def hours():
        return [{"time": f"{h:02d}:00", "temp_c": 10, "wind_ms": 2, "pop_pct": 80 if h >= 12 else 10,
                 "rain_mm": 5 if h >= 12 else 0, "snow_cm": 0, "sky": "비" if h >= 12 else "맑음"}
                for h in range(5, 21)]
    monkeypatch.setattr(weather, "risk_for_many", lambda os_, d, now=None: {
        o["id"]: {"hours": hours(), "risk": {}, "best_window": None, "source": "test"} for o in os_})
    r = recommend.recommend(date(2026, 12, 7), purpose="일출", fitness="초보", use_vegetation=False, now=NOW)
    top = r["recommendations"][0]
    assert top["weather"]["level"] == "양호" and top["weather"]["window"].startswith("06:")


def test_best_window_stays_in_daylight():
    o = find_oreum("다랑쉬")
    start_h, end_h = weather.daylight_hours(o, date(2026, 12, 7))
    assert start_h == 8 and end_h == 16  # 일출 07:2x, 일몰 17:2x
    hours = [{"time": f"{h:02d}:00", "temp_c": 10, "wind_ms": 9 if h < 16 else 0, "pop_pct": 0,
              "rain_mm": 0, "snow_cm": 0, "sky": "맑음"} for h in range(5, 21)]
    w = weather.best_window(hours, start_h, end_h)
    assert w["to"] <= "17:00"


def test_risk_for_many_dedupes_grid(monkeypatch):
    calls = []
    def fake(o, d, now):
        calls.append(o["id"])
        return [{"time": "09:00", "temp_c": 10, "wind_ms": 2, "pop_pct": 0, "rain_mm": 0, "snow_cm": 0,
                 "sky": "맑음"}], "test", []
    monkeypatch.setattr(weather, "_fetch_hours", fake)
    a = find_oreum("다랑쉬")
    twin = {**a, "id": "twin", "name": "같은격자"}
    out = weather.risk_for_many([a, twin], date(2026, 12, 7), now=NOW)
    assert len(calls) == 1 and set(out) == {a["id"], "twin"}


def test_vegetation_basis_wording(monkeypatch):
    monkeypatch.setenv("NDVI_API_URL", "http://x"); monkeypatch.setenv("NDVI_READ_API_KEY", "k")
    monkeypatch.setattr(vegetation, "latest_for_many", lambda ids: {})
    r = recommend.recommend(date(2026, 12, 20), purpose="일출", use_weather=False, now=NOW)
    assert "유효값 없음" in r["basis"][-1]
