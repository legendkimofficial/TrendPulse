# live 브랜치 재사용 지도 (단계 1: 코드 대조)

> 이 표는 구현 전의 비교 기록이다. 12월 7일 통합 후의 수집·판정·알림 흐름은 [작동 방식](HOW_IT_WORKS.md), 검증 결과는 [진행 상황](../PROGRESS.md)에 정리했다.

- 조사일: 2026-11-30. 기준: `live` @ `ef22655`, `origin/project-verification` @ `be2948c`.
- project-verification 파일은 `git show origin/project-verification:<경로>` 로만 읽었다. 체크아웃·수정하지 않았다.
- 분류: **그대로** = 수정 없이 import·실행 / **고쳐 씀** = 함수나 방식을 가져와 live용으로 바꿈 / **새로 만듦** = 해당 기능 없음.

## 1. live 브랜치

| 기능 | 있는 곳(브랜치·파일·함수) | 그대로 / 고쳐 씀 / 새로 만듦 | 이유 한 줄 |
|---|---|---|---|
| GKG 내려받기·슬림 변환 | live · `scripts/gdelt_download.py` · `slots`, `fetch`, `process_zip`, `parse_row`, `write_atomic_gz`, `main` | 고쳐 씀 | 날짜 범위를 한 번 내려받는 도구다. 파싱(`parse_row`, `process_zip`)은 재사용하고, "가장 최근 15분 파일" 순회는 새로 짜야 한다. |
| 빠진 15분 파일 표시 | live · `scripts/gdelt_download.py` · `main`(404면 `HHMM.missing` 기록), `download_log.csv` | 그대로 | 슬롯 단위로 빠진 파일이 이미 기록된다. |
| 스트림 읽기 | live · `trendpulse/gkg.py` · `iter_articles`, `list_days`, `make_keys`, `GkgArticle`, `GkgConfig` | 그대로 | 날짜 폴더를 순서대로 흘려 읽는 계약이 live에도 맞다. |
| manifest·해시 | live · `trendpulse/gkg.py` · `build_manifest`(원본 파일 sha256 + `canonical_line` 스트림 sha256, 슬롯별 `missing_on_server`/`not_downloaded`), `manifest_summary`; `scripts/gkg_build.py` · `main` | 그대로 | 입력 해시와 빠진 슬롯이 이미 manifest에 들어간다. |
| 감쇠 엔진 | live · `trendpulse/gkg_engine.py` · `TimeDecayWindow`(`add`, `score`, `bias_corrected_rate`, `snapshot`, `top`), `GkgEngine.process`/`run`/`snapshot` | 그대로 | 72h·168h·720h 반감기, O(1) 갱신이 실시간 흐름에도 그대로 쓰인다. |
| 신규 이슈(72h) | live · `gkg_engine.py` · `GkgEngine._detect_new`, `ActivityTracker` | 그대로 | lift, 20기사·5매체 조건, 7일 워밍업이 구현돼 있다. |
| 반짝·꾸준(30일) | live · `gkg_engine.py` · `GkgEngine._detect_trend`, `trend_label`, `smoothed_ratio` | 그대로 | rising/steady/cooling 판정이 있고 21일 워밍업이 있다. |
| 5% 규칙 | live · `gkg_engine.py` · `SlotCoverage.missing_ratio`, `GkgEngine.gaps`, `GkgEngineConfig.gap_limit = 0.05` | 그대로 | 빠진 슬롯이 5%를 넘으면 판정을 "근거 부족"으로 보류한다. |
| θ 정리(가지치기) | live · `gkg_engine.py` · `TimeDecayWindow.prune`(`threshold`, `prune_every_hours`), `variant_name` | 그대로 | 낮은 점수 키를 지우는 기능이 있다. |
| 엔진 상태 저장·불러오기 | **없음** (`gkg_engine.py`, `gkg_cache.py`, `scripts/` 어디에도 save/load·pickle·checkpoint 없음) | 새로 만듦 | 지금은 재시작할 때마다 전체를 다시 재생한다. live에서는 마지막 상태에서 이어서 돌아야 한다. |
| 근거 기사 저장소 | live · `trendpulse/gkg_evidence.py` · `EvidenceStore`(`track`, `add_article`, `articles_for`) | 그대로 | sqlite에 Top N 키의 근거 기사만 저장한다. 계속 추가되는 흐름에도 맞다. |
| 대시보드 캐시 | live · `trendpulse/gkg_cache.py` · `build_cache`, `ensure_cache`, `fingerprint`, `module_hashes`, `CacheReader` | 고쳐 씀 | 전체 재생 결과를 6시간마다 저장하는 사전 계산 방식이다. 새 슬롯을 덧붙이는 증분 저장이 필요하다. `CacheReader`는 재사용할 수 있다. |
| LLM 연결 | live · `trendpulse/gkg_agent.py` · `ask`, `GkgTools`(`get_top`, `get_key_detail`), `check_citations`, `provider`(LLM_*/UPSTAGE_API_KEY 환경변수) | 그대로 | `CacheReader`만 쓰므로 캐시가 갱신되면 그대로 동작한다. |
| 대시보드 | live · `app_gkg.py` · `create_app`(`/snapshot`, `/state`, `/series`, `/key`, `/ask` 등), `web/templates/gkg.html`, `web/static/gkg.js`, `gkg.css` | 고쳐 씀 | 고정된 과거 구간의 시간 슬라이더용이다. 최신 시각 자동 갱신과 "마지막 수집" 표시가 필요하다. |
| 실험 실행기 | live · `experiments/run_gkg_experiments.py` · `MainRun`, `e5_run`, `summarize_e1`/`e2`/`e4`, `report`; `scripts/gkg_run.py`, `scripts/gkg_app_cache.py` | 그대로 | 2024 고정 구간용 오프라인 실험이다. live에서 손댈 이유가 없다. |
| L0 확인(영어+번역 GKG) | live · `scripts/l0_check.py` · `select_day`, `fetch_list_tail`, `download`, `scan_rows`, `source_lang` | 고쳐 씀 | 하루치 번역 GKG의 `srclc:kor` 행 집계는 여기에만 있다. 15분 수집으로 옮기려면 단위를 바꿔야 한다. |
| 테스트 | live · `tests/` 11개 파일 | 그대로 | 149개 모두 통과(아래 참고). |

### 테스트 실행 결과
- 명령: `.venv/Scripts/python -m unittest discover -s tests` → `Ran 149 tests ... OK`.
- **pytest는 `.venv`에 설치돼 있지 않아 실행하지 못했다** (`No module named pytest`). CLAUDE.md 규칙(새 패키지는 먼저 묻는다)에 따라 설치하지 않았다. pytest 기준 통과 수: [미확인].
- 파일별 테스트 수: test_agent 18, test_algorithms 12, test_api 5, test_v03 15, test_v04 17 (HuffPost, 합계 67) / test_gkg_app 29, test_gkg_data 14, test_gkg_detect 13, test_gkg_engine 13, test_gkg_experiments 7 (GKG, 76) / test_l0_check 6.

## 2. origin/project-verification

이 브랜치는 GKG가 아니라 **GAL(GDELT Global Article List, `gdeltv3/gal/*.gal.json.gz`, 1분 단위 파일)** 을 다룬다. 그래서 코드를 그대로 쓸 수 없고 방식만 가져올 수 있다.

| 기능 | 있는 곳(브랜치·파일·함수) | 그대로 / 고쳐 씀 / 새로 만듦 | 이유 한 줄 |
|---|---|---|---|
| 15분 갱신(refresh) | project-verification · `scripts/refresh_gal.py` · `refresh(days)`, `last_complete_days`; 상태 파일 `data/processed/gdelt/refresh_state.json`(원자적 교체) | 새로 만듦 (상태 파일 원자 교체 방식만 참고) | 실제로는 "최근 N개 완결 UTC 일"을 다시 모으는 일 단위 갱신이다. 15분 주기 스케줄러나 타이머는 없다(`app_gdelt.py`에도 없음). 대상도 GAL이다. |
| 빠진 슬롯 기록 | project-verification · `scripts/fetch_gdelt_gal.py` · `cmd_collect`(슬롯별 `empty_slots`, 404=`absent_404`, `failed`), `cmd_normalize`(연속 빈 슬롯을 `collection_gaps` 구간으로 묶음), `slot_stamps` | 고쳐 씀 | live에는 슬롯 단위 기록(`.missing`, `build_manifest`)이 이미 있다. 연속 구간으로 묶는 표기만 가져온다. |
| 같은 구간 재수집 시 해시 동일 검사 | project-verification · `scripts/refresh_gal.py` · `check()`(collect+normalize 재실행 후 `input_sha256` 비교, 다르면 exit 4); `scripts/fetch_gdelt_gal.py` · `cmd_verify`(정규화 재실행 sha256 비교 + 두 번 재생한 순서·스냅샷 해시 비교) | 고쳐 씀 | live `build_manifest`의 스트림 sha256에 같은 검사를 붙이면 된다. GAL 함수를 직접 부를 수는 없다. |

### mappings/domain_countries_v1.tsv 의 한국(KR) 도메인
TSV에 KR로 직접 적힌 도메인은 5개다.

| 도메인 | 국가 |
|---|---|
| koreatimes.co.kr | KR |
| koreaherald.com | KR |
| joongang.co.kr | KR |
| chosun.com | KR |
| yna.co.kr | KR |

- TSV는 예외 목록이다. 적용 순서는 `fetch_gdelt_gal.py::country_of`가 먼저 TSV를 보고, 없으면 ccTLD 규칙(`.kr`, `co.kr` → KR)을 쓰는 것이다. 따라서 TSV에 없는 `*.kr` 도메인도 KR로 분류된다.
- L0 5번 목록과 비교:
  - `en.yna.co.kr`은 TSV에 없다(`yna.co.kr`만 있다). `country_of`는 `www.`만 떼므로 ccTLD 규칙으로 KR이 된다.
  - `koreajoongangdaily.joins.com`, `koreabizwire.com`은 TSV에 없고, `.com`이라 규칙으로도 KR이 되지 않는다.
