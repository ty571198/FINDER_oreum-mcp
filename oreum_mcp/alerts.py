"""기상특보(주의보·경보): 기상청 기상특보 조회서비스 특보현황 → 오름별 특보구역 매칭.

특보구역(2026.6.1. 세분화, 제주지방기상청):
  제주도산지(해발 600m 이상) · 제주시/서귀포시 중산간(200~600m)
  제주시 서부(한림·한경)·동부(구좌·우도)·북부(그 외) · 서귀포시 서부(대정)·동부(성산·표선)·남부(그 외)
특보는 '현재' 상태라 방문일이 오늘일 때만 적용하고, 예비특보는 오늘·내일에 참고로 붙인다.
"""
from __future__ import annotations

import os
import re
import time
from datetime import date, datetime

import httpx

from .data import KST

URL = "https://apis.data.go.kr/1360000/WthrWrnInfoService/getPwnStatus"
TIMEOUT = 8.0
CACHE_SEC = 600
_cache: dict[str, tuple[float, dict]] = {}

ZONES = ["제주도산지", "제주시중산간", "서귀포시중산간", "제주시서부", "제주시동부", "제주시북부",
         "서귀포시서부", "서귀포시동부", "서귀포시남부", "제주시(산지 제외)", "서귀포시(산지 제외)", "추자도", "제주도"]
# 해상 구역명(육지 구역으로 잘못 읽지 않도록 먼저 걸러 냄)
MARINE = ["제주도북부앞바다", "제주도동부앞바다", "제주도남부앞바다", "제주도서부앞바다", "제주도앞바다",
          "제주도남쪽바깥먼바다", "제주도남동쪽안쪽먼바다", "제주도남서쪽안쪽먼바다", "남해서부서쪽먼바다"]
MARINE_TYPES = ("풍랑", "폭풍해일")
SEVERE = ("강풍", "호우", "대설", "태풍")  # 오름 탐방에 직접 위험한 특보
MANAGED_KINDS = ("hours", "reservation", "paid")


def _key() -> str | None:
    return os.environ.get("KMA_SERVICE_KEY")


def zones_of(oreum: dict) -> set[str]:
    """오름이 걸치는 특보구역(정상·기슭 높이 둘 다 고려)."""
    town = oreum.get("town") or oreum.get("address") or ""
    city = "서귀포시" if town.startswith("서귀포시") else "제주시"
    if city == "제주시":
        low = "제주시서부" if any(t in town for t in ("한림", "한경")) else (
            "제주시동부" if any(t in town for t in ("구좌", "우도")) else "제주시북부")
    else:
        low = "서귀포시서부" if "대정" in town else (
            "서귀포시동부" if any(t in town for t in ("성산", "표선")) else "서귀포시남부")
    top = oreum.get("elevation_m")
    rel = oreum.get("relative_height_m") or 0
    out = {"제주도", f"{city}(산지 제외)"}
    if top is None:  # 높이 미상: 낮은 지대·중산간 포함, 한라산 가까우면 산지도(보수적)
        out |= {low, f"{city}중산간"}
        lat, lon = oreum.get("lat"), oreum.get("lon")
        if lat and lon and ((lat - 33.3617) ** 2 + ((lon - 126.5292) * 0.835) ** 2) ** 0.5 * 111 < 12:
            out.add("제주도산지")
        return out
    base = top - rel
    for h in (top, base):
        if h >= 600:
            out.add("제주도산지")
        elif h >= 200:
            out.add(f"{city}중산간")
        else:
            out.add(low)
    if "우도" in town:
        out.add("제주시동부")
    return out


def parse_status(body: dict) -> dict:
    """특보현황 응답 → {'active': [{'type','level','zones'}], 'preliminary': [...], 'issued': str}."""
    items = (((body.get("response") or {}).get("body") or {}).get("items") or {}).get("item") or []
    if isinstance(items, dict):
        items = [items]
    if not items:
        return {"active": [], "preliminary": [], "issued": None}
    it = items[0]
    active_text = str(it.get("t6") or "")
    pre_text = str(it.get("t7") or "")
    if not active_text and not pre_text:  # 필드명이 다르면 모든 문자열에서 찾는다
        active_text = "\n".join(str(v) for v in it.values() if isinstance(v, str))
    return {"active": _parse_lines(active_text), "preliminary": _parse_lines(pre_text),
            "issued": str(it.get("tmFc") or it.get("tmEf") or "") or None}


def _zones_in(text: str) -> list[str]:
    """구역명을 긴 것부터 찾아 겹치지 않게 뽑는다('제주도산지' 안의 '제주도'는 제외)."""
    t = text.replace(" ", "")
    # '제주도(제주도산지,추자도)'는 괄호 안 구역만 해당 — 바깥 '제주도'는 묶음 이름
    t = re.sub(r"제주도\(", "(", t)
    taken = [False] * len(t)
    found = set()
    for z in sorted(MARINE + ZONES, key=len, reverse=True):
        zz = z.replace(" ", "")
        start = 0
        while (i := t.find(zz, start)) >= 0:
            if not any(taken[i:i + len(zz)]):
                found.add(z)
                for k in range(i, i + len(zz)):
                    taken[k] = True
            start = i + 1
    return sorted(found - set(MARINE))


def _parse_lines(text: str) -> list[dict]:
    out = []
    for line in re.split(r"\n|(?=o\s)", text):
        pre = "예비특보" in line
        m = re.search(r"([가-힣]+?)\s*(주의보|중대경보|경보|예비특보)\s*:\s*(.+)", line)
        if not m:
            continue
        kind, level, rest = m.group(1).strip(), m.group(2), m.group(3)
        if kind in MARINE_TYPES:
            continue
        found = _zones_in(rest)
        if found:
            out.append({"type": kind, "level": "예비특보" if pre else level, "zones": found})
    return out


def fetch_status() -> dict:
    hit = _cache.get("status")
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    key = _key()
    if not key:
        raise RuntimeError("기상청 키 미설정")
    r = httpx.get(URL, params={"serviceKey": key, "dataType": "JSON", "numOfRows": 10, "pageNo": 1},
                  timeout=TIMEOUT)
    r.raise_for_status()
    data = parse_status(r.json())
    _cache["status"] = (time.time(), data)
    return data


def for_oreum(oreum: dict, d: date, now: datetime | None = None, status: dict | None = None) -> dict:
    """오름·방문일에 해당하는 특보. 방문일이 오늘이면 발효 특보, 오늘·내일이면 예비특보도."""
    now = now or datetime.now(KST)
    days = (d - now.date()).days
    out = {"checked": False, "active": [], "preliminary": [], "zones": sorted(zones_of(oreum))}
    if days < 0 or days > 1:
        out["note"] = "기상특보는 현재 발효 상태라 오늘·내일 방문에만 반영돼요."
        return out
    try:
        status = status or fetch_status()
    except Exception as exc:  # noqa: BLE001
        out["note"] = "기상특보를 확인하지 못했습니다."
        out["error"] = type(exc).__name__
        return out
    mine = zones_of(oreum)
    match = lambda w: bool(set(w["zones"]) & mine)  # noqa: E731
    out.update(checked=True, issued=status.get("issued"),
               active=[w for w in status["active"] if match(w)] if days == 0 else [],
               preliminary=[w for w in status["preliminary"] if match(w)])
    return out


def severity(alert: dict) -> str | None:
    """'위험'(탐방 자제) / '주의' / None."""
    for w in alert.get("active", []):
        if w["level"] != "주의보" or w["type"] in SEVERE:
            return "위험"
    if alert.get("active") or alert.get("preliminary"):
        return "주의"
    return None


def status_or_none(d: date, now: datetime | None = None) -> dict | None:
    """오늘·내일 방문이면 특보 현황(한 번만 조회), 아니면 None."""
    now = now or datetime.now(KST)
    if not 0 <= (d - now.date()).days <= 1:
        return None
    try:
        return fetch_status()
    except Exception:  # noqa: BLE001
        return None


def blocked(oreum: dict, d: date, now: datetime | None = None, status: dict | None = None) -> bool:
    """위험 특보(탐방 자제) 구역이면 True. status가 None이면 확인하지 않음(False)."""
    if status is None:
        return False
    return severity(for_oreum(oreum, d, now=now, status=status)) == "위험"


def messages(alert: dict, oreum: dict) -> list[str]:
    msgs = []
    for w in alert.get("active", []):
        msgs.append(f"기상특보 발효 중: {w['type']}{w['level']} ({', '.join(w['zones'])})")
    for w in alert.get("preliminary", []):
        msgs.append(f"예비특보: {w['type']}{w['level']} 예상 ({', '.join(w['zones'])})")
    if alert.get("active"):
        if severity(alert) == "위험":
            msgs.append("특보가 발효된 구역이라 오름 탐방을 미루세요. 능선·정상은 바람이 훨씬 강합니다.")
        if (oreum.get("access") or {}).get("kind") in MANAGED_KINDS:
            msgs.append("관리 기관이 있는 탐방지는 기상 악화 시 입장을 중단할 수 있어요. 방문 전 운영 여부를 확인하세요.")
    return msgs
