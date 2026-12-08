from urllib.parse import unquote

import httpx
import pytest

from oreum_mcp import places
from oreum_mcp.data import every_oreum, find_oreum
from oreum_mcp.server import get_nearby_restaurants


def restaurant(name, distance, **overrides):
    return {
        "place_name": name,
        "category_group_code": "FD6",
        "category_name": "음식점 > 한식",
        "distance": str(distance),
        "road_address_name": "제주 제주시 예시로 1",
        "address_name": "제주 제주시 예시리 1",
        "phone": "064-000-0000",
        "place_url": "http://place.map.kakao.com/123456",
        **overrides,
    }


@pytest.fixture
def kakao(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-key")
    calls = []
    documents = []

    def get(url, *, params, headers, timeout):
        calls.append((url, params, headers))
        return httpx.Response(200, json={"documents": documents}, request=httpx.Request("GET", url))

    monkeypatch.setattr(places.httpx, "get", get)
    return calls, documents


def test_category_search_returns_valid_restaurants_in_distance_order(kakao):
    calls, documents = kakao
    documents.extend([
        restaurant("가게 B", 450),
        restaurant("가게 A", 50, road_address_name="", phone=""),
        restaurant("반경 밖 가게", 1001),
        restaurant("비음식점", 30, category_group_code="CE7"),
        restaurant("거리 누락", ""),
    ])
    result = get_nearby_restaurants("새별오름", radius_m=1000)
    oreum = find_oreum("새별오름")
    assert calls == [(
        places.KAKAO_CATEGORY_URL,
        {"category_group_code": "FD6", "x": oreum["lon"], "y": oreum["lat"],
         "radius": 1000, "sort": "distance", "size": 5},
        {"Authorization": "KakaoAK test-key"},
    )]
    assert result["available"]
    assert [place["distance_m"] for place in result["restaurants"]] == [50, 450]
    assert result["restaurants"][0] == {
        "name": "가게 A",
        "category": "음식점 > 한식",
        "distance_m": 50,
        "address": "제주 제주시 예시리 1",
        "phone": None,
        "map_url": "http://place.map.kakao.com/123456",
    }
    assert "별점" in result["basis"]


def test_menu_search_uses_keyword_api_with_same_center_and_radius(kakao):
    calls, documents = kakao
    documents.extend([restaurant("가게 A", 500), restaurant("가게 B", 600)])
    result = get_nearby_restaurants("새별", "  고기국수  ", radius_m=3000, limit=1)
    url, params, _ = calls[0]
    assert url == places.KAKAO_URL
    assert params["query"] == "고기국수"
    assert params["category_group_code"] == "FD6"
    assert params["radius"] == 3000 and params["size"] == 1
    assert params["x"] == result["center"]["lon"] and params["y"] == result["center"]["lat"]
    assert result["keyword"] == "고기국수"
    assert len(result["restaurants"]) == 1


def test_every_registered_oreum_can_search_by_id(kakao):
    calls, _ = kakao
    for oreum in every_oreum():
        result = get_nearby_restaurants(oreum["id"])
        assert result["oreum_id"] == oreum["id"]
        assert result["available"] and result["restaurants"] == []
        assert "검색 조건에 맞는 음식점이 없습니다" in result["message"]
    assert [(call[1]["x"], call[1]["y"]) for call in calls] == [
        (oreum["lon"], oreum["lat"]) for oreum in every_oreum()
    ]


def test_duplicate_and_unknown_oreums_do_not_call_kakao(kakao):
    calls, _ = kakao
    ambiguous = get_nearby_restaurants("갯거리")
    assert "getgeoli" in ambiguous["error"] and "kto1889833" in ambiguous["error"]
    assert "등록된 오름" in get_nearby_restaurants("없는오름")["error"]
    assert not calls
    assert get_nearby_restaurants("갯거리오름(대포동)")["oreum_id"] == "kto1889833"


def test_missing_key_uses_map_search_without_http(monkeypatch, kakao):
    calls, _ = kakao
    monkeypatch.delenv("KAKAO_REST_API_KEY")
    result = get_nearby_restaurants("새별오름", "고기국수")
    assert not calls
    assert not result["available"] and result["restaurants"] == []
    assert unquote(result["search_url"]).endswith("제주시 애월읍 고기국수")
    assert result["search_label"] == "제주시 애월읍 고기국수 카카오맵 검색"
    assert "키" not in result["message"]


@pytest.mark.parametrize("status,payload", [
    (403, {"message": "denied"}),
    (200, {"unrelated": []}),
    (200, {"documents": [None, restaurant("거리 누락", "")]}),
])
def test_invalid_provider_response_does_not_report_no_restaurants(monkeypatch, status, payload):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-key")

    def get(url, **_kwargs):
        return httpx.Response(status, json=payload, request=httpx.Request("GET", url))

    monkeypatch.setattr(places.httpx, "get", get)
    result = get_nearby_restaurants("새별오름")
    assert not result["available"] and result["restaurants"] == []
    assert result["search_url"].startswith("https://map.kakao.com/link/search/")
    assert "test-key" not in result["message"]
