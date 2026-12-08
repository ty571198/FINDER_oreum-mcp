"""'근처' 기준 위치 찾기: 오름 이름 → 주요 장소 → 읍면동 → 좌표 → 카카오 로컬 검색(키가 있을 때).

카카오 로컬: KAKAO_REST_API_KEY (카카오디벨로퍼스 앱 REST API 키, 카카오맵 사용 설정 ON).
키가 없거나 실패해도 내장 장소·읍면동으로 동작한다.
"""
from __future__ import annotations

import os
import re
import time
from functools import lru_cache
from urllib.parse import quote

import httpx

from .data import OreumNotFound, all_oreums, find_oreum

# 주요 장소 좌표(대략, 근처 판단용)
LANDMARKS = {
    "제주국제공항": (33.5066, 126.4929, ["제주공항", "공항"]),
    "제주항": (33.5207, 126.5432, ["제주항 연안여객터미널", "제주여객터미널"]),
    "성산항": (33.4734, 126.9338, ["성산포항"]),
    "모슬포항": (33.2147, 126.2506, ["모슬포", "운진항"]),
    "제주시청": (33.4996, 126.5312, ["제주시내", "제주 시내", "시청"]),
    "동문시장": (33.5125, 126.5279, ["동문재래시장"]),
    "노형동": (33.4836, 126.4800, ["노형", "신제주"]),
    "연동": (33.4889, 126.4925, ["바오젠거리"]),
    "서귀포시내": (33.2541, 126.5601, ["서귀포 시내", "서귀포시청", "서귀포 매일올레시장", "올레시장"]),
    "중문관광단지": (33.2493, 126.4123, ["중문", "중문해수욕장", "색달해변"]),
    "협재해수욕장": (33.3940, 126.2396, ["협재", "협재해변"]),
    "금능해수욕장": (33.3897, 126.2357, ["금능"]),
    "한림": (33.4140, 126.2690, ["한림항", "한림읍내"]),
    "곽지해수욕장": (33.4508, 126.3048, ["곽지"]),
    "애월 한담해안산책로": (33.4627, 126.3105, ["한담", "애월카페거리", "애월"]),
    "이호테우해수욕장": (33.4977, 126.4527, ["이호테우", "이호"]),
    "함덕해수욕장": (33.5432, 126.6694, ["함덕", "함덕해변"]),
    "김녕해수욕장": (33.5578, 126.7590, ["김녕"]),
    "월정리해변": (33.5562, 126.7958, ["월정리", "월정"]),
    "세화해변": (33.5254, 126.8604, ["세화"]),
    "비자림": (33.4910, 126.8085, []),
    "에코랜드": (33.4545, 126.6670, []),
    "사려니숲길": (33.4093, 126.6438, ["사려니"]),
    "표선해수욕장": (33.3262, 126.8395, ["표선", "표선해변"]),
    "남원 큰엉": (33.2789, 126.7187, ["남원", "큰엉"]),
    "쇠소깍": (33.2522, 126.6237, []),
    "천지연폭포": (33.2470, 126.5544, ["천지연"]),
    "산방산": (33.2390, 126.3130, ["화순", "사계"]),
    "대정": (33.2253, 126.2520, ["대정읍"]),
    "1100고지": (33.3577, 126.4626, ["1100도로"]),
}
KAKAO_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
KAKAO_CATEGORY_URL = "https://dapi.kakao.com/v2/local/search/category.json"
RESTAURANT_CATEGORY = "FD6"
_cache: dict[str, tuple[float, dict | None]] = {}


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").replace("근처", "").replace("쪽", "")


@lru_cache(maxsize=1)
def town_centers() -> dict[str, tuple[float, float, int]]:
    """읍면동 이름 → 그 안 오름들의 평균 위치(데이터 기반)."""
    acc: dict[str, list[tuple[float, float]]] = {}
    for o in all_oreums():
        parts = (o.get("town") or "").split()
        for t in parts[1:2]:
            if t.endswith(("읍", "면", "동")):
                acc.setdefault(t, []).append((o["lat"], o["lon"]))
    return {t: (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v), len(v)) for t, v in acc.items()}


def _kakao(query: str) -> dict | None:
    key = os.environ.get("KAKAO_REST_API_KEY")
    if not key:
        return None
    hit = _cache.get(query)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    q = query if "제주" in query else f"제주 {query}"
    try:
        r = httpx.get(KAKAO_URL, params={"query": q, "size": 5}, timeout=6,
                      headers={"Authorization": f"KakaoAK {key}"})
        r.raise_for_status()
        docs = [d for d in r.json().get("documents", []) if 33.1 < float(d["y"]) < 33.6]
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    res = None
    if docs:
        d = docs[0]
        res = {"name": d["place_name"], "lat": float(d["y"]), "lon": float(d["x"]),
               "address": d.get("road_address_name") or d.get("address_name"),
               "source": "카카오 로컬 장소 검색"}
    _cache[query] = (time.time(), res)
    return res


def map_link(o: dict) -> str:
    """카카오맵 길찾기 링크(키 불필요)."""
    return f"https://map.kakao.com/link/to/{quote(o['name'])},{o['lat']},{o['lon']}"


def nearby_restaurants(oreum: dict, keyword: str = "", radius_m: int = 5000, limit: int = 5) -> dict:
    """등록 오름 좌표 주변의 음식점을 카카오 로컬 API로 찾는다."""
    keyword = keyword.strip()
    subject = keyword or "음식점"
    area = " ".join(oreum["town"].split()[:2])
    search_phrase = f"{area} {subject}"
    search = quote(search_phrase, safe="")
    result = {
        "oreum": oreum["name"],
        "oreum_id": oreum["id"],
        "town": oreum["town"],
        "center": {"lat": oreum["lat"], "lon": oreum["lon"]},
        "radius_m": radius_m,
        "keyword": keyword,
        "search_url": f"https://map.kakao.com/link/search/{search}",
        "search_label": f"{search_phrase} 카카오맵 검색",
        "source": "카카오 로컬 장소 검색",
        "available": False,
        "restaurants": [],
    }
    key = os.environ.get("KAKAO_REST_API_KEY", "").strip()
    if not key:
        return {
            **result,
            "source": "카카오맵",
            "message": "카카오맵에서 음식점 후보를 확인할 수 있습니다.",
            "basis": "오름이 있는 읍·면·동과 메뉴로 검색합니다. 검색 반경과 결과 수는 API 조회에만 적용됩니다.",
        }

    url = KAKAO_URL if keyword else KAKAO_CATEGORY_URL
    params = {
        "category_group_code": RESTAURANT_CATEGORY,
        "x": oreum["lon"],
        "y": oreum["lat"],
        "radius": radius_m,
        "sort": "distance",
        "size": limit,
    }
    if keyword:
        params["query"] = keyword
    try:
        response = httpx.get(url, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=6)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        return {**result, "message": "카카오 로컬 음식점 조회에 실패했습니다. 카카오맵 검색 링크를 열어 보세요."}

    documents = data.get("documents") if isinstance(data, dict) else None
    invalid_response = {**result, "message": "카카오 로컬 응답을 읽지 못했습니다. 카카오맵 검색 링크를 열어 보세요."}
    if not isinstance(documents, list):
        return invalid_response
    restaurants = [place for doc in documents if (place := _restaurant(doc, radius_m)) is not None]
    if documents and not restaurants:
        return invalid_response
    restaurants.sort(key=lambda place: place["distance_m"])
    result.update(available=True, restaurants=restaurants[:limit],
                  basis="오름 등록 좌표와 매장 사이의 직선거리순입니다. 별점·후기·영업시간은 카카오맵 상세에서 확인하세요.")
    if not restaurants:
        result["message"] = "검색 조건에 맞는 음식점이 없습니다. 검색 반경이나 메뉴를 바꿔 보세요."
    return result


def _restaurant(doc: object, radius_m: int) -> dict | None:
    if not isinstance(doc, dict) or doc.get("category_group_code") != RESTAURANT_CATEGORY:
        return None
    if not doc.get("place_name") or not doc.get("place_url"):
        return None
    try:
        distance = int(doc["distance"])
    except (KeyError, TypeError, ValueError):
        return None
    if not 0 <= distance <= radius_m:
        return None
    return {
        "name": doc["place_name"],
        "category": doc.get("category_name"),
        "distance_m": distance,
        "address": doc.get("road_address_name") or doc.get("address_name"),
        "phone": doc.get("phone") or None,
        "map_url": doc["place_url"],
    }


def resolve(text: str) -> dict:
    """기준 위치 → {'name','lat','lon','kind','source'}. 못 찾으면 OreumNotFound(후보 안내)."""
    raw = (text or "").strip()
    if not raw:
        raise OreumNotFound("기준 위치가 비어 있습니다.")
    m = re.match(r"^\s*(3[23]\.\d+)\s*,\s*(12[67]\.\d+)\s*$", raw)
    if m:
        return {"name": f"좌표({m.group(1)}, {m.group(2)})", "lat": float(m.group(1)), "lon": float(m.group(2)),
                "kind": "좌표", "source": "사용자 좌표"}
    key = _norm(raw)
    try:
        o = find_oreum(raw)
        return {"id": o["id"], "name": o["name"], "lat": o["lat"], "lon": o["lon"], "kind": "오름", "source": "오름 데이터"}
    except OreumNotFound:
        pass
    for town, (lat, lon, n) in town_centers().items():
        if key == town:
            return {"name": town, "lat": lat, "lon": lon, "kind": "읍면동",
                    "source": f"{town} 오름 {n}곳의 평균 위치"}
    for name, (lat, lon, aliases) in LANDMARKS.items():
        if any(_norm(n) and (_norm(n) == key or _norm(n) in key) for n in [name, *aliases]):
            return {"name": name, "lat": lat, "lon": lon, "kind": "주요 장소", "source": "내장 장소 좌표(대략)"}
    for town, (lat, lon, n) in town_centers().items():
        if town in key or key in (town, town[:-1]):
            return {"name": town, "lat": lat, "lon": lon, "kind": "읍면동",
                    "source": f"{town} 오름 {n}곳의 평균 위치"}
    k = _kakao(raw)
    if k:
        return {**k, "kind": "카카오 장소"}
    hints = ", ".join(list(LANDMARKS)[:8])
    raise OreumNotFound(f"'{raw}' 위치를 찾지 못했습니다. 오름 이름, 읍면동(예: 애월읍), 주요 장소(예: {hints}) "
                        "또는 '위도,경도'로 알려 주세요.")
