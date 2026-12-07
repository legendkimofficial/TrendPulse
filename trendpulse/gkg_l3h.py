"""Human-only judgment sample L3h (step 14), for scoring post-hoc v3 (rules/live_rules_posthoc_v3.yaml).

Population: events of a frozen evaluation file (eval_2026-11-30.json, the run the L3 sample came from)
whose 7-day window is closed, any class, minus the events already in judge/L3_final.csv.
Draw (one random.Random(seed), in this order): 15 of the major events (overseas outlets >= N, posthoc v1
screen default 50), then 15 of the other events; each stratum sorted by event id before drawing.
Rows (sorted by event id) give the person only what is needed to search Naver themselves: event id,
surge date (KST), 3 representative English titles, the judgment period (KST dates surge - 1 day ..
surge + 7 days) and empty judgment / memo columns. No key names, search terms, classes or LLM output.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
D = 86400
SEED = 20261201
COLUMNS = ["구분", "사건_id", "surge_날짜(KST)", "en_제목1", "en_제목2", "en_제목3", "판정_기간(KST)",
           "판정(보도 있음/없음)", "메모"]


def parse_utc(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def sample(events: list[dict], exclude_ids, major_n: int, seed: int = SEED, n_major: int = 15,
           n_rest: int = 15) -> list[tuple[dict, str]]:
    """[(event, label)] sorted by event id; label "주요(N=..)" or "나머지"."""
    excl = set(exclude_ids)
    pop = sorted((e for e in events if e.get("window_closed") and e["event_id"] not in excl),
                 key=lambda e: e["event_id"])
    major = [e for e in pop if (e.get("outlets") or 0) >= major_n]
    rest = [e for e in pop if (e.get("outlets") or 0) < major_n]
    rng = random.Random(seed)
    a = rng.sample(major, min(n_major, len(major)))
    b = rng.sample(rest, min(n_rest, len(rest)))
    out = [(e, f"주요(N={major_n})") for e in a] + [(e, "나머지") for e in b]
    return sorted(out, key=lambda x: x[0]["event_id"])


def period_kst(surge: float) -> str:
    a = datetime.fromtimestamp(surge - D, KST).date()
    b = datetime.fromtimestamp(surge + 7 * D, KST).date()
    return f"{a} ~ {b}"


def rows(drawn: list[tuple[dict, str]], titles: dict[str, list[str]]) -> list[dict]:
    """titles: {event_id: up to 3 English titles}."""
    out = []
    for e, lab in drawn:
        s = parse_utc(e["surge_time_utc"])
        t = (titles.get(e["event_id"]) or []) + ["", "", ""]
        out.append({"구분": lab, "사건_id": e["event_id"],
                    "surge_날짜(KST)": datetime.fromtimestamp(s, KST).strftime("%Y-%m-%d %H:%M"),
                    "en_제목1": t[0], "en_제목2": t[1], "en_제목3": t[2], "판정_기간(KST)": period_kst(s),
                    "판정(보도 있음/없음)": "", "메모": ""})
    return out
