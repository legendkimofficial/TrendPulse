# Trend Pulse 실시간 — 해외 급부상 사건과 한국 보도

GDELT 영어 기사 흐름을 15분마다 읽어 감쇠 창으로 해외에서 갑자기 뜬 사건을 찾는다. 그 사건을 한국 언론이 보도했는지는
LLM 한국어 검색어로 Google 뉴스 한국판을 기간 검색해 추정한다.

### 바로 켜기 (고정 스냅샷, 네트워크·키 불필요)

```bash
python -m venv .venv            # Python 3.11 이상
.venv\Scripts\activate         # Mac·Linux: source .venv/bin/activate
pip install -r requirements.txt
python app_gkg.py --frozen      # → http://127.0.0.1:5002
```

Windows PowerShell에서는 실행 정책 때문에 `activate`가 막힐 수 있다. 그럴 때는 활성화하지 말고 가상환경의 python을 직접 부른다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app_gkg.py --frozen
```

저장소에 커밋된 `data/frozen/`의 결과 파일을 그대로 보여 준다. 상단에 "고정 스냅샷 (생성 시각) · 실시간 아님" 배너가 붙는다.

### 실시간으로 켜기

```bash
python scripts/gkg_backfill.py                          # 최근 30일 백필 + 엔진 시작 (처음 한 번)
python scripts/gkg_live_update.py                       # 갱신 1회 (이후 15분마다)
python app_gkg.py                                       # → http://127.0.0.1:5002 (data/gdelt_live 를 읽음)
```

- **백필**: 30일 기준 약 44분 걸렸다(내려받기 28분 + 엔진 16분). 디스크는 `data/gdelt_live` 약 1.2GB를 쓴다
  (영어 slim 0.9GB, 엔진 상태 약 215MB). 번역 GKG 원본은 하루 약 540MB인데, 받아서 거른 뒤 지운다.
- **갱신 1회**: 약 1~3분. 백필 없이 짧게 해 보려면 `python scripts/gkg_live_update.py --init-start <오늘 UTC 날짜> --no-llm`.
  상태가 없으면 그날 0시(UTC)부터 지금까지 따라잡는다(새 환경에서 약 30초, 약 30MB). 신규 이슈는 준비 기간이 7일, 반짝·꾸준은 21일이라
  이렇게 짧게 돌리면 카드와 탭이 비어 있는 것이 정상이다. 채워진 화면은 백필하거나 `--frozen`으로 본다.
- **LLM 키는 선택**이다. `LLM_API_KEY`·`LLM_BASE_URL`·`LLM_MODEL`(OpenAI 호환) 또는 `UPSTAGE_API_KEY`(Solar)는 환경변수로만 읽는다.
  키가 없으면 검색어는 Wikidata 한국어 표기로, 카드 요약은 오프라인 요약으로 대신한다.
- **15분 예약 실행은 Windows 전용 선택 사항**이다: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_live_task.ps1`
  (작업 `TrendPulseLive`, 로그 `data\gdelt_live\logs\`).
- `python app_gkg.py --demo`는 화면 확인용 가짜 데이터다(DEMO 배너).
- `python app_gkg.py --archive-2024`는 이전 검증 화면이다. 2024 원본 데이터(`data/gdelt/slim/`, 2024-09-15 ~ 2024-11-14)가 필요하다.
  저장소에는 이 데이터가 없으므로 먼저 `python scripts/gdelt_download.py --start 2024-09-15 --end 2024-11-14`로 받아야 한다.

| 파일 | 하는 일 |
|---|---|
| `app_gkg.py` | 화면(Flask). 기본은 실시간, `--frozen` 고정 스냅샷, `--demo`, `--archive-2024` |
| `scripts/gkg_live_update.py` | 갱신 1회: 15분 슬롯 수집 → 엔진 → 카드·탭 결과 파일 세 개 |
| `scripts/gkg_backfill.py` | 30일 백필, 엔진 따라잡기, 평가용 정답 |
| `scripts/gkg_streams.py` | GDELT 파일을 en / ko slim 스트림으로 거름 |
| `trendpulse/gkg_engine.py` | 감쇠 창(반감기 72·168·720h), 신규 이슈, 반짝·꾸준 |
| `trendpulse/gkg_live.py` | 슬롯 읽기, 엔진 상태 저장·불러오기 |
| `trendpulse/gkg_gap.py` | 급부상 시각, 사건 묶기 |
| `trendpulse/gkg_llm.py` | LLM 한국어 검색어, 카드 요약 |
| `trendpulse/gkg_recheck.py` | Google 뉴스 한국판 기간 검색, Wikidata 검색어 |
| `trendpulse/gkg_cards.py` | 카드·수집 상태 (`cards.json`, `status.json`) |
| `trendpulse/gkg_live_snapshot.py` | 신규 이슈·반짝·꾸준 탭 (`snapshot.json`) |
| `scripts/freeze_snapshot.py` | `data/gdelt_live` → `data/frozen` 복사 (고정 스냅샷) |
| `scripts/gkg_eval_v3.py` | v3 채점, `rescore`로 커밋된 파일만으로 재현 |
| `rules/*.yaml` | 사전 등록·사후 분석 규칙(기준값) |

작동 방식: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) · 결과와 한계: [docs/LIVE_RESULTS.md](docs/LIVE_RESULTS.md)

### 다른 환경에서 실행할 때

- **GDELT는 키가 필요 없다.** `python scripts/gkg_backfill.py --start 2026-10-31 --end 2026-11-29`처럼 `--start`/`--end`를 주면
  같은 기간의 파일을 받을 수 있다. 다만 엔진은 그 뒤 서버의 최신 슬롯까지 계속 따라잡는다.
- **LLM 키가 없으면** 검색어는 Wikidata 한국어 표기로, 요약은 오프라인 요약으로 동작한다. Wikidata에 한국어 표기가 없는
  사건은 판정하지 않으므로 많은 카드가 '확인 중'으로 남는다. 채점한 v3는 Solar `solar-mini4` 모델과 terms-2 검색어 기준이다
  (현재 서비스는 terms-3이며 terms-3은 채점하지 않았다).
- **다른 OpenAI 호환 서비스**는 `LLM_API_KEY`·`LLM_BASE_URL`·`LLM_MODEL` 세 개를 모두 설정하면 쓸 수 있다. 검증한 것은 Solar뿐이다.
  z.ai는 코딩 플랜 주소가 아니라 일반 API 주소 `https://api.z.ai/api/paas/v4`를 써야 한다.
- **Google 뉴스 RSS는 비공식 경로**라 같은 검색도 시점마다 결과가 다를 수 있다. 한 번에 최대 100건까지만 보인다.
  저장된 검색 결과로 채점을 재현하는 방법은 HOW_IT_WORKS.md 7절에 있다: `python scripts/gkg_eval_v3.py rescore`.
- **15분 예약 실행은 Windows 작업 스케줄러 전용**이다. Mac·Linux에서는 `python scripts/gkg_live_update.py`를 직접 실행하거나
  cron에 등록한다(예: `*/15 * * * * cd <저장소> && .venv/bin/python scripts/gkg_live_update.py`). cron 방식은 검증하지 않았다 [미확인].
  겹쳐 실행되면 잠금 파일 때문에 나중 실행이 종료 코드 3으로 끝난다.

---

# Trend Pulse — 실시간 화제 키워드

> 빅데이터개론 그룹 프로젝트 · Team **cloudnine** · 프로토타입 v0.4
> 키워드 목록 없이 뉴스 제목 스트림에서 화제를 발견하고, **저장 키워드 수를 줄였을 때 어떤 순위 오류가 생기는지** 측정한다.

처음 프로젝트를 공부한다면 [프로젝트 이해 가이드](docs/프로젝트_이해_가이드.md)에서 주제·목적, 계산 원리, 실행하며 공부하는 순서를 확인한다.

저장소: [legendkimofficial/TrendPulse](https://github.com/legendkimofficial/TrendPulse)

![dashboard](docs/img/dashboard.png)

## GKG 브랜치 (`gdelt-gkg`)

키워드 목록 없이 **GDELT GKG 2.1 영어 기사 흐름**(2024-09-15 ~ 2024-11-14, 하루 약 16만 건)에서
인물·기관·장소 키로 **7일 주요 이슈 / 72시간 신규 이슈 / 30일 반짝·꾸준**을 시간 감쇠 윈도우(반감기
72·168·720시간)로 찾고, 낮은 점수 삭제(θ)의 영향을 측정한다. 기존 HuffPost 코드(`app.py` 등)는 그대로다.

| 단계 | 명령 | 결과 |
|---|---|---|
| 내려받기 | `python scripts/gdelt_download.py --start 2024-09-15 --end 2024-11-14` | `data/gdelt/slim/` (원본, 읽기 전용) |
| 입력 점검 | `python scripts/gkg_build.py --start 2024-10-01 --end 2024-10-01` | `experiments/results/gkg/input_manifest.json` |
| 엔진 재생 | `python scripts/gkg_run.py --start 2024-10-01 --end 2024-10-01` | `experiments/results/gkg/engine_*.json` |
| 대시보드 | `python app_gkg.py --archive-2024` → http://127.0.0.1:5002 | 캐시가 없거나 입력이 바뀌면 전체 재생 → `data/gdelt/processed/gkg_cache.sqlite` |
| 캐시 기록 | `python scripts/gkg_app_cache.py --start … --end …` | `experiments/results/gkg/app_cache_*.json` |
| 테스트 | `python -m unittest discover -s tests` | |

- 코드: `trendpulse/gkg.py`(스트림·키), `gkg_engine.py`(감쇠 창·판별), `gkg_evidence.py`(근거 sqlite),
  `gkg_cache.py`(대시보드 캐시), `gkg_agent.py`(질문 답변), `app_gkg.py`, `web/templates/gkg.html`,
  `web/static/gkg.js`, `web/static/gkg.css`(v0.4 `style.css` 위에 추가).
- 대시보드(gkg-0.4): HuffPost v0.4 화면과 같은 레이아웃·카드·색·아이콘. 6시간 스냅샷 재생(재생/일시정지/한 칸/속도/처음으로),
  사건 프리셋(`experiments/gkg_events.json`)·날짜 선택·사건 장면, 일별 기사 수 타임라인(빠진 슬롯·사건 표시, 클릭 이동),
  KPI 5개, 탭 3개 × 키 종류 필터, 보기 3종(순위표 / 순위 흐름 / 선택 키 보도율 비교)과 CSV, 급상승(72시간 신규 상위),
  신규 Top 10 진입 기록, 메모리 절약의 대가(실험 E1 결과), 나라 언급, 상세 드로어(키 검색·보도율 추이·근거 기사·
  함께 등장한 키·DGIM), 설정(Top K·근거 얇음 기준·θ 캐시 선택), 도움말, 테마, 링크 공유, v0.4 단축키,
  에이전트 질문(모델: `LLM_API_KEY`·`LLM_BASE_URL`·`LLM_MODEL`이 모두 있으면 그 OpenAI 호환 API, 아니면 `UPSTAGE_API_KEY`로 Solar,
  둘 다 없으면 오프라인 요약; 키는 환경변수로만). θ 변형은
  `python scripts/gkg_app_cache.py --start … --end … --theta 0.5`로 캐시를 만들면 설정에서 고를 수 있다.
  기능 대응표: `experiments/results/gkg/summary.md`의 "대시보드 v0.4 기능 대응".
- 재현 명령·데이터·결과·한계: [docs/GKG_SUBMISSION.md](docs/GKG_SUBMISSION.md),
  수치와 설계 변경 기록: [experiments/results/gkg/summary.md](experiments/results/gkg/summary.md).

## v0.4에서 달라진 점 (UI 중심 스프린트)

| 영역 | 내용 |
|---|---|
| **화면 구조** | 앱 바(스트림 시각·상태) → 재생 제어 + **타임라인**(월별 기사 밀도, 사례 사건 26개 마커, 클릭하면 그 날짜로 이동) → **핵심 지표 5개**(저장 키워드, Top K 일치, 점수 오차, 근거 얇은 순위, 처리 속도) → 순위 + 사이드 패널 → 에이전트 대화 |
| **순위 3가지 보기** | **순위표** · **순위 흐름**(최근 36 스냅샷의 Top 10 bump chart, 현재 1~3위 색·선택 키워드 강조) · **정확 비교**(근사 vs 정확 순위 slope chart, 다른 순위는 주황) |
| **근거 수** | 순위표의 **근거** 열 = 최근 구간(1/c일 또는 1/c건)에 그 키워드가 나온 기사 수. 설정의 기준(기본 2건) 이하이면 행을 흐리게 표시하고 KPI에 개수를 센다 (v0.3 제안 2, E8 근거) |
| **키워드 상세** | 오른쪽 슬라이드 패널: 순위·진입, 근사/정확 점수, 최근/이전 구간 기사 수 비교, 점수 추이(호버 툴팁), 근거 기사, 함께 등장한 단어, DGIM, "에이전트에게 묻기" |
| **에이전트** | 대화형(질문·답변 말풍선, 추천 질문, 도구 호출 접기) |
| **설정·도움말** | 대화상자형 설정(프리셋 v0.3/v0.2, 실시간 힌트, 잘못된 값은 적용 전 거부), 첫 방문 도움말(표기·단축키) |
| **그 밖에** | 라이트/다크/시스템 테마, 공유 링크(`?start=…&kw=…&view=…`), 순위 CSV 내려받기, 첫 진입 토스트, 단축키(Space · → · / · 1 2 3 · ?), 폰 너비 대응 |

<p><img src="docs/img/v04_race.png" width="49%" alt="순위 흐름"> <img src="docs/img/v04_compare.png" width="49%" alt="정확 비교"></p>

다크 테마 화면은 `docs/img/v04_dark.png`에 있다.

## 핵심 아이디어

| 구성 | 역할 | 교과 연결 |
|---|---|---|
| **감쇠 윈도우 + 제거** (주 기능) | 모든 키워드 점수를 감쇠시키고 새 기사에 나온 키워드는 +1, 점수가 θ 아래인 키워드는 삭제 → 최근 화제 순위 | 4주차 Exponentially Decaying Window |
| **정확 기준 방식** (비교용) | 같은 계산에서 삭제만 끈 버전(모든 키워드 유지) | — |
| **두 단어 묶기** (v0.3) | 인접한 두 키워드를 구로 함께 집계("donald trump", "supreme court"). 구가 대부분을 차지하는 단어는 순위에서 숨긴다 | — |
| **날짜 기준 감쇠** (v0.3 기본) | 기사 수 대신 날짜로 감쇠(반감기 7일). 기사가 적은 2018년 이후에도 화제를 바로 반영 | 감쇠 윈도우 변형 |
| **급상승** (v0.3) | 짧은 반감기 점수가 긴 반감기로 예상한 값보다 얼마나 큰지로 "평소보다 갑자기 늘어난" 키워드를 찾는다 | 감쇠 윈도우 2개 |
| **순위 불확실성 ≈** (v0.3) | 키워드별 오차 상한으로 "근사 때문에 순서가 바뀔 수 있는" 순위에만 표시(놓친 역전 0건 검증) | 오차 보장 |
| **DGIM** (보조 기능) | 추적 키워드가 **최근 N개 기사** 중 몇 개에 나왔는지 근사. 추적 시작 이후 기사만 센다 | 4주차 DGIM |
| **Upstage Solar 에이전트** | 통계·관련 기사 도구를 호출해 "왜 화제인가"를 설명. 인용한 기사 id는 앱이 조회 결과와 대조해 검증 | — |

## 빠른 시작

```bash
# 1) 가상환경 + 패키지 (Python 3.11 이상)
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2) 데이터 받기 (87MB, Kaggle 로그인 불필요)
python scripts/download_data.py

# 3) 대시보드 → http://127.0.0.1:5000   (발표 장면: http://127.0.0.1:5000/?demo=1)
python app.py

# (선택) Solar 에이전트 — 키가 없으면 같은 도구를 쓰는 오프라인 요약 모드
set UPSTAGE_API_KEY=up_xxx        # PowerShell: $env:UPSTAGE_API_KEY="up_xxx"
set UPSTAGE_MODEL=solar-pro2      # 선택, 기본값 solar-pro2

# 4) 테스트 / 실험
python -m unittest discover -s tests -t .      # 67개, 데이터 없이도 실행됨
python experiments/run_experiments.py          # E0~E6 (알고리즘 비교, 약 7분)
python experiments/run_sprint3.py              # E7~E11 (v0.3 기능, 약 3분)
python experiments/eval_agent.py               # 에이전트 평가 (키가 있으면 Solar, 없으면 오프라인 기준선)
```

처음 실행 시 정리·토큰화·구 추출 결과를 `data/processed/stream_v3.pkl`에 캐시한다(약 10초, 이후 1초 미만).
PowerShell에서 이 폴더로 이동할 때 경로에 `` ` ``가 있으면 작은따옴표로 감싼다: `cd 'D:\...\TrendPulse'`.

### 대시보드 사용법
- **재생 / Space**: 스트림 재생. 속도 = 틱(0.7초)당 기사 수(20 / 50 / 200 / 1,000). **진행 / →** = 한 틱.
- **타임라인**: 월별 기사 수(2018년 이후 급감)와 현재 위치. 누르면 그 날짜로 이동한다 — 앞으로 4만 건 이내면 그대로 진행(진입 기록 유지), 뒤로 가거나 멀면 그 날짜에서 warm-up 후 다시 시작. ◇ 마커 = 사례 평가 사건(주황 = v0.2 사건, 회색 = 사전 등록 사건), 누르면 그 날짜로 이동.
- **시작일 프리셋 / 다시 시작**: 시작일 이전 구간으로 미리 채운(warm-up) 뒤 재생. **🎬 데모 장면** = 발표 장면(2016-02-16, `scalia` 선택, 에이전트 질문) 복원.
- **핵심 지표**: 저장 키워드 수(근사/정확, 감소율) · Top K 구성원 일치(순서 동일 여부) · 점수 최대 오차(상한 θ/(1−θ) 대비) · 근거 얇은 순위 수 · 엔진 처리 속도.
- **순위표**: **진입** = 직전 화면 갱신 대비 Top K에 새로 들어옴 · **≈** = 근사 때문에 바로 위·아래(마지막 순위는 Top K 밖 키워드)와 순서가 바뀔 수 있음 · **근거** = 최근 구간 기사 수(기준 이하면 흐리게, "얇음") · **정확** = 모든 키워드를 유지한 계산의 순위(다르면 주황) · DGIM **관측 n** = 추적 시작 후 n건만 관측.
- **순위 흐름**: 최근 36개 스냅샷에서 Top 10 순위의 움직임. 현재 1·2·3위는 보라·주황·청록, 나머지는 회색, 선택하거나 가리킨 키워드는 진하게. 끊긴 구간 = Top 10 밖. 호버하면 그 시점의 Top 10.
- **정확 비교**: 왼쪽 근사 순위 ↔ 오른쪽 정확 순위. 같은 순위는 회색 직선, 다른 순위는 주황 곡선, 한쪽에만 있으면 점선. 호버하면 두 점수와 오차 상한.
- **급상승**: 평소보다 갑자기 많이 나온 키워드. ×배수 = 짧은 창 점수 ÷ 평소 비율로 예상한 점수, +값 = 초과분, 뒤의 n건 = 최근 구간 기사 수. "Top K 밖"이면 급상승이 순위보다 먼저 잡은 것.
- **Top K 진입 기록**: **첫 진입** = 이번 재생에서 처음 Top K(warm-up 제외) · **재진입** = 일정 기간 밖에 있다가 복귀. 전체/첫 진입/재진입 필터. 재생 중 첫 진입은 토스트로도 알린다.
- **키워드 상세(오른쪽 패널)**: 행·목록·차트의 키워드를 누르거나 `/`로 검색. 위에서부터 순위·진입 시점, 근사/정확 점수, 최근/이전 구간 기사 수, 점수 추이, 근거 기사(위 3건이 대표 기사), 함께 등장한 단어, DGIM(고정 추적 버튼).
- **에이전트**: 질문·답변이 대화로 쌓인다. 답변에 기준 시점, 모드(Solar / 오프라인 요약 / Solar 대체), 근거 검증 결과, 인용 `[#id]`(원문 링크), 도구 호출 기록(접힘). 질문한 구가 아직 기사에 없으면 어떤 단어로 답했는지 경고.
- **설정(⚙)**: 감쇠 단위·반감기·c·θ, K·두 단어 묶기·근거 얇음 기준, DGIM N·r, 급상승 비율·최소 점수. 프리셋 **v0.3 기본**(날짜 7일·구) / **v0.2**(기사 수 c=0.001·단어). 잘못된 값은 400으로 거부되고 엔진 상태는 바뀌지 않는다.
- **그 밖에**: 테마(시스템/라이트/다크), 링크 복사(`/?start=2016-01-01&kw=scalia&view=compare`), 순위 CSV 내려받기(↓), 도움말(?), Esc로 패널 닫기.

## 측정 용어 (발표·문서 공통)

| 용어 | 뜻 | 아닌 것 |
|---|---|---|
| **저장 키워드 수** | 집계가 들고 있는 키워드(단어·구) 개수(논리 지표) | 바이트 수 |
| **Python 객체 크기** | `trendpulse/memory.py`의 `deep_sizeof`로 잰 집계 자료구조(딕셔너리·키 문자열·float·**힙**) 바이트 | 기사 원문·관련 기사 인덱스·프로세스 전체 메모리 |
| **논리 bit** (DGIM) | 압축 저장을 가정한 모델: 버킷당 `log₂N + log₂log₂N` bit / 정확 쪽 `min(등장 수·log₂N, N)` bit | 실제 구현 크기 |
| **Top K 구성원 겹침** | 같은 시점 두 방식의 Top K 집합이 겹치는 비율(순서 무관) | 사람이 판단한 화제 적중률(→ 사례 평가) |
| **순서 동일** | Top K의 순서까지 정확 기준과 같은 시점의 비율 | 시간에 따른 순위 안정성 |
| **반감기** | 기사의 영향이 절반이 되는 데 걸리는 양. 기사 수 감쇠 c=0.001 → 693건, 날짜 감쇠 → 7일. 1/c는 대표 규모일 뿐 경계가 아니다 | 그 이전이 사라지는 창 |
| **사례 평가 성공** | 사건일부터 7일 안에 사건 표현(목록 중 하나)이 Top 20에 진입 | 사람 평가(→ casestudies.md 팀 평가 열) |
| **사전 등록 사건** | v0.3 실행 전에 사건·표현·기준을 정한 10개. 사후에 표현을 추가한 v0.2 사건 16개와 구분해 보고 | — |

## 주요 결과 (자세한 표: `experiments/results/summary.md`, `experiments/results/v03/summary.md`)

| 항목 | 결과 |
|---|---|
| 저장 키워드 수 (단어, 기사 수 감쇠, θ=0.5) | 2,854 / 40,265개 → **92.9% 감소** |
| Python 집계 객체 크기 (같은 설정) | 0.66 / 4.24 MB → **84.4% 감소** |
| Top 20 구성원 겹침 / 순서 동일 | **99.91%** (최저 95%) / **89.0%** |
| 두 단어 묶기 추가 시 | 근사 1.03 MB vs 정확 19.46 MB(**94.7% 감소**). 근사 쪽은 단어만일 때의 1.56배, 입력 갱신은 0.61배 속도 |
| 사례 평가 (26개, 사건일~7일 Top 20 진입) | 기사 수 감쇠 16/26 → **날짜 감쇠 23/26**. 사전 등록 10개만 보면 **3/10 → 9/10** |
| 급상승 Top 10 (사례 26개) | **24/26**이 7일 안에 진입, 17개 사건에서 Top 20보다 먼저. 급상승 목록의 48%는 그 시점 Top 20에 없는 키워드 |
| 순위 불확실성 ≈ | Top 20 인접 쌍 37,905개 중 **놓친 역전 0건**. 표시 비율 66.6%(전체 상한) → **2.4%**(키워드별 상한), 메모리 +29.6% |
| 처리 성능 (5회 중앙값) | 입력 갱신 194k 건/s(정확 684k) · Top 20 조회 0.51 ms(정확 11.35 ms) · 엔진 전체 v0.3 기본 20k 건/s |

## 프로젝트 구조

```
TrendPulse/
├─ app.py                     Flask 앱 팩토리 + REST API
├─ trendpulse/
│  ├─ text.py                 제목 토큰화 + 두 단어 구 추출
│  ├─ data.py                 로드·정리(빈 제목/중복 링크)·날짜순 정렬·캐시
│  ├─ decaying.py             감쇠 윈도우 (지연 감쇠, 힙 기반 제거, 일 단위 감쇠, 키워드별 오차 상한)
│  ├─ ranking.py              구 흡수, 순위 불확실성, 급상승 점수
│  ├─ cases.py                사례 평가 사건 26개 (실험과 대시보드 타임라인이 공유)
│  ├─ dgim.py                 DGIM (r 파라미터, midpoint/textbook 추정)
│  ├─ sliding.py              효율적 정확 구간 집계 (DGIM 비교 대상)
│  ├─ engine.py               재생 엔진 (순위·근거 수, 진입 이벤트, 급상승, 순위 스냅샷, 시점 이동, DGIM 추적 정책, 인덱스)
│  ├─ memory.py               deep_sizeof / 프로세스 RSS
│  └─ agent.py                Solar 에이전트 (도구 호출 + 근거 검증 + 오프라인 모드)
├─ web/                       대시보드 (프레임워크 없음 · SVG 차트 직접 그림 · 라이트/다크 · 글꼴만 CDN, 없으면 시스템 글꼴)
├─ experiments/
│  ├─ run_experiments.py      E0~E6 → results/ (summary.md, casestudies.md, figures/)
│  ├─ run_sprint3.py          E7~E11 → results/v03/
│  └─ eval_agent.py           에이전트 평가 → results/agent_eval/ (report.md에 사람 평가 칸)
├─ tests/                     67개 (brute-force 비교, 불확실성 보장, 엔진 정책, 근거 수·순위 스냅샷·시점 이동, API, Solar mock)
├─ docs/                      1차 발표 자료(TrendPulse_1차발표_v0.4.pptx/.pdf, 영어, 생성기 slides_v04/), 영어 대본(1차발표_대본_v0.4.md),
│                             v0.3 발표 자료(slides.html → TrendPulse_발표.pdf, 발표_대본.md), 리뷰 문서, 활동 일지(ACTIVITY_LOG.md)
└─ PROGRESS.md                진행 상황 · 스프린트별 반영 내역
```

### API
| Method | Path | 설명 |
|---|---|---|
| GET | `/api/state` | 시각(감쇠 단위·반감기), 순위(≈ 표시·오차 상한·**근거 수 `evidence`·`thin`**), 급상승(근거 수·현재 순위), 진입 기록, 메모리·정확도 지표, **정확 Top K `baseline_ranking`**, **순위 스냅샷 `race`**(최근 60개, Top 10) |
| POST | `/api/step` `{n}` | 기사 n건 진행 (1~20,000) |
| POST | `/api/reset` `{start_date, decay_unit, half_life_days, phrases, c, threshold, k, min_evidence, dgim_n, dgim_r, burst_ratio, burst_min, ...}` | 설정 검증 후 재시작. 잘못된 값은 400, 상태 불변 |
| POST | `/api/seek` `{date}` | 타임라인 이동. 앞으로 4만 건 이내면 진행(`seek: stepped`), 아니면 그 날짜에서 재시작(`seek: reset`) |
| GET | `/api/timeline` | 월별 기사 수, 사례 사건 26개(날짜·표현·그룹), 데이터 범위 |
| POST | `/api/demo` | 발표 장면 복원 |
| GET | `/api/keyword/<w>` | 화제 요약(활성 감쇠 단위 기준 최근/이전 구간), 점수 추이, DGIM, 함께 등장한 단어, 관련 기사. `w`에 구도 가능(`supreme court`) |
| POST | `/api/track` `{keyword}` | DGIM 추적 고정. 용량 초과 시 409 |
| POST | `/api/ask` `{question, keyword?}` | 에이전트 질문 → 답변, 기준 시점, 인용 목록(검증 결과), 도구 호출 기록, 경고 |

## 구현 규칙

### 전처리 규칙 (`text.py`)
- 제목만 집계하고 기사당 1회만 센다. 소문자, 길이 3 이상, 숫자 포함 토큰 제거, 하이픈 분리(`COVID-19` → `covid`), 소유격 제거.
- 불용어: 일반 영어 + 뉴스 제목 상투어(`photos`, `video`, `watch`, `says` …).
- 약어 유지(대소문자 구분): `AI`, `UK`/`U.K.` → `u.k.`, `EU`, `UN`, `US`/`U.S.` → `u.s.`. 제목 전체가 대문자이면 적용하지 않는다.
- **두 단어 구**(v0.3): 같은 절 안에서 바로 이웃한 두 키워드를 `"a b"`로 함께 센다. 구두점(`:`, `,`, `?`, 따옴표 …)이나 지워진 단어를 건너뛰지 않는다(`Trump: White House` → `white house`만). `new`는 불용어지만 구의 첫 단어는 될 수 있다(`new york`). 제목이 Title Case라 대소문자로는 이름을 찾을 수 없어, 자주 나오는 쌍은 남고 드문 쌍은 감쇠 윈도우가 지우는 방식에 맡긴다.
- **구 흡수**: 구의 점수가 그 안 단어 점수의 0.8배 이상이면 그 단어를 순위에서 숨긴다(`donald` → `donald trump`, `trump`는 유지).

### 데이터 정리 (`data.py`)
- 원본 209,527행 → 빈 제목 6건, 같은 링크 중복 41건(먼저 나온 것 유지) 제거 → **209,480건**.
- 같은 날짜·같은 제목이지만 링크가 다른 408건은 서로 다른 기사일 수 있어 유지(개수만 보고).
- 날짜만 있고 시각이 없어 같은 날짜 안 순서는 원본 파일 역순으로 고정한다(영향은 E5: 하루 끝 Top 20 겹침 99.3%).

### 감쇠 윈도우 (`decaying.py`)
- **지연 감쇠**: `v(w) = score(w)·g`로 저장하고 전역 계수 `g`만 키운다 → 모든 점수 감쇠가 O(1). 기사당 비용은 토큰 수만큼의 갱신, 힙 push/pop, 가끔의 재정규화·힙 정리다.
- **감쇠 단위**: `add(keywords, steps)`의 `steps`만큼 감쇠한다. 기사 수 감쇠는 기사마다 1, 날짜 감쇠는 이전 기사와의 날짜 차(같은 날 0).
- **제거**: `score < θ ⇔ v < θ·g` 이므로 최소 힙 맨 위만 확인해 기사마다 교과서 방식대로 삭제한다. 오래된 힙 항목이 `1.2 × 키워드 수 + 1024`를 넘으면 정리한다.
- **오차 상한**: 전체 상한은 제거로 잃는 점수 < `θ/(1-θ)`. v0.3은 키워드가 (다시) 들어온 시점을 기억해 **키워드별 상한** `θ/(1-θ)·(1-c)^경과`를 계산한다(키워드당 숫자 1개, 객체 크기 +29.6%). 오래 머문 키워드는 사실상 정확하다.
- 순위 동점은 키워드 문자열로 정렬해 결과를 재현 가능하게 한다(구가 그 첫 단어보다 앞에 온다).

### 순위 불확실성 (`ranking.py`)
- 정확 점수는 `[s, s + e)`(e = 키워드별 상한) 안에 있다. 이웃한 i, i+1은 `s_i < s_{i+1} + e_{i+1}`일 때만 정확 계산에서 순서가 바뀔 수 있으므로 그때만 ≈를 표시한다. 마지막 순위는 그 아래 키워드 중 따라잡을 수 있는 모든 키워드(점수가 전체 상한 이내)와 비교한다.
- 보장 범위: **원점수 순위**에 대한 보장이다. 구 흡수로 숨겨지는 단어가 정확 계산과 달라지는 경우는 포함하지 않는다.

### 급상승 (`ranking.py`)
- 같은 감쇠 단위로 반감기가 1/7인 짧은 창을 하나 더 둔다. 꾸준히 비율 p로 나오는 키워드의 점수는 짧은 창 ≈ p/c_s, 긴 창 ≈ p/c_l 이므로 `예상 = 긴 점수 × c_l / c_s`, **초과분 = 짧은 점수 − 예상**으로 순위를 매기고 `배수 = 짧은 점수 / 예상`을 보여 준다.
- 짧은 창 점수 3 미만은 제외한다(한두 번 나온 단어 방지). 긴 창 점수는 최소 1로 본다.

### DGIM 추적 정책 (`engine.py`)
- Top K에 들어온 키워드는 자동 추적하고, 사용자는 키워드를 고정할 수 있다. 용량 `max_tracked`(기본 300)는 자동·사용자 추적에 함께 적용한다.
- 현재 Top K와 고정 키워드는 교체하지 않는다. 가득 차면 Top K를 떠난 지 가장 오래된 자동 추적을 교체한다. 고정은 용량의 절반까지.
- 다시 추적하면 관측이 처음부터 다시 시작되고 "n번째 추적(관측 초기화)"로 표시한다. 추적 시작 이전 기사는 세지 않는다(설계상 결정).
- 추정: midpoint(가장 오래된 버킷의 참값 범위 `[합-크기+1, 합]`의 중앙값).

### Solar 근거 검증 (`agent.py`)
1. 첫 요청은 `tool_choice="required"`로 도구 호출을 강제한다.
2. 키워드 질문이면 `search_related_news` 조회와 1개 이상의 인용이 필요하다. 인용 id는 모두 이번 세션 도구 결과에 있어야 한다.
3. 실패하면 1회 재작성시키고, 그래도 실패하면 검증되지 않은 답변은 버리고 오프라인 요약을 경고와 함께 보여 준다.
4. 도구는 호출할 때만 엔진 잠금을 잡고, 기사는 질문 시점(`as_of`)까지만 조회한다.
5. 질문의 구가 아직 기사에 없으면(예: 사건 직후의 `george floyd`) 어떤 단어로 답했는지 경고로 알린다.
- **검증 범위**: 위 흐름은 mock 테스트와 오프라인 기준선(`eval_agent.py`)으로 확인했다. 실제 Upstage API로는 아직 호출하지 않았다.

## 데이터와 해석의 한계
- 데이터: [News Category Dataset](https://www.kaggle.com/datasets/rmisra/news-category-dataset) (Rishabh Misra, CC BY 4.0), HuffPost 2012-01-28 ~ 2022-09-23.
- 순위는 HuffPost 데이터 안에서 관찰한 화제이며 사회 전체의 관심도를 뜻하지 않는다. 과거 데이터 재생이며 실제 실시간 수집이 아니다.
- 2018년 이후 하루 기사가 약 5건으로 줄어든다. 날짜 감쇠는 화제를 바로 반영하지만, 최근 7일 기사가 2건 이하인 "근거가 얇은" 키워드가 Top 20의 73~78%를 차지한다(기사 수 감쇠는 81~88%).
- 처리 성능은 실행 환경에 따라 달라진다(실행마다 ±10~30%).

## 공유 파일 범위

- 코드, 테스트, 실험 결과(JSON·표·그래프), 발표 PDF·HTML·대본, 진행 보고와 과거 리뷰를 포함한다. v0.3 실험 결과는 `experiments/results/v03/`, 에이전트 평가는 `experiments/results/agent_eval/`에 있다.
- 가상환경(`.venv/`), 원본 데이터(`data/raw/`), 토큰 캐시(`data/processed/`), API 키·로컬 설정은 `.gitignore`로 제외한다. 원본 데이터는 빠른 시작의 다운로드 스크립트로 받고 캐시는 실행 시 생성한다.
- 작업 폴더 상위의 초기 기획안과 대화·설명 스크린샷은 이 저장소에 포함하지 않는다.
- `docs/FEEDBACK_2026-11-08.md`는 v0.1 검토 기록이며, 현재 반영 상태와 남은 작업은 `PROGRESS.md`에, 날짜·시간순 작업 과정(시도·문제·결정)은 `docs/ACTIVITY_LOG.md`에 정리되어 있다.

## 사용한 오픈소스와 디자인 근거 (대시보드)
- 글꼴: [Pretendard](https://github.com/orioncactus/pretendard) (SIL OFL) · [JetBrains Mono](https://www.jetbrains.com/lp/mono/) (SIL OFL) — jsDelivr CDN에서 불러오며, 오프라인이면 시스템 글꼴(맑은 고딕 등)로 대체된다. 그 밖의 외부 의존성은 없다(프레임워크·차트 라이브러리 없음).
- 아이콘: [Lucide](https://lucide.dev) (ISC) — 필요한 24개만 SVG 스프라이트로 인라인.
- 차트 색: 색각 이상(적록) 시뮬레이션과 명도 대비를 검사한 범주 팔레트(보라 `#6250d6` / 주황 `#eb6834` / 청록 `#1baf7a`, 다크 모드는 별도 단계)를 쓰고, 상태색(초록·호박·빨강)은 의미가 있을 때만 라벨·아이콘과 함께 쓴다. 선 2px, 격자는 헤어라인, 10개 계열은 "하나만 강조하고 나머지는 회색" 방식으로 그린다.
- 화면 설계: 시스템 상태 가시성(스트림 시각·재생 상태·타임라인 위치), 기억보다 인식(표기 범례·툴팁·도움말), 사용자 통제(언제든 일시정지·Esc·되돌리기 가능한 설정 적용)의 원칙을 따랐다. 폭 390px(폰)·1180px·1440px에서 가로 넘침과 콘솔 오류가 없는 것을 Edge 헤드리스로 확인했다.
