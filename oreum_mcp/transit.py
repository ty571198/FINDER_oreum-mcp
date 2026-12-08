"""카카오모빌리티 제휴 대중교통 경로를 조회한다."""
from __future__ import annotations

import os
from datetime import datetime, time
from math import ceil

import httpx

from . import access, places
from .data import KST, parse_date, parse_hhmm

API_URL = "https://apis-navi.kakaomobility.com/affiliate/publictransit/v1/multimodal/directions"
KEY_ENV = "KAKAO_TRANSIT_REST_API_KEY"
SOURCE = "카카오모빌리티 제휴 대중교통"
NO_ROUTE = {
    2: "출발지 주변에서 대중교통 연결 지점을 찾지 못했습니다.",
    3: "목적지 주변에서 대중교통 연결 지점을 찾지 못했습니다.",
    1001: "요청한 출발 시각에 이용할 수 있는 경로가 조회되지 않았습니다.",
}


def configured() -> bool:
    return bool(os.environ.get(KEY_ENV, "").strip())


def _clock(seconds: int | None) -> tuple[str | None, int | None]:
    if seconds is None or seconds < 0:
        return None, None
    offset, second_of_day = divmod(seconds, 86400)
    hour, remainder = divmod(second_of_day, 3600)
    return f"{hour:02d}:{remainder // 60:02d}", offset


def _stop(stop: dict) -> dict:
    return {
        "id": stop.get("stop_id"),
        "name": stop["stop_name"],
        "boardable": stop.get("boardable", True),
    }


def _section(section: dict) -> dict:
    origin, destination = section["departure_stop"], section["arrival_stop"]
    route = section["route"]
    name = route["route_short_name"]
    departure, departure_offset = _clock(origin.get("departure_time"))
    arrival, arrival_offset = _clock(destination.get("arrival_time"))
    return {
        "mode": "walk" if name == "Walk" else "bus",
        "route": name,
        "route_id": route.get("route_id"),
        "headsign": route.get("last_stop_name_of_trip"),
        "from_stop": _stop(origin),
        "to_stop": _stop(destination),
        "departure_time": departure,
        "departure_day_offset": departure_offset,
        "arrival_time": arrival,
        "arrival_day_offset": arrival_offset,
        "duration_min": ceil(section["time"] / 60),
    }


def _summarize(journey: dict) -> dict:
    summary = journey["summary"]
    return {
        "distance_m": summary["distance"],
        "duration_min": ceil(summary["total_time"] / 60),
        "walking_min": ceil(summary["walking_time"] / 60),
        "waiting_min": ceil(summary["waiting_time"] / 60),
        "transfers": summary["transfer_count"],
        "sections": [_section(section) for section in journey["sections"]],
    }


def find_route(origin: str, destination: str, date: str = "", departure_time: str = "") -> dict:
    key = os.environ.get(KEY_ENV, "").strip()
    result: dict = {"status": "unavailable", "source": SOURCE, "routes": []}
    if not key:
        return {**result, "message": "카카오모빌리티 제휴 대중교통 API 키 설정이 필요합니다."}

    now = datetime.now(KST)
    travel_date = parse_date(date) if date else now.date()
    try:
        clock = time(*parse_hhmm(departure_time)) if departure_time else now.time()
    except ValueError as exc:
        raise ValueError("출발 시각은 24시간제 HH:MM으로 입력하세요. 예: 08:30") from exc
    day_type = {5: "Saturday", 6: "Holiday"}.get(travel_date.weekday(), "Weekday")
    if access.holiday_name(travel_date):
        day_type = "Holiday"

    start = places.resolve_route_endpoint(origin)
    goal = places.resolve_route_endpoint(destination)
    result.update(origin=start, destination=goal, date=travel_date.isoformat(),
                  departure_time=clock.strftime("%H:%M"))

    params = {
        "start": f"{start['lon']},{start['lat']}",
        "goal": f"{goal['lon']},{goal['lat']}",
        "date": travel_date.strftime("%Y%m%d"),
        "hhmmss": clock.strftime("%H%M%S"),
        "day_type": day_type,
        "route_type": "Bus",
    }
    try:
        response = httpx.get(API_URL, params=params, timeout=8,
                             headers={"Authorization": f"KakaoAK {key}", "Accept": "application/json",
                                      "Content-Type": "application/json"})
        response.raise_for_status()
        payload = response.json()
        code = payload["result_code"]
        if code in NO_ROUTE:
            return {**result, "status": "no_route", "message": NO_ROUTE[code]}
        if code != 0:
            return {**result, "message": "카카오모빌리티가 경로를 확인하지 못했습니다."}
        routes = [_summarize(journey) for journey in payload["journeys"][:3]]
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            return {**result, "message": "카카오모빌리티 제휴 API 키와 사용 권한을 확인하세요."}
        return {**result, "message": "카카오모빌리티에서 경로 응답을 받지 못했습니다."}
    except (httpx.RequestError, KeyError, TypeError, ValueError):
        return {**result, "message": "카카오모빌리티에서 유효한 경로 응답을 받지 못했습니다."}

    if not routes:
        return {**result, "status": "no_route", "message": "조회된 대중교통 경로가 없습니다."}
    return {**result, "status": "ok", "routes": routes,
            "basis": "한국시간 기준 제공처 경로입니다. 대기시간에는 첫 차량을 타기 전 대기가 포함되지 않습니다."}
