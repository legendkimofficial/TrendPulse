"""Real-world events used by the case-study evaluation and shown as markers on the
dashboard timeline.

(date, expressions, label, group). An event counts as a success when one of its
expressions enters Top 20 within 7 days of the date.

Two lists, one per data family:

GENERAL_EVENTS  (HuffPost, all categories; v0.2 ~ v0.4, E6/E11)
  group "v0.2"    : the 16 events of v0.2; extra expressions were added AFTER seeing
                    the v0.2 results (post-hoc, e.g. "school shooting" for Parkland)
  group "holdout" : 10 events registered on 2026-11-08 before run_sprint3.py was
                    first run (pre-registered, see PROGRESS.md E11)

SCIENCE_EVENTS  (science scope: EurekAlert! / HuffPost SCIENCE; science-scope branch, S2)
  group "science" : 31 events registered on 2026-12-20 BEFORE the science data was
                    opened or any ranking was computed on it (pre-registered).
                    Expressions follow the tokenizer: digits are dropped, so
                    "H1N1" / "COVID-19" / "SARS-CoV-2" become "swine flu" / "covid" /
                    "sars cov". Do not add expressions after seeing results; if you
                    must, put the event in a new group and report it separately.

Each list is *data shared by the experiments and the UI*; changing it changes the
reported numbers, so edit it only together with a re-run of the experiment that
uses it (run_sprint3.py for GENERAL_EVENTS, run_science.py for SCIENCE_EVENTS).
"""
from __future__ import annotations

Event = tuple[str, list[str], str, str]

GENERAL_EVENTS: list[Event] = [
    ("2012-10-29", ["sandy", "hurricane sandy"], "허리케인 샌디 상륙", "v0.2"),
    ("2012-12-14", ["newtown", "sandy hook"], "샌디훅 초등학교 총격", "v0.2"),
    ("2013-04-15", ["boston", "boston marathon"], "보스턴 마라톤 폭탄 테러", "v0.2"),
    ("2013-07-13", ["zimmerman", "george zimmerman"], "짐머먼 무죄 평결", "v0.2"),
    ("2014-03-08", ["malaysia", "malaysia airlines"], "말레이시아항공 MH370 실종", "v0.2"),
    ("2014-08-09", ["ferguson", "michael brown"], "퍼거슨 사건", "v0.2"),
    ("2014-09-30", ["ebola"], "미국 첫 에볼라 확진", "v0.2"),
    ("2015-06-17", ["charleston", "charleston shooting"], "찰스턴 교회 총격", "v0.2"),
    ("2016-02-13", ["scalia", "antonin scalia"], "스캘리아 대법관 사망", "v0.2"),
    ("2016-06-12", ["orlando", "orlando shooting"], "올랜도 나이트클럽 총격", "v0.2"),
    ("2016-06-23", ["brexit"], "브렉시트 국민투표", "v0.2"),
    ("2017-08-12", ["charlottesville"], "샬러츠빌 집회 폭력", "v0.2"),
    ("2018-02-14", ["parkland", "school shooting", "florida school"], "파크랜드 고교 총격", "v0.2"),
    ("2020-03-11", ["coronavirus", "coronavirus pandemic"], "WHO 팬데믹 선언", "v0.2"),
    ("2020-05-25", ["floyd", "george floyd"], "조지 플로이드 사망", "v0.2"),
    ("2022-02-24", ["ukraine", "russia ukraine"], "러시아의 우크라이나 침공", "v0.2"),
    ("2015-11-13", ["paris", "paris attacks"], "파리 테러", "holdout"),
    ("2017-08-25", ["harvey", "hurricane harvey"], "허리케인 하비", "holdout"),
    ("2017-09-20", ["maria", "puerto rico"], "허리케인 마리아", "holdout"),
    ("2017-10-05", ["weinstein", "harvey weinstein"], "와인스타인 보도", "holdout"),
    ("2018-09-16", ["kavanaugh", "brett kavanaugh"], "캐버노 의혹 보도", "holdout"),
    ("2019-04-15", ["notre", "notre dame"], "노트르담 화재", "holdout"),
    ("2019-09-24", ["impeachment", "impeachment inquiry"], "트럼프 탄핵 조사 착수", "holdout"),
    ("2020-01-26", ["kobe", "kobe bryant"], "코비 브라이언트 사망", "holdout"),
    ("2021-01-06", ["capitol", "capitol riot"], "미국 의사당 난입", "holdout"),
    ("2022-06-24", ["roe", "abortion rights"], "로 대 웨이드 판결 폐기", "holdout"),
]

# Registered 2026-12-20, before the EurekAlert! file was opened (see module docstring).
SCIENCE_EVENTS: list[Event] = [
    ("1997-02-23", ["dolly", "cloning", "cloned"], "복제양 돌리 발표", "science"),
    ("2000-06-26", ["genome", "human genome"], "인간 게놈 초안 발표", "science"),
    ("2001-10-04", ["anthrax"], "미국 탄저균 우편 테러", "science"),
    ("2003-02-01", ["columbia", "shuttle"], "컬럼비아호 공중 분해", "science"),
    ("2003-03-12", ["sars"], "WHO 사스 전 세계 경보", "science"),
    ("2004-12-26", ["tsunami"], "인도양 지진해일", "science"),
    ("2005-08-29", ["katrina", "hurricane katrina"], "허리케인 카트리나", "science"),
    ("2006-08-24", ["pluto", "dwarf planet"], "명왕성 왜행성 재분류", "science"),
    ("2009-04-24", ["swine flu", "flu", "pandemic"], "신종플루(H1N1) 발생", "science"),
    ("2010-04-14", ["volcanic ash", "volcano", "iceland"], "아이슬란드 화산재 항공 대란", "science"),
    ("2010-04-20", ["oil spill", "deepwater horizon", "gulf"], "딥워터 호라이즌 기름 유출", "science"),
    ("2011-03-11", ["fukushima", "tsunami", "japan earthquake"], "동일본 대지진·후쿠시마", "science"),
    ("2012-07-04", ["higgs", "higgs boson"], "힉스 입자 발견 발표", "science"),
    ("2012-08-06", ["curiosity", "mars rover"], "큐리오시티 화성 착륙", "science"),
    ("2013-02-15", ["meteor", "chelyabinsk", "meteorite"], "첼랴빈스크 운석", "science"),
    ("2014-08-08", ["ebola"], "에볼라 국제 비상사태", "science"),
    ("2014-11-12", ["rosetta", "philae", "comet"], "필레 혜성 착륙", "science"),
    ("2015-07-14", ["pluto", "new horizons"], "뉴호라이즌스 명왕성 근접", "science"),
    ("2016-02-01", ["zika", "zika virus"], "지카 국제 비상사태", "science"),
    ("2016-02-11", ["gravitational waves", "gravitational wave"], "LIGO 중력파 검출 발표", "science"),
    ("2017-08-21", ["eclipse", "solar eclipse"], "미국 개기일식", "science"),
    ("2017-10-16", ["neutron star", "neutron stars"], "중성자별 병합 관측 발표", "science"),
    ("2018-11-26", ["gene edited", "crispr"], "유전자 편집 아기 발표", "science"),
    ("2019-04-10", ["black hole", "event horizon"], "첫 블랙홀 사진", "science"),
    ("2020-01-30", ["coronavirus", "covid", "novel coronavirus"], "코로나19 국제 비상사태", "science"),
    ("2020-11-30", ["alphafold", "protein folding"], "알파폴드 CASP14", "science"),
    ("2022-05-20", ["monkeypox", "mpox"], "엠폭스 다국가 발생", "science"),
    ("2022-07-12", ["webb", "james webb"], "제임스웹 첫 영상", "science"),
    ("2022-11-30", ["chatgpt", "large language"], "ChatGPT 공개", "science"),
    ("2022-12-13", ["fusion", "ignition", "nuclear fusion"], "핵융합 점화 발표", "science"),
    ("2024-04-08", ["eclipse", "solar eclipse"], "북미 개기일식", "science"),
]

# Backward-compatible name: the v0.2~v0.4 experiments import EVENTS.
EVENTS = GENERAL_EVENTS


def events_as_dicts(events: list[Event] | None = None,
                    first_date: str | None = None, last_date: str | None = None) -> list[dict]:
    """JSON-friendly view sorted by date (the dashboard timeline uses this).
    Events outside [first_date, last_date] are left out (the data cannot show them)."""
    rows = [{"date": d, "exprs": list(e), "label": l, "group": g}
            for d, e, l, g in (GENERAL_EVENTS if events is None else events)
            if (first_date is None or d >= first_date) and (last_date is None or d <= last_date)]
    rows.sort(key=lambda r: r["date"])
    return rows
