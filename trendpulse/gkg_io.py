"""Readers shared by the live service and the evaluation: the rules file (rules/live_rules_v1.yaml) and
the slim article files. Moved here from gkg_match / gkg_truth (2026-12-01) so that the service path does
not call the evaluation modules; both modules re-export these names unchanged."""
from __future__ import annotations

import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PATH = os.path.join(REPO_ROOT, "rules", "live_rules_v1.yaml")


def read_rule_block(path: str, block: str) -> dict:
    """Scalars of one top-level block of the rules file. "key: value" lines indented 2 spaces
    give "key"; lines indented 4 spaces under a "parent:" line with no value give "parent.key".
    List items and comments are skipped. Minimal reader for this file only (no YAML package
    in the standard library)."""
    out, inside, parent = {}, False, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if re.match(r"^\S", line):
                inside = line.split(":", 1)[0].strip() == block
                parent = None
                continue
            m = re.match(r"^( {2}| {4})(\w+):\s*(.*?)\s*$", line) if inside else None
            if not m:
                continue
            indent, name, val = len(m.group(1)), m.group(2), m.group(3)
            if indent == 2:
                if val == "" or val.startswith("#"):
                    parent = name
                    continue
                parent = None
            elif parent is None:
                continue
            else:
                name = f"{parent}.{name}"
            if val.startswith('"'):
                val = val[1:val.index('"', 1)]
            else:
                val = val.split("#", 1)[0].strip()
                for cast in (int, float):
                    try:
                        val = cast(val)
                        break
                    except ValueError:
                        pass
            out[name] = val
    if not out:
        raise ValueError(f"block {block!r} not found in {path}")
    return out


def index_slim_articles(root: str, start: str, end: str, keys) -> dict:
    """{key: [(ts, url, themes, places, domain, title), ...]} for the given keys, read from slim files
    (themes and places are not carried by GkgArticle). Same key rules as iter_articles
    (gkg.make_keys, default GkgConfig); URLs are not de-duplicated here (event_articles does)."""
    import gzip
    import json
    import os
    from trendpulse.gkg import GkgConfig, list_days, make_keys, ts_to_epoch, FILE_RE
    want, cfg = set(keys), GkgConfig()
    out = {k: [] for k in want}
    for day in list_days(root, start, end):
        d = os.path.join(root, "slim", day)
        for name in sorted(n for n in os.listdir(d) if FILE_RE.match(n)):
            with gzip.open(os.path.join(d, name), "rt", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    ks = [k for k in make_keys(rec, cfg)[0] if k in want]
                    if ks:
                        a = (ts_to_epoch(rec["ts"]), (rec.get("url") or "").strip(), rec.get("themes") or [],
                             rec.get("places") or [], rec.get("domain") or "", rec.get("title") or "")
                        for k in ks:
                            out[k].append(a)
    return out
