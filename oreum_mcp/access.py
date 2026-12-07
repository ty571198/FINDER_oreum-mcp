"""방문일 기준 출입 가능 여부, 운영시간, 예약 일정 판단."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache

import holidays

from .data import KST, checked_on, parse_hhmm

KIND_LABEL = {"open": "상시 개방", "open_limited": "상시 개방(일부 통제 가능)", "limited": "일부 통제 가능 — 방문 전 문의",
              "hours": "운영시간 있음", "unknown": "운영 정보 미확인", "closed": "출입 금지",
              "reservation": "예약제", "paid": "유료", "free": "무료"}

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


@lru_cache(maxsize=8)
def kr_holidays(year: int) -> dict:
    return holidays.KR(years=[year - 1, year, year + 1])


def holiday_name(d: date) -> str | None:
    return kr_holidays(d.year).get(d)


def nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def monthly_closed_day(rule: dict, year: int, month: int) -> date:
    d = nth_weekday(year, month, rule["weekday"], rule["nth"])
    if rule.get("shift_if_holiday"):
        while holiday_name(d):
            d += timedelta(days=1)
    return d


def hours_for(oreum: dict, d: date) -> dict | None:
    for h in oreum["access"]["hours"]:
        if d.month in h["months"]:
            return h
    return None


def booking_window(d: date) -> tuple[datetime, datetime]:
    """거문오름형 예약: 탐방 전달 1일 09:00 ~ 탐방 전날 17:00."""
    prev_month_last = d.replace(day=1) - timedelta(days=1)
    opens = datetime.combine(prev_month_last.replace(day=1), time(9, 0), KST)
    closes = datetime.combine(d - timedelta(days=1), time(17, 0), KST)
    return opens, closes


def check_access(oreum: dict, d: date, now: datetime | None = None) -> dict:
    now = now or datetime.now(KST)
    acc = oreum["access"]
    reasons: list[str] = []
    warnings: list[str] = []
    hol = holiday_name(d)

    if d.weekday() in acc["weekly_closed"]:
        reasons.append(f"매주 {WEEKDAYS[d.weekday()]}요일 휴무")
    if acc.get("monthly_closed"):
        rule = acc["monthly_closed"]
        if d == monthly_closed_day(rule, d.year, d.month):
            reasons.append(f"정기 휴무: {rule['label']}")
    for name in acc["holiday_closed"]:
        if hol and name in hol and "전날" not in hol and "다음날" not in hol:
            reasons.append(f"{hol} 휴무")
    for name in acc["holiday_closed"]:
        if hol and name in hol and ("전날" in hol or "다음날" in hol):
            warnings.append(f"{hol}: 명절 연휴 운영 여부는 관리기관 공지를 확인하세요.")

    for c in acc.get("closures") or []:
        if not c.get("until") or d <= date.fromisoformat(c["until"]):
            reasons.append(c["reason"] + (f" — {c['until']}까지" if c.get("until") else ""))
        else:
            warnings.append(f"출입 금지 종료 예정일({c['until']}) 이후입니다. 연장 여부를 제주도 공고로 확인하세요.")
    kind = acc["kind"]
    phone = acc.get("phone") or "제주관광정보센터 064-740-6000"
    if kind == "unknown":
        warnings.append(f"운영·통제 정보가 확인되지 않은 오름입니다. 사유지·통제 여부를 현장 안내판이나 {phone}로 확인하세요.")
    elif kind in ("limited", "open_limited"):
        warnings.append(f"관광공사 안내상 일부 구간이 통제될 수 있습니다. 방문 전 {phone}로 확인하세요.")

    restrictions = []
    for r in acc["restrictions"]:
        if r.get("until") and d > date.fromisoformat(r["until"]):
            warnings.append(f"{r['area']} 통제 예정 종료일({r['until']}) 이후입니다. 해제 여부를 공고로 확인하세요.")
            continue
        restrictions.append(r)

    h = hours_for(oreum, d)
    hours = None
    if acc["always_open"]:
        hours = "상시 개방(야간 탐방은 안전상 권장하지 않음)"
    elif kind in ("unknown", "limited") and not h:
        hours = acc.get("usetime_text") or "운영 정보 미확인"
    elif h:
        hours = (f"{h['open']}~{h['close']} (입장 마감 {h['last_entry']})" if h.get("close")
                 else f"첫 입장 {h['open']} · 마지막 입장 {h['last_entry']}")

    result = {
        "oreum": oreum["name"],
        "date": d.isoformat(),
        "weekday": WEEKDAYS[d.weekday()],
        "holiday": hol,
        "status": "휴무" if reasons else ("부분 통제" if restrictions else "탐방 가능"),
        "closed_reasons": reasons,
        "hours": hours,
        "access_kind": KIND_LABEL.get(kind, kind),
        "fee": acc["fee"] or ("확인 안 됨" if kind == "unknown" else "무료"),
        "parking": acc.get("parking"),
        "restricted_areas": restrictions,
        "rules": acc["rules"],
        "warnings": warnings,
        "reservation_required": acc["kind"] == "reservation",
        "basis": (f"규칙 확인일 {checked_on(oreum)} · 출처 {len(oreum['sources'])}건"
                  + ("" if oreum.get("data_level", "full") == "full" else
                     (" · 관광공사 관광정보 기준" if oreum.get("data_level") == "tour" else " · 위치·높이만 공식 자료"))),
        "sources": oreum["sources"],
    }

    res = acc.get("reservation")
    if res and not reasons:
        opens, closes = booking_window(d)
        if now < opens:
            state = "예약 오픈 전"
        elif now <= closes:
            state = "예약 가능 기간(선착순, 잔여석은 예약 사이트에서 확인)"
        else:
            state = "예약 마감(당일 예약 불가)"
        result["reservation"] = {
            "booking_opens": opens.strftime("%Y-%m-%d %H:%M"),
            "booking_closes": closes.strftime("%Y-%m-%d %H:%M"),
            "booking_state": state,
            "slots": res["slots"],
            "per_slot": res["per_slot"],
            "daily_capacity": res["daily"],
            "slot_note": res.get("slot_limit_note"),
            "url": res["url"],
            "phone": res["phone"],
        }
    return result
