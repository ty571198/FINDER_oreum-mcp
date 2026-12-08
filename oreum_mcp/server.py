"""제주 오름 탐방 MCP 서버 (Streamable HTTP, 경로 /mcp)."""
from __future__ import annotations

import os
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import access, alerts, checklist, fire, places, plan, recommend, sun, vegetation, weather
from .data import (DetailMissing, OreumNotFound, all_oreums, checked_on, data_counts, data_note, every_oreum,
                   find_oreum, parse_date, require_detail)

INSTRUCTIONS = """제주 오름 탐방 도구입니다. 날짜는 YYYY-MM-DD(한국시간)로 넘기세요.
- 어디 갈지 모르면 recommend_oreum(조건 맞춤 추천), 이름·특징으로 찾을 땐 search_oreum
- 방문일 출입·예약은 check_access, 일정은 plan_visit(한 곳) 또는 plan_day_route(여러 곳)
- 일출·일몰 관측 시각과 등록 지점 도착 목표는 get_sun_times. terrain_viewpoint의 sun_visible, events, notes를 함께 안내
- 오름 근처 맛집·식사 장소는 get_nearby_restaurants. 동명 오름은 지역을 확인하고 ID로 다시 조회
  이 도구에서 available=false이면 search_label을 제목으로 search_url 링크를 안내. 반경과 후보 수는 API 조회 결과에만 적용
- 날씨와 걷기 좋은 시간대는 get_weather, 산불 위험은 get_fire_risk, 식생(초록·억새) 상태는 get_vegetation, 준비물은 get_checklist
결과의 warnings, alternatives, basis(기준 시각·출처)는 사용자에게 꼭 전달하세요."""

mcp = FastMCP(
    "jeju-oreum",
    instructions=INSTRUCTIONS,
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8000")),
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

OreumName = Annotated[str, Field(description="오름 이름 또는 별칭. 예: '다랑쉬', '용눈이오름', '성산일출봉'")]
DateStr = Annotated[str, Field(description="방문일 YYYY-MM-DD(한국시간). 비우면 오늘")]
Fitness = Annotated[str, Field(description="'초보', '보통', '숙련'")]
KNOWN = (OreumNotFound, DetailMissing, ValueError)


def _err(exc: Exception) -> dict[str, Any]:
    return {"error": str(exc)}


@mcp.tool()
def recommend_oreum(
    date: DateStr = "",
    purpose: Annotated[str, Field(description="'일출','일몰','억새','숲','조망','바다','분화구','가볍게','자유' 중 하나. '숲이 울창한 곳·그늘·초록'은 '숲'(위성 식생 순위로 정렬)")] = "자유",
    area: Annotated[str, Field(description="'동부','서부','서남부','북부'(제주시 시내권),'남부'(서귀포 시내권),'전체'(비우면 전체)")] = "",
    fitness: Fitness = "보통",
    max_minutes: Annotated[int, Field(description="탐방에 쓸 수 있는 최대 시간(분). 0이면 제한 없음")] = 0,
    with_kids: Annotated[bool, Field(description="아이 동반 여부")] = False,
    near: Annotated[str, Field(description="현재 위치·숙소 기준으로 가까운 순 가산(선택). 오름 이름, 주요 장소(제주공항·협재·중문·성산항 등), 읍면동(애월읍·노형동), '위도,경도', 그 밖의 장소명(카카오 장소 검색)")] = "",
    limit: Annotated[int, Field(description="추천 개수(1~5)")] = 3,
    start_time: Annotated[str, Field(description="출발 시각 HH:MM(목적이 일출·일몰이 아닐 때). 비우면 09:00. 저녁 출발이면 어두운 구간을 감점")] = "",
) -> dict[str, Any]:
    """조건에 맞는 오름을 점수로 추천한다. 휴무·예약 마감·시간 초과 오름은 이유와 함께 제외하고,
    목적·난이도·통제·예약·날씨(3일 이내)·산불위험(3일 이내)·식생·어두운 구간·거리를 가감한 점수와 이유(reasons)를 준다."""
    try:
        r = recommend.recommend(parse_date(date), purpose=purpose, area=area, fitness=fitness,
                                max_minutes=max_minutes, with_kids=with_kids, near=near, limit=limit,
                                start_time=start_time or None)
        return _compact(r)
    except KNOWN as exc:
        return _err(exc)


def _compact(r: dict) -> dict:
    """응답 길이 줄이기: 나머지 후보는 10곳만, 같은 특보로 빠진 오름은 한 줄로 묶음."""
    others = r["others"]
    groups: dict[str, list[str]] = {}
    excluded = []
    for e in r["excluded"]:
        if e["reason"].startswith("기상특보 발효"):
            groups.setdefault(e["reason"], []).append(e["oreum"])
        else:
            excluded.append(e)
    for reason, names in groups.items():
        excluded.append({"oreums": names, "count": len(names), "reason": reason})
    return {**r, "others": others[:10], "others_count": len(others), "excluded": excluded}


@mcp.tool()
def search_oreum(
    query: Annotated[str, Field(description="이름·지역·특징 키워드. 예: '억새', '동부', '구좌읍', '아끈다랑쉬'. 비우면 상세 오름 목록")] = "",
    difficulty: Annotated[str, Field(description="'하','중','상' 중 하나로 거르기(선택, 상세 오름만 해당)")] = "",
) -> dict[str, Any]:
    """오름을 이름·지역·특징으로 찾는다. data_level: full=직접 조사한 상세, tour=관광공사 운영정보 기반,
    official_csv=위치·높이만 공식 자료(운영정보 미확인). 소요시간 estimate=true는 추정값. ndvi_id는 식생 조회용 ID."""
    q = query.strip() if query else ""
    toks = [t.replace("오름", "") or t for t in q.split()]
    out = []
    for o in every_oreum():
        if not q and o.get("data_level") != "full":
            continue
        hay = " ".join([o["name"], *o["aliases"], o["area"], o["town"], *o["tags"], o["summary"]])
        if toks and not any(t in hay for t in toks):
            continue
        if difficulty and not any(c["difficulty"] == difficulty for c in o["courses"]):
            continue
        item = {"name": o["name"], "id": o["id"], "detail": o["detail"], "data_level": o.get("data_level", "basic"),
                "ndvi_id": o.get("ndvi_id"),
                "area": o["area"], "town": o["town"], "elevation_m": o["elevation_m"],
                "map_url": places.map_link(o)}
        if o["detail"]:
            item.update({
                "relative_height_m": o["relative_height_m"],
                "access": access.KIND_LABEL.get(o["access"]["kind"], o["access"]["kind"]),
                "restricted": [r["area"] for r in o["access"]["restrictions"]],
                "tags": o["tags"], "summary": o["summary"],
                "courses": [{"name": c["name"], "difficulty": c["difficulty"], "up_min": c["up_min"],
                             "total_min": c["total_min"], "distance_km": c.get("distance_km"),
                             "estimate": bool(c.get("estimate"))} for c in o["courses"]],
            })
        elif o.get("area_m2"):
            item["area_m2"] = o["area_m2"]
        out.append(item)
    rank = {"full": 0, "tour": 1, "official_csv": 2, "basic": 3}
    out.sort(key=lambda x: (rank.get(x["data_level"], 3), x["name"]))
    return {"count": len(out), "results": out[:30], "truncated": len(out) > 30,
            "basis": (f"직접 조사 {data_counts().get('full', 0)}곳(확인일 {checked_on()}) + 관광공사 운영정보 {data_counts().get('tour', 0)}곳"
                      f" + 위치·높이만 {data_counts().get('official_csv', 0) + len(every_oreum()) - len(all_oreums())}곳. {data_note()}")}


@mcp.tool()
def get_nearby_restaurants(
    oreum: Annotated[str, Field(description="등록 오름 이름·별칭 또는 search_oreum이 반환한 오름 ID")],
    keyword: Annotated[str, Field(description="원하는 메뉴나 상호명. 예: '고기국수', '흑돼지'. 비우면 음식점 전체")] = "",
    radius_m: Annotated[int, Field(ge=1, le=20000, description="오름 등록 좌표부터 직선 검색 반경(미터). 기본 5000")] = 5000,
    limit: Annotated[int, Field(ge=1, le=15, description="음식점 후보 수. 기본 5")] = 5,
) -> dict[str, Any]:
    """오름 인근 식당·맛집 후보를 카카오맵 직선거리순으로 찾는다.
    API 조회가 가능한 경우 상호·분류·거리·주소·전화와 지도 상세 링크를 반환한다.
    카카오맵 검색 링크는 지도에서 바로 열 수 있다. 별점과 영업시간은 각 장소의 지도 상세에서 확인한다.
    """
    try:
        o = find_oreum(oreum, require_unique=True)
        return places.nearby_restaurants(o, keyword, radius_m, limit)
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def check_access(oreum: OreumName, date: DateStr = "") -> dict[str, Any]:
    """방문일 기준 휴무·운영시간·입장료·통제 구간과 예약 필요 여부, 예약 오픈/마감 일시를 확인한다.
    오늘·내일이면 기상특보도 함께 본다. weather_alerts.severity가 '위험'이면 출입 규칙상 열려 있어도 탐방을 미루라는 뜻이고,
    그때는 같은 날 대안(alternatives)을 준다. 바람·비 예보는 get_weather."""
    try:
        o = require_detail(find_oreum(oreum))
        d = parse_date(date)
        result = access.check_access(o, d)
        al = alerts.for_oreum(o, d)
        sev = alerts.severity(al)
        result["weather_alerts"] = {**al, "messages": alerts.messages(al, o), "severity": sev}
        if sev == "위험":
            result["go_today"] = False
            result["verdict"] = "출입 규칙상 열려 있지만 기상특보로 탐방을 권하지 않음"
            alts = recommend.calm_alternatives(o, d)[:3]  # 특보일 땐 숲길·짧고 낮은 코스 위주
            if alts:
                result["alternatives"] = alts
        elif result.get("closed_reasons"):
            result["go_today"] = False
            alts = recommend.alternatives(o, d)
            if alts:
                result["alternatives"] = alts
        result["map_url"] = places.map_link(o)
        return result
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def get_sun_times(oreum: OreumName, date: DateStr = "") -> dict[str, Any]:
    """오름의 천문 일출·일몰과 시민박명, 등록 좌표에서 지형을 반영한 관측 예상 시각과 도착 목표를 제공한다."""
    try:
        o = find_oreum(oreum)
        d = parse_date(date)
        result = {**sun.sun_summary(o, d), "map_url": places.map_link(o)}
        terrain = sun.terrain_summary(o, d)
        if terrain is not None:
            result["terrain_viewpoint"] = terrain
        return result
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def plan_visit(
    oreum: OreumName,
    date: DateStr = "",
    goal: Annotated[str, Field(description="'일출', '일몰', '자유' 중 하나")] = "자유",
    course: Annotated[str, Field(description="코스 이름(선택). 비우면 기본 코스")] = "",
    fitness: Fitness = "보통",
    start_time: Annotated[str, Field(description="자유 일정일 때 출발 희망 시각 HH:MM(선택)")] = "",
) -> dict[str, Any]:
    """한 오름의 탐방 일정을 계산한다. 일출·일몰이면 정상 도착 시각에서 거꾸로 출발 시각을 정하고
    운영시간·예약 차수·휴무·통제를 반영한다. 갈 수 없으면 같은 날 가까운 대안(alternatives)을 준다.
    share_text는 동행인에게 보낼 문구."""
    try:
        r = plan.plan_visit(oreum, parse_date(date), goal=goal, course_name=course or None,
                            fitness=fitness, start_time=start_time or None)
        r["map_url"] = places.map_link(find_oreum(oreum))
        return r
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def plan_day_route(
    oreums: Annotated[list[str], Field(description="방문 순서대로 오름 이름 목록(최대 5곳)")],
    date: DateStr = "",
    start_time: Annotated[str, Field(description="첫 오름 출발 가능 시각 HH:MM")] = "08:00",
    fitness: Fitness = "보통",
    end_with_sunset: Annotated[bool, Field(description="마지막 오름에서 일몰을 볼지")] = False,
) -> dict[str, Any]:
    """하루에 여러 오름을 도는 동선. 차량 이동시간 추정, 휴무 오름 제외, 마지막 오름 일몰 맞춤, 빈 시간 안내."""
    try:
        return plan.plan_day_route(oreums, parse_date(date), start_time=start_time, fitness=fitness,
                                   end_with_sunset=end_with_sunset)
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def get_weather(oreum: OreumName, date: DateStr = "") -> dict[str, Any]:
    """오름 위치의 시간별 예보와 강풍·강수·체감온도 위험도, 걷기 좋은 시간대(best_window). 오늘~3일 뒤까지.
    오늘·내일이면 오름이 걸친 특보구역의 기상특보(주의보·경보, 예비특보)를 weather_alerts로 함께 준다.
    위험이면 바람을 덜 받는 대안 오름(alternatives)을 준다."""
    try:
        o = find_oreum(oreum)
        d = parse_date(date)
        result = weather.get_weather(o, d)
        al = alerts.for_oreum(o, d)
        result["weather_alerts"] = {**al, "messages": alerts.messages(al, o), "severity": alerts.severity(al)}
        if alerts.severity(al) == "위험" and result.get("available"):
            result["risk"] = {**result["risk"], "level": "위험",
                              "reasons": ["기상특보 발효"] + list(result["risk"].get("reasons", []))}
        if result.get("available") and result["risk"]["level"] == "위험" and o.get("detail"):
            alts = recommend.calm_alternatives(o, d)
            if alts:
                result["alternatives"] = alts[:3]
                result["alternatives_note"] = "특보 구역 밖이면서 숲길·짧은 코스인 곳이에요. 날짜를 바꾸는 것도 고려하세요."
        result["map_url"] = places.map_link(o)
        return result
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def get_fire_risk(
    oreum: OreumName,
    date: DateStr = "",
    start_time: Annotated[str, Field(description="탐방 시작 HH:MM(예: 16:30). 비우면 하루 전체 최고값")] = "",
    end_time: Annotated[str, Field(description="탐방 종료 HH:MM. 비우면 시작 후 2시간")] = "",
) -> dict[str, Any]:
    """오름이 속한 시(제주시·서귀포시)의 산불위험지수·등급(국립산림과학원, 오늘~3일 뒤).
    탐방 시간대를 주면 그 시간 전후 예보 중 최고값, 없으면 하루 전체 최고값으로 판단한다.
    산불조심기간 여부와 화기·입산통제 주의사항도 준다. plan_visit 결과의 시작·하산 시각을 넘기면 정확하다."""
    try:
        o = find_oreum(oreum)
        r = fire.get_fire_risk(o, parse_date(date), start_time=start_time or None, end_time=end_time or None)
        r["scope_note"] = "오름 개별 값이 아니라 오름이 속한 시 전체(제주시·서귀포시) 예보입니다."
        r["map_url"] = places.map_link(o)
        return r
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def get_vegetation(oreum: OreumName) -> dict[str, Any]:
    """FINDER 위성 식생(NDVI) 관측으로 오름의 초록 정도, 최근 추이, 제주 오름 90곳 대비 위치를 알려 준다."""
    try:
        return vegetation.get_vegetation(find_oreum(oreum))
    except KNOWN as exc:
        return _err(exc)


@mcp.tool()
def get_checklist(
    oreum: OreumName,
    date: DateStr = "",
    goal: Annotated[str, Field(description="'일출', '일몰', '자유'")] = "자유",
) -> dict[str, Any]:
    """계절·목적·오름별 준비물과 입산 전 주의사항을 만든다."""
    try:
        g = plan.GOALS.get(goal.strip().lower(), "free")
        o = find_oreum(oreum)
        return {**checklist.get_checklist(o, parse_date(date), g), "map_url": places.map_link(o)}
    except KNOWN as exc:
        return _err(exc)


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "oreums_detail": len(all_oreums()), "data_levels": data_counts(), "oreums_total": len(every_oreum()),
                         "checked_on": checked_on(), "kma_key": bool(os.environ.get("KMA_SERVICE_KEY")),
                         "ndvi_api": vegetation.configured(),
                         "kakao_key": bool(os.environ.get("KAKAO_REST_API_KEY")),
                         "forest_key": bool(os.environ.get("FOREST_SERVICE_KEY") or os.environ.get("KMA_SERVICE_KEY"))})


def main() -> None:
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
