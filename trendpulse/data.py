"""Load a dataset as an ordered article stream.

Three datasets share one ``Article`` shape (see ``DATASETS``):

  eurekalert        (default, science scope) AAAS EurekAlert! research press releases,
                    2001 ~ 2025-03, from the open dataset of Zhang et al. (2025,
                    DataverseNL doi:10.34894/EZO4JE, CC BY-NC 4.0)
  huffpost-science  HuffPost News Category Dataset, category SCIENCE only (2012 ~ 2022)
  huffpost          HuffPost, every category (the v0.2 ~ v0.4 stream)

Pick one with ``load_stream(dataset=...)`` or the TRENDPULSE_DATASET environment
variable. Both sources only have a calendar date per article (no time of day), so
the replay is a *simulation* of a live feed, not real-time collection.

Cleaning rules
  HuffPost (v2): drop empty headlines; when the same link appears more than once keep
    the first occurrence in stream order. Identical headlines with *different* links
    are kept (they can be separate articles, e.g. recurring column titles); their
    count is reported only. Same-day order: reversed file order (file is newest-first).
  EurekAlert! (s1):
    * keep research news only: release types "Peer-Reviewed Publication",
      "Reports and Proceedings" and untyped releases; grant/award, business, book and
      meeting announcements are dropped (their titles are "X receives $2M grant ...")
    * drop dates before 2001-01-01 (placeholder dates such as 1969-12-31 and 17
      isolated 1997~2000 records; the feed is continuous from 2001-06)
    * drop empty titles and repeated links
    * drop a release whose (date, lower-cased title) was already seen: the same
      release cross-posted by several institutions would otherwise count twice
    * same-day order: ascending EurekAlert! id (= posting order on the site)
    * category = the first subject area, second level ("Cell biology"), else top level
    * HTML entities in titles and descriptions are decoded ("Per&#250;" -> "Perú";
      354 titles and ~34k descriptions carry them)
"""
from __future__ import annotations

import gzip
import html
import json
import os
import pickle
from dataclasses import dataclass, field
from pathlib import Path

from .text import SCIENCE_DIGIT_TERMS, SCIENCE_STOPWORDS, STOPWORDS, phrases, tokenize

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
CACHE_DIR = ROOT / "data" / "processed"
# v0.4 names, kept for scripts that import them
RAW_PATH = RAW_DIR / "News_Category_Dataset_v3.json"
CACHE_PATH = CACHE_DIR / "stream_v3.pkl"


@dataclass(slots=True)
class Article:
    idx: int            # position in the stream (0-based); the stream clock
    date: str           # YYYY-MM-DD
    headline: str
    description: str
    category: str
    link: str
    tokens: tuple[str, ...]
    phrases: tuple[str, ...] = ()   # adjacent keyword pairs, used when phrases are enabled


@dataclass(frozen=True)
class DatasetInfo:
    name: str
    label: str              # short Korean label for the UI
    source: str             # citation line for the UI footer and docs
    raw_path: Path
    cache_path: Path
    scope: str              # "science" | "general"  -> which case-study events apply
    default_start: str
    demo: dict = field(default_factory=dict)
    science_tokens: bool = True


DATASETS: dict[str, DatasetInfo] = {
    "eurekalert": DatasetInfo(
        name="eurekalert", label="EurekAlert! 과학 보도자료",
        source="EurekAlert! open dataset (Zhang et al., 2025, DataverseNL doi:10.34894/EZO4JE, CC BY-NC 4.0)",
        raw_path=RAW_DIR / "eurekalert_2025.jsonl.gz",
        cache_path=CACHE_DIR / "stream_eurekalert_s1.pkl",
        scope="science", default_start="2016-01-01",
        # LIGO/Virgo announced the neutron-star merger GW170817 on 2017-10-16: "neutron"
        # enters the Top 20 and the event fills the top of the burst list that day.
        demo={"start_date": "2017-10-01", "until_date": "2017-10-16",
              "keyword": "neutron", "question": "neutron이 왜 순위에 올랐어?"},
    ),
    "huffpost-science": DatasetInfo(
        name="huffpost-science", label="HuffPost SCIENCE 카테고리",
        source="News Category Dataset (Rishabh Misra, CC BY 4.0), category SCIENCE",
        raw_path=RAW_PATH, cache_path=CACHE_DIR / "stream_huffpost_science_s1.pkl",
        scope="science", default_start="2014-01-01",
        demo={"start_date": "2014-01-01", "until_date": "2014-11-20",
              "keyword": "comet", "question": "comet이 왜 순위에 올랐어?"},
    ),
    "huffpost": DatasetInfo(
        name="huffpost", label="HuffPost 전체",
        source="News Category Dataset (Rishabh Misra, CC BY 4.0)",
        raw_path=RAW_PATH, cache_path=CACHE_PATH,
        scope="general", default_start="2016-01-01",
        # Justice Scalia died on 2016-02-13 (the v0.4 presentation scene).
        demo={"start_date": "2016-01-01", "until_date": "2016-02-16",
              "keyword": "scalia", "question": "scalia가 왜 순위에 올랐어?"},
        science_tokens=False,
    ),
}
DEFAULT_DATASET = "eurekalert"

EUREKALERT_TYPES = frozenset({"Peer-Reviewed Publication", "Reports and Proceedings", ""})
EUREKALERT_FIRST_DATE = "2001-01-01"


def dataset_info(name: str | None = None) -> DatasetInfo:
    name = name or os.environ.get("TRENDPULSE_DATASET") or DEFAULT_DATASET
    if name not in DATASETS:
        raise ValueError(f"unknown dataset {name!r}; choose one of {', '.join(DATASETS)}")
    return DATASETS[name]


def _tokenizer(info: DatasetInfo):
    if info.science_tokens:
        return (lambda t: tuple(tokenize(t, SCIENCE_STOPWORDS, SCIENCE_DIGIT_TERMS)),
                lambda t: tuple(phrases(t, SCIENCE_STOPWORDS, SCIENCE_DIGIT_TERMS)))
    return (lambda t: tuple(tokenize(t)), lambda t: tuple(phrases(t)))


# --------------------------------------------------------------------- HuffPost
def _build_huffpost(raw_path: Path, info: DatasetInfo) -> tuple[list[Article], dict]:
    rows = []
    with raw_path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    rows.reverse()  # newest-first file -> oldest-first stream
    # Stable sort guards against any out-of-order lines in the source file.
    rows.sort(key=lambda r: r["date"])
    report = {"dataset": info.name, "raw_rows": len(rows),
              "dropped_empty_headline": 0, "dropped_duplicate_link": 0}
    if info.name == "huffpost-science":
        before = len(rows)
        rows = [r for r in rows if r.get("category") == "SCIENCE"]
        report["dropped_other_category"] = before - len(rows)
    tok, phr = _tokenizer(info)
    seen_links: set[str] = set()
    date_headline: set[tuple[str, str]] = set()
    same_date_headline = 0
    articles: list[Article] = []
    for r in rows:
        headline = (r.get("headline") or "").strip()
        link = (r.get("link") or "").strip()
        if not headline:
            report["dropped_empty_headline"] += 1
            continue
        if link and link in seen_links:
            report["dropped_duplicate_link"] += 1
            continue
        seen_links.add(link)
        key = (r["date"], headline)
        if key in date_headline:
            same_date_headline += 1
        date_headline.add(key)
        articles.append(Article(
            idx=len(articles), date=r["date"], headline=headline,
            description=(r.get("short_description") or "").strip(),
            category=r.get("category", ""), link=link,
            tokens=tok(headline), phrases=phr(headline),
        ))
    report["kept"] = len(articles)
    report["kept_same_date_and_headline_extra"] = same_date_headline
    report["kept_without_tokens"] = sum(1 for a in articles if not a.tokens)
    return articles, report


# --------------------------------------------------------------------- EurekAlert!
def _category(subjects: list[str]) -> str:
    if not subjects:
        return ""
    parts = subjects[0].split("/")
    return parts[1] if len(parts) > 1 else parts[0]


def _build_eurekalert(raw_path: Path, info: DatasetInfo,
                      types: frozenset = EUREKALERT_TYPES) -> tuple[list[Article], dict]:
    """``types``: release types kept (run_science.py S2b passes a wider set)."""
    with gzip.open(raw_path, "rt", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    report = {"dataset": info.name, "raw_rows": len(rows), "dropped_before_2001": 0,
              "dropped_non_research_type": 0, "dropped_empty_headline": 0,
              "dropped_duplicate_link": 0, "dropped_cross_posted": 0}
    rows.sort(key=lambda r: (r["date"], int(r["euid"]) if str(r["euid"]).isdigit() else 0))
    tok, phr = _tokenizer(info)
    seen_links: set[str] = set()
    seen_titles: set[tuple[str, str]] = set()
    articles: list[Article] = []
    for r in rows:
        title = html.unescape(r.get("title") or "").strip()
        if r["date"] < EUREKALERT_FIRST_DATE:
            report["dropped_before_2001"] += 1
            continue
        if (r.get("type") or "") not in types:
            report["dropped_non_research_type"] += 1
            continue
        if not title:
            report["dropped_empty_headline"] += 1
            continue
        link = r.get("link") or ""
        if link and link in seen_links:
            report["dropped_duplicate_link"] += 1
            continue
        seen_links.add(link)
        key = (r["date"], " ".join(title.lower().split()))
        if key in seen_titles:
            report["dropped_cross_posted"] += 1
            continue
        seen_titles.add(key)
        articles.append(Article(
            idx=len(articles), date=r["date"], headline=title,
            description=html.unescape(r.get("description") or ""),
            category=_category(r.get("subjects") or []), link=link,
            tokens=tok(title), phrases=phr(title),
        ))
    report["kept"] = len(articles)
    report["kept_without_tokens"] = sum(1 for a in articles if not a.tokens)
    return articles, report


_BUILDERS = {"eurekalert": _build_eurekalert, "huffpost-science": _build_huffpost,
             "huffpost": _build_huffpost}
_DOWNLOAD_HINT = {"eurekalert": "python scripts/download_data.py",
                  "huffpost-science": "python scripts/download_data.py --dataset huffpost",
                  "huffpost": "python scripts/download_data.py --dataset huffpost"}


def load_stream(raw_path: Path | None = None, cache_path: Path | None = None,
                use_cache: bool = True, dataset: str | None = None) -> list[Article]:
    """Return all articles of ``dataset`` in stream order, using a pickle cache when fresh."""
    return _load(dataset_info(dataset), raw_path, cache_path, use_cache)[0]


def quality_report(raw_path: Path | None = None, cache_path: Path | None = None,
                   dataset: str | None = None) -> dict:
    """Counts of what the cleaning rules removed / kept (see module docstring)."""
    return _load(dataset_info(dataset), raw_path, cache_path, True)[1]


def _load(info: DatasetInfo, raw_path: Path | None, cache_path: Path | None,
          use_cache: bool) -> tuple[list[Article], dict]:
    raw_path = raw_path or info.raw_path
    cache_path = cache_path or info.cache_path
    if not raw_path.exists():
        raise FileNotFoundError(
            f"Dataset '{info.name}' not found at {raw_path}. Run: {_DOWNLOAD_HINT[info.name]}")
    # The cache is stale if the raw data, the tokenizer or this loader changed after it was written.
    sources = [raw_path, Path(__file__).with_name("text.py"), Path(__file__)]
    newest_input = max(p.stat().st_mtime for p in sources)
    if use_cache and cache_path.exists() and cache_path.stat().st_mtime >= newest_input:
        with cache_path.open("rb") as fh:
            return pickle.load(fh)
    built = _BUILDERS[info.name](raw_path, info)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("wb") as fh:
        pickle.dump(built, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return built


def first_index_on_or_after(articles: list[Article], date: str) -> int:
    """Binary search for the first article whose date >= ``date``."""
    lo, hi = 0, len(articles)
    while lo < hi:
        mid = (lo + hi) // 2
        if articles[mid].date < date:
            lo = mid + 1
        else:
            hi = mid
    return lo
