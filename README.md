# Trend Pulse 1.0 — 키워드 목록 없이 뉴스 흐름에서 화제를 찾는다

빅데이터개론 그룹 프로젝트 · Team **cloudnine** · [GitHub 저장소](https://github.com/legendkimofficial/TrendPulse)

뉴스 기사를 한 건씩 흘려 읽으며 **지수 감쇠 윈도우**(교재 4.7절)로 지금 화제인 키워드·인물·사건을 찾는다.
미리 정한 키워드 목록은 쓰지 않는다. 점수가 θ보다 낮은 항목을 지웠을 때 메모리가 얼마나 줄고 순위가 얼마나 달라지는지 측정했다.
최근 N건 안의 출현 수는 **DGIM**으로 근사했다. 1.0에서는 이 방법을 GDELT 실시간 기사에 적용해
**해외에서 급부상한 사건을 한국 언론이 보도했는지** 추정한다.

![Trend Pulse 1.0 실시간 화면 (고정 스냅샷)](docs/img/live_v1.png)

**웹에서 바로 보기: <https://legendkimofficial.github.io/TrendPulse/>** — 설치 없이 위 화면(고정 스냅샷)을 연다. 서버가 계산할 결과를 미리 파일로 만들어 올린 사본이다.
화면의 날짜(2026-12-01 21:57 KST)는 일부러 고정한 기준점이다. README대로 실행한 화면, 웹 사본, 발표 영상이 같은 결과를 보여 주도록 그 시점의 수집 결과를 저장소에 넣었다.
실시간 수집은 `python app_gkg.py`와 수집기로 15분마다 갱신된다([실시간으로 켜기](#실시간으로-켜기)).
카드, 네 탭, 키워드 상세와 근거 기사를 볼 수 있다. 질문, 알림, 사이트 분석은 아래 3)처럼 로컬에서 실행해야 쓸 수 있다([웹 사본](#웹-사본-github-pages)).

## 세 단계

| 단계 | 데이터 | 찾는 것 | 화면 |
|---|---|---|---|
| ① [HuffPost 재생](docs/HUFFPOST.md) (v0.1~v0.4) | HuffPost 제목 209,527건 (2012~2022) | 화제 키워드 순위, θ 삭제의 오차·메모리, DGIM, 급상승 | `python app.py` |
| ② GDELT GKG 2024 재생 | GKG 영어 기사 61일 8,313,313건 | 인물·기관·장소의 7일 주요·72시간 신규·30일 반짝/꾸준 | `python app_gkg.py --archive-2024` |
| ③ **실시간 GKG (1.0)** | 15분마다 GDELT 영어 기사와 한국어 원문 기사 | 해외 급부상 사건과 한국 보도 여부 | `python app_gkg.py` (`--frozen`) |

## 처음부터 검증하기 (새로 받은 저장소, 네트워크·API 키 불필요)

Python 3.11 이상이 필요하다. 아래 명령은 macOS·Linux 기준이다.
Windows PowerShell에서는 `source` 줄 대신 `python`을 `.\.venv\Scripts\python`으로 바꿔 쓴다.

```bash
python3 -m venv .venv          # Windows: python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

python -m unittest discover -s tests -t .   # 1) 전체 테스트: 516개 중 513개 통과, 3개는 수집 원본이 없어 건너뜀
python scripts/gkg_eval_v3.py rescore       # 2) 실시간 평가 재채점: 마지막 줄 "OK: identical to ..."
python app_gkg.py --frozen                  # 3) 실시간 화면(고정 스냅샷) → http://127.0.0.1:5002
```

3)의 화면에는 저장소에 커밋된 2026-12-01 21:57 KST 수집 결과가 나온다. 전체 사건 66건 중 한국 미보도 추정은 15건이고,
기본 필터(해외 매체 50곳 이상)를 적용하면 6건이다. 서버는 모델과 외부 사이트를 호출하지 않는다. 종료는 `Ctrl+C`다.

HuffPost 화면은 데이터를 받은 뒤 켠다. 데이터는 87 MB이며 로그인이 필요 없다.

```bash
python scripts/download_data.py             # Hugging Face 미러에서 내려받기
python app.py                               # → http://127.0.0.1:5000/?demo=1 (발표 장면: 2016-02-16 scalia)
```

| 명령 | 네트워크 | API 키 | 추가 데이터·시간 |
|---|---|---|---|
| 테스트, `rescore`, `app_gkg.py --frozen`, `--demo` | 필요 없음 | 필요 없음 | 없음 |
| `scripts/download_data.py` → `app.py` | 내려받기 1회 | 선택(질문 도우미) | 87 MB, 첫 실행 캐시 약 10초 |
| `app_gkg.py` (실시간) | GDELT·Google 뉴스 | 선택(LLM 검색어·요약) | 백필 30일 약 44분, 약 1.2 GB ([실시간으로 켜기](#실시간으로-켜기)) |
| `app_gkg.py --archive-2024`, 2024 실험 | GDELT 2024 원본 | 필요 없음 | 61일 원본 내려받기와 재생 수 시간 ([2024년 실험](#2024년-gkg-실험과-재생)) |

API 키가 없으면 질문·요약은 오프라인 요약으로 동작한다. 키는 환경변수로만 읽는다([언어 모델 공통 설정](#언어-모델-공통-설정)).

## 주요 결과

| 단계 | 결과 | 근거 |
|---|---|---|
| ① HuffPost | θ=0.5에서 저장 키워드 **92.9% 감소**, Top 20 구성원 겹침 **99.91%**. 날짜 감쇠로 사례 사건 **23/26**이 7일 안에 Top 20 진입. 순위 불확실성 표시에서 놓친 역전 **0건** | [experiments/results/summary.md](experiments/results/summary.md), [v03](experiments/results/v03/summary.md) |
| ② GKG 2024 | 168시간 창에서 θ=0.5로 키 **62% 감소**(θ=1은 88%). 평가 시점 180개 모두 Top 20 겹침 1.000. 신규 이슈 포착은 정확 계산과 θ=0.5가 6건 모두 같음 | [docs/GKG_SUBMISSION.md](docs/GKG_SUBMISSION.md) |
| ③ 실시간 | 한국 보도 자동 판정 v3(LLM 한국어 검색어 + Google 뉴스 기간 검색)의 재현율 **88.9%**, 특이도 **72.7%**, 정확도 **82.8%**. 사람이 판정한 29건 기준 사후 평가 | [docs/LIVE_RESULTS.md](docs/LIVE_RESULTS.md) |

**한계.** 실시간 평가 표본은 29건으로 작고, v2·v3 판정 규칙은 데이터를 본 뒤 만든 사후 분석이다.
GKG는 인물·장소를 기사 본문에서 뽑는다. 그래서 급부상한 이름이 사건의 주변 인물인 경우가 많고,
같은 사건이 이름별로 여러 카드에 나뉘기도 한다. 1.0에서는 카드 맨 위에 사건 제목을 보여 주고, 같은 사건일 수 있는 카드를 서로 표시한다.
근거가 약한 카드에는 경고를 붙인다([1.0 변경 사항](#10에서-달라진-점)).
한국 보도 판정에 쓴 Google 뉴스 자동 조회는 평가 기간(2026-10-31~12-01)의 기록이다. robots.txt·약관 문제로 지금은 기본값을 껐다([실시간으로 켜기](#실시간으로-켜기)). HuffPost는 단일 매체의 과거 기사이며,
2018년 이후에는 기사가 적어 근거가 얇다.

## 1.0에서 달라진 점

- **사건 카드:** 카드 맨 위에 사건 제목을 보여 준다. LLM 요약이 있으면 그 제목을 쓰고, 없으면 가장 많은 매체가 실은 기사 제목을 쓴다.
  개체 이름은 그 아래에 둔다. 고정 스냅샷 66장 중 64장에 사건 제목이 붙는다.
- **같은 사건 연결:** 같은 사건일 수 있는 카드를 서로 표시한다. 기준은 이름이 포함 관계이거나 근거 기사를 공유하고, 급부상 시각이 72시간 이내인 경우다.
  예를 들어 `kilmar abrego garcia` 카드는 미보도 추정이지만, 같은 사건의 `abrego garcia` 카드는 보도 추정이다. 이 엇갈림이 화면에 보인다.
- **근거 경고:** 근거 기사가 한 사이트에서만 나왔고 제목이 모두 다르며 어느 제목에도 이름이 없으면 경고를 붙인다.
  이런 카드는 LLM 제목을 머리에 올리지 않는다.
- 위 세 가지는 화면 표시용이다(`trendpulse/gkg_card_view.py`). 카드 수와 한국 보도 판정, `rules/`의 규칙, 커밋된 스냅샷 파일은 바꾸지 않았다.
- 고정 스냅샷 화면의 시계는 현재 시각 대신 스냅샷 생성 시각을 보여 준다. 알림 입력창 예시는 각 화면의 예문을 쓴다.
- 실시간 화면의 버전 표기를 `v1.0`으로 바꿨다. HuffPost 화면(`v0.4`)과 2024 재생 화면(`v0.4-gkg`)은 당시 단계의 표기를 유지한다.

## 문서 지도

| 문서 | 내용 |
|---|---|
| [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) | 실시간 수집기·엔진·카드·한국 보도 판정의 작동 방식, 평가 재현 |
| [docs/LIVE_RESULTS.md](docs/LIVE_RESULTS.md) | 실시간 평가(v1~v3) 결과와 한계 |
| [docs/GKG_SUBMISSION.md](docs/GKG_SUBMISSION.md) | 2024년 GKG 61일 재생 실험(E1~E5) |
| [docs/HUFFPOST.md](docs/HUFFPOST.md) | HuffPost 재생 단계: 화면 사용법, 실험 재현, API, 구현 규칙, 한계 |
| [experiments/results/summary.md](experiments/results/summary.md) | HuffPost 실험(E0~E11) |
| [docs/프로젝트_이해_가이드.md](docs/프로젝트_이해_가이드.md) | 두 엔진의 차이와 개념 설명 |
| [docs/TrendPulse_최종발표_1.0.pptx](docs/TrendPulse_최종발표_1.0.pptx), [docs/최종발표_대본_1.0.md](docs/최종발표_대본_1.0.md) | 최종 발표 자료 13장(발표자 노트 포함)과 소개 영상 대본. 생성기는 `docs/slides_v10/` |
| [PROGRESS.md](PROGRESS.md), [docs/ACTIVITY_LOG.md](docs/ACTIVITY_LOG.md) | 진행 기록, 검증 기록, 날짜별 작업 과정 |

과학 분야로 범위를 좁힌 별도 실험(EurekAlert! 보도자료)은 [`science-scope` 브랜치](https://github.com/legendkimofficial/TrendPulse/tree/science-scope)에 있다.
GDELT 제목 목록(GAL) 분석은 [`project-verification` 브랜치](https://github.com/legendkimofficial/TrendPulse/tree/project-verification)에 있다.
두 브랜치는 `main`에 합치지 않았다.

---

# 상세 설명

## 실시간 GKG — 해외 급부상 사건과 한국 보도

GDELT 영어 기사 흐름을 15분마다 읽어 감쇠 창으로 해외에서 갑자기 뜬 사건을 찾는다. 그 사건을 한국 언론이 보도했는지는
모델이 만든 한국어 검색어나 Wikidata 한국어 표기로 Google 뉴스 한국판을 기간 검색해 추정한다.

### 실행 모드 선택

| 목적 | 실행 명령 | 필요한 데이터와 기능 |
|---|---|---|
| 설치 후 바로 확인 | `python app_gkg.py --frozen` | 저장소의 실제 수집 결과. 오프라인 질문·알림 조건 해석 |
| 실시간 현황 보기 | `python app_gkg.py` | 별도 수집기가 갱신하는 `data/gdelt_live/`. 사건 카드·개체 알림·사이트 분석 |
| 예시 화면 확인 | `python app_gkg.py --demo` | 가상 데이터. 새 수집 결과는 반영되지 않으며 모델·사이트 호출은 가능 |
| 2024년 GKG 실험 재생 | `python app_gkg.py --archive-2024` | 별도로 받은 61일치 기사. 6시간 단위 재생·θ 비교·질문. 알림·사이트 분석은 제외 |
| HuffPost 제목 분석 | `python app.py` | `python scripts/download_data.py`로 받은 과거 기사. 순위 비교·DGIM·알림 미리보기·사이트 분석 |

기본 주소는 GKG가 [포트 5002](http://127.0.0.1:5002), HuffPost가 [포트 5000](http://127.0.0.1:5000)이다.
[프로젝트 이해 가이드](docs/프로젝트_이해_가이드.md)에서 두 엔진의 차이를, [진행 상황](PROGRESS.md)에서 통합 이력과 검증 결과를 볼 수 있다.

[11~13주차 제출 보고서와 후속 진행 상황](PROGRESS.md#주간-보고서와-후속-진행-상황)에는 별도 `project-verification` 브랜치의 GDELT GAL 제목 분석 결과도 정리했다. 현재 실시간 화면은 GKG의 인물·기관·장소를 분석한다.

### 2026-12-07 통합 기능

실시간 화면 아래에서 **키워드 알림**과 **사이트 키워드 분석**을 사용할 수 있다.
질문·카드 요약·한국어 검색어·알림 조건 해석·사이트 분석에 쓰는 모델은 [공통 설정](#언어-모델-공통-설정)을 따른다.

- **GKG 알림**: 7일 주요 이슈 Top 20 진입, 신규 이슈의 급상승 배수, 최근 최대 7일의 시간별 언급 수를 검사한다.
  화면이 열려 있는 동안 새 스냅샷을 확인한다. 스냅샷에 보관된 개체만 감시할 수 있고, 이름을 그대로 따옴표로 감싸면
  세 단어 이상인 개체명도 사용할 수 있다. 날짜 조건은 KST 기준이며 시간 단위는 일로 올림한다.
  원본 스트림 재생이 없는 GKG에서는 30일 미리보기를 제공하지 않는다. 규칙·받은 알림은 서버 재시작 시 초기화된다.
- **고정 스냅샷**: 질문과 알림 조건 해석은 오프라인으로 실행한다. 외부 사이트 분석도 비활성화해 API 키가 있어도
  서버는 모델과 외부 사이트를 호출하지 않는다. 고정된 데이터에서는 새 알림이 발생하지 않는다.
  브라우저는 글꼴 CDN에 접속을 시도할 수 있고, 오프라인에서는 시스템 글꼴을 쓴다.

### 바로 켜기 (고정 스냅샷, 네트워크·키 불필요)

macOS·Linux에서는 Python 3.11 이상으로 가상환경을 만든다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app_gkg.py --frozen      # → http://127.0.0.1:5002
```

Windows PowerShell에서는 가상환경의 Python을 직접 호출하면 실행 정책으로 `activate`가 막혀도 사용할 수 있다. 이후 예시의 `python`도 같은 경로로 바꿔 실행한다.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python app_gkg.py --frozen
```

저장소에 커밋된 `data/frozen/`의 결과 파일을 그대로 보여 준다. 상단에 "고정 스냅샷 (생성 시각) · 실시간 아님" 배너가 붙는다.
실시간 수집 결과는 실행할 때마다 달라지고 수집 원본과 API 키가 필요하다. 그래서 검증하는 사람이 같은 화면을 볼 수 있도록 한 시점의 결과를 고정했다.
현재 포함된 파일의 생성 시각은 **2026-12-01 21:57 KST**다. 전체 카드 66건 중 미보도 추정은 15건이다.
기본 필터(해외 매체 50곳 이상)를 적용하면 6건이 보인다.

### 웹 사본 (GitHub Pages)

<https://legendkimofficial.github.io/TrendPulse/> 는 같은 고정 스냅샷 화면을 서버 없이 보여 준다. `scripts/build_static_site.py`가 앱을 프로세스 안에서 실행해,
화면이 읽는 응답을 `build/site/data/`에 JSON 파일로 저장한다. 대상은 카드 필터 4가지, 탭 2개×종류 4가지, 목록 키 118개와 함께 나온 키를 합친 147개의 상세다.
`index.html`은 같은 템플릿에서 상대 경로로 만든다. `<body data-static="1">`이면 `gkg_live.js`가 API 대신 이 파일을 읽는다.
질문, 알림, 사이트 분석은 서버가 계산해야 하므로 웹 사본에서는 뺐다. `build/site/site.json`에 입력 세 파일의 SHA-256을 적는다.

```bash
python scripts/build_static_site.py      # → build/site/ (약 3 MB, 몇 초)
python -m http.server -d build/site 8000 # 로컬에서 확인 → http://127.0.0.1:8000
```

게시는 `build/site/`의 내용을 `gh-pages` 브랜치 최상위에 커밋해 올리는 것이다. 저장소의 Pages 설정은 이 브랜치의 `/`를 가리킨다.

### 실시간으로 켜기

화면 서버와 수집기는 따로 실행한다. 서버만 켜면 마지막 결과를 표시하며, 결과가 없으면 수집을 기다린다.
백필 마지막 단계와 예약 갱신도 환경에 설정된 모델을 호출할 수 있다.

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
- **LLM 키는 선택**이다. 공통 설정(`LLM_*` 세 변수, `ZAI_API_KEY`, `ANTHROPIC_API_KEY`, `UPSTAGE_API_KEY`)은 환경변수로만 읽는다.
  키가 없으면 검색어는 Wikidata 한국어 표기로, 카드 요약은 오프라인 요약으로 대신한다.
  갱신 명령에 `--no-llm`을 붙여도 GDELT 수집과 Wikidata 조회는 가능하다.
- **Google 뉴스 재확인은 기본으로 꺼져 있다.** 평가 기간(2026-10-31~12-01)에는 Google 뉴스 RSS를 자동 조회했다. 이후 robots.txt·약관상 자동 접근이 금지됨을 확인해 기본값을 껐고(`--recheck-max 0`), 저장된 결과는 그 기간의 기록으로만 쓴다.
  `--recheck-max`를 0보다 크게 주면 경고를 출력하고 조회한다.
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
| `trendpulse/gkg_alerts.py` | GKG 스냅샷을 공통 알림 규칙에 연결 |
| `trendpulse/llm.py`, `trendpulse/features/` | 모델 선택·호출, 알림과 사이트 키워드 분석 |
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
- **다른 OpenAI 호환 서비스**는 `LLM_API_KEY`·`LLM_BASE_URL`·`LLM_MODEL` 세 개를 모두 설정하면 쓸 수 있다.
  기존 채점에는 Solar를 썼다. 각 공급자의 기본 모델과 설정 방법은 [언어 모델 공통 설정](#언어-모델-공통-설정)을 참고한다.
- **Google 뉴스 RSS는 비공식 경로**라 같은 검색도 시점마다 결과가 다를 수 있다. 한 번에 최대 100건까지만 보인다.
  저장된 검색 결과로 채점을 재현하는 방법은 HOW_IT_WORKS.md 7절에 있다: `python scripts/gkg_eval_v3.py rescore`.
- **15분 예약 실행은 Windows 작업 스케줄러 전용**이다. Mac·Linux에서는 `python scripts/gkg_live_update.py`를 직접 실행하거나
  cron에 등록한다(예: `*/15 * * * * cd <저장소> && .venv/bin/python scripts/gkg_live_update.py`). cron 방식은 검증하지 않았다 [미확인].
  겹쳐 실행되면 잠금 파일 때문에 나중 실행이 종료 코드 3으로 끝난다.
  OS 잠금용 `live_update.lock.guard` 파일은 정상 종료 후에도 남는다. 파일의 존재 자체는 실행 중이라는 뜻이 아니다.
  살아 있는 수집기의 잠금은 30분이 지나도 탈취하지 않는다. 소유 PID가 없는 이전 잠금 메타데이터에만 시간 만료를 적용한다.

---

## 2024년 GKG 실험과 재생

키워드 목록 없이 **GDELT GKG 2.1 영어 기사 흐름**(2024-09-15 ~ 2024-11-14, 61일간 8,313,313건)에서
인물·기관·장소 키로 **7일 주요 이슈 / 72시간 신규 이슈 / 30일 반짝·꾸준**을 시간 감쇠 윈도우(반감기
72·168·720시간)로 찾고, 낮은 점수 삭제(θ)의 영향을 측정한다. 이 화면의 API는 `/api/gkg/` 아래에 있다. `--start`·`--end`·`--theta`·`--rebuild`는 `--archive-2024`와 함께 쓴다.

| 단계 | 명령 | 결과 |
|---|---|---|
| 내려받기 | `python scripts/gdelt_download.py --start 2024-09-15 --end 2024-11-14` | `data/gdelt/slim/` (원본, 읽기 전용) |
| 입력 점검 | `python scripts/gkg_build.py --start 2024-10-01 --end 2024-10-01` | `experiments/results/gkg/input_manifest.json` |
| 엔진 재생 | `python scripts/gkg_run.py --start 2024-10-01 --end 2024-10-01` | `experiments/results/gkg/engine_*.json` |
| 대시보드 | `python app_gkg.py --archive-2024` → http://127.0.0.1:5002 | 캐시가 없거나 입력이 바뀌면 전체 재생 → `data/gdelt/processed/gkg_cache.sqlite` |
| 캐시 기록 | `python scripts/gkg_app_cache.py --start … --end …` | `experiments/results/gkg/app_cache_*.json` |
| 테스트 | `python -m unittest discover -s tests -t .` | [저장소 전체 검증 결과](PROGRESS.md) |

- 코드: `trendpulse/gkg.py`(스트림·키), `gkg_engine.py`(감쇠 창·판별), `gkg_evidence.py`(근거 sqlite),
  `gkg_cache.py`(대시보드 캐시), `gkg_agent.py`(질문 답변), `app_gkg.py`, `web/templates/gkg.html`,
  `web/static/gkg.js`, `web/static/gkg.css`(v0.4 `style.css` 위에 추가).
- 대시보드(gkg-0.4): HuffPost v0.4 화면과 같은 레이아웃·카드·색·아이콘. 6시간 스냅샷 재생(재생/일시정지/한 칸/속도/처음으로),
  사건 프리셋(`experiments/gkg_events.json`)·날짜 선택·사건 장면, 일별 기사 수 타임라인(빠진 슬롯·사건 표시, 클릭 이동),
  KPI 5개, 탭 3개 × 키 종류 필터, 보기 3종(순위표 / 순위 흐름 / 선택 키 보도율 비교)과 CSV, 급상승(72시간 신규 상위),
  신규 Top 10 진입 기록, 메모리 절약의 대가(실험 E1 결과), 나라 언급, 상세 드로어(키 검색·보도율 추이·근거 기사·
  함께 등장한 키·DGIM), 설정(Top K·근거 얇음 기준·θ 캐시 선택), 도움말, 테마, 링크 공유, v0.4 단축키,
  에이전트 질문([공통 모델 설정](#언어-모델-공통-설정), 키가 없으면 오프라인 요약). θ 변형은
  `python scripts/gkg_app_cache.py --start … --end … --theta 0.5`로 캐시를 만들면 설정에서 고를 수 있다.
  기능 대응표: `experiments/results/gkg/summary.md`의 "대시보드 v0.4 기능 대응".
- 재현 명령·데이터·결과·한계: [docs/GKG_SUBMISSION.md](docs/GKG_SUBMISSION.md),
  수치와 설계 변경 기록: [experiments/results/gkg/summary.md](experiments/results/gkg/summary.md).

## HuffPost 뉴스 제목 재생 (① 이전 단계)

프로젝트의 첫 단계다. HuffPost 제목 209,527건(2012~2022)을 재생하며 감쇠 윈도우의 θ 삭제가 순위·메모리에 주는 영향, DGIM, 급상승을 측정했다.
실행 방법은 [처음부터 검증하기](#처음부터-검증하기-새로-받은-저장소-네트워크api-키-불필요)에 있다. 화면 사용법, 실험 재현 명령(E0~E11), API, 구현 규칙, 결과와 한계는
**[docs/HUFFPOST.md](docs/HUFFPOST.md)** 에 모았다.

## 언어 모델 공통 설정

두 대시보드와 실시간 수집기는 [llm.py](trendpulse/llm.py)에서 아래 순서로 공급자를 고른다.
서버와 수집기는 각각 실행한 환경의 변수를 읽는다. `.env` 파일을 자동으로 불러오지 않는다.

| 순서 | 환경 변수 | 공급자 | 기본값 |
|---|---|---|---|
| 1 | `LLM_API_KEY` + `LLM_BASE_URL` + `LLM_MODEL` (셋 다) | 아무 OpenAI 호환 API | — |
| 2 | `ZAI_API_KEY` (+ `ZAI_BASE_URL`, `ZAI_MODEL`) | Z.ai GLM | `https://api.z.ai/api/paas/v4`, `glm-4.7-flash` |
| 3 | `ANTHROPIC_API_KEY` (+ `ANTHROPIC_MODEL`, `ANTHROPIC_EFFORT`, `ANTHROPIC_BASE_URL`) | Claude (아래 "Claude 연동") | `claude-opus-5-5` |
| 4 | `UPSTAGE_API_KEY` (+ `UPSTAGE_BASE_URL`, `UPSTAGE_MODEL`) | Upstage Solar | `https://api.upstage.ai/v1`, `solar-pro2` |

`LLM_PROVIDER=llm|zai|claude|solar`로 하나를 직접 고를 수 있다. 직접 고른 공급자 설정이 빠지면 오프라인으로 동작한다.
OpenAI 호환 API에서 도구 호출 강제를 지원하지 않으면 `LLM_TOOL_CHOICE_REQUIRED=0`으로 지정한다.
`LLM_JSON_MODE=1`은 JSON 응답 형식 요청을 활성화한다. 공급자 정보는 HuffPost의 `/api/info`, GKG 재생의 `/api/gkg/info`,
실시간의 `/api/live/tab` 응답에서 `llm`으로 확인한다. API 키는 포함되지 않는다.
`python scripts/check_llm.py`는 실제 모델을 호출하므로 비용이 발생할 수 있다.

### GLM 연동 (Z.ai)

**Windows에 키 저장하기** (PowerShell)

```powershell
# 방법 1 · 이번 창에서만 (창을 닫으면 사라짐)
$env:ZAI_API_KEY = "여기에_키"

# 방법 2 · 계속 쓰기 (사용자 환경 변수). 키가 화면·명령 기록에 남지 않게 입력받는다
$k = Read-Host "ZAI API key" -MaskInput        # Windows PowerShell 5.1이면 방법 3
[Environment]::SetEnvironmentVariable("ZAI_API_KEY", $k, "User"); Remove-Variable k
# → 새로 연 터미널·VS Code부터 적용된다 (이미 열린 창은 다시 열기)

# 방법 3 · 화면에서: Win+R → rundll32 sysdm.cpl,EditEnvironmentVariables → 사용자 변수 → 새로 만들기

# 확인 / 삭제
python scripts/check_llm.py
[Environment]::SetEnvironmentVariable("ZAI_API_KEY", $null, "User")
```

- `setx ZAI_API_KEY 키`나 `$env:...="키"`처럼 키를 명령에 직접 쓰면 PowerShell 기록(`(Get-PSReadLineOption).HistorySavePath`)에 평문으로 남는다. 계속 쓸 키는 방법 2·3으로 넣는다.
- 키를 코드·커밋·스크린샷·채팅에 넣지 않는다. `.env`는 `.gitignore`에 있지만 이 앱은 `.env`를 읽지 않으므로 환경 변수를 쓴다. 노출되면 Z.ai 콘솔에서 키를 지우고 새로 만든다.
- Coding Plan 구독 키는 일반 API 주소가 아니라 `ZAI_BASE_URL=https://api.z.ai/api/coding/paas/v4`를 쓴다(Z.ai 문서상 코딩 도구용이라 일반 호출이 막힐 수 있다).

**GLM과 Solar의 차이 (2026-11-25 Z.ai 문서 기준)**
- GLM은 `tool_choice`로 `"auto"`만 받는다. 그래서 GLM일 때는 앱이 첫 도구(키워드 통계 + 관련 기사, 또는 Top 10)를 먼저 호출해 결과를 도구 메시지로 넘긴다. 도구 호출 기록에 "(앱이 먼저 호출)"로 표시된다. 근거 검증 규칙은 Solar와 같다.
- 응답의 도구 인자(`arguments`)가 문자열 또는 객체로 올 수 있어 둘 다 받는다.
- `glm-5.3`은 항상 추론하며 기본 `reasoning_effort`가 `max`라 느리다. 앱은 `low`를 보낸다(`ZAI_REASONING_EFFORT`로 변경).
- [미확인] 기본 모델 `glm-4.7-flash`는 요금표에 무료로 나오지만 API 스키마의 모델 목록에는 없다. `check_llm.py`가 모델 오류를 내면 `$env:ZAI_MODEL = "glm-4.6"`(유료) 등으로 바꾼다.

### Claude 연동 (선택, 유료)

`ANTHROPIC_API_KEY`가 있으면 Claude를 쓴다. 공식 `anthropic` SDK(`requirements.txt`에 포함)로 Messages API를 부른다. GLM 키도 있으면 GLM이 먼저이므로 `LLM_PROVIDER=claude`로 고른다.

| 환경 변수 | 기본값 | 뜻 |
|---|---|---|
| `ANTHROPIC_MODEL` | `claude-opus-5-5` | 더 싼 모델: `claude-sonnet-5-5`, `claude-haiku-5-5` |
| `ANTHROPIC_EFFORT` | 앱이 정함 (JSON 해석 `low`, 에이전트 `medium`) | `low`·`medium`·`high`·`xhigh`·`max`. 정하면 모든 호출에 적용 |

**키 저장**

```bash
# macOS: 키체인에 저장 (입력이 화면·명령 기록에 남지 않는다)
security add-generic-password -a "$USER" -s anthropic-api-key -U -w
# 쓸 때
LLM_PROVIDER=claude ANTHROPIC_API_KEY="$(security find-generic-password -s anthropic-api-key -w)" python scripts/check_llm.py
```

```powershell
# Windows: 사용자 환경 변수 (새로 연 터미널부터 적용)
$k = Read-Host "Anthropic API key" -MaskInput; [Environment]::SetEnvironmentVariable("ANTHROPIC_API_KEY", $k, "User"); Remove-Variable k
```

**GLM과 다른 점** (Claude API 참고 문서와 anthropic SDK 2.16 기준, 2026-12-02)
- Claude Opus 5.5·Sonnet 5.5는 도구 호출 강제(`tool_choice` any/tool)를 400으로 거절한다. 그래서 GLM처럼 앱이 첫 도구를 먼저 호출한다. 다만 결과를 가짜 도구 대화가 아니라 **질문 안의 데이터**로 넘긴다. 사고 블록이 붙는 모델은 assistant 턴을 모델이 만든 그대로 돌려줘야 하기 때문이다(대화는 덧붙이기만 한다).
- 사고 기능은 끌 수 없고 `effort`로 깊이를 정한다. `temperature`는 보내지 않는다(400).
- 거절 대비: `claude-opus-5-5`·`claude-sonnet-5-5` 요청은 서버 쪽 대체 모델(베타 `server-side-fallback-2026-07-01`, `fallbacks="default"`)을 켜 둔다. 모델이 거절하면 같은 호출 안에서 대체 모델이 답한다. 끄려면 `llm.FALLBACK_MODELS`에서 모델을 뺀다. 대체 모델까지 거절하면 에이전트는 오프라인 요약, 알림은 간단한 해석기로 넘어간다.
- 요금(100만 토큰당, 2026-11 표): Opus 5.5 입력 $4 / 출력 $20, Sonnet 5.5 $2 / $10, Haiku 5.5 $0.10 / $0.50. 사고 토큰도 출력으로 센다. 실제 요금은 공식 요금표를 확인한다.
- [미확인] 진짜 키로는 아직 돌려 보지 않았다. 틀린 키로 실제 API에 보내 401과 도움말이 나오는 것까지 확인했다(인증이 먼저라 요청 본문 검증은 진짜 키로 해야 한다).

## 사이트 키워드 (대시보드 맨 아래)

뉴스 사이트나 RSS·Atom 주소를 넣으면 지금 올라와 있는 제목을 받아 화제 키워드를 보여 준다. HuffPost와 GKG 실시간·데모 화면에서 원래 스트림과 독립적으로 계산한다(기능 모듈 `trendpulse/features/site_keywords/`, `POST /api/site {url, llm, k}`).

1. 피드 주소면 바로 읽고, 웹 페이지면 `<link rel="alternate">`가 가리키는 피드를 먼저 찾는다. 피드가 없으면 h1~h3 제목과 4단어 이상인 링크 문구를 쓴다(메뉴·푸터·스크립트는 뺀다).
2. **통계 키워드**: 스트림과 같은 토크나이저와 두 단어 구로 제목당 1회씩 센다. 제목 절반 이상에 날짜가 있으면 최근 제목에 가중치를 준다(반감기 3일, 감쇠 윈도우와 같은 생각). 구가 대부분을 덮는 단어는 숨긴다.
3. **언어 모델 키워드**(선택, 키가 있을 때): 제목 최대 120개를 번호와 함께 보내 JSON으로 받는다. 제목에 없는 키워드는 버리고, 건수는 앱이 다시 센다. 영문은 단어 경계를 확인해 `said`에서 `AI`를 세지 않으며, 한글은 공백을 제거해 비교한다. 한국어 사이트는 통계 토크나이저가 영어 전용이라 이 모드를 써야 한다.

안전 규칙: `http(s)`만 받고, 내부망·로컬 주소(127.0.0.1, 10.x, 169.254.x, IPv4를 품은 IPv6 표기 등)는 리디렉션 중에도 막는다. 호스트를 한 번만 조회해 **검사한 IP로 접속**하므로 확인과 접속 사이에 DNS가 바뀌는 공격(rebinding)도 막힌다. 2 MB·**가져오기 한 번당 10초**(DNS 조회·헤더·본문 수신 포함)·리디렉션 3번까지, `robots.txt`를 지키며, 엔티티를 선언한 XML은 실제 XML 파서로 확인해 읽지 않는다(UTF-16·긴 주석 뒤에 숨긴 선언 포함).

**거의 같은 제목 묶기**: 같은 기사를 조금 고쳐 다시 올린 제목(문자 5-gram Jaccard 0.7 이상)은 한 번만 센다(`trendpulse/minhash.py`, MinHash 64개·LSH 16밴드×4행 후보 → 정확한 Jaccard로 확인). 단어 하나 추가는 0.76, 같은 사건을 다르게 쓴 별개 기사는 0.63이라 후자는 따로 센다.

## 키워드 알림 (자연어, 대시보드 "키워드 알림" 카드)

조건을 문장으로 쓰면 규칙으로 바꿔 보여 주고, **알림 켜기**를 눌러야 감시를 시작한다.
[알림 모듈](trendpulse/features/alerts/)은 규칙을 최대 20개, 받은 알림을 규칙당 최근 200건까지 메모리에 보관한다.
서버를 다시 시작하면 초기화된다. 규칙을 잠시 멈추면 순위·급상승·언급 수의 조건 변화는 계속 기록하되 알림은 보내지 않는다.
재개해도 멈춘 동안 발생한 알림이 뒤늦게 쏟아지지 않는다.

### GKG 알림

[실시간 동작 방식](docs/HOW_IT_WORKS.md)에서 수집·스냅샷 갱신 주기와 API를 확인할 수 있다.
예를 들어 `'new york, united states'가 최근 3일 동안 5건 이상 나오면`처럼 화면의 개체명을 따옴표로 감싼다.
스냅샷이 아직 없으면 규칙을 등록할 수 없다. `--frozen`에서는 조건을 해석하고 확인해 볼 수 있다.

### HuffPost 알림

재생 스트림에 대한 Top N 진입·급상승·언급 수 규칙과 켜기 전 30일 미리보기는 [docs/HUFFPOST.md](docs/HUFFPOST.md#huffpost-알림)에 있다.

### 알림 API

| 요청 | 동작 |
|---|---|
| `GET /api/alerts/info` | 해석기, 순위 상한, 예문, 미리보기·감시 가능 여부 |
| `POST /api/alerts/parse` | `{text}` 조건 해석만 수행. 최대 500자, `llm: false`면 오프라인 |
| `POST /api/alerts/backtest` | `{rule, days}` 미리보기. HuffPost 1~90일(기본 30일), GKG 실시간 화면은 501 |
| `POST /api/alerts/rules` | `{rule}` 규칙 등록 |
| `POST /api/alerts/rules/<id>/pause` | `{paused}` 일시정지 또는 재개 |
| `DELETE /api/alerts/rules/<id>` | 규칙 삭제 |
| `GET /api/alerts?since=<id>` | 규칙 목록과 해당 번호 이후의 알림 |

## 기능 모듈 붙이기 (`trendpulse/features/`)

[app.py](app.py)와 [app_gkg.py](app_gkg.py)의 `create_live_app`이 공통 모듈을 등록한다.
아래는 HuffPost 예시다. GKG에서는 `TrendEngineSource` 대신 [GkgAlertSource](trendpulse/gkg_alerts.py)를 쓴다.
고정 모드에서는 `alerts.install(..., allow_llm=False)`와 `site_keywords.install(..., allow_network=False)`를 적용한다.

```
trendpulse/features/
├─ __init__.py              자산 등록 + 템플릿 함수 tp_feature_styles() / tp_feature_scripts()
├─ alerts/
│  ├─ core.py               규칙 해석·검증·평가 (Flask 없음)
│  ├─ source.py             엔진 어댑터 규약 AlertSource + HuffPost용 TrendEngineSource
│  ├─ __init__.py           install(): Blueprint(API + 정적 파일)
│  └─ static/alerts.js, alerts.css   카드를 스스로 그린다
└─ site_keywords/           같은 구조 (엔진 필요 없음)
```

붙이는 법:

```python
# 1) 앱 팩토리에서, 엔진을 만든 뒤
from trendpulse.features import alerts, site_keywords
alerts.install(app, alerts.TrendEngineSource(engine), lock)   # lock = 엔진을 진행할 때 잡는 락
site_keywords.install(app)
```

```html
<!-- 2) 템플릿: <head>의 style.css 다음 -->
{{ tp_feature_styles() }}
<!-- 3) 카드를 놓을 자리 (JS가 이 div를 카드로 바꾼다) -->
<div data-tp-feature="alerts"></div>
<div data-tp-feature="site"></div>
<!-- 4) </body> 앞, 페이지 자체 스크립트 다음 -->
{{ tp_feature_scripts() }}
```

- 같은 앱에 두 번째 엔진을 붙일 때는 `install(..., api="/api/gal/alerts", name="tp_gal_alerts")`처럼 주소와 이름을 바꾼다. 스크립트가 `data-api`로 주소를 받는다.
- 페이지에 전역 함수 `toast(html, onClick)`·`select(keyword)`가 있으면 알림이 그것을 쓴다(대시보드의 `app.js`에 있다). 없으면 카드 안에만 표시하고, 새 알림마다 `document`에 `tp:alert` 이벤트를 보낸다.
- CSS는 `style.css`의 색 변수와 `.card`·`.btn`·`.badge`를 쓴다. GKG 실시간 화면(`gkg_live.html`)도 같은 `style.css`를 쓴다.

**다른 엔진에 알림 붙이기**: `core.py`는 엔진을 직접 보지 않고 아래 10개만 쓴다. 엔진마다 이것을 갖춘 어댑터 클래스 하나를 만들면 된다. `TrendEngineSource`가 예시이고, 테스트의 `FakeSource`(`tests/test_features.py`)가 최소 구현이다.

| 멤버 | 내용 |
|---|---|
| `top_max` | 규칙이 볼 수 있는 가장 큰 Top N |
| `reentry_gap` | 밖에 이만큼 스냅샷 있어야 재진입 알림 |
| `subscribe(fn)` | 순위 스냅샷마다 `fn(top, live)` 호출. `top`=[(키워드, 점수)], `live`=False면 재시작 |
| `clock()` | (위치, "YYYY-MM-DD") |
| `current_top()` | 마지막 스냅샷 순위 |
| `bursts()` | `keyword`·`lift`·`evidence`·`excess` 행 목록 |
| `mentions(w, days)` | 최근 `days`일(오늘 포함) 제목 수 |
| `evidence(w)` | 순위의 최근 구간 제목 수(근거 열) |
| `related(w, limit)` | `id`·`headline`·`link` 최신 기사 |
| `vocab()` | 나올 수 있는 키워드 집합(오타 경고용), 없으면 `None` |

`TrendEngine`에는 이를 위한 확장 지점 하나만 있다: `engine.snapshot_listeners`(스냅샷마다 부르는 함수 목록). 다른 엔진은 스냅샷을 만드는 곳에서 `subscribe`로 받은 함수를 부르면 된다.

## 프로젝트 구조

최상위의 실행 파일은 프로젝트 단계별 진입점이다. **처음 볼 때는 `app_gkg.py --frozen` 하나만 켜면 된다.**

| 최상위 파일 | 역할 | 직접 실행 |
|---|---|---|
| `app_gkg.py` | **메인 (1.0).** ③ 실시간 GKG 화면. 옵션으로 고정 스냅샷(`--frozen`), 데모(`--demo`), ② 2024년 재생(`--archive-2024`)을 연다 | 예 |
| `app.py` | ① HuffPost 재생 화면 (v0.4). 방법을 처음 검증한 단계 | 예 (데이터 받은 뒤) |
| `run_live_update.bat`, `run_live_update_hidden.vbs` | Windows 작업 스케줄러가 15분마다 `scripts/gkg_live_update.py`를 창 없이 실행하는 데 쓰는 보조 파일. 예약 작업이 이 경로를 가리키므로 최상위에 둔다 | 아니요 (`scripts/register_live_task.ps1`이 등록) |
| `requirements.txt` | 의존 패키지(flask, matplotlib, anthropic) | — |
| `CLAUDE.md` | 개발 규칙(데이터 규모, 입력 계약, 수정 금지 범위, 검증 절차) | — |
| `README.md`, `PROGRESS.md` | 개요·실행 방법, 진행·검증 기록 | — |

```
TrendPulse/
├─ app_gkg.py                 메인(1.0): GKG 실시간·고정·데모 및 2024년 재생 서버
├─ app.py                     ① HuffPost 재생 서버와 API
├─ run_live_update.bat/.vbs   Windows 15분 예약 수집용 보조 파일 (직접 실행하지 않음)
├─ data/frozen/               고정 결과 세 파일과 생성 정보·파일 해시
├─ build/site/                웹 사본 (scripts/build_static_site.py가 만듦, 커밋하지 않고 gh-pages 브랜치에 게시)
├─ scripts/                   수집·백필·갱신·평가·스냅샷 복사·웹 사본 생성·모델 점검
├─ rules/                     GKG 실시간 평가 사전 등록 규칙과 사후 변경 기록
├─ trendpulse/
│  ├─ gkg*.py                 GKG 스트림·엔진·근거·캐시·카드·질문·알림·평가
│  ├─ text.py                 제목 토큰화 + 두 단어 구 추출
│  ├─ data.py                 로드·정리(빈 제목/중복 링크)·날짜순 정렬·캐시
│  ├─ decaying.py             감쇠 윈도우 (지연 감쇠, 힙 기반 제거, 일 단위 감쇠, 키워드별 오차 상한)
│  ├─ ranking.py              구 흡수, 순위 불확실성, 급상승 점수
│  ├─ cases.py                사례 평가 사건 26개 (실험과 대시보드 타임라인이 공유)
│  ├─ dgim.py                 DGIM (r 파라미터, midpoint/textbook 추정)
│  ├─ sliding.py              효율적 정확 구간 집계 (DGIM 비교 대상)
│  ├─ engine.py               재생 엔진 (순위·근거 수, 진입 이벤트, 급상승, 순위 스냅샷, 시점 이동, DGIM 추적 정책, 인덱스)
│  ├─ memory.py               deep_sizeof / 프로세스 RSS
│  ├─ agent.py                에이전트 (도구 호출 + 근거 검증 + 오프라인 모드)
│  ├─ llm.py                  언어 모델 공급자 선택 + 공통 호출 chat() (GLM · Claude · Solar · OpenAI 호환)
│  ├─ webguard.py             요청 검사 (Host 허용 목록, JSON 전용 쓰기, 64 KB, JSON 오류)
│  ├─ minhash.py              MinHash + LSH 거의 같은 제목 묶기 (MMDS 3장)
│  └─ features/               붙였다 뗄 수 있는 기능 모듈 (사이트 키워드, 키워드 알림)
├─ web/                       대시보드 (프레임워크 없음 · SVG 차트 직접 그림 · 라이트/다크 · 글꼴만 CDN, 없으면 시스템 글꼴)
├─ experiments/
│  ├─ run_gkg_experiments.py  2024년 GKG E1~E5 → results/gkg/ (실시간 평가는 results/gkg/live/)
│  ├─ run_experiments.py      E0~E6 → results/ (summary.md, casestudies.md, figures/)
│  ├─ run_sprint3.py          E7~E11 → results/v03/
│  └─ eval_agent.py           에이전트 평가 → results/agent_eval/ (report.md에 사람 평가 칸)
├─ tests/                     두 엔진·대시보드·공통 기능·수집·평가 회귀 테스트
├─ docs/                      최종 발표 자료(TrendPulse_최종발표_1.0.pptx, 생성기 slides_v10/), 영상 대본(최종발표_대본_1.0.md),
│                             HuffPost 단계 설명(HUFFPOST.md), 1차 발표 자료(TrendPulse_1차발표_v0.4.pptx/.pdf, 영어, 생성기 slides_v04/), 영어 대본(1차발표_대본_v0.4.md),
│                             v0.3 발표 자료(slides.html → TrendPulse_발표.pdf, 발표_대본.md), 리뷰 문서, 활동 일지(ACTIVITY_LOG.md)
└─ PROGRESS.md                진행 상황 · 스프린트별 반영 내역
```

## 보안·운영 메모

대시보드는 `127.0.0.1`에서 띄우는 것을 전제로 한다. 2026-12 검토에서 재현한 문제를 고쳤고, 회귀 테스트는 `tests/test_hardening.py`에 있다.

- **Host 허용 목록**: 다른 웹페이지가 DNS rebinding으로 `127.0.0.1` 대시보드에 붙는 것을 막는다. 같은 네트워크의 다른 PC에서 열어야 하면 그 이름을 `TRENDPULSE_ALLOWED_HOSTS=192.168.0.5,mybox.local`로 더한다(믿을 수 있는 네트워크에서만).
- **POST·PUT·PATCH 요청은 JSON만**: 다른 사이트가 보내는 `text/plain`·폼 POST(사전 확인 없이 보낼 수 있는 요청)는 415로 막힌다. 본문은 64 KB, 질문은 1,000자까지.
- **HuffPost의 긴 재생은 나눠서**: `/api/step`·`/api/seek`는 스냅샷 25개마다 엔진 잠금을 풀어 다른 요청이 끼어든다(6만 건·비싼 설정에서 다른 요청 대기 13.1초 → 0.7초 측정, 이후 덩어리를 더 줄임).
- **에이전트**: 모델이 보낸 도구 인자는 형식을 검사하고, 한 번에 도구 8개까지, 전체 150초까지. 모델 API 호출은 리디렉션을 따라가지 않는다(키가 다른 호스트로 가지 않게).
- **데이터 이용 조건 요약**(2026-12 조사): HuffPost 데이터셋은 CC BY 4.0(출처 표시, 원본 JSON은 커밋하지 않고 내려받기 스크립트 사용). GDELT는 인용·링크 조건으로 재배포 가능. `news.google.com`은 robots.txt가 `/`를 막고 Google 약관이 robots.txt를 어기는 자동 접근을 금지한다. 네이버 검색 API 약관은 결과를 AI에 넣거나 저장하는 것을 금지한다.

## 공유 파일 범위

- 코드, 테스트, 실험 결과(JSON·표·그래프), 발표 PDF·HTML·대본, 진행 보고와 과거 리뷰를 포함한다. v0.3 실험 결과는 `experiments/results/v03/`, 에이전트 평가는 `experiments/results/agent_eval/`에 있다.
- 가상환경(`.venv/`), HuffPost 원본·토큰 캐시(`data/raw/`, `data/processed/`), GKG 원본과 운영 상태(`data/gdelt/`, `data/gdelt_live/`), API 키·로컬 설정은 `.gitignore`로 제외한다. 모드별 명령으로 데이터를 받으면 실행 시 캐시가 생성된다. `data/frozen/`과 [실시간 재채점용 입력](docs/HOW_IT_WORKS.md)은 저장소에 포함한다.
- 작업 폴더 상위의 초기 기획안과 대화·설명 스크린샷은 이 저장소에 포함하지 않는다.
- `docs/FEEDBACK_2026-11-08.md`는 v0.1 검토 기록이며, 현재 반영 상태와 남은 작업은 `PROGRESS.md`에, 날짜·시간순 작업 과정(시도·문제·결정)은 `docs/ACTIVITY_LOG.md`에 정리되어 있다.

## 사용한 오픈소스와 디자인 근거 (대시보드)
- 글꼴: [Pretendard](https://github.com/orioncactus/pretendard) (SIL OFL) · [JetBrains Mono](https://www.jetbrains.com/lp/mono/) (SIL OFL) — jsDelivr CDN에서 불러오며, 오프라인이면 시스템 글꼴(맑은 고딕 등)로 대체된다. 그 밖의 외부 의존성은 없다(프레임워크·차트 라이브러리 없음).
- 아이콘: [Lucide](https://lucide.dev) (ISC) — 필요한 24개만 SVG 스프라이트로 인라인.
- 차트 색: 색각 이상(적록) 시뮬레이션과 명도 대비를 검사한 범주 팔레트(보라 `#6250d6` / 주황 `#eb6834` / 청록 `#1baf7a`, 다크 모드는 별도 단계)를 쓰고, 상태색(초록·호박·빨강)은 의미가 있을 때만 라벨·아이콘과 함께 쓴다. 선 2px, 격자는 헤어라인, 10개 계열은 "하나만 강조하고 나머지는 회색" 방식으로 그린다.
- 화면 설계: 시스템 상태 가시성(스트림 시각·재생 상태·타임라인 위치), 기억보다 인식(표기 범례·툴팁·도움말), 사용자 통제(언제든 일시정지·Esc·되돌리기 가능한 설정 적용)의 원칙을 따랐다. 폭 390px(폰)·1180px·1440px에서 가로 넘침과 콘솔 오류가 없는 것을 Edge 헤드리스로 확인했다.
