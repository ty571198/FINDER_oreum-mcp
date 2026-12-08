"""조건 맞춤 오름 추천과 막혔을 때의 대안.

점수는 50점에서 시작해 항목별로 더하고 뺀다. 모든 가감에 이유를 붙여 결과를 설명할 수 있게 한다.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from . import alerts, fire, places, plan, vegetation, weather
from .access import check_access
from .data import KST, all_oreums, config, drive_minutes, find_oreum, needs_ferry, require_detail

NEAR_MAX_MIN = 60  # 기준 위치(near)에서 이 시간보다 멀면 사실상 제외

PURPOSES = {
    "일출": {"tags": {"일출"}, "goal": "sunrise"},
    "일몰": {"tags": {"노을"}, "goal": "sunset"},
    "노을": {"tags": {"노을"}, "goal": "sunset"},
    "억새": {"tags": {"억새"}, "goal": "free"},
    "숲": {"tags": {"숲길"}, "goal": "free"},
    "초록": {"tags": {"숲길"}, "goal": "free"},
    "조망": {"tags": {"조망", "우도 조망", "마라도 조망", "해안", "바다 조망", "한라산 조망"}, "goal": "free"},
    "바다": {"tags": {"해안", "우도 조망", "마라도 조망", "바다 조망"}, "goal": "free"},
    "분화구": {"tags": {"분화구", "분화구 습지"}, "goal": "free"},
    "가볍게": {"tags": {"초보", "짧은 코스", "완만함"}, "goal": "free"},
    "자유": {"tags": set(), "goal": "free"},
}
WEATHER_POOL = 20
AREAS = {"동부", "서부", "서남부", "북부", "남부", "전체", ""}
GOAL_LABEL = {"sunrise": "일출", "sunset": "일몰", "free": "자유"}


ALIASES = {"울창": "숲", "그늘": "숲", "녹음": "숲", "숲길": "숲", "노을": "일몰", "해돋이": "일출",
           "해넘이": "일몰", "쉬운": "가볍게", "초보": "가볍게", "짧은": "가볍게", "경치": "조망", "전망": "조망"}


def _purpose(p: str) -> tuple[str, dict]:
    p = (p or "자유").strip()
    for alias, target in ALIASES.items():
        if alias in p and not any(k in p for k in PURPOSES if k != target):
            return target, PURPOSES[target]
    for k, v in PURPOSES.items():
        if k in p:
            return k, v
    raise ValueError("목적은 " + ", ".join(PURPOSES) + " 중에서 고르세요.")


def alternatives(oreum: dict, d: date, goal: str = "free", limit: int = 3,
                 now: datetime | None = None, exclude: set[str] | None = None) -> list[dict]:
    """같은 날 같은 목적으로 갈 수 있는 가까운 오름."""
    exclude = (exclude or set()) | {oreum["id"]}
    status = alerts.status_or_none(d, now)
    out = []
    pool = sorted((o for o in all_oreums() if o["id"] not in exclude and o["access"]["kind"] not in ("unknown", "closed")),
                  key=lambda o: (drive_minutes(oreum, o), o["name"]))
    for o in pool:
        if needs_ferry(o) and not needs_ferry(oreum):
            continue
        p = plan.plan_visit(o["name"], d, goal=goal, now=now, with_alternatives=False)
        if not p["possible"] or alerts.blocked(o, d, now, status):
            continue
        out.append({"oreum": o["name"], "drive_min": drive_minutes(oreum, o),
                    "start": p["timeline"][1]["time"], "course": p["course"],
                    "note": o["summary"], "map_url": places.map_link(o)})
        if len(out) >= limit:
            break
    return sorted(out, key=lambda x: (x["drive_min"], x["oreum"]))[:limit]


def calm_alternatives(oreum: dict, d: date, now: datetime | None = None) -> list[dict]:
    """강풍·강수 위험일 때: 숲길·짧은 코스 위주의 대안."""
    status = alerts.status_or_none(d, now)
    picks = [o for o in all_oreums() if o["id"] != oreum["id"]
             and ({"숲길", "짧은 코스"} & set(o["tags"])) and o["access"]["kind"] not in ("unknown", "closed")
             and not needs_ferry(o)
             and o["courses"][0]["difficulty"] != "상"
             and (o.get("elevation_m") or 0) < 600
             and not check_access(o, d, now=now)["closed_reasons"]
             and not alerts.blocked(o, d, now, status)]
    return [{"oreum": o["name"], "drive_min": drive_minutes(oreum, o),
             "why": "숲길이라 바람을 덜 받음" if "숲길" in o["tags"] else "짧아서 노출 시간이 적음",
             "map_url": places.map_link(o)}
            for o in sorted(picks, key=lambda o: drive_minutes(oreum, o))[:5]]


def _mins(hm: str) -> int:
    h, m = hm.split(":")[:2]
    return int(h) * 60 + int(m)


def dark_minutes(p: dict) -> int:
    """탐방(시작~종료) 중 시민박명 밖(어두운 시간)에 걷는 분."""
    start, finish = _mins(p["timeline"][1]["time"]), _mins(p["timeline"][-1]["time"])
    if finish < start:
        finish += 24 * 60
    dawn, dusk = _mins(p["sun"]["civil_dawn"]), _mins(p["sun"]["civil_dusk"])

    def overlap(a: int, b: int) -> int:
        return max(0, min(finish, b) - max(start, a))
    # 밤 구간: 0시~새벽 박명, 저녁 박명~다음날 새벽 박명 (탐방 시간과 겹치는 만큼만)
    return overlap(0, dawn) + overlap(dusk, 24 * 60 + dawn)


def recommend(d: date, purpose: str = "자유", area: str = "", fitness: str = "보통",
              max_minutes: int = 0, with_kids: bool = False, near: str = "", limit: int = 3,
              use_weather: bool = True, use_vegetation: bool = True, use_fire: bool | None = None,
              start_time: str | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.now(KST)
    pkey, pinfo = _purpose(purpose)
    goal = pinfo["goal"]
    area = (area or "").strip()
    if area not in AREAS:
        raise ValueError("지역은 '동부', '서부', '서남부', '북부'(제주시 시내권), '남부'(서귀포 시내권), '전체' 중 하나로 입력하세요.")
    if fitness not in config()["fitness_multiplier"]:
        raise ValueError("체력은 '초보', '보통', '숙련' 중 하나로 입력하세요.")
    origin = places.resolve(near) if near else None
    limit = max(1, min(limit, 5))

    candidates, excluded = [], []
    alert_status = None
    if use_weather and 0 <= (d - now.date()).days <= 1:
        try:
            alert_status = alerts.fetch_status()
        except Exception:  # noqa: BLE001
            alert_status = None
    for o in all_oreums():
        if area and area != "전체" and o["area"] != area:
            continue
        acc = check_access(o, d, now=now)
        if acc["closed_reasons"]:
            excluded.append({"oreum": o["name"], "reason": " · ".join(acc["closed_reasons"])})
            continue
        if acc.get("reservation", {}).get("booking_state", "").startswith("예약 마감"):
            excluded.append({"oreum": o["name"], "reason": "예약 마감(탐방 전날 17:00까지 예약)"})
            continue
        p = plan.plan_visit(o["name"], d, goal=goal, fitness=fitness, now=now, with_alternatives=False,
                            start_time=start_time if goal == "free" else None)
        if not p["possible"]:
            excluded.append({"oreum": o["name"], "reason": p["reason"]})
            continue
        close_warn = next((w for w in p.get("warnings", []) if w.startswith("폐장(")), None)
        if close_warn:
            excluded.append({"oreum": o["name"], "reason": close_warn.replace(" 전에 나오도록 일정을 앞당기세요.", " 이후에 끝나는 일정")})
            continue
        if max_minutes and p["durations_min"]["total"] > max_minutes:
            excluded.append({"oreum": o["name"],
                             "reason": f"소요 {p['durations_min']['total']}분이 가용 시간 {max_minutes}분보다 깁니다."})
            continue
        if alert_status is not None:
            al = alerts.for_oreum(o, d, now=now, status=alert_status)
            if alerts.severity(al) == "위험":
                w = al["active"][0]
                excluded.append({"oreum": o["name"], "reason": f"기상특보 발효: {w['type']}{w['level']}({', '.join(w['zones'])})"})
                continue
        candidates.append((o, acc, p))

    ndvi = vegetation.latest_for_many([c[0]["ndvi_id"] for c in candidates if c[0]["ndvi_id"]]) \
        if use_vegetation else {}
    if use_fire is None:
        use_fire = use_weather
    green_purpose = pkey in ("숲", "초록")
    ranks = vegetation.green_ranks() if (use_vegetation and green_purpose and ndvi) else {}

    def score_all(cands, wx, fires):
        scored = []
        for o, acc, p in cands:
            score, reasons = 50, []
            course = next(c for c in o["courses"] if c["name"] == p["course"])
            diff = course["difficulty"]

            def add(pts: int, why: str) -> None:
                nonlocal score
                if pts == 0:
                    return
                score += pts
                reasons.append(f"{'+' if pts >= 0 else ''}{pts} {why}")

            v = ndvi.get(o["ndvi_id"]) if o["ndvi_id"] else None
            if pinfo["tags"] and green_purpose and ranks:
                if o["ndvi_id"] in ranks:
                    rank, total = ranks[o["ndvi_id"]]
                    top_share = 1 - (rank - 1) / max(1, total - 1)  # 1=가장 초록, 0=가장 옅음
                    pts = max(-20, min(30, round((top_share - 0.5) * 60)))
                    add(pts, f"위성 식생: {total}곳 중 {rank}번째로 초록 · {vegetation.describe(v)}")
                else:
                    add(-20, "위성 식생 정보 없음")
                if "숲길" in o["tags"]:
                    add(10, "숲길 코스")
            elif pinfo["tags"]:
                tags = set(o["tags"])
                if course["total_min"] <= 40 and diff == "하":
                    tags.add("짧은 코스")  # 추가 오름도 코스가 짧고 쉬우면 '가볍게'에 해당
                hit = pinfo["tags"] & tags
                if hit:
                    add(30, f"목적({pkey})에 맞음: {', '.join(sorted(hit))}")
                else:
                    add(-20, f"목적({pkey}) 관련 특징이 없음")
            if pkey == "억새" and 9 <= d.month <= 11:
                add(10, "억새철(9~11월)")
            elif pkey == "억새":
                reasons.append("참고: 억새는 9~11월이 절정이에요")
            if fitness == "초보" or with_kids:
                add({"하": 15, "중": 0, "상": -25}[diff], f"난이도 {diff}" + (" · 아이 동반" if with_kids else " · 초보"))
            elif fitness == "숙련" and diff == "상":
                add(5, "숙련자에게 맞는 난이도 상")
            if acc["restricted_areas"]:
                add(-5, "일부 구간 통제: " + ", ".join(r["area"] for r in acc["restricted_areas"]))
            kind = o["access"]["kind"]
            if kind == "unknown":
                add(-10, "운영·통제 정보 미확인(현장 확인 필요)")
            elif kind in ("limited", "open_limited"):
                add(-5, "일부 통제 가능(방문 전 문의)")
            if course.get("height_unknown"):
                add(-5, "높이·소요시간 정보 부족(추정값)")
            elif course.get("estimate") and o.get("data_level") != "full":
                add(-2, "소요시간 추정값")
            if acc["reservation_required"]:
                add(-5, "사전 예약 필요(전날 17:00 마감)")
            w = wx.get(o["id"])
            if w:
                start_t, finish_t = p["timeline"][1]["time"], p["timeline"][-1]["time"]
                w = {**w, "risk": weather.assess_between(w["hours"], start_t, finish_t)}
                lv = w["risk"]["level"]
                if w["risk"]["window"].startswith("하루 전체"):
                    reasons.append(f"참고: 탐방 시간({start_t}~{finish_t}) 예보가 없어 날씨 점수 미반영(하루 전체 {lv})")
                else:
                    add({"양호": 10, "주의": -5, "위험": -40}[lv], f"탐방 시간({start_t}~{finish_t}) 날씨 {lv}" +
                        (f": {w['risk']['flags'][0]}" if w["risk"]["flags"] else ""))
            fr = fires.get(o["id"])
            if fr and fr.get("available") and fr["level"] in ("다소높음", "높음", "매우높음"):
                add({"다소높음": -5, "높음": -15, "매우높음": -30}[fr["level"]],
                    f"탐방 시간 산불위험 {fr['level']}({fr['city']} 지수 {fr['index']}, {fr['peak_time']})")
            dark = dark_minutes(p)
            if goal == "free" and dark > 0:
                add(-max(2, round({"하": 10, "중": 20, "상": 35}[diff] * min(1.0, dark / 30))),
                    f"어두운 시간 도보 약 {dark}분(박명 {p['sun']['civil_dusk']} 후) · 난이도 {diff}")
            elif goal == "free" and _mins(p["timeline"][-1]["time"]) > _mins(p["sun"]["sunset"]):
                add(-5, f"일몰({p['sun']['sunset']}) 뒤 하산")
            ferry = bool(origin) and needs_ferry(o) and not needs_ferry(origin)
            if origin:
                dm = drive_minutes(origin, o) if origin.get("id") != o["id"] else 0
                if dm > NEAR_MAX_MIN:
                    add(-100, f"{origin['name']}에서 차로 약 {dm}분(근처 기준 {NEAR_MAX_MIN}분 초과)")
                else:
                    add(-(dm // 2), f"{origin['name']}에서 차로 약 {dm}분")
                if ferry:
                    add(-20, "섬 오름이라 배편 필요(배 시간·대기 별도)")
            item = {"oreum": o["name"], "score": score, "reasons": reasons, "area": o["area"], "dark_walk_min": dark,
                    "course": p["course"], "difficulty": diff, "total_min": p["durations_min"]["total"],
                    "start": p["timeline"][1]["time"], "finish": p["timeline"][-1]["time"],
                    "summary": o["summary"], "ndvi_id": o["ndvi_id"],
                    "map_url": places.map_link(o)}
            fee = acc.get("fee")
            if isinstance(fee, str) and fee not in ("무료", "확인 안 됨"):
                m = re.search(r"성인\s*[\d,]+\s*원", fee)
                item["fee"] = m.group(0) + " 등(유료)" if m else " ".join(fee.split())[:60]
            if acc.get("hours") and acc["hours"] != "확인 안 됨":
                item["hours"] = acc["hours"]
            if origin:
                item["drive_min_from_origin"] = drive_minutes(origin, o) if origin.get("id") != o["id"] else 0
            if needs_ferry(o):
                item["ferry_required"] = True
                item["ferry_note"] = "섬 오름: 배편 필요(차량 이동시간에 배 시간·대기는 빠져 있어요)"
            if v is not None:
                item["vegetation"] = {"ndvi": round(v, 3), "state": vegetation.describe(v)}
            if fr:
                item["fire"] = {k: fr.get(k) for k in ("available", "level", "index", "fire_season")}
            if w:
                item["weather"] = {"level": w["risk"]["level"], "window": w["risk"]["window"],
                                   "best_window": w["best_window"], "source": w["source"]}
            scored.append(item)
        scored.sort(key=lambda x: (-x["score"], x["total_min"], x["oreum"]))
        return scored

    # 1차: 날씨·산불 없이 점수 → 상위 후보만 날씨·산불 조회(오름 수가 많아 API 호출을 줄임)
    scored = score_all(candidates, {}, {})
    top_ids = {x["oreum"] for x in scored[:WEATHER_POOL]}
    pool = [c for c in candidates if c[0]["name"] in top_ids]
    wx = weather.risk_for_many([c[0] for c in pool], d, now=now) if use_weather else {}
    fire_windows = {c[0]["id"]: (c[2]["timeline"][1]["time"], c[2]["timeline"][-1]["time"]) for c in pool}
    fires = fire.risk_for_cities([c[0] for c in pool], d, now=now, windows=fire_windows) if use_fire else {}
    if wx or fires:
        rest = [x for x in scored if x["oreum"] not in top_ids]
        scored = score_all(pool, wx, fires) + rest
    basis = [f"날짜 {d.isoformat()} · 목적 {pkey}({GOAL_LABEL[goal]}) · 체력 {fitness}"
             + (f" · 출발 {start_time}" if goal == "free" and start_time else (" · 출발 09:00 가정" if goal == "free" else "")),
             "점수: 기본 50점에 목적·난이도·통제·예약·정보 확인 수준·어두운 구간·날씨·산불위험·식생·거리를 가감",
             f"후보 {len(candidates)}곳 중 1차 상위 {min(WEATHER_POOL, len(candidates))}곳만 날씨·산불 반영"]
    basis.append("날씨 반영: " + (f"{len(wx)}곳" if wx else "안 함(3일 뒤까지만 예보 또는 조회 실패)"))
    if alert_status is None:
        basis.append("기상특보 반영: " + ("안 함(오늘·내일만 반영)" if use_weather else "안 함"))
    else:
        act = [f"{w['type']}{w['level']}" for w in alert_status["active"]]
        basis.append("기상특보 반영: " + (", ".join(sorted(set(act))) + " 발효 구역 제외" if act else "발효 중인 특보 없음"))
    if origin:
        basis.append(f"기준 위치: {origin['name']} ({origin['kind']} · {origin['source']}), 이동시간은 직선거리 기반 추정")
    fire_any = next(iter(fires.values()), None) if fires else None
    if not use_fire:
        basis.append("산불위험 반영: 안 함")
    elif fire_any and fire_any.get("available"):
        basis.append("산불위험 반영: " + ", ".join(sorted({f"{v['city']} {v['level']}" for v in fires.values()})))
    else:
        basis.append("산불위험 반영: 안 함(" + ((fire_any or {}).get("message") or "후보 없음") + ")")
    if not use_vegetation:
        veg_note = "안 함"
    elif ndvi:
        veg_note = f"{len(ndvi)}곳"
    elif vegetation.configured():
        veg_note = "안 함(최근 위성 관측에 유효값 없음: 구름 등)"
    else:
        veg_note = "안 함(식생 API 미설정)"
    basis.append("식생 반영: " + veg_note)
    return {"date": d.isoformat(), "purpose": pkey, "recommendations": scored[:limit],
            "others": [s["oreum"] for s in scored[limit:]], "excluded": excluded, "basis": basis}
