"""계절·목적·오름별 준비물과 입산 전 주의사항."""
from __future__ import annotations

from datetime import date

from .fire import season_of as fire_season_of

BASE = ["물", "편한 운동화(오름은 흙길·계단·송이길)", "휴대폰 충전", "쓰레기 봉투(되가져오기)"]
SEASON = {
    "겨울": ["방풍 겉옷", "장갑·모자", "핫팩", "미끄럼 방지 아이젠(눈 온 뒤)"],
    "봄": ["얇은 겉옷", "선크림", "모자"],
    "여름": ["물 넉넉히", "선크림", "모자", "벌레·진드기 기피제", "긴 바지(풀숲 진드기 대비)"],
    "가을": ["얇은 겉옷", "선크림", "벌레·진드기 기피제"],
}
GOAL = {
    "sunrise": ["헤드랜턴(어두운 오르막)", "보온 옷 한 벌 더(정상 대기)"],
    "sunset": ["헤드랜턴(하산 시 어두워짐)", "보온 옷 한 벌 더"],
}
COMMON_CAUTIONS = [
    "탐방로 밖과 통제선 안으로 들어가지 않기(자연휴식년제 위반 시 최대 200만원 과태료)",
    "오름은 대부분 사유지·목장과 붙어 있어요. 철조망·출입금지 표지를 지켜 주세요.",
    "강풍특보·호우특보가 있으면 능선·정상 탐방을 미루세요.",
]


def season_of(d: date) -> str:
    return {12: "겨울", 1: "겨울", 2: "겨울", 3: "봄", 4: "봄", 5: "봄",
            6: "여름", 7: "여름", 8: "여름"}.get(d.month, "가을")


def get_checklist(oreum: dict, d: date, goal: str = "free") -> dict:
    season = season_of(d)
    items = BASE + SEASON[season] + GOAL.get(goal, [])
    acc = oreum.get("access") or {}
    cautions = list(COMMON_CAUTIONS) + acc.get("rules", [])
    fs = fire_season_of(d)
    if fs:
        cautions.append(f"{fs}: 라이터·버너 등 화기 소지와 흡연 금지, 입산통제 구간 확인")
    if 4 <= d.month <= 10:
        cautions.append("4~10월은 진드기 활동기예요. 풀밭에 앉지 말고 다녀와서 옷을 털어 주세요.")
    if acc.get("fee"):
        fee = acc["fee"]
        cautions.append("입장료가 있어요: " + (", ".join(f"{k} {v:,}원" for k, v in fee.items()) if isinstance(fee, dict)
                                            else " ".join(str(fee).split())[:120]))
    if not acc:
        cautions.append(f"{oreum['name']}은(는) 운영규칙 정보가 없어요. 출입 통제 여부를 현장 안내판으로 확인하세요.")
    seen, uniq = set(), []
    for x in items:
        if x not in seen:
            seen.add(x); uniq.append(x)
    return {"oreum": oreum["name"], "date": d.isoformat(), "season": season, "items": uniq, "cautions": cautions}
