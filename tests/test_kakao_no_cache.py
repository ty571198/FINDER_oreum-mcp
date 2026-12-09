"""카카오 로컬 API 결과는 저장하지 않고 매번 실시간으로 조회한다(카카오 운영정책)."""
import httpx

from oreum_mcp import places


def test_place_lookup_calls_kakao_every_time(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-key")
    calls = []
    doc = {"place_name": "테스트카페", "y": "33.40", "x": "126.30",
           "road_address_name": "제주 제주시 예시로 1"}

    def get(url, *, params, headers, timeout):
        calls.append(params["query"])
        return httpx.Response(200, json={"documents": [doc]}, request=httpx.Request("GET", url))

    monkeypatch.setattr(places.httpx, "get", get)
    a = places._kakao("테스트카페")
    b = places._kakao("테스트카페")
    assert a == b and a["name"] == "테스트카페"
    assert len(calls) == 2
    assert not hasattr(places, "_cache")
