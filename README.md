# FINDER · 제주 오름 탐방 MCP

Be My Agent 대회 **오름 탐방 관리 에이전트**가 쓰는 MCP 서버입니다.
"그 오름에, 그날, 그 시간에 갈 수 있는가"를 판단합니다 — 조건 맞춤 추천, 방문일 출입·예약 확인, 일출·일몰 역산 일정, 하루 동선,
날씨·기상특보·산불위험, 위성 식생, 준비물까지. 제주 오름 **138곳**을 다룹니다(한라산 제외).

## 도구 (11개)

| 도구 | 하는 일 |
|---|---|
| `recommend_oreum` | 날짜·목적(일출/일몰/억새/숲/조망/바다/분화구/가볍게/자유)·지역(동부/서부/서남부/북부/남부)·체력·가용 시간·아이 동반·**현재 위치/숙소**(오름·주요 장소·읍면동·좌표·카카오 장소 검색)·**출발 시각**으로 점수와 **이유**를 붙여 추천. 휴무·휴식년제·예약 마감·폐장 후 일정·기상특보 구역은 제외 사유와 함께 표시 |
| `search_oreum` | 이름·지역·특징으로 오름 찾기. 정보 수준(`data_level`)과 소요시간 추정 여부 표시 |
| `check_access` | 방문일 휴무(요일·월례·명절)·출입 금지 기간, 운영시간, 입장료, 주차, 통제 구간, 예약 오픈·마감 일시 |
| `get_sun_times` | 오름 기준 일출·일몰·시민박명. 등록 오름 138곳의 지형 보정 관측 예상 시각과 도착 목표 |
| `plan_visit` | 한 오름 일정. 일출·일몰이면 정상 도착 시각에서 거꾸로 출발 시각 계산, 예약 차수 맞춤. 갈 수 없으면 같은 날 가까운 대안. 특보·배편·추정값 경고, 동행인 공유 문구 |
| `plan_day_route` | 여러 오름(최대 5곳) 하루 동선. 휴무 오름 제외, 마지막 오름 일몰 맞춤, 빈 시간 안내 |
| `get_transit_route` | 장소명·주소·오름·좌표 간 버스와 도보 경로, 승하차 시각·환승·소요시간 |
| `get_weather` | 기상청 단기예보(실패 시 Open-Meteo). 위험도, **걷기 좋은 3시간대**, 오늘·내일 **기상특보**(오름 구역별), 위험하면 숲길·짧은 코스 대안 |
| `get_fire_risk` | 산불위험지수·등급(국립산림과학원, 제주시·서귀포시, 오늘~3일 뒤). 탐방 시간대 기준, 산불조심기간·화기 주의 |
| `get_vegetation` | 위성 NDVI로 초록 정도, 최근 추이, 제주 오름 90곳 중 위치 |
| `get_checklist` | 계절·목적·오름별 준비물과 주의사항 |

모든 결과에 계산 기준(`basis`)과 출처를 담습니다. 미확인 정보와 추정값은 결과에 그대로 표시합니다.

### 추천 점수
기본 50점에서 시작해 항목마다 더하고 뺍니다. 결과의 `reasons`에 항목별 가감이 그대로 나옵니다.

| 항목 | 가감 |
|---|---|
| 목적 특징 일치 / 불일치 | +30 / −20 |
| 억새 목적 + 9~11월 | +10 |
| 초보·아이 동반: 난이도 하 / 상 | +15 / −25 |
| 일부 구간 통제, 사전 예약 필요 | 각 −5 |
| 운영정보 미확인 / 일부 통제 가능(관광공사 안내) | −10 / −5 |
| 높이·소요시간 정보 부족 / 소요시간 추정값 | −5 / −2 |
| 어두운 시간 도보(시민박명 밖) | 난이도 하 −10 · 중 −20 · 상 −35 (30분 기준 비례), 일몰 뒤 하산 −5 |
| 날씨 양호 / 주의 / 위험 (3일 이내, 탐방 시간대) | +10 / −5 / −40 |
| 산불위험 다소높음 / 높음 / 매우높음 (탐방 시간대) | −5 / −15 / −30 |
| 숲·초록 목적: 위성 식생 순위 | −20 ~ +30 (정보 없음 −20) |
| 기준 위치(현재 위치·숙소)에서의 이동시간 | 분÷2, 최대 −30 |

- 제외: 휴무·자연휴식년제·예약 마감·폐장 이후 종료·가용 시간 초과·**기상특보**(오늘·내일, 경보 또는 강풍·호우·대설·태풍 주의보 구역)
- 날씨·산불은 1차 점수 상위 20곳만 조회합니다(API 호출 절약).

### 등록 지점에서 보는 일출·일몰

전체 138곳의 등록 좌표에서 주변 지형을 반영해 해의 일부가 처음 보이는 시각과 마지막으로 보이는 시각을 추정합니다.
응답의 `terrain_viewpoint`에 기준 좌표, 관측 예상 시각, 도착 목표와 지형 모형에서의 관측 가능 여부가 들어갑니다.
기본 여유 시간은 일출 15분, 일몰 30분입니다. 도착 목표는 분 단위로 내림합니다.
등록 좌표는 오름에 따라 정상, 분화구, 입구 또는 산기슭일 수 있습니다.
일정 도구는 기존 천문 시각을 기준으로 계산합니다. 당일 구름과 출입 여부는 날씨 및 출입 도구에서 따로 확인합니다.

`data/sun_viewpoints.json`은 [Copernicus GLO-30 제주 타일](https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com/Copernicus_DSM_COG_10_N33_00_E126_00_DEM/Copernicus_DSM_COG_10_N33_00_E126_00_DEM.tif)에서 계산한 방향별 지평선입니다.
관측 높이는 해당 셀의 지표면에서 1.7m 위로 설정했습니다. 지구 곡률을 반영해 해수면 지평선을 구하고 제주 타일의 표고는 반경 50km까지 사용했습니다. [Copernicus DEM 라이선스](https://dataspace.copernicus.eu/sites/default/files/media/files/2025-06/copernicus_contributing_mission_data_access_v2_cop_dem_licenses.pdf#page=23)

등록 좌표나 목록을 갱신한 후에는 위 GeoTIFF를 내려받아 `pip install rasterio`로 생성 도구의 의존성을 설치한 뒤
`python scripts/build_sun_viewpoints.py <제주 타일 GeoTIFF 경로>`로 지평선을 다시 생성합니다. MCP 서버는 생성된 JSON을 읽습니다.

> produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved
>
> The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30

### 제주 대중교통 경로

`get_transit_route`는 카카오모빌리티 제휴 API를 호출해 입력한 출발일·시각의 버스·도보 경로를 최대 3개 제공합니다.
예를 들어 `origin="제주공항"`, `destination="성산일출봉"`, `date="2026-12-08"`, `departure_time="14:00"`을 전달할 수 있습니다.
등록 오름은 등록 좌표를 사용합니다. 정확한 입구로 가려면 입구 이름·주소 또는 `위도,경도`를 입력하세요.
`waiting_min`은 첫 차량에 탑승하기 전의 대기시간을 제외한 공급자 대기시간이며, 날짜를 넘긴 시각은 구간의 `arrival_day_offset`과 `departure_day_offset`으로 구분합니다.

`KAKAO_TRANSIT_REST_API_KEY`에 제휴 권한이 있는 REST API 키를 설정합니다. 장소명과 주소 조회에는 `KAKAO_REST_API_KEY`를 우선 사용합니다.
`/health`의 `kakao_transit_key`는 키 설정 여부를 나타냅니다. 실제 안내 범위는 제공처의 경로 데이터에 따릅니다.
[제휴 신청](https://developers.kakaomobility.com/affiliate/publictransit/start.html) · [API 명세](https://developers.kakaomobility.com/affiliate/publictransit/multimodal.html)

### 기상특보
- 기상청 기상특보 조회서비스(특보현황). 특보는 현재 상태이므로 **오늘·내일 방문**에만 반영합니다.
- 특보구역(2026.6.1. 세분화): 제주도산지(해발 600m↑) · 제주시/서귀포시 중산간(200~600m) · 제주시 서부(한림·한경)/동부(구좌·우도)/북부 · 서귀포시 서부(대정)/동부(성산·표선)/남부
- 오름 정상·기슭 높이로 걸치는 구역을 판단하고, 높이 미상은 보수적으로 판단합니다. 해상 특보(풍랑 등)는 제외합니다.
- 관리 기관이 있는 탐방지(운영시간·예약제)는 "기상 악화 시 입장 중단 가능"을 함께 안내합니다.

### 산불 위험
- 국립산림과학원 산불위험예보 V2(제주시 50110 · 서귀포시 50130), 3시간 간격 예보
- 등급: 낮음 <51 · 다소높음 51~66 · 높음 66~86 · 매우높음 86 이상
- 탐방 시작~하산 전후 예보 중 최고값(시간을 모르면 하루 최고값). 산불조심기간(2/1~5/15, 11/1~12/15)에는 화기 주의 안내

## 오름 데이터 (138곳)

| 수준(`data_level`) | 곳 | 출처·내용 |
|---|---|---|
| `full` | 10 | 직접 조사: 코스별 소요시간·운영시간·예약 규칙·통제 구간·출처 (거문·백약이·용눈이·다랑쉬·아부·따라비·금오름·송악산·성산일출봉·새별) |
| `tour` | 75 | 한국관광공사 국문 관광정보(KorService2): 운영시간·휴무·주차·입장료·개요 + 제주도 공식 비고 |
| `official_csv` | 53 | 제주도 '제주오름요약설명'(공공데이터포털): 위치·비고·설명만 — 운영정보 미확인으로 안내 |

- 출입 금지: 자연휴식년제 도너리오름(2026.12.31까지), 송악산 정상부(2027.7.31까지), 백약이오름 정상 일부 — 제주도 발표 기준
- 소요시간: `full` 외에는 비고(높이) 기반 추정(`estimate`), 높이 미상은 `height_unknown`. 출처로 확인한 값은 보정표로 반영(예: 큰노꼬메오름)
- 오름 간 이동시간은 직선거리 기반 추정값입니다.

| 파일 | 내용 |
|---|---|
| `data/oreums.json` | 직접 조사 10곳 (확인일 2026-12-06) |
| `data/oreums_extra.json` | 추가 128곳 (`scripts/build_extra.py`로 생성, 확인일 2026-12-07) |
| `data/tour_oreums.json` | 관광공사 원본 수집본 |
| `data/jeju_oreum_summary_20211130.csv` | 제주도 공식 오름 요약 CSV (확인된 오류 수정본) |
| `data/oreums_basic.csv` | 팀 저장소 오름 90곳 위치·면적(식생 ID 매칭용) |
| `data/config.json` | 체력 배수, 날씨 위험 기준 등 계산 기준값 |

CSV에서 알오름·알밤오름의 좌표와 새신오름의 행정시를 바로잡았습니다.
도청오름의 해발고도를 100.5m로, 원물오름 설명에 적힌 비고를 98m로 정정했습니다.
[알오름](https://www.visitjeju.net/kr/detail/view?contentsid=CONT_000000000500422)
· [알밤오름](https://www.visitjeju.net/kr/detail/view?contentsid=CONT_000000000500418)
· [새신오름](https://clik.nanet.go.kr/clikr-collection/policyinfo/74/644/2017/CLIKC2001763536685432_attach_2.pdf#page=142)
· [도청오름](https://www.jeju.go.kr/is/oreum/info/jejuoreum/view.wp?menuId=MENU000000000000261&oreumId=105)
· [원물오름](https://www.jeju.go.kr/is/oreum/info/jejuoreum/view.wp?menuId=MENU000000000000261&oreumId=301)

갱신: GitHub Actions → `fetch-tour` 실행(Secret `TOUR_SERVICE_KEY`) → `python scripts/build_extra.py`

## 외부 API

| 용도 | API | 키 |
|---|---|---|
| 날씨 | 기상청 단기예보 조회서비스 (대체: Open-Meteo) | `KMA_SERVICE_KEY` |
| 기상특보 | 기상청 기상특보 조회서비스 | `KMA_SERVICE_KEY` (활용신청 필요) |
| 산불위험 | 산림청 국립산림과학원 산불위험예보정보 V2 | `FOREST_SERVICE_KEY`, 없으면 `KMA_SERVICE_KEY` |
| 장소 검색('근처' 기준) | 카카오 로컬 키워드 검색 (없으면 내장 장소·읍면동) | `KAKAO_REST_API_KEY` |
| 대중교통 경로 | 카카오모빌리티 제휴 대중교통 통합 길찾기 | `KAKAO_TRANSIT_REST_API_KEY` |
| 식생 | FINDER NDVI API ([FINDER_be-my-agent](https://github.com/silv06/FINDER_be-my-agent)) | `NDVI_API_URL`, `NDVI_READ_API_KEY` |
| 오름 운영정보(수집 시 1회) | 한국관광공사 국문 관광정보 서비스 | Actions Secret `TOUR_SERVICE_KEY` |

공공데이터포털 인증키는 계정 단위라 같은 키를 쓰고, 서비스마다 활용신청만 하면 됩니다.

## 빌더에 등록

1. 빌더 **리소스 → MCP Server → 생성 → Git 소스 빌드**
2. 저장소 주소와 브랜치(`main`), Dockerfile은 저장소 최상위
3. 컨테이너 포트 `8000`, MCP 경로 `/mcp`
4. 환경 변수 `NDVI_API_URL`, 시크릿 `KMA_SERVICE_KEY`·`NDVI_READ_API_KEY`(필요 시 `FOREST_SERVICE_KEY`) — 없으면 해당 기능만 꺼짐
5. 릴리즈 생성 → 검수 → 배포 후 `/health`에서 `status: ok`, `kma_key`, `forest_key`, `ndvi_api`, `data_levels` 확인

## 로컬 실행·테스트

```bash
pip install -r requirements.txt pytest
python -m pytest -q
python -m oreum_mcp.server   # http://localhost:8000/mcp
```

변경 기록은 [CHANGELOG.md](CHANGELOG.md)를 보세요.
