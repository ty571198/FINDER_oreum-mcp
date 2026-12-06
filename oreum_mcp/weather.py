"""기상청 단기예보(실패 시 Open-Meteo)로 오름 날씨와 위험도를 정리한다."""
from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta

import httpx

from .data import KST, config
from .sun import sun_times

KMA_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
BASE_HOURS = [2, 5, 8, 11, 14, 17, 20, 23]
TIMEOUT = 8.0
SKY = {"1": "맑음", "3": "구름많음", "4": "흐림"}
PTY = {"0": "", "1": "비", "2": "비/눈", "3": "눈", "4": "소나기"}


def latlon_to_grid(lat: float, lon: float) -> tuple[int, int]:
    """기상청 단기예보 5km 격자(LCC) 변환."""
    re, grid = 6371.00877, 5.0
    slat1, slat2, olon, olat, xo, yo = 30.0, 60.0, 126.0, 38.0, 43, 136
    d = math.pi / 180.0
    re_g = re / grid
    s1, s2, ol, oa = slat1 * d, slat2 * d, olon * d, olat * d
    sn = math.log(math.cos(s1) / math.cos(s2)) / math.log(math.tan(math.pi * 0.25 + s2 * 0.5) / math.tan(math.pi * 0.25 + s1 * 0.5))
    sf = math.pow(math.tan(math.pi * 0.25 + s1 * 0.5), sn) * math.cos(s1) / sn
    ro = re_g * sf / math.pow(math.tan(math.pi * 0.25 + oa * 0.5), sn)
    ra = re_g * sf / math.pow(math.tan(math.pi * 0.25 + lat * d * 0.5), sn)
    theta = lon * d - ol
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn
    return int(ra * math.sin(theta) + xo + 0.5), int(ro - ra * math.cos(theta) + yo + 0.5)


def latest_base(now: datetime) -> datetime:
    """발표 후 약 10분 뒤부터 조회되므로 그 시각을 넘긴 가장 최근 발표시각."""
    t = now - timedelta(minutes=10)
    for h in reversed(BASE_HOURS):
        if t.hour >= h:
            return t.replace(hour=h, minute=0, second=0, microsecond=0)
    prev = t - timedelta(days=1)
    return prev.replace(hour=23, minute=0, second=0, microsecond=0)


def wind_chill(temp_c: float, wind_ms: float) -> float:
    v = wind_ms * 3.6
    if temp_c > 10 or v < 4.8:
        return temp_c
    return 13.12 + 0.6215 * temp_c - 11.37 * v ** 0.16 + 0.3965 * temp_c * v ** 0.16


def _num(v) -> float:
    if v is None:
        return 0.0
    s = str(v)
    if "없음" in s or s.strip() in ("", "-"):
        return 0.0
    if "미만" in s:
        return 0.5
    s = s.replace("mm", "").replace("cm", "").strip()
    if "~" in s:
        s = s.split("~")[0]
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_kma(items: list[dict], target: date) -> list[dict]:
    rows: dict[str, dict] = {}
    for it in items:
        if it.get("fcstDate") != target.strftime("%Y%m%d"):
            continue
        hh = it["fcstTime"][:2] + ":00"
        rows.setdefault(hh, {"time": hh})[it["category"]] = it["fcstValue"]
    hours = []
    for hh in sorted(rows):
        r = rows[hh]
        if "TMP" not in r:
            continue
        sky = SKY.get(str(r.get("SKY", "")), "")
        pty = PTY.get(str(r.get("PTY", "0")), "")
        hours.append({"time": hh, "temp_c": _num(r.get("TMP")), "wind_ms": _num(r.get("WSD")),
                      "pop_pct": int(_num(r.get("POP"))), "rain_mm": _num(r.get("PCP")),
                      "snow_cm": _num(r.get("SNO")), "sky": pty or sky})
    return hours


def assess(hours: list[dict]) -> dict:
    w = config()["weather"]
    pick = [h for h in hours if w["hours_from"] <= int(h["time"][:2]) <= w["hours_to"]] or hours
    if not pick:
        return {"level": "정보 없음", "flags": []}
    max_wind = max(h["wind_ms"] for h in pick)
    max_pop = max(h["pop_pct"] for h in pick)
    rain = sum(h["rain_mm"] for h in pick)
    snow = sum(h.get("snow_cm", 0) for h in pick)
    min_chill = min(wind_chill(h["temp_c"], h["wind_ms"]) for h in pick)
    max_temp = max(h["temp_c"] for h in pick)
    flags, level = [], 0
    if max_wind >= w["wind_danger_ms"]:
        flags.append(f"강풍 위험: 최대 {max_wind:.0f}m/s. 능선·정상 탐방을 미루세요."); level = 2
    elif max_wind >= w["wind_caution_ms"]:
        flags.append(f"바람 강함: 최대 {max_wind:.0f}m/s. 능선에서 몸이 흔들릴 수 있어요."); level = max(level, 1)
    if rain >= w["rain_danger_mm"] or snow > 0:
        flags.append(f"강수 위험: 낮 동안 비 {rain:.0f}mm" + (f", 눈 {snow:.0f}cm" if snow else "") + ". 흙길·계단이 미끄럽습니다."); level = 2
    elif rain >= w["rain_caution_mm"] or max_pop >= w["pop_caution_pct"]:
        flags.append(f"비 가능성: 강수확률 최대 {max_pop}%. 우비를 챙기세요."); level = max(level, 1)
    if min_chill <= w["windchill_danger_c"]:
        flags.append(f"체감온도 매우 낮음: 최저 {min_chill:.0f}℃."); level = 2
    elif min_chill <= w["windchill_caution_c"]:
        flags.append(f"체감온도 영하: 최저 {min_chill:.0f}℃. 방풍·보온 옷을 챙기세요."); level = max(level, 1)
    if max_temp >= w["heat_caution_c"]:
        flags.append(f"더위 주의: 최고 {max_temp:.0f}℃. 그늘이 적은 오름은 오전에 오르세요."); level = max(level, 1)
    return {"level": ["양호", "주의", "위험"][level], "flags": flags,
            "max_wind_ms": round(max_wind, 1), "max_pop_pct": max_pop, "rain_mm": round(rain, 1),
            "min_windchill_c": round(min_chill, 1), "max_temp_c": round(max_temp, 1)}


def _kma(lat: float, lon: float, target: date, now: datetime) -> tuple[list[dict], str]:
    key = os.environ.get("KMA_SERVICE_KEY")
    if not key:
        raise RuntimeError("KMA_SERVICE_KEY 미설정")
    nx, ny = latlon_to_grid(lat, lon)
    base = latest_base(now)
    params = {"serviceKey": key, "pageNo": 1, "numOfRows": 2000, "dataType": "JSON",
              "base_date": base.strftime("%Y%m%d"), "base_time": base.strftime("%H%M"), "nx": nx, "ny": ny}
    r = httpx.get(KMA_URL, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    body = r.json()["response"]
    if body["header"]["resultCode"] != "00":
        raise RuntimeError(body["header"]["resultMsg"])
    items = body["body"]["items"]["item"]
    return parse_kma(items, target), f"기상청 단기예보 {base.strftime('%m/%d %H:%M')} 발표 (격자 {nx},{ny})"


def _open_meteo(lat: float, lon: float, target: date) -> tuple[list[dict], str]:
    params = {"latitude": lat, "longitude": lon, "timezone": "Asia/Seoul", "wind_speed_unit": "ms",
              "hourly": "temperature_2m,wind_speed_10m,precipitation_probability,precipitation,snowfall,weather_code",
              "start_date": target.isoformat(), "end_date": target.isoformat()}
    r = httpx.get(OPEN_METEO_URL, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    h = r.json()["hourly"]
    hours = []
    for i, t in enumerate(h["time"]):
        code = h["weather_code"][i] or 0
        sky = "맑음" if code <= 1 else "구름많음" if code <= 3 else "흐림" if code < 51 else "눈" if 71 <= code <= 77 or code in (85, 86) else "비"
        hours.append({"time": t[11:16], "temp_c": h["temperature_2m"][i], "wind_ms": h["wind_speed_10m"][i],
                      "pop_pct": int(h["precipitation_probability"][i] or 0), "rain_mm": h["precipitation"][i] or 0.0,
                      "snow_cm": h["snowfall"][i] or 0.0, "sky": sky})
    return hours, "Open-Meteo 예보(기상청 응답 실패 시 대체)"


def _safe_error(exc: Exception) -> str:
    """오류 문구에 요청 주소(서비스키 포함)가 섞이지 않게 정리한다."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return type(exc).__name__
    msg = str(exc)
    key = os.environ.get("KMA_SERVICE_KEY")
    if key:
        msg = msg.replace(key, "***")
    return f"{type(exc).__name__}: {msg[:80]}"


_cache: dict[tuple, tuple[float, list[dict], str]] = {}
CACHE_SEC = 1800


def daylight_hours(oreum: dict, target: date) -> tuple[int, int]:
    """걷기 좋은 시간대를 찾을 범위: 일출 뒤 첫 정시 ~ 일몰 전에 끝나는 마지막 시간대."""
    s = sun_times(oreum["lat"], oreum["lon"], target)
    start_h = s["sunrise"].hour + (1 if s["sunrise"].minute else 0)
    end_h = s["sunset"].hour - 1
    return start_h, end_h


def assess_between(hours: list[dict], start: str, finish: str) -> dict:
    """탐방 시간대(start~finish, HH:MM)의 예보만으로 위험도를 낸다. 해당 시간 자료가 없으면 하루 전체."""
    lo, hi = int(start[:2]), int(finish[:2])
    pick = [h for h in hours if lo <= int(h["time"][:2]) <= hi]
    return {**assess(pick or hours), "window": f"{start}~{finish}" if pick else "하루 전체(해당 시간 예보 없음)"}


def best_window(hours: list[dict], start_h: int = 6, end_h: int = 18, span: int = 3) -> dict | None:
    """바람·비·체감온도가 가장 덜한 연속 span시간 구간."""
    def cost(h: dict) -> float:
        chill = wind_chill(h["temp_c"], h["wind_ms"])
        return h["wind_ms"] * 2 + h["pop_pct"] / 10 + h["rain_mm"] * 5 + max(0.0, 5 - chill) * 0.5

    day = sorted((h for h in hours if start_h <= int(h["time"][:2]) <= end_h), key=lambda h: h["time"])
    if len(day) < span:
        return None
    best = min(range(len(day) - span + 1), key=lambda i: (sum(cost(h) for h in day[i:i + span]), i))
    seg = day[best:best + span]
    end = f"{int(seg[-1]['time'][:2]) + 1:02d}:00"
    return {"from": seg[0]["time"], "to": end,
            "avg_wind_ms": round(sum(h["wind_ms"] for h in seg) / span, 1),
            "max_pop_pct": max(h["pop_pct"] for h in seg),
            "why": "바람·강수확률·체감온도를 합쳐 가장 덜한 시간대"}


def _fetch_hours(oreum: dict, target: date, now: datetime) -> tuple[list[dict], str, list[str]]:
    grid = latlon_to_grid(oreum["lat"], oreum["lon"])
    ckey = (grid, target.isoformat(), latest_base(now).isoformat())
    hit = _cache.get(ckey)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1], hit[2], []
    errors = []
    for fetch in (lambda: _kma(oreum["lat"], oreum["lon"], target, now),
                  lambda: _open_meteo(oreum["lat"], oreum["lon"], target)):
        try:
            hours, source = fetch()
            if hours:
                _cache[ckey] = (time.time(), hours, source)
                return hours, source, errors
            errors.append(f"{source}: 해당 날짜 자료 없음")
        except Exception as exc:  # noqa: BLE001 - 다음 공급원으로 넘어간다
            errors.append(_safe_error(exc))
    return [], "", errors


def _range_message(target: date, now: datetime) -> str | None:
    days_ahead = (target - now.date()).days
    if days_ahead < 0:
        return "지난 날짜의 예보는 제공하지 않습니다."
    if days_ahead > 3:
        return f"단기예보는 3일 뒤까지만 나옵니다. {target - timedelta(days=3)} 이후에 다시 확인하세요."
    return None


def get_weather(oreum: dict, target: date, now: datetime | None = None) -> dict:
    now = now or datetime.now(KST)
    base = {"oreum": oreum["name"], "date": target.isoformat()}
    msg = _range_message(target, now)
    if msg:
        return {**base, "available": False, "message": msg}
    hours, source, errors = _fetch_hours(oreum, target, now)
    if not hours:
        return {**base, "available": False, "message": "지금은 날씨를 불러오지 못했습니다. 잠시 후 다시 시도하세요.",
                "errors": errors}
    pick = [h for h in hours if 5 <= int(h["time"][:2]) <= 20 and int(h["time"][:2]) % 3 == 0] or hours
    return {**base, "available": True, "source": source, "checked_at": now.strftime("%Y-%m-%d %H:%M"),
            "risk": assess(hours), "best_window": best_window(hours, *daylight_hours(oreum, target)), "hourly": pick,
            "note": "예보 지점은 오름 주변 평지 기준입니다. 정상과 능선은 바람이 더 셉니다."}


def risk_for_many(oreums: list[dict], target: date, now: datetime | None = None,
                  deadline_sec: float = 12.0) -> dict[str, dict]:
    """추천용: 여러 오름 예보를 병렬로 받는다(같은 격자는 한 번만). 시간 안에 못 받은 오름은 빠진다."""
    now = now or datetime.now(KST)
    if _range_message(target, now):
        return {}
    by_grid: dict[tuple[int, int], list[dict]] = {}
    for o in oreums:
        by_grid.setdefault(latlon_to_grid(o["lat"], o["lon"]), []).append(o)
    out: dict[str, dict] = {}
    pool = ThreadPoolExecutor(max_workers=8)
    futures = {pool.submit(_fetch_hours, group[0], target, now): group for group in by_grid.values()}
    done, _ = wait(futures, timeout=deadline_sec)
    for f in done:
        try:
            hours, source, _err = f.result()
        except Exception:  # noqa: BLE001
            continue
        if not hours:
            continue
        for o in futures[f]:
            out[o["id"]] = {"hours": hours, "risk": assess(hours), "source": source,
                            "best_window": best_window(hours, *daylight_hours(o, target))}
    pool.shutdown(wait=False, cancel_futures=True)
    return out
