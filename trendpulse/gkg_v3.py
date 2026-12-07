"""Scoring of the human-only sample L3h against v1 (names), v2 (place + theme) and v3 (LLM Korean terms +
Google News Korea period search), rules/live_rules_posthoc_v3.yaml.

Verdicts are 보도 있음 / 보도 없음:
  v1, v2   class of the frozen run != none_within_7d  -> 보도 있음
  v3       Google News search status ok and union count >= min_articles -> 보도 있음;
           no valid LLM term -> 보도 없음 (counted as llm_failed); a search that never worked -> not_checked
           (left out of the v3 matrix and reported).
Human judgments: 보도 있음 / 보도 없음 are scored; 애매 rows are excluded (listed); any other value stops.
Groups: 전체, 주요 (label starts with 주요), 나머지.
"""
from __future__ import annotations

COVERED, NOT_COVERED, UNSURE = "보도 있음", "보도 없음", "애매"
NOT_CHECKED = "not_checked"
GROUPS = (("all", "전체"), ("major", "주요"), ("rest", "나머지"))


def verdict_class(cls: str) -> str:
    return NOT_COVERED if cls == "none_within_7d" else COVERED


def verdict_v3(terms: dict, search: dict | None, min_articles: int = 1) -> tuple[str, str]:
    """(verdict, note). ``terms``: CardLlm.korean_terms result; ``search``: recheck_terms result or None."""
    if terms.get("status") != "ok":
        return NOT_COVERED, "llm_failed"
    if not search or search.get("status") != "ok":
        return NOT_CHECKED, "search_failed"
    return (COVERED if search["count"] >= min_articles else NOT_COVERED), "ok"


def human_judgments(rows: list[dict], col: str = "판정(보도 있음/없음)") -> tuple[dict, list[str]]:
    """({event_id: 보도 있음 | 보도 없음}, [excluded 애매 ids]); ValueError on an empty or unknown value."""
    out, unsure = {}, []
    for r in rows:
        v = " ".join((r.get(col) or "").split())
        if v == UNSURE:
            unsure.append(r["사건_id"])
        elif v in (COVERED, NOT_COVERED):
            out[r["사건_id"]] = v
        else:
            raise ValueError(f"{r['사건_id']}: judgment {v!r} is not {COVERED} / {NOT_COVERED} / {UNSURE}")
    return out, unsure


def confusion(pairs) -> dict:
    """pairs: [(human, method)]; pairs whose method verdict is not_checked are counted, not scored."""
    scored = [(h, v) for h, v in pairs if v != NOT_CHECKED]
    tp = sum(1 for h, v in scored if h == COVERED and v == COVERED)
    fn = sum(1 for h, v in scored if h == COVERED and v == NOT_COVERED)
    fp = sum(1 for h, v in scored if h == NOT_COVERED and v == COVERED)
    tn = sum(1 for h, v in scored if h == NOT_COVERED and v == NOT_COVERED)
    n = len(scored)
    return {"n": n, "not_checked": len(pairs) - n, "tp": tp, "fn": fn, "fp": fp, "tn": tn,
            "recall": tp / (tp + fn) if tp + fn else None, "specificity": tn / (tn + fp) if tn + fp else None,
            "accuracy": (tp + tn) / n if n else None}


def in_group(label: str, group: str) -> bool:
    if group == "all":
        return True
    return label.startswith("주요") if group == "major" else not label.startswith("주요")


def score(rows: list[dict], methods=("v1", "v2", "v3")) -> dict:
    """rows: [{"label", "human", "v1", "v2", "v3"}] -> {method: {group: confusion}}."""
    return {m: {g: confusion([(r["human"], r[m]) for r in rows if in_group(r["label"], g)]) for g, _ in GROUPS}
            for m in methods}
