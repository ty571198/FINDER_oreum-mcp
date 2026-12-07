"""기상특보 구역 매칭·파싱·추천 반영."""
from datetime import date, datetime

from oreum_mcp import alerts, recommend
from oreum_mcp.data import KST, find_oreum

NOW = datetime(2026, 12, 7, 21, 0, tzinfo=KST)
TODAY = date(2026, 12, 7)


def test_zones():
    assert "제주도산지" in alerts.zones_of(find_oreum("큰노꼬메"))  # 해발 833.8m
    z = alerts.zones_of(find_oreum("다랑쉬"))
    assert {"제주시중산간", "제주시동부"} <= z  # 정상 382m, 기슭 155m
    assert "서귀포시동부" in alerts.zones_of(find_oreum("성산일출봉"))
    assert "제주시동부" in alerts.zones_of(find_oreum("소머리오름"))  # 우도
    assert "서귀포시서부" in alerts.zones_of(find_oreum("송악산"))


BODY = {"response": {"body": {"items": {"item": [{
    "tmFc": 202612072000,
    "t6": "o 강풍주의보 : 제주도산지, 제주시중산간\no 건조주의보 : 제주시북부, 서귀포시남부",
    "t7": "o 대설 예비특보 : 12월 08일 새벽(00시~06시) : 제주도산지",
}]}}}}


def test_parse_status():
    st = alerts.parse_status(BODY)
    assert {"type": "강풍", "level": "주의보", "zones": ["제주도산지", "제주시중산간"]} in st["active"]
    assert any(w["type"] == "건조" for w in st["active"])
    assert st["preliminary"] and st["preliminary"][0]["zones"] == ["제주도산지"]


def test_grouped_and_marine():
    body = {"response": {"body": {"items": {"item": [{"tmFc": 1, "t6":
            "o 강풍주의보 : 제주도(제주도산지, 추자도)\no 풍랑주의보 : 제주도남쪽바깥먼바다, 제주도앞바다"}]}}}}
    st = alerts.parse_status(body)
    assert st["active"] == [{"type": "강풍", "level": "주의보", "zones": ["제주도산지", "추자도"]}]
    dal = alerts.for_oreum(find_oreum("다랑쉬"), TODAY, now=NOW, status=st)
    assert alerts.severity(dal) is None
    assert alerts.severity(alerts.for_oreum(find_oreum("큰노꼬메"), TODAY, now=NOW, status=st)) == "위험"


def test_for_oreum_severity():
    st = alerts.parse_status(BODY)
    dal = alerts.for_oreum(find_oreum("다랑쉬"), TODAY, now=NOW, status=st)
    assert alerts.severity(dal) == "위험" and any("미루세요" in m for m in alerts.messages(dal, find_oreum("다랑쉬")))
    seo = alerts.for_oreum(find_oreum("삼매봉"), TODAY, now=NOW, status=st)
    assert alerts.severity(seo) == "주의"  # 서귀포시남부 건조주의보만(정상 153m)
    later = alerts.for_oreum(find_oreum("다랑쉬"), date(2026, 12, 10), now=NOW, status=st)
    assert not later["checked"] and "오늘·내일" in later["note"]


def test_recommend_excludes_alert_zone(monkeypatch):
    monkeypatch.setattr(alerts, "fetch_status", lambda: alerts.parse_status(BODY))
    from oreum_mcp import weather  # 날씨 API 없이 특보만 확인
    monkeypatch.setattr(weather, "risk_for_many", lambda *a, **k: {})
    r = recommend.recommend(TODAY, use_vegetation=False, use_fire=False, now=NOW, limit=5)
    assert any(e["reason"].startswith("기상특보 발효: 강풍주의보") for e in r["excluded"])
    assert any("기상특보 반영" in b for b in r["basis"])
