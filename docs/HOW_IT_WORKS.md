# Trend Pulse 실시간 버전 — 작동 방식

2026-12-07에 통합된 실시간 화면(`python app_gkg.py`)과 수집기의 동작을 정리했다.
[실행 모드와 설치 방법](../README.md) · [실험 결과와 한계](LIVE_RESULTS.md) · [2024년 재생 실험](GKG_SUBMISSION.md)

평가 당시 기준은 `rules/*.yaml`에, 현재 서비스 동작은 아래 담당 파일에 있다. 특히 채점에 쓴 검색어 규칙과 현재 서비스 규칙이 다르다.

## 1. 전체 흐름

GDELT가 15분마다 새 GKG 파일을 올린다. 갱신 1회(`scripts/gkg_live_update.py`)는 그 파일을 받아 엔진 상태에 더한다.
그다음 카드·탭 결과 파일 세 개를 다시 쓰고 끝난다. 화면 서버(`app_gkg.py`)는 카드·순위·근거를 이 파일에서 읽는다.
브라우저는 화면 데이터를 60초마다 다시 요청한다. 화면을 새로 고쳐도 수집기가 실행되지는 않는다.

```
 GDELT GKG 2.1 (15분 파일, 키 불필요)
   │  영어 GKG ─────────────────────────────┐        번역 GKG 중 srclc:kor ──┐
   ▼                                         │                                ▼
 [1 수집] scripts/gkg_streams.py              │                       ko 스트림 (평가 재현용,
   en: 한국 매체(.kr 등) 제외, 웹 기사만      │                       카드 판정에는 안 씀)
   → data/gdelt_live/en/slim/날짜/HHMM.jsonl.gz
   ▼
 [2 감쇠 창 엔진] trendpulse/gkg_engine.py  (상태: data/gdelt_live/state/en.pkl, gkg_live.py)
   키 = 인물 P: / 기관 O: / 장소 L:,  반감기 72h · 168h · 720h,  1시간마다 스냅샷
   ▼
 [3 신규 이슈] lift = (r72+α)/(r168+α) 상위 10개 → 처음 Top 10에 든 시각 = 급부상 시각
   ▼
 [4 사건 묶기] trendpulse/gkg_gap.py  (급부상 6시간 이내 + 기사 URL Jaccard ≥ 0.3 → union-find)
   ▼
 [5 LLM 검색어] trendpulse/gkg_llm.py  (대표 영어 제목 5개 → 한국어 검색어 1~3개)
   │   LLM 없음/실패 → Wikidata 한국어 표기 (gkg_recheck.KoreanTerms)
   ▼
 [6 Google 뉴스 확인] trendpulse/gkg_recheck.py  (한국판 RSS, 급부상 -24h ~ +7일, 1건 이상 → 보도 추정)
                       기본값 꺼짐(--recheck-max 0): 평가 기간 10-31~12-01에만 자동 조회
   ▼
 [7 카드] trendpulse/gkg_cards.py → cards.json, status.json
          trendpulse/gkg_live_snapshot.py → snapshot.json (신규 이슈·반짝·꾸준 탭, 근거 기사)
   ▼
 [화면] app_gkg.py + web/templates/gkg_live.html, web/static/gkg_live.{js,css}
        --frozen 이면 data/frozen/ 의 같은 세 파일 (scripts/freeze_snapshot.py 가 복사)
```

## 2. 단계별 담당 파일과 기준값

| 단계 | 담당 파일 | 기준값 (출처) |
|---|---|---|
| 수집 | `scripts/gkg_streams.py`, `scripts/gkg_live_update.py` | 15분 슬롯. en = 영어 GKG에서 한국 매체(`.kr`, koreaherald.com 등 4곳) 제외, 웹 기사만. ko = 번역 GKG 중 `srclc:kor` (`rules/live_rules_v1.yaml` korean_domains) |
| 상태 저장 | `trendpulse/gkg_live.py` | 기본 자료형만 담은 pickle. 읽을 때 클래스 조회를 거부. 임시 파일에 쓴 뒤 `os.replace`로 교체 |
| 감쇠 창 엔진 | `trendpulse/gkg_engine.py` | 반감기 72·168·720시간, Top M 2000, 스냅샷 60분, 실시간은 exact(θ 없음) (`live_rules_v1.yaml` engine) |
| 신규 이슈 | `gkg_engine.py` | lift = (r72+α)/(r168+α), α = 1. 72시간 기사 ≥ 20건, 매체 ≥ 5곳. 상위 10개(new_k). 준비 기간 7일 |
| 반짝·꾸준 | `gkg_engine.py`, `gkg_live_snapshot.py` | (r168+α)/(r720+α) ≥ 1.5면 상승, 1/1.5 이상이면 꾸준, 그 밖은 식는 중. 준비 기간 21일 |
| 빠진 슬롯 규칙 | `gkg_engine.py`, `gkg_cards.py` | 창에서 슬롯이 5% 넘게 빠지면 그 창의 판정을 보류 (gap_limit 0.05) |
| 급부상 시각 | `gkg_gap.surge_times` | 키가 en 엔진 신규 이슈 Top K에 처음 든 스냅샷 시각 (surge_time) |
| 사건 묶기 | `trendpulse/gkg_gap.py` | 두 키의 급부상 시각 차가 6시간 이하이고, 각 키의 급부상 후 24시간 기사 URL 집합 Jaccard가 0.3 이상이면 연결. union-find로 묶음 (event_grouping) |
| 카드 대상 | `trendpulse/gkg_cards.py` | 급부상이 최근 8일 안인 사건(CARD_DAYS). 해외 기사·매체 수는 급부상 후 24시간 기준. 화면 기본 필터는 해외 매체 50곳 이상 (`live_rules_posthoc_v1.yaml` screen_default_N) |
| LLM 검색어 | `trendpulse/gkg_llm.py` | 대표 제목 5개(시간순, URL·제목 중복 제외). 검색어 1~3개, 한글 포함, 40자 이하. 프롬프트 terms-3: 대문자 영문 약어 2~5자만 허용, 한 단어·일반어 검색어는 버림 (`live_rules_posthoc_v3_service.yaml`). 검색어와 카드 요약 각각 실행당 호출 50회, 150초, 연속 실패 3회면 해당 작업 중단 |
| Google 뉴스 확인 | `trendpulse/gkg_recheck.py` | `news.google.com/rss/search`, hl=ko·gl=KR. 기간: 급부상 −24시간 ~ +7일(pubDate로 정확히 거름). 검색어마다 따옴표 없이 검색한 뒤 합집합. 1건 이상이면 보도 추정. 평가 기간(2026-10-31~12-01)에만 자동 조회했다. 이후 robots.txt·약관상 자동 접근이 금지됨을 확인해 기본값을 껐다(`--recheck-max 0`). 켜면(`--recheck-max N`) 경고를 출력하고 실행당 N개 사건을 조회한다. 끈 상태의 새 사건은 '확인 중'으로 남는다. 검색 기간이 끝나기 전에 0건이었던 캐시는 6시간이 지나면 재확인 대상(LLM·Wikidata 모두 적용) |
| 카드 상태 | `gkg_cards.korean_status` | 보도 추정 / 미보도 추정 / 확인 실패 / 확인 중. Wikidata 영어 이름 검색(한국어 표기 없음)은 판정하지 않고 '확인 중' |
| 카드 요약 | `gkg_llm.card_summary` | 한국어 제목 1줄 + 요약 2줄. 줄마다 제목 번호 인용 필수. 틀리면 오프라인 요약 |
| 카드 표시 (1.0) | `trendpulse/gkg_card_view.py` | 서버가 카드를 보낼 때만 덧붙인다(파일은 그대로). 사건 제목(LLM 제목 또는 가장 많은 매체가 실은 제목), 같은 사건일 수 있는 카드(이름 포함 관계나 같은 근거 URL, 72시간 이내), 근거 경고(한 사이트·서로 다른 제목·이름 없음). 카드 수·판정은 바꾸지 않음 |
| 질문 | `app_gkg.py`, `trendpulse/gkg_agent.py` | `snapshot.json`의 순위·근거 기사 조회, 인용 번호 검증. 모델이 없거나 검증에 실패하면 오프라인 요약 |
| 키워드 알림 | `trendpulse/gkg_alerts.py`, `trendpulse/features/alerts/` | 순위 진입·급상승·언급 수 조건을 새 스냅샷에서 검사 |
| 사이트 분석 | `trendpulse/features/site_keywords/`, `trendpulse/minhash.py` | 요청한 페이지나 피드의 제목을 따로 분석. GKG 순위와 카드에는 합치지 않음 |

### 모델과 외부 조회

[공통 설정](../README.md#언어-모델-공통-설정)에 따라 OpenAI 호환 API, GLM, Claude, Solar 순으로 선택한다.
`LLM_PROVIDER`를 지정하면 그 공급자만 사용한다. 수집기는 검색어와 요약을 만들고, 화면 서버는 질문과 알림 조건 해석, 선택한 사이트 분석에 모델을 쓴다.
이미 저장된 카드의 생성 모델과 현재 질문에 답하는 모델은 다를 수 있다.

- `--no-llm`은 해당 갱신의 모델 호출을 끈다. Wikidata 조회는 남는다. Google 뉴스 재확인은 기본으로 꺼져 있다(`--recheck-max 0`). 0보다 크게 주면 robots.txt·약관 경고를 출력하고 조회한다.
- `--no-cards`는 엔진만 갱신하고 화면 결과 세 파일은 쓰지 않는다. 백필은 따라잡기 중에 이 옵션을 쓰고 마지막 갱신에서 카드를 만든다.
- 검색어·요약 캐시와 요청 로그는 `data/gdelt_live/llm/`에 둔다. 캐시 키는 프롬프트 버전과 사건 정보에 기반하며 요약에는 제목 해시도 들어간다. 공급자만 바꿔도 기존 캐시를 재사용할 수 있다.

## 3. 수업 개념이 쓰인 곳

| 개념 | 쓰인 곳 | 서비스 경로? |
|---|---|---|
| **감쇠 창** (MMDS §4.7, Exponentially Decaying Window) | `trendpulse/gkg_engine.py` `TimeDecayWindow`. 점수 = Σ 2^(−(t−tᵢ)/h). 키마다 숫자 하나만 두고 기준 시각으로 지연 감쇠한다. 반감기가 다른 창 세 개(72·168·720h)의 비율로 신규 이슈(lift)와 반짝·꾸준을 가른다. 편향 보정 비율 = 점수·ln2/h / (1−2^(−경과/h)) | 예 (모든 판정의 바탕) |
| **θ 정리** (낮은 점수 삭제) | 같은 `TimeDecayWindow`의 `threshold`. 6시간마다 점수가 θ보다 낮은 키를 지운다. 지운 키는 0에서 다시 시작하므로 정리된 점수는 정확한 점수를 넘지 않는다(항상 과소추정). 원래 감쇠 창(`trendpulse/decaying.py`)에서는 잃는 양이 θ/(1−θ) 미만이다. 2024 데이터에서 θ가 메모리·순위에 주는 영향을 쟀다(`python app_gkg.py --archive-2024`, `experiments/results/gkg/summary.md`) | 실시간은 exact(θ 없음). θ는 2024 실험에서만 |
| **MinHash** | v1 이름 일치에서 영어 키와 한국어 키를 맞출 후보를 찾는 데 썼다(문자 3-shingle, 순열 128, 0.8). 개발 데이터에서 오탐이 나와 v1.1~1.2에서 판정에서 뺐다(`live_rules_v1.yaml` name_matching) | GKG 보도 판정에서는 제외. 사이트 분석에서는 별도 구현으로 비슷한 제목을 묶음(문자 5-gram, MinHash 64개, LSH 후보의 Jaccard ≥ 0.7) |
| **TF.IDF** | v2에서 사건을 대표하는 GKG 테마 5개를 고르는 데 썼다. tf = 사건 기사 중 그 테마 비율, idf = ln(N/df), 말뭉치는 백필 30일 en 기사(`live_rules_posthoc_v2.yaml` signature.themes) | 아니오 (검증 과정) |
| 사건 묶기의 Jaccard | URL 집합 유사도 ≥ 0.3, union-find (`gkg_gap.py`) | 예 |

## 4. 한국 보도 판정의 변천: v1 → v2 → v3

| 판정 | 방법 | 바꾼 이유 |
|---|---|---|
| **v1 이름 일치** (사전 등록, `live_rules_v1.yaml`) | 한국어 GKG(ko 스트림) 엔진 키를 영어 키와 이름으로 맞춘다(정규화 후 완전 일치, 인물·기관은 단어 집합 일치). 맞춘 한국어 키의 기사로 하루 단위 보도 여부를 본다 | 사건 키가 현지 경찰·피해자·지역 정치인 같은 주변 이름이라 한국 기사와 이름이 겹치지 않았다. "미보도"의 상당수가 실제로는 보도된 사건이었다(L3 사람 검토) |
| **v2 장소+테마** (사후, `live_rules_posthoc_v2.yaml`) | 사건의 대표 장소 3곳과 TF.IDF 상위 테마 5개를 정한다. 장소가 맞고 테마가 2개 이상(나라만 있으면 3개) 겹치는 한국어 기사를 같은 사건으로 본다 | 재현율은 올랐지만, 같은 나라에서 같은 종류의 다른 사건(예: 우크라이나+공격)까지 보도로 잡는 오탐이 많았다. GDELT 한국어 기사는 매체 45곳 안팎뿐이었다 |
| **v3 LLM 검색어 + Google 뉴스** (사후, `live_rules_posthoc_v3.yaml`, 서비스 `..._v3_service.yaml`) | 대표 영어 제목으로 LLM이 한국어 검색어를 만든다. Google 뉴스 한국판에서 기간을 정해 검색하고, 1건 이상이면 보도 추정으로 본다 | 사람만 판정한 표본(L3h)에서 셋 중 가장 나았다. 채점은 terms-2 검색어로 했다. 이후 서비스는 영문 약어 탓에 검색어가 사라지는 문제를 고친 terms-3을 쓴다(채점하지 않음) |

v1·v2 코드(`gkg_match.py`, `gkg_gap_v2.py`, `gkg_truth.py`, `gkg_eval*.py`)는 결과 재현용으로 남겼다.
서비스 경로는 이 코드를 부르지 않는다. 수치와 표본 크기는 [LIVE_RESULTS.md](LIVE_RESULTS.md) 3절과 7절에 있다.

## 5. 15분 자동 실행 구조

```
Windows 작업 스케줄러 "TrendPulseLive" (15분마다, 제한 10분, 실행 중이면 새 실행 무시)
  └ wscript.exe run_live_update_hidden.vbs        창 없이 실행, 끝날 때까지 기다림
      └ run_live_update.bat                        로그: data\gdelt_live\logs\live_update_<UTC 날짜>.log
          └ .venv\Scripts\python.exe scripts\gkg_live_update.py
```

- **등록**: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_live_task.ps1`.
  로그인해 있는 동안 현재 사용자로 실행한다(암호 저장 없음). Windows 전용이다.
- **따라잡기**: 각 스트림은 상태 파일에 마지막으로 처리한 슬롯(`last_slot`)을 둔다. 실행할 때마다 서버의 최신 슬롯
  (`lastupdate.txt`)까지 빈 슬롯을 시간순으로 받아 넣는다. 한 번에 최대 7일(`--max-days`)까지 처리하고,
  남은 양은 `backlog_slots_left`로 보고한다. PC가 꺼져 있었다면 다음 실행들이 순서대로 따라잡는다.
  슬롯은 `last_slot`보다 뒤인 것만 읽으므로 한 번만 들어간다.
- **잠금**은 `data/gdelt_live/live_update.lock.guard`에 운영체제 잠금을 걸고, `live_update.lock`에 PID와 소유자 토큰을 남긴다.
  실행이 겹치면 뒤의 갱신은 종료 코드 3으로 끝난다. 종료 후에도 `.guard` 파일은 남는다.
  이전 PID가 종료됐다면 남은 기록을 바로 교체한다. PID를 읽을 수 없는 기록만 기본 30분(`--stale-minutes`) 뒤 교체하며,
  실행 중인 소유자의 잠금은 시간만으로 해제하지 않는다. 종료 시에는 자신의 소유 기록만 지운다.
- **빠진 슬롯 재시도**: GDELT가 15분 파일을 늦게 올리는 경우가 있다. 처음 404였던 슬롯은 `.missing`으로 표시하고,
  실행마다 최근 24시간(`RETRY_HOURS`)의 `.missing`을 다시 요청한다. 지금 받을 수 있고 그 뒤 슬롯이 아직 엔진에
  들어가지 않았으면 넣는다. 이미 뒤 슬롯이 들어갔으면 시간순이 깨지므로 엔진에는 넣지 않는다.
  그 파일은 `<stream>/late/`에 받아 두고 `late_slots.jsonl`에 "늦게 도착, 미반영"으로 남긴다.
  404가 아닌 다운로드 실패는 그 스트림을 그 슬롯에서 멈춘다. 다음 실행이 그 슬롯부터 다시 시도한다.
- **원자적 쓰기**: 상태(`state/*.pkl`)와 결과 파일(`cards.json`, `snapshot.json`, `status.json`)은 임시 파일에 쓴 뒤
  `os.replace`로 바꾼다. 파일별로 교체하므로 카드와 탭의 생성 시각은 다를 수 있다.
- **실행 기록**: `experiments/results/gkg/live/live_update_<UTC 시각>.json` (git에는 올리지 않음).

### 갱신 뒤 화면이 비어 있거나 오래된 경우

| 확인할 항목 | 해석 |
|---|---|
| `/api/live/status`가 `waiting` | 아직 상태 파일이 없다. 초기 백필이나 첫 갱신이 끝났는지 확인한다. |
| 신규 이슈·반짝·꾸준 탭이 준비 중 | 데이터가 각각 7일·21일 쌓여야 한다. 화면만 확인하려면 `--frozen`으로 실행한다. |
| 상태 갱신 시각과 카드·탭 시각이 크게 다름 | `status.json`의 `cards_error`와 `snapshot_error`를 확인한다. 생성이 실패한 파일은 이전 결과가 남을 수 있다. |
| 갱신 명령 종료 코드 1 또는 3 | 1은 스트림 처리 중단, 3은 잠금 충돌이다. 실행 기록과 예약 작업 로그에서 마지막 처리 슬롯과 동시 실행 여부를 확인한다. |

## 6. 고정 스냅샷 (`--frozen`)

`python scripts/freeze_snapshot.py`는 `data/gdelt_live/`의 세 결과 파일을 `data/frozen/`으로 복사하고
`data/frozen/frozen.json`에 다음을 적는다: 생성 시각(`generated_utc` = status.json의 갱신 시각), 복사 시각,
파일별 sha256·크기. `data/frozen/`은 커밋된다.

`python app_gkg.py --frozen`은 이 파일만 읽어 실시간 화면을 그대로 보여 준다. 상단에 "고정 스냅샷 (생성 시각 KST) · 실시간 아님"
배너가 붙는다. 질문과 알림 조건 해석은 키가 있어도 오프라인으로 처리한다. 새 데이터가 없어 알림은 발생하지 않고,
외부 사이트 분석은 비활성화된다. 브라우저의 CDN 글꼴을 불러올 수 없으면 시스템 글꼴을 쓴다.
`--demo`는 가상 데이터를 쓰며 모델·사이트 호출이 가능하다.

## 7. 평가 재현 (v3 L3h 채점)

L3h 채점에 쓴 입력은 모두 커밋돼 있다.

| 파일 | 내용 |
|---|---|
| `experiments/results/gkg/live/judge/L3h_sample.json` | 표본 30건 (시드 20261201) |
| `experiments/results/gkg/live/judge/L3h_final.csv` | 사람 판정 (네이버 뉴스) |
| `experiments/results/gkg/live/v3_L3h_search_2026-12-01.json` | 저장된 LLM 검색어와 Google 뉴스 검색 결과 |
| `experiments/results/gkg/live/llm_cache/l3h_v3/llm_terms.json` | 채점에 쓴 LLM 검색어 캐시(terms-2, 30건). `data/gdelt_live/llm_eval_v3/llm_terms.json`의 복사본 |
| `experiments/results/gkg/live/llm_cache/service/llm_terms.json`, `llm_summaries.json` | 2026-12-01 서비스 캐시(terms-2·terms-3 검색어, summary-2 요약)의 복사본. L3h 채점에는 쓰지 않음 |
| `experiments/results/gkg/live/eval_2026-11-30.json`, `eval_v2_2026-11-30.json` | 고정된 v1·v2 결과 |
| `experiments/results/gkg/live/eval_v3_2026-12-01.json` | 채점 결과 (한 번만 채점) |

캐시 복사본에는 모델 이름, 생성 시각, 입력 제목, 검색어나 요약이 들어 있다. API 키와 요청 로그(`llm_log.jsonl`)는 넣지 않았다.

다시 돌리는 명령 (네트워크·LLM 키 불필요, 파일을 쓰지 않음):

```bash
python scripts/gkg_eval_v3.py rescore
```

이 명령은 다음을 확인한다.

1. 저장된 검색 파일의 sha256이 `eval_v3_2026-12-01.json`에 적힌 값과 같다.
2. 30건의 검색어가 캐시 복사본(`l3h_v3/llm_terms.json`)과 같다.
3. 저장된 검색어와 Google 뉴스 건수로 v3 판정을 다시 계산하면 저장된 판정과 같다.
4. v1·v2·v3를 같은 방식으로 다시 채점하면 `eval_v3_2026-12-01.json`의 점수와 같다.

모두 같으면 표를 출력하고 종료 코드 0으로 끝난다. 다르면 `MISMATCH`와 그 항목을 출력하고 1로 끝난다.
`score` 단계는 한 번만 채점한다는 규칙 때문에 결과 파일이 있으면 실행을 거부하므로, 재현에는 `rescore`를 쓴다.
Google 뉴스 검색 자체를 다시 하는 `search` 단계는 결과가 시점마다 달라질 수 있어 재현 대상이 아니다. 또한 robots.txt·약관상 자동 접근이 금지되므로 다시 실행하지 않는다. 재현은 저장된 결과로 하는 `rescore`만 쓴다.

## 8. 화면 API와 알림 동작

실시간·고정·데모 화면은 아래 API를 공유한다. 실시간에서 필요한 결과 파일이 없으면 해당 조회는 `status: "waiting"`을 반환한다.

| 요청 | 입력과 결과 |
|---|---|
| `GET /api/live/status` | 수집 상태와 갱신 시각, 데모·고정 여부 |
| `GET /api/live/cards` | 기본은 `filter=uncovered&major=1`. `major=0`이면 매체 수 제한을 풀고 `filter=all`이면 모든 사건을 반환 |
| `GET /api/live/tab` | `tab=new` 또는 `trend`, `kind=all` 또는 `P`·`O`·`L`. 신규 이슈는 종류별 최대 20개이며 전체 Top 10 진입이 급부상 기준 |
| `GET /api/live/key` | `key=P:이름` 등으로 상세·근거·시간별 언급 수 조회. 저장된 근거 기사는 개체당 최신 20건까지 |
| `GET /api/live/series` | `key`를 최대 5개까지 반복해 보도율 추이와 시간별 언급 수 비교 |
| `GET /api/live/resolve` | `keyword`에 해당하는 개체 키 조회. 이름 전체를 우선하고 한 단어가 일치하는 이름도 찾음 |
| `POST /api/live/ask` | JSON으로 `question`(최대 1,000자)과 선택 항목 `key`를 전송 |
| `GET /api/site/info`, `POST /api/site` | 활성화 여부 확인 후 URL 분석. 고정 모드에서 분석 요청은 403 |
| [알림 API](../README.md#알림-api) | `/api/alerts/info`에서 예문과 지원 기능 확인. GKG는 원본을 재생하는 미리보기를 지원하지 않음 |

브라우저가 알림 목록을 주기적으로 요청하면 서버가 `snapshot.json`의 판정 시각과 생성 시각을 확인한다.
같은 조합은 한 번만 처리한다. 주요 순위가 준비 중이면 진입·이탈을 만들지 않는다.
화면을 닫은 동안 지나간 중간 스냅샷은 재생하지 않으며, 규칙과 알림은 서버를 다시 시작하면 사라진다.

- **순위 진입**은 7일 주요 이슈의 전체 순위에서 최대 Top 20까지 검사한다. 같은 이름은 한 번만 센다.
- **급상승**은 신규 이슈의 배수와 최근 72시간 기사 수를 쓴다.
- **언급 수**는 보관된 개체의 최근 최대 7일 중 지정 기간과 겹치는 UTC 시간 단위 집계를 더한다. 날짜 조건은 KST 기준이며 시간으로 쓴 기한은 일 단위로 올림한다.
