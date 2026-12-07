"""'근처' 기준 위치."""
from datetime import date, datetime

import pytest

from oreum_mcp import places, recommend
from oreum_mcp.data import KST, OreumNotFound

NOW = datetime(2026, 12, 7, 21, 0, tzinfo=KST)


@pytest.mark.parametrize("text,kind,name", [
    ("다랑쉬", "오름", "다랑쉬오름"), ("제주공항", "주요 장소", "제주국제공항"),
    ("협재해수욕장 근처 숙소", "주요 장소", "협재해수욕장"), ("애월읍", "읍면동", "애월읍"),
    ("33.25,126.41", "좌표", "좌표(33.25, 126.41)"),
])
def test_resolve(text, kind, name):
    r = places.resolve(text)
    assert r["kind"] == kind and r["name"] == name and 33.1 < r["lat"] < 33.6


def test_unknown_without_kakao(monkeypatch):
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)
    with pytest.raises(OreumNotFound, match="위치를 찾지 못했습니다"):
        places.resolve("어딘가모를펜션")


def test_recommend_near_landmark():
    r = recommend.recommend(date(2026, 12, 8), near="협재", use_weather=False, use_vegetation=False,
                            use_fire=False, now=NOW, limit=3)
    assert all(x["drive_min_from_origin"] <= 30 for x in r["recommendations"])
    assert any("기준 위치: 협재해수욕장" in b for b in r["basis"])
    assert r["recommendations"][0]["map_url"].startswith("https://map.kakao.com/link/to/")
