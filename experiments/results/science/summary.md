# science-scope 실험 결과 (S0~S2)

- 실행: 2026-12-20 · `python experiments/run_science.py` · 설정: 날짜 감쇠 반감기 7일, θ=0.5, K=20, 두 단어 묶기, 급상승 반감기 비 7, 최소 점수 3
- 사례 판정은 하루가 끝날 때 한 번씩 확인한다(E11은 기사마다). 사건일 0~7일 안 진입 = 성공.

## S0. 데이터 비교

| | EurekAlert! 과학 보도자료 | HuffPost SCIENCE 카테고리 | HuffPost 전체 |
|---|---|---|---|
| 기사 수 (정리 후) | 480,281 | 2,206 | 209,480 |
| 기간 | 2001-02-16 ~ 2025-03-31 | 2012-01-28 ~ 2022-09-03 | 2012-01-28 ~ 2022-09-23 |
| 하루 기사 수 중앙값 2005 | 34 | - | - |
| 하루 기사 수 중앙값 2010 | 61 | - | - |
| 하루 기사 수 중앙값 2014 | 81 | 2.0 | 88 |
| 하루 기사 수 중앙값 2016 | 93 | 1.0 | 93.0 |
| 하루 기사 수 중앙값 2019 | 96.0 | 1 | 6 |
| 하루 기사 수 중앙값 2022 | 99.0 | 1 | 5.5 |
| 하루 기사 수 중앙값 2024 | 102.0 | - | - |
| 요일별 비중 (월~일) | 22 / 21 / 22 / 22 / 10 / 1 / 3 | 10 / 10 / 10 / 10 / 10 / 27 / 24 | 15 / 15 / 15 / 15 / 15 / 12 / 12 |

EurekAlert! 정리: 원본 566,566건 → 연구 외 유형(연구비·수상·기업·도서·학회 안내) 85,402건, 2001년 이전 날짜 27건, 빈 제목 5건, 같은 날 같은 제목(여러 기관 중복 게시) 851건 제거 → **480,281건**.

EurekAlert! 제목 상위 키워드(과학 불용어 적용 후): cancer, risk, patients, disease, brain, health, cells, treatment, heart, drug, children, cell, covid, blood, climate, gene, care, human, therapy, early, light, genetic, breast, change, protein

## S1. 기본 파이프라인 (근사 vs 정확, 순위 성격)

| | EurekAlert! 과학 보도자료 | HuffPost SCIENCE 카테고리 | HuffPost 전체 |
|---|---|---|---|
| 저장 키워드 감소율 (평균) | 98.4% | 99.1% | 98.2% |
| Top 20 구성원 겹침 (평균 / 최저) | 99.72% / 90% | 85.45% / 25% | 97.63% / 80% |
| Top 20 순서 동일 | 88.8% | 3.0% | 52.6% |
| 4주 뒤에도 Top 20에 남는 비율 | 71.9% | 3.2% | 39.2% |
| 근거 얇은(7일 2건 이하) Top 20 비율, 전체 평균 | 4.5% | 99.7% | 32.8% |
| 급상승 Top 10 중 Top 20 밖 키워드 (B0 / B1 / B2) | 36% / 51% / 59% | - / - / - | 41% / 43% / 49% |

**EurekAlert! 과학 보도자료 집계 객체 크기** (근사 / 정확): 2005 0.4 / 6.1 MB (1,863 / 69,459개) · 2010 0.6 / 18.8 MB (2,926 / 181,678개) · 2015 0.8 / 30.2 MB (3,531 / 319,202개) · 2020 0.9 / 53.8 MB (4,390 / 484,355개) · 2024 1.1 / 63.0 MB (5,286 / 642,974개)
**HuffPost SCIENCE 카테고리 집계 객체 크기** (근사 / 정확): 2012 0.0 / 0.1 MB (84 / 904개) · 2012 0.0 / 0.1 MB (93 / 933개) · 2015 0.0 / 0.6 MB (36 / 6,418개) · 2020 0.0 / 0.8 MB (5 / 9,209개)
**HuffPost 전체 집계 객체 크기** (근사 / 정확): 2012 0.9 / 2.9 MB (4,420 / 33,715개) · 2012 0.9 / 2.9 MB (4,313 / 33,945개) · 2015 0.9 / 19.4 MB (4,152 / 197,648개) · 2020 0.1 / 36.5 MB (412 / 353,728개)

마지막 날 Top 20: 
- EurekAlert! 과학 보도자료 (2025-03-31): cancer, risk, disease, brain, ai, health, patients, heart, treatment, cells, cell, system, therapy, u.s., future, drug, adults, technology, data, breakthrough
- HuffPost SCIENCE 카테고리 (2022-09-03): nasa, moon, shot, ruins nasa, new moon, moon rocket, leak ruins, launching, fuel leak, saturday, safety, reschedules artemis, nasa reschedules, moon mission, artemis moon, always
- HuffPost 전체 (2022-09-23): fiona, biden, water, u.s., hurricane, russian, dead, queen, dies, puerto, sept, funniest tweets, storm, body, american, hurricane fiona, category, charged, race, ukrainian

## S2. 과학 사건 사례 평가 (사전 등록 31개)

| 데이터 | 범위 안 사건 | Top 20 | 급상승 B0 (v0.3) | 급상승 B1 (기본) | 급상승 B2 (z) | 7일 동안 언급 0건 |
|---|---|---|---|---|---|---|
| EurekAlert! 과학 보도자료 | 29 | 0/29 | 8/29 | 8/29 | 8/29 | 12 |
| HuffPost SCIENCE 카테고리 | 16 | 7/16 | 3/16 | 3/16 | 3/16 | 9 |
| (참고) HuffPost 전체 · 일반 사건 26개 | 26 | 23/26 | 22/26 | 22/26 | 22/26 | 0 |

### S2b. 탐색 분석 (첫 S2 결과를 본 뒤 추가 — 사전 등록 기준 아님)

| 데이터 | 사건 | Top 20 7일 / 30일 | 급상승 B1 7일 / 30일 | 언급 0건 7일 / 30일 |
|---|---|---|---|---|
| EurekAlert! 과학 보도자료 | 29 | 0 / 3 | 8 / 9 | 12 / 3 |
| EurekAlert! + Business Announcement | 29 | 0 / 4 | 8 / 10 | 11 / 1 |
| HuffPost SCIENCE 카테고리 | 16 | 7 / 7 | 3 / 3 | 9 / 8 |

데이터 범위 밖이라 제외: 복제양 돌리 발표(1997-02-23), 인간 게놈 초안 발표(2000-06-26)

사건별 상세: `casestudies.md`.
