"""카카오모빌리티 제휴 대중교통 MCP의 요청·응답 계약."""
import httpx
import pytest

from oreum_mcp import places, transit
from oreum_mcp.data import every_oreum, find_oreum
from oreum_mcp.server import get_transit_route


ENDPOINT = "https://apis-navi.kakaomobility.com/affiliate/publictransit/v1/multimodal/directions"
KEY = "test-partner-key"


@pytest.fixture
def capture(monkeypatch):
    monkeypatch.setenv("KAKAO_TRANSIT_REST_API_KEY", KEY)

    def stub(payload, *, status=200):
        requests = []

        def get(url, **kwargs):
            request = httpx.Request("GET", url, params=kwargs["params"], headers=kwargs["headers"])
            requests.append(request)
            return httpx.Response(status, json=payload, request=request)

        monkeypatch.setattr(transit.httpx, "get", get)
        return requests

    return stub


def test_route_calls_affiliate_api_with_coordinates_and_holiday_then_formats_journey(capture):
    requests = capture({
        "result_code": 0,
        "journeys": [{
            "summary": {
                "distance": 18000,
                "total_time": 2640,
                "walking_time": 420,
                "waiting_time": 240,
                "transfer_count": 0,
                "transport_type": ["Walk", "Bus"],
            },
            "sections": [{
                "route": {"route_short_name": "Walk", "route_full_name": "Walk"},
                "departure_stop": {"stop_name": "출발지", "departure_time": -1},
                "arrival_stop": {"stop_name": "고산환승정류장", "arrival_time": -1},
                "distance": 500,
                "time": 420,
                "waiting_time": 0,
            }, {
                "route": {"route_id": "JEB202", "route_short_name": "202",
                          "route_full_name": "202", "vehicle_type_name": "GENERAL",
                          "last_stop_name_of_trip": "제주버스터미널"},
                "departure_stop": {"stop_id": "JEB001", "stop_name": "고산환승정류장",
                                   "departure_time": 86100, "boardable": True},
                "arrival_stop": {"stop_id": "JEB002", "stop_name": "제주버스터미널",
                                 "arrival_time": 88200, "boardable": True},
                "distance": 17500,
                "time": 2100,
                "waiting_time": 240,
                "last_trip": True,
            }],
        }],
    })

    result = get_transit_route("수월봉", "33.499,126.532", "2026-12-25", "23:40")

    [request] = requests
    assert str(request.url.copy_with(query=None)) == ENDPOINT
    assert request.headers["Authorization"] == f"KakaoAK {KEY}"
    oreum = find_oreum("수월봉")
    assert tuple(map(float, request.url.params["start"].split(","))) == (oreum["lon"], oreum["lat"])
    assert request.url.params["goal"] == "126.532,33.499"
    assert request.url.params["date"] == "20261225"
    assert request.url.params["hhmmss"] == "234000"
    assert request.url.params["day_type"] == "Holiday"
    assert request.url.params["route_type"] == "Bus"

    assert result["status"] == "ok"
    assert result["origin"]["name"] == "수월봉"
    assert result["destination"]["lat"] == 33.499
    assert result["date"] == "2026-12-25"
    assert result["departure_time"] == "23:40"
    assert "카카오모빌리티" in result["source"]
    [route] = result["routes"]
    assert route["distance_m"] == 18000
    assert route["duration_min"] == 44
    assert route["walking_min"] == 7
    assert route["waiting_min"] == 4
    assert route["transfers"] == 0
    walk, bus = route["sections"]
    assert walk["mode"].lower() == "walk"
    assert walk["departure_time"] is None and walk["arrival_time"] is None
    assert walk["departure_day_offset"] is None and walk["arrival_day_offset"] is None
    assert bus["mode"].lower() == "bus"
    assert bus["route"] == "202"
    assert bus["headsign"] == "제주버스터미널"
    assert bus["from_stop"]["name"] == "고산환승정류장"
    assert bus["from_stop"]["id"] == "JEB001"
    assert bus["to_stop"]["name"] == "제주버스터미널"
    assert bus["departure_time"] == "23:55"
    assert bus["departure_day_offset"] == 0
    assert bus["arrival_time"] == "00:30"
    assert bus["arrival_day_offset"] == 1


@pytest.mark.parametrize(("provider_code", "http_status", "status"), [
    (1001, 200, "no_route"),
    (0, 200, "no_route"),
    (1, 200, "unavailable"),
    (300, 200, "unavailable"),
    (-5, 403, "unavailable"),
])
def test_provider_no_route_is_distinct_from_service_failure(capture, provider_code, http_status, status):
    payload = {"result_code": provider_code} if http_status == 200 else {"code": provider_code}
    if provider_code == 0:
        payload["journeys"] = []
    requests = capture(payload, status=http_status)

    result = get_transit_route("제주공항", "성산일출봉", "2026-12-12", "18:00")

    [request] = requests
    assert request.url.params["day_type"] == "Saturday"
    assert result["status"] == status
    assert not result.get("routes")


def test_route_uses_requested_address_instead_of_nearby_landmark(monkeypatch):
    monkeypatch.setenv("KAKAO_TRANSIT_REST_API_KEY", KEY)
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-geocoding-key")
    address = "제주 제주시 노형동 920"
    records = []

    def get(url, **kwargs):
        request = httpx.Request("GET", url, params=kwargs["params"], headers=kwargs["headers"])
        records.append(request)
        if url == "https://dapi.kakao.com/v2/local/search/address.json":
            payload = {"documents": [{"address_name": address, "x": "126.472", "y": "33.484"}]}
        else:
            assert url == ENDPOINT
            payload = {"result_code": 1001}
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(transit.httpx, "get", get)

    result = get_transit_route(address, "33.499,126.532", "2026-12-08", "18:00")

    geocode, directions = records
    assert geocode.url.params["query"] == address
    assert geocode.headers["Authorization"] == "KakaoAK test-geocoding-key"
    assert directions.url.params["start"] == "126.472,33.484"
    assert directions.headers["Authorization"] == f"KakaoAK {KEY}"
    assert result["origin"]["name"] == address
    assert result["status"] == "no_route"


def test_route_geocodes_named_place_on_chujado(monkeypatch):
    monkeypatch.setenv("KAKAO_TRANSIT_REST_API_KEY", KEY)
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)
    address = "제주특별자치도 제주시 추자면 대서리 1"
    place = "추자면 실제숙소"
    records = []

    def get(url, **kwargs):
        records.append((url, kwargs["params"]))
        request = httpx.Request("GET", url)
        if url == "https://dapi.kakao.com/v2/local/search/address.json":
            payload = {"documents": []}
        elif url == "https://dapi.kakao.com/v2/local/search/keyword.json":
            payload = {"documents": [{"place_name": place, "address_name": address,
                                      "x": "126.299", "y": "33.96"}]}
        else:
            assert url == ENDPOINT
            payload = {"result_code": 1001}
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(transit.httpx, "get", get)

    result = get_transit_route(place, "33.94,126.322", "2026-12-08", "18:00")

    address_search, keyword_search, directions = records
    assert address_search[1]["query"] == keyword_search[1]["query"] == f"제주 {place}"
    assert directions[1]["start"] == "126.299,33.96"
    assert result["origin"]["name"] == place
    assert result["origin"]["address"] == address
    assert result["status"] == "no_route"


def test_all_registered_oreums_resolve_at_catalog_coordinates(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("등록 오름 좌표를 확인하는 중 외부 API를 호출했습니다.")

    monkeypatch.setattr(places.httpx, "get", unexpected_request)

    for oreum in every_oreum():
        for name in (oreum["id"], oreum["name"]):
            point = places.resolve_route_endpoint(name)
            assert point["name"] == oreum["name"]
            assert (point["lat"], point["lon"]) == (oreum["lat"], oreum["lon"]), name


def test_missing_partner_key_does_not_call_provider(monkeypatch):
    monkeypatch.delenv("KAKAO_TRANSIT_REST_API_KEY", raising=False)

    def unexpected_request(*args, **kwargs):
        pytest.fail("제휴 키 없이 경로 API를 호출했습니다.")

    monkeypatch.setattr(transit.httpx, "get", unexpected_request)

    result = get_transit_route("33.499,126.532", "수월봉", "2026-12-08", "12:00")

    assert result["status"] == "unavailable"
    assert not result.get("routes")


def test_transit_provider_timeout_returns_unavailable(monkeypatch):
    monkeypatch.setenv("KAKAO_TRANSIT_REST_API_KEY", KEY)

    def timeout(url, **kwargs):
        raise httpx.ReadTimeout(f"provider read timed out: {KEY}")

    monkeypatch.setattr(transit.httpx, "get", timeout)

    result = get_transit_route("수월봉", "제주공항", "2026-12-08", "19:00")

    assert result["status"] == "unavailable"
    assert KEY not in repr(result)
