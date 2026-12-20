# Trend Pulse 1.0 — 키워드 목록 없이 뉴스 흐름에서 화제를 찾는다

빅데이터개론 그룹 프로젝트 · Team **cloudnine** · [GitHub 저장소](https://github.com/legendkimofficial/TrendPulse)

뉴스 기사를 한 건씩 흘려 읽으며 **지수 감쇠 윈도우**(교재 4.7절)로 지금 화제인 키워드·인물·사건을 찾는다.
미리 정한 키워드 목록은 쓰지 않는다. 점수가 θ보다 낮은 항목을 지웠을 때 메모리가 얼마나 줄고 순위가 얼마나 달라지는지 측정했다.
최근 N건 안의 출현 수는 **DGIM**으로 근사했다. 1.0에서는 이 방법을 GDELT 실시간 기사에 적용해
**해외에서 급부상한 사건을 한국 언론이 보도했는지** 추정한다.

![Trend Pulse 1.0 실시간 화면 (고정 스냅샷)](docs/img/live_v1.png)

## 세 단계

| 단계 | 데이터 | 찾는 것 | 화면 |
|---|---|---|---|
| ① HuffPost 재생 (v0.1~v0.4) | HuffPost 제목 209,527건 (2012~2022) | 화제 키워드 순위, θ 삭제의 오차·메모리, DGIM, 급상승 | `python app.py` |
| ② GDELT GKG 2024 재생 | GKG 영어 기사 61일 8,313,313건 | 인물·기관·장소의 7일 주요·72시간 신규·30일 반짝/꾸준 | `python app_gkg.py --archive-2024` |
| ③ **실시간 GKG (1.0)** | 15분마다 GDELT 영어 기사와 한국어 원문 기사 | 해외 급부상 사건과 한국 보도 여부 | `python app_gkg.py` (`--frozen`) |

## 처음부터 검증하기 (새로 받은 저장소, 네트워크·API 키 불필요)

Python 3.11 이상이 필요하다. 아래 명령은 macOS·Linux 기준이다.
Windows PowerShell에서는 `source` 줄 대신 `python`을 `.\.venv\Scripts\python`으로 바꿔 쓴다.

```bash
python3 -m venv .venv          # Windows: python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

python -m unittest discover -s tests -t .   # 1) 전체 테스트: 508개 중 505개 통과, 3개는 수집 원본이 없어 건너뜀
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
근거가 약한 카드에는 경고를 붙인다([1.0 변경 사항](#10에서-달라진-점)). HuffPost는 단일 매체의 과거 기사이며,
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
| [experiments/results/summary.md](experiments/results/summary.md) | HuffPost 실험(E0~E11) |
| [docs/프로젝트_이해_가이드.md](docs/프로젝트_이해_가이드.md) | 두 엔진의 차이와 개념 설명 |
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
현재 포함된 파일의 생성 시각은 **2026-12-01 21:57 KST**다. 전체 카드 66건 중 미보도 추정은 15건이다.
기본 필터(해외 매체 50곳 이상)를 적용하면 6건이 보인다.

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
  갱신 명령에 `--no-llm`을 붙여도 GDELT 수집과 Wikidata·Google 뉴스 조회는 가능하다.
  한국 보도 재확인도 생략하려면 `--recheck-max 0`을 함께 쓴다.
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

## HuffPost 뉴스 제목 재생

빅데이터개론 그룹 프로젝트 · Team **cloudnine** · [TrendPulse 저장소](https://github.com/legendkimofficial/TrendPulse)

키워드 목록 없이 뉴스 제목에서 화제를 발견하고, 저장 키워드 수를 줄였을 때 어떤 순위 오류가 생기는지 측정한다.

![HuffPost 대시보드](docs/img/dashboard.png)

### v0.4에서 달라진 점 (UI 중심 스프린트)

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

### 핵심 아이디어

| 구성 | 역할 | 교과 연결 |
|---|---|---|
| **감쇠 윈도우 + 제거** (주 기능) | 모든 키워드 점수를 감쇠시키고 새 기사에 나온 키워드는 +1, 점수가 θ 아래인 키워드는 삭제 → 최근 화제 순위 | 4주차 Exponentially Decaying Window |
| **정확 기준 방식** (비교용) | 같은 계산에서 삭제만 끈 버전(모든 키워드 유지) | — |
| **두 단어 묶기** (v0.3) | 인접한 두 키워드를 구로 함께 집계("donald trump", "supreme court"). 구가 대부분을 차지하는 단어는 순위에서 숨긴다 | — |
| **날짜 기준 감쇠** (v0.3 기본) | 기사 수 대신 날짜로 감쇠(반감기 7일). 기사가 적은 2018년 이후에도 화제를 바로 반영 | 감쇠 윈도우 변형 |
| **급상승** (v0.3) | 짧은 반감기 점수가 긴 반감기로 예상한 값보다 얼마나 큰지로 "평소보다 갑자기 늘어난" 키워드를 찾는다 | 감쇠 윈도우 2개 |
| **순위 불확실성 ≈** (v0.3) | 키워드별 오차 상한으로 "근사 때문에 순서가 바뀔 수 있는" 순위에만 표시(놓친 역전 0건 검증) | 오차 보장 |
| **DGIM** (보조 기능) | 추적 키워드가 **최근 N개 기사** 중 몇 개에 나왔는지 근사. 추적 시작 이후 기사만 센다 | 4주차 DGIM |
| **질문 도우미** | 통계·관련 기사 도구를 호출해 "왜 화제인가"를 설명. 인용한 기사 id는 앱이 조회 결과와 대조해 검증 | — |

### HuffPost 빠른 시작

위의 [설치 방법](#바로-켜기-고정-스냅샷-네트워크키-불필요)으로 환경을 준비한다. 아래 명령은 가상환경의 Python을 사용한다.

```bash
# 1) 데이터 받기 (87MB, Kaggle 로그인 불필요)
python scripts/download_data.py

# 2) 대시보드 → http://127.0.0.1:5000   (발표 장면: http://127.0.0.1:5000/?demo=1)
# 선택 사항인 언어 모델은 서버를 실행하기 전에 설정한다.
python app.py

# 3) 테스트 / 실험 (기존 실험 결과를 다시 쓰며 에이전트 평가는 설정된 모델을 호출할 수 있음)
python -m unittest discover -s tests -t .      # 원본이 필요한 테스트는 해당 데이터가 없으면 건너뜀
python experiments/run_experiments.py          # E0~E6 (알고리즘 비교, 약 7분)
python experiments/run_sprint3.py              # E7~E11 (v0.3 기능, 약 3분)
python experiments/eval_agent.py               # 에이전트 평가 (기존 보고서의 온라인 집계는 Solar 기준)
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
- **에이전트**: 질문·답변이 대화로 쌓인다. 답변에 기준 시점, 모드(공급자·모델 / 오프라인 요약 / 호출 실패 시 대체), 근거 검증 결과, 인용 `[#id]`(원문 링크), 도구 호출 기록(접힘). 질문한 구가 아직 기사에 없으면 어떤 단어로 답했는지 경고.
- **설정(⚙)**: 감쇠 단위·반감기·c·θ, K·두 단어 묶기·근거 얇음 기준, DGIM N·r, 급상승 비율·최소 점수. 프리셋 **v0.3 기본**(날짜 7일·구) / **v0.2**(기사 수 c=0.001·단어). 잘못된 값은 400으로 거부되고 엔진 상태는 바뀌지 않는다.
- **그 밖에**: 테마(시스템/라이트/다크), 링크 복사(`/?start=2016-01-01&kw=scalia&view=compare`), 순위 CSV 내려받기(↓), 도움말(?), Esc로 패널 닫기.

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

1. **해석**: 언어 모델 키가 있으면 GLM 등이 JSON 규칙으로 바꾸고, 없으면 정규식 기반 해석기가 처리한다. 한국어 이름은 영어 제목 표현으로 바꾼다(키가 없으면 작은 사전만 쓴다: 트럼프→trump 등).
2. **검증**: 앱이 조건 종류, 숫자 범위, 날짜, 키워드를 확인한다. 키워드는 스트림 토크나이저 기준(단어 또는 두 단어 구)으로 맞추고, 데이터 전체에 한 번도 없는 표현이면 경고한다. 키워드를 못 찾았는데 "어떤 키워드든" 같은 말도 없으면 거절한다(모든 키워드 감시가 실수로 켜지지 않게).
3. **확인**: 앱이 만든 한국어 문장과 JSON을 보여 주고, 사람이 켠다.
4. **감시**: 엔진의 순위 스냅샷마다 검사한다. 재생 속도(틱당 기사 수)가 달라도 결과가 같다.

| 조건 | 예문 | 울리는 때 |
|---|---|---|
| Top N 진입 `top_entry` | "scalia가 Top 10에 처음 들어오면" | 밖에서 안으로 들어올 때. 켤 때 이미 안이면 알려 주고, 나갔다 들어올 때 울린다. 경계에서 들락날락하면 `new_entry_gap` 스냅샷(대시보드 "재진입" 기준)보다 오래 밖에 있어야 다시 울린다 |
| 급상승 `burst` | "어떤 키워드든 3배 이상 급상승하면 하루 3개까지" | 급상승 배수가 기준을 넘을 때(최근 기사 5건 이상이 기본) |
| 언급 수 `mentions` | "'supreme court'가 최근 3일 동안 5건 이상 나오면" | 최근 N일 기사 수가 기준을 넘을 때 |

시간 조건: "N일/N시간 안에"(켠 뒤 기한, 시간은 일로 올림), "2016년 2월에"·"2016년 3월부터"(기간), "N일에 한 번만"(같은 키워드 재알림 간격). "어떤 키워드든" 규칙은 기본 하루 최대 3개, 강한 것부터 울린다.

- 두 단어 구가 단어를 흡수하면(`donald` → `donald trump`) 그 단어의 규칙은 구의 순위를 따른다. 알림에 "'donald trump'로 표시"가 붙는다.
- **켜기 전 미리보기**: 해석 결과 아래에 "지난 30일에 켜 두었다면 N번 울렸을지"를 보여 준다. 재생 스트림의 **복사본**을 30일 전부터 다시 재생해 계산하므로(실제 데이터 약 0.2–0.6초) 대시보드와 켜 둔 규칙은 건드리지 않는다. 의미는 "그날 재생을 다시 시작하고(예열 포함) 바로 켰다면"이다. 하루 3번 이상이면 "알림이 많다"고 알려 준다.
- 미리보기는 실제 알림 보관 한도인 200건을 넘어도 전체 발생 횟수와 고유 키워드 수를 집계한다. 예시는 마지막 8건까지 보여 준다.
- 재생을 다시 시작하거나 뒤로 이동하면 모든 규칙이 새 시작일 기준으로 다시 켜진다.
- 실제 데이터 확인(2016-01-01부터 재생): `supreme court` 언급 규칙 2016-02-14(스칼리아 사망 다음 날), `scalia` Top 10 첫 진입 2016-02-17(8위). "어떤 키워드든 급상승" 규칙은 2016년 한 해 하루 약 1건이 울렸다.
- 언어 모델이 해석한 규칙과 답변에는 "AI 생성 · 오류 가능"을 붙인다(Z.ai 약관은 AI 출력 표시를 요구한다).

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

## HuffPost 측정 용어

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

## HuffPost 주요 결과 (자세한 표: `experiments/results/summary.md`, `experiments/results/v03/summary.md`)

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
├─ app_gkg.py                 GKG 실시간·고정·데모 및 2024년 재생 서버
├─ data/frozen/               고정 결과 세 파일과 생성 정보·파일 해시
├─ scripts/                   수집·백필·갱신·평가·스냅샷 복사·모델 점검
├─ rules/                     GKG 실시간 평가 사전 등록 규칙과 사후 변경 기록
├─ app.py                     HuffPost 재생 서버와 API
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
├─ docs/                      1차 발표 자료(TrendPulse_1차발표_v0.4.pptx/.pdf, 영어, 생성기 slides_v04/), 영어 대본(1차발표_대본_v0.4.md),
│                             v0.3 발표 자료(slides.html → TrendPulse_발표.pdf, 발표_대본.md), 리뷰 문서, 활동 일지(ACTIVITY_LOG.md)
└─ PROGRESS.md                진행 상황 · 스프린트별 반영 내역
```

### HuffPost API

GKG 실시간 API는 [작동 방식](docs/HOW_IT_WORKS.md), 2024년 재생 API는 [GKG 제출 문서](docs/GKG_SUBMISSION.md)를 참고한다.

| Method | Path | 설명 |
|---|---|---|
| GET | `/api/info` | 버전, 기사 수와 기간, 모델 설정, 데모 정보 |
| GET | `/api/state` | 시각(감쇠 단위·반감기), 순위(≈ 표시·오차 상한·**근거 수 `evidence`·`thin`**), 급상승(근거 수·현재 순위), 진입 기록, 메모리·정확도 지표, **정확 Top K `baseline_ranking`**, **순위 스냅샷 `race`**(최근 60개, Top 10) |
| POST | `/api/step` `{n}` | 기사 n건 진행 (1~20,000) |
| POST | `/api/reset` `{start_date, decay_unit, half_life_days, phrases, c, threshold, k, min_evidence, dgim_n, dgim_r, burst_ratio, burst_min, ...}` | 설정 검증 후 재시작. 잘못된 값은 400, 상태 불변 |
| POST | `/api/seek` `{date}` | 타임라인 이동. 앞으로 4만 건 이내면 진행(`seek: stepped`), 아니면 그 날짜에서 재시작(`seek: reset`) |
| GET | `/api/timeline` | 월별 기사 수, 사례 사건 26개(날짜·표현·그룹), 데이터 범위 |
| POST | `/api/demo` | 발표 장면 복원 |
| GET | `/api/keyword/<w>` | 화제 요약(활성 감쇠 단위 기준 최근/이전 구간), 점수 추이, DGIM, 함께 등장한 단어, 관련 기사. `w`에 구도 가능(`supreme court`) |
| POST | `/api/track` `{keyword}` | DGIM 추적 고정. 용량 초과 시 409 |
| POST | `/api/ask` `{question, keyword?}` | 에이전트 질문 → 답변, 기준 시점, 인용 목록(검증 결과), 도구 호출 기록, 경고 |

## HuffPost 구현 규칙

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

### 질문 답변 근거 검증 (`agent.py`)

1. Solar와 기본 OpenAI 호환 설정에서는 첫 요청에 도구 호출을 요구한다. GLM·Claude 등 강제 호출을 쓰지 않는 설정에서는 앱이 먼저 도구를 실행한다.
2. 키워드 질문이면 `search_related_news` 조회와 1개 이상의 인용이 필요하다. 인용 id는 모두 이번 세션 도구 결과에 있어야 한다.
3. 실패하면 1회 재작성시키고, 그래도 실패하면 검증되지 않은 답변은 버리고 오프라인 요약을 경고와 함께 보여 준다.
4. 도구는 호출할 때만 엔진 잠금을 잡고, 기사는 질문 시점(`as_of`)까지만 조회한다.
5. 질문의 구가 아직 기사에 없으면(예: 사건 직후의 `george floyd`) 어떤 단어로 답했는지 경고로 알린다.
- **검증 범위**: 위 흐름은 mock 테스트와 오프라인 기준선(`eval_agent.py`)으로 확인했다. 실제 Upstage API로는 아직 호출하지 않았다.

## 보안·운영 메모

대시보드는 `127.0.0.1`에서 띄우는 것을 전제로 한다. 2026-12 검토에서 재현한 문제를 고쳤고, 회귀 테스트는 `tests/test_hardening.py`에 있다.

- **Host 허용 목록**: 다른 웹페이지가 DNS rebinding으로 `127.0.0.1` 대시보드에 붙는 것을 막는다. 같은 네트워크의 다른 PC에서 열어야 하면 그 이름을 `TRENDPULSE_ALLOWED_HOSTS=192.168.0.5,mybox.local`로 더한다(믿을 수 있는 네트워크에서만).
- **POST·PUT·PATCH 요청은 JSON만**: 다른 사이트가 보내는 `text/plain`·폼 POST(사전 확인 없이 보낼 수 있는 요청)는 415로 막힌다. 본문은 64 KB, 질문은 1,000자까지.
- **HuffPost의 긴 재생은 나눠서**: `/api/step`·`/api/seek`는 스냅샷 25개마다 엔진 잠금을 풀어 다른 요청이 끼어든다(6만 건·비싼 설정에서 다른 요청 대기 13.1초 → 0.7초 측정, 이후 덩어리를 더 줄임).
- **에이전트**: 모델이 보낸 도구 인자는 형식을 검사하고, 한 번에 도구 8개까지, 전체 150초까지. 모델 API 호출은 리디렉션을 따라가지 않는다(키가 다른 호스트로 가지 않게).
- **데이터 이용 조건 요약**(2026-12 조사): HuffPost 데이터셋은 CC BY 4.0(출처 표시, 원본 JSON은 커밋하지 않고 내려받기 스크립트 사용). GDELT는 인용·링크 조건으로 재배포 가능. `news.google.com`은 robots.txt가 `/`를 막고 Google 약관이 robots.txt를 어기는 자동 접근을 금지한다. 네이버 검색 API 약관은 결과를 AI에 넣거나 저장하는 것을 금지한다.

## HuffPost 데이터와 해석의 한계
- 데이터: [News Category Dataset](https://www.kaggle.com/datasets/rmisra/news-category-dataset) (Rishabh Misra, CC BY 4.0), HuffPost 2012-01-28 ~ 2022-09-23.
- 순위는 HuffPost 데이터 안에서 관찰한 화제이며 사회 전체의 관심도를 뜻하지 않는다. 과거 데이터 재생이며 실제 실시간 수집이 아니다.
- 2018년 이후 하루 기사가 약 5건으로 줄어든다. 날짜 감쇠는 화제를 바로 반영하지만, 최근 7일 기사가 2건 이하인 "근거가 얇은" 키워드가 Top 20의 73~78%를 차지한다(기사 수 감쇠는 81~88%).
- 처리 성능은 실행 환경에 따라 달라진다(실행마다 ±10~30%).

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
