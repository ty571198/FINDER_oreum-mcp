"""탐방 일정 계산: 한 오름 일정과 하루 여러 오름 동선."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

from .access import check_access, hours_for
from .data import KST, config, drive_minutes, find_course, find_oreum, needs_ferry, parse_hhmm, require_detail
from .sun import sun_times

GOALS = {"일출": "sunrise", "sunrise": "sunrise", "일몰": "sunset", "노을": "sunset",
         "sunset": "sunset", "자유": "free", "free": "free", "": "free"}


def _fmt(t: datetime) -> str:
    return t.strftime("%H:%M")


def _at(d: date, hhmm: str) -> datetime:
    h, m = parse_hhmm(hhmm)
    return datetime.combine(d, time(h, m), KST)


def _floor5(t: datetime) -> datetime:
    return t - timedelta(minutes=t.minute % 5, seconds=t.second, microseconds=t.microsecond)


def _durations(course: dict, fitness: str) -> tuple[int, int, str]:
    cfg = config()
    mult = cfg["fitness_multiplier"].get(fitness)
    if mult is None:
        raise ValueError("체력은 '초보', '보통', '숙련' 중 하나로 입력하세요.")
    up = math.ceil(course["up_min"] * mult)
    total = math.ceil(course["total_min"] * mult)
    return up, total, f"{fitness}(×{mult})"


def _next_slot(slots: list[str], d: date, desired: datetime) -> datetime | None:
    for s in slots:
        t = _at(d, s)
        if t >= desired:
            return t
    return None


def plan_visit(oreum_name: str, d: date, goal: str = "free", course_name: str | None = None,
               fitness: str = "보통", start_time: str | None = None,
               now: datetime | None = None, with_alternatives: bool = True) -> dict:
    """한 오름 일정. 불가능하면 같은 날 갈 수 있는 가까운 대안을 붙인다."""
    result = _plan_visit(oreum_name, d, goal, course_name, fitness, start_time, now)
    if with_alternatives and result.get("possible"):
        from . import alerts  # 사용자에게 보이는 일정에만 특보 확인(추천 계산 중에는 생략)
        o = find_oreum(oreum_name)
        al = alerts.for_oreum(o, d, now=now)
        msgs = alerts.messages(al, o)
        if msgs:
            result["warnings"] = msgs + result["warnings"]
            result["weather_alert_severity"] = alerts.severity(al)
    if with_alternatives and (not result["possible"] or result.get("weather_alert_severity") == "위험"):
        from .recommend import alternatives, calm_alternatives  # 순환 참조 방지
        goal_key = GOALS.get((goal or "").strip().lower(), "free")
        if result["possible"]:  # 열려 있지만 위험 특보 → 바람을 덜 받는 곳
            alts = calm_alternatives(find_oreum(oreum_name), d, now=now)[:3]
        else:
            alts = alternatives(find_oreum(oreum_name), d, goal=goal_key, now=now)
        if alts:
            result["alternatives"] = alts
            result["suggestion"] = (result.get("suggestion", "") +
                                    f" 같은 날 가까운 대안: {', '.join(a['oreum'] for a in alts)}").strip()
    return result


def _plan_visit(oreum_name: str, d: date, goal: str = "free", course_name: str | None = None,
               fitness: str = "보통", start_time: str | None = None,
               now: datetime | None = None) -> dict:
    cfg = config()
    oreum = require_detail(find_oreum(oreum_name))
    course = find_course(oreum, course_name)
    goal_key = GOALS.get((goal or "").strip().lower(), None)
    if goal_key is None:
        raise ValueError("목적은 '일출', '일몰', '자유' 중 하나로 입력하세요.")
    access = check_access(oreum, d, now=now)
    base = {"oreum": oreum["name"], "date": d.isoformat(), "course": course["name"],
            "goal": {"sunrise": "일출", "sunset": "일몰", "free": "자유"}[goal_key]}
    if access["closed_reasons"]:
        return {**base, "possible": False, "reason": " · ".join(access["closed_reasons"]),
                "suggestion": "다른 날짜를 고르거나 search_oreum으로 근처 다른 오름을 찾아보세요.",
                "access": access}

    up, total, fit_label = _durations(course, fitness)
    stay = cfg["summit_stay_min"]
    down = max(total - up, 5)
    sun = sun_times(oreum["lat"], oreum["lon"], d)
    hours = hours_for(oreum, d)
    warnings: list[str] = list(access["warnings"])
    res = oreum["access"].get("reservation")

    if res and goal_key != "free":
        return {**base, "possible": False,
                "reason": f"{oreum['name']}은(는) 예약 차수({res['slots'][0]}~{res['slots'][-1]})로만 입장해 "
                          f"{base['goal']} 시각에 맞출 수 없습니다.",
                "suggestion": "자유 일정으로 차수를 고르거나 일출·일몰은 다른 오름(예: 다랑쉬오름, 새별오름)을 이용하세요.",
                "access": access}

    if goal_key == "sunrise":
        summit = sun["sunrise"] - timedelta(minutes=cfg["sunrise_arrive_before_min"])
        start = _floor5(summit - timedelta(minutes=up))
    elif goal_key == "sunset":
        summit = sun["sunset"] - timedelta(minutes=cfg["sunset_arrive_before_min"])
        start = _floor5(summit - timedelta(minutes=up))
    else:
        start = _at(d, start_time) if start_time else _at(d, "09:00")

    if hours:
        open_t, last_t = _at(d, hours["open"]), _at(d, hours["last_entry"])
        if start < open_t:
            warnings.append(f"개장 시각({hours['open']}) 전이라 출발을 {hours['open']}로 늦췄습니다."
                            + (" 정상에서 일출을 보기 어렵고 탐방로 중간에서 보게 됩니다." if goal_key == "sunrise" else ""))
            start = open_t
        if start > last_t:
            return {**base, "possible": False,
                    "reason": f"입장 마감({hours['last_entry']}) 이후 출발이라 탐방할 수 없습니다.",
                    "suggestion": f"{hours['last_entry']} 전에 입장하도록 일정을 앞당기세요.", "access": access}

    slot_info = None
    if res:
        slot = _next_slot(res["slots"], d, start)
        if slot is None:
            return {**base, "possible": False,
                    "reason": f"마지막 차수({res['slots'][-1]}) 이후라 탐방할 수 없습니다.",
                    "suggestion": "더 이른 차수로 예약하세요.", "access": access}
        blocked = res.get("slot_limits", {}).get(slot.strftime("%H:%M"), [])
        if course["id"] in blocked:
            ok = [s for s in res["slots"] if course["id"] not in res.get("slot_limits", {}).get(s, [])]
            return {**base, "possible": False,
                    "reason": f"{slot.strftime('%H:%M')} 차수는 {course['name']}을(를) 이용할 수 없습니다. {res.get('slot_limit_note', '')}",
                    "suggestion": f"{course['name']}은(는) {ok[-1]} 이전 차수로 예약하세요.", "access": access}
        if slot != start:
            warnings.append(f"예약 차수에 맞춰 출발을 {_fmt(slot)}로 조정했습니다.")
        start = slot
        slot_info = _fmt(slot)

    arrive_before = cfg["reservation_arrive_before_min"] if res else cfg["prep_min"]
    arrive = start - timedelta(minutes=arrive_before)
    timeline = [{"time": _fmt(arrive), "step": "주차장·탐방안내소 도착" + (" (차수 20분 전 도착 권장)" if res else "")},
                {"time": _fmt(start), "step": f"탐방 시작 ({course['name']})" + (f" · 예약 차수 {slot_info}" if slot_info else "")}]
    if course.get("loop") and res:
        finish = start + timedelta(minutes=total)
    else:
        summit_at = start + timedelta(minutes=up)
        timeline.append({"time": _fmt(summit_at), "step": "정상(능선) 도착"})
        leave = summit_at + timedelta(minutes=stay)
        if goal_key == "sunrise":
            leave = max(leave, sun["sunrise"] + timedelta(minutes=10))
            timeline.append({"time": _fmt(sun["sunrise"]), "step": "일출"})
        if goal_key == "sunset":
            timeline.append({"time": _fmt(sun["sunset"]), "step": "일몰"})
            leave = sun["sunset"] + timedelta(minutes=5)
        timeline.append({"time": _fmt(leave), "step": "하산 시작"})
        finish = leave + timedelta(minutes=down)
    timeline.append({"time": _fmt(finish), "step": "탐방 종료"})

    if start < sun["dawn"] or finish > sun["dusk"]:
        warnings.append(f"어두운 시간(박명 {_fmt(sun['dawn'])} 전 또는 {_fmt(sun['dusk'])} 후)에 걷는 구간이 있습니다. 헤드랜턴을 챙기고 2인 이상 동행하세요.")
    elif goal_key == "free" and finish > sun["sunset"]:
        warnings.append(f"일몰({_fmt(sun['sunset'])}) 이후에 끝납니다. 출발을 앞당기세요.")
    if hours and hours.get("close") and finish > _at(d, hours["close"]):
        warnings.append(f"폐장({hours['close']}) 전에 나오도록 일정을 앞당기세요.")
    for r in access["restricted_areas"]:
        warnings.append(f"통제 구간: {r['area']} ({r['reason']})")
    if course.get("estimate"):
        warnings.append("이 코스의 소요시간은 " + (course.get("estimate_basis") or "탐방 후기 기반") + "값입니다."
                        if course.get("estimate_basis") else "이 코스의 소요시간은 탐방 후기 기반 추정값입니다.")
    for rule in oreum["access"].get("rules", []):
        if "배편" in rule:
            warnings.append(rule)

    lines = [f"[오름 일정] {d.strftime('%m/%d')} {oreum['name']} · {course['name']}"]
    lines += [f"{t['time']} {t['step']}" for t in timeline]
    if res:
        lines.append(f"예약 필수: {res['url']} (탐방 전날 17:00 마감)")
    share = "\n".join(lines)

    return {**base, "possible": True, "fitness": fit_label, "timeline": timeline,
            "durations_min": {"up": up, "total": total, "summit_stay": stay},
            "sun": {"civil_dawn": _fmt(sun["dawn"]), "sunrise": _fmt(sun["sunrise"]),
                    "sunset": _fmt(sun["sunset"]), "civil_dusk": _fmt(sun["dusk"])},
            "warnings": warnings, "share_text": share,
            "basis": "소요시간은 코스 기준값×체력 배수, 일출·일몰은 천문 계산값입니다. 날씨는 get_weather로 따로 확인하세요."}


def plan_day_route(oreum_names: list[str], d: date, start_time: str = "08:00", fitness: str = "보통",
                   end_with_sunset: bool = False, now: datetime | None = None) -> dict:
    if not oreum_names:
        raise ValueError("오름을 한 곳 이상 입력하세요.")
    if len(oreum_names) > 5:
        raise ValueError("하루 동선은 최대 5곳까지 계산합니다.")
    stops, skipped, warnings = [], [], []
    clock = _at(d, start_time)
    prev = None
    for i, name in enumerate(oreum_names):
        o = require_detail(find_oreum(name))
        is_last = i == len(oreum_names) - 1
        drive = drive_minutes(prev, o) if prev else 0
        if prev and needs_ferry(o) != needs_ferry(prev):
            warnings.append(f"{prev['name']}→{o['name']}: 배편이 필요해요. 이동시간 {drive}분에 배 시간·대기는 빠져 있어요.")
        ready = clock + timedelta(minutes=drive)
        goal = "sunset" if (end_with_sunset and is_last) else "free"
        p = plan_visit(o["name"], d, goal=goal, fitness=fitness, with_alternatives=False,
                       start_time=None if goal == "sunset" else _fmt(ready + timedelta(minutes=config()["prep_min"])),
                       now=now)
        if not p["possible"]:
            skipped.append({"oreum": o["name"], "reason": p["reason"]})
            continue
        start = _at(d, p["timeline"][1]["time"])
        if start < ready:
            warnings.append(f"{o['name']}: 이동 후 도착({_fmt(ready)})이 계획 출발({_fmt(start)})보다 늦습니다. 앞 일정을 줄이세요.")
        wait = max(0, int((start - ready).total_seconds() // 60) - config()["prep_min"])
        if wait >= 60:
            warnings.append(f"{o['name']} 출발까지 {wait}분이 비어요. 식사나 다른 오름을 사이에 넣을 수 있어요.")
        stops.append({"order": len(stops) + 1, "oreum": o["name"], "drive_from_prev_min": drive,
                      "arrive": _fmt(ready), "start": p["timeline"][1]["time"],
                      "finish": p["timeline"][-1]["time"], "wait_min": wait,
                      "warnings": p["warnings"]})
        clock = _at(d, p["timeline"][-1]["time"])
        prev = o
    lines = [f"[오름 동선] {d.strftime('%m/%d')}"] + [
        f"{s['order']}. {s['start']}~{s['finish']} {s['oreum']}" + (f" (이동 {s['drive_from_prev_min']}분)" if s['drive_from_prev_min'] else "")
        for s in stops]
    return {"date": d.isoformat(), "fitness": fitness, "stops": stops, "skipped": skipped,
            "warnings": warnings, "share_text": "\n".join(lines),
            "basis": "이동시간은 직선거리×1.35÷시속 40km 추정값입니다. 실제 길찾기와 다를 수 있습니다."}
