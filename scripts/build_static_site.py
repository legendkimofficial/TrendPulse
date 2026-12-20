"""Write the frozen-snapshot screen as a static web copy (for GitHub Pages).

    python scripts/build_static_site.py                 # -> build/site/
    python scripts/build_static_site.py --out DIR

It runs the same Flask app as ``python app_gkg.py --frozen`` in-process (no server, no network) and
saves what the page reads as files:

    index.html                      gkg_live.html with static_site=True (relative paths, no question box,
                                    no alert / site tools, which need the server)
    static/                         style.css, gkg_live.css, gkg_live.js
    data/status.json                /api/live/status
    data/cards_{filter}_{0|1}.json  /api/live/cards for each filter and major-only switch
    data/tab_{tab}_{kind}.json      /api/live/tab for both tabs and each kind
    data/key/{fnv1a(key)}.json      /api/live/key?full=1&limit=20 for every key in the tabs and the keys
                                    shown next to them ("함께 나온 키")
    site.json                       what was built, from which snapshot files (SHA-256)

The JavaScript maps the API paths to these files when <body data-static="1">. Publishing is a copy of the
folder to the gh-pages branch (README, "웹에서 보기").
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import render_template  # noqa: E402

import app_gkg  # noqa: E402

ASSETS = ("style.css", "gkg_live.css", "gkg_live.js")
KEY_QUERY = {"full": "1", "limit": "20"}      # what gkg_live.js asks for in selectKey()


def fnv1a(text: str) -> str:
    """FNV-1a 32-bit over UTF-8 as 8 hex digits; gkg_live.js fnv1a() gives the same name."""
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _write(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def build(out: str, frozen_root: str = app_gkg.FROZEN_ROOT) -> dict:
    """Write the site into ``out`` (emptied first) and return the site.json summary."""
    app = app_gkg.create_live_app(frozen=True, frozen_root=frozen_root)
    client = app.test_client()

    def get(path, **query):
        r = client.get(path, query_string=query)
        if r.status_code != 200:
            raise RuntimeError(f"{path} {query} -> HTTP {r.status_code}")
        return r.get_json()

    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, "static"))
    with app.test_request_context("/"):
        html = render_template("gkg_live.html", version=app_gkg.LIVE_VERSION, demo=False,
                               frozen=app.config["LIVE_FROZEN"], static_site=True)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    for name in ASSETS:
        shutil.copyfile(os.path.join(app_gkg.REPO_ROOT, "web", "static", name), os.path.join(out, "static", name))
    open(os.path.join(out, ".nojekyll"), "w").close()     # serve files as they are

    data = os.path.join(out, "data")
    status = get("/api/live/status")
    if status.get("status") != "ok":
        raise RuntimeError(f"frozen snapshot not readable: {status.get('message')}")
    _write(os.path.join(data, "status.json"), status)
    cards = {}
    for flt in app_gkg.LIVE_FILTERS:
        for major in ("0", "1"):
            d = get("/api/live/cards", filter=flt, major=major)
            _write(os.path.join(data, f"cards_{flt}_{major}.json"), d)
            cards[f"{flt}_{major}"] = len(d["cards"])
    keys: list[str] = []
    for tab in app_gkg.LIVE_TABS:
        for kind in app_gkg.KINDS:
            d = get("/api/live/tab", tab=tab, kind=kind)
            _write(os.path.join(data, f"tab_{tab}_{kind}.json"), d)
            keys += [r["key"] for r in d.get("rows", [])]
    listed = list(dict.fromkeys(keys))
    details = {}
    for key in listed:
        details[key] = get("/api/live/key", key=key, **KEY_QUERY)
    for d in list(details.values()):          # one step out: the "함께 나온 키" chips are clickable
        for k, _ in d.get("cooccurring", {}).get("keys", []):
            if k not in details:
                details[k] = get("/api/live/key", key=k, **KEY_QUERY)
    names = {}
    for key, d in details.items():
        name = fnv1a(key)
        if names.setdefault(name, key) != key:
            raise RuntimeError(f"file name collision: {key!r} and {names[name]!r}")
        _write(os.path.join(data, "key", name + ".json"), d)

    fz = app.config["LIVE_FROZEN"]
    summary = {
        "built_by": "python scripts/build_static_site.py",
        "snapshot_generated_kst": fz.get("generated_kst"),
        "inputs_sha256": {n: _sha256(os.path.join(frozen_root, n))
                          for n in ("cards.json", "status.json", "snapshot.json")},
        "cards": cards, "listed_keys": len(listed), "key_files": len(details),
    }
    _write(os.path.join(out, "site.json"), summary)
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(app_gkg.REPO_ROOT, "build", "site"))
    args = ap.parse_args(argv)
    s = build(args.out)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(args.out) for f in fs)
    print(f"wrote {args.out}: cards {s['cards']}, keys {s['listed_keys']} listed / {s['key_files']} files, "
          f"{size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
