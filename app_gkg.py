"""Trend Pulse GKG dashboard (gdelt-gkg branch). The HuffPost app (app.py) is unchanged.

    python app_gkg.py                         -> http://127.0.0.1:5002  live screen (default): 한국 미보도
                                              (cards.json, status.json), 신규 이슈 and 반짝·꾸준 tabs, key detail
                                              and questions (snapshot.json), all in data/gdelt_live
    python app_gkg.py --frozen                live screen from the committed snapshot in data/frozen (cards.json,
                                              snapshot.json, status.json; scripts/freeze_snapshot.py), marked
                                              "고정 스냅샷 · 실시간 아님"; no network, the question box answers offline
    python app_gkg.py --demo                  live screen with made-up DEMO cards and tabs
    python app_gkg.py --archive-2024          earlier validation on the fixed 2024 data (replay, reproducible)
    python app_gkg.py --archive-2024 [--start 2024-09-15 --end 2024-11-14] [--rebuild]   (range shown = default)
    python app_gkg.py --live                  same as the default (kept for compatibility)
    python scripts/gkg_app_cache.py --start 2024-09-15 --end 2024-10-14 --theta 0.5
                                              (adds a θ variant the settings dialog can switch to)
    set LLM_API_KEY=... LLM_BASE_URL=... LLM_MODEL=...   -> any OpenAI-compatible API
    set UPSTAGE_API_KEY=...                   -> Solar agent (when LLM_* is not fully set)
                                              (neither: offline summary; keys only from the environment)

On start the exact cache for the range is reused or rebuilt (one full replay) in
data/gdelt/processed/gkg_cache.sqlite. Every cache file found there (gkg_cache.sqlite,
gkg_cache_theta<θ>.sqlite) is offered as a variant. The pages only read the caches.
The layout and interactions follow the HuffPost v0.4 screen (web/templates/index.html);
the GKG copies are web/templates/gkg.html, web/static/gkg.js and web/static/gkg.css.
"""
from __future__ import annotations

import argparse
import json
import os
import threading

from flask import Flask, jsonify, render_template, request

from trendpulse import webguard
from trendpulse.webguard import body as json_body, text
from trendpulse.gkg import DEFAULT_ROOT, REPO_ROOT
from trendpulse.gkg_agent import ask as gkg_ask
from trendpulse.gkg_agent import public_provider
from trendpulse.gkg_card_view import decorate as decorate_cards
from trendpulse.gkg_cache import KIND_KO, CacheConfig, CacheReader, discover_variants, ensure_cache
from trendpulse.gkg_engine import variant_name

VERSION = "0.4-gkg"            # shown as "Trend Pulse v0.4-gkg" (2024 archive screen)
PORT = 5002
TABS = ("major", "new", "trend")
KINDS = ("all", "P", "O", "L")
GROUPS = ("rising", "cooling", "steady")
RESULTS_JSON = os.path.join(REPO_ROOT, "experiments", "results", "gkg", "results.json")
EVENTS_JSON = os.path.join(REPO_ROOT, "experiments", "gkg_events.json")
SPARK_N = 28            # sparkline / rank-race length in stored snapshots (7 days)


def load_event_catalog(path: str = EVENTS_JSON) -> list[dict]:
    """Presets and timeline marks from the fixed event list (read only)."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        ev = json.load(f)
    out = []
    for group in ("warmup_reference_only", "events"):
        for e in ev.get(group, []):
            out.append({"id": e["id"], "name": e["name"], "time": e["first_report_utc"],
                        "match": e.get("match", []), "types": e.get("types", []),
                        "verified": e.get("verified"), "group": "warmup" if group != "events" else "E2"})
    return sorted(out, key=lambda e: e["time"])


def load_e1(path: str = RESULTS_JSON) -> dict:
    """E1 (θ vs memory and Top-20 overlap) from the experiment results, or a waiting marker."""
    if not os.path.exists(path):
        return {"status": "waiting"}
    try:
        with open(path, encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError) as exc:
        return {"status": "error", "error": str(exc)}
    if "E1" not in res:
        return {"status": "waiting"}
    meta = res.get("meta", {})
    return {"status": "ok", "k": res["E1"].get("k"), "thetas": res["E1"].get("thetas"), "rows": res["E1"]["rows"],
            "command": meta.get("command"), "range": meta.get("range"), "eval_from": meta.get("eval_from"),
            "created_utc": meta.get("created_utc"),
            "stream_sha256": (meta.get("input") or {}).get("stream_sha256")}


def series_payload(reader, keys: list[str], t: int | None) -> dict:
    """/series body: rates per hour of the keys at every stored snapshot up to t (2024 and live)."""
    return reader.series(keys, t)


def key_payload(reader, key: str, t: int | None, limit: int, full: bool) -> dict:
    """/key body: the key's row and evidence at t; ``full`` adds rates, series, entries and
    co-occurring keys. ``reader`` is a CacheReader (2024) or a gkg_live_snapshot.LiveReader (live)."""
    s = reader.snapshot(t)
    out = {"t": s["t"], "key": key, "row": reader.find_row(s, key),
           "evidence": reader.evidence(key, s["articles"], limit=limit)}
    if full:
        ser = reader.series([key], s["t"])
        out.update(rates=reader.rates_at(key, s["t"]), series={"t": ser["t"], **ser["series"][key]},
                   entries=reader.key_events(key, s["t"]),
                   cooccurring=reader.cooccurring(key, s["articles"]))
    return out


def create_app(cache_path: str | None = None, evidence_path: str | None = None, *,
               variants: dict[str, tuple[str, str]] | None = None, default_variant: str | None = None,
               results_path: str = RESULTS_JSON, events_path: str = EVENTS_JSON) -> Flask:
    if variants is None:
        if cache_path is not None:
            variants = {"exact": (cache_path, evidence_path)}
        else:
            variants = discover_variants()
    readers: dict[str, CacheReader] = {}
    for name, (c, e) in variants.items():
        if os.path.exists(c):
            r = CacheReader(c, e)
            readers[variant_name(r.meta["config"].get("theta"))] = r
    if not readers:
        raise FileNotFoundError("no dashboard cache; run python app_gkg.py (builds it) first")
    default = default_variant if default_variant in readers else ("exact" if "exact" in readers else next(iter(readers)))
    catalog = load_event_catalog(events_path)

    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.json.ensure_ascii = False
    webguard.install(app)
    app.config["READER"] = readers[default]
    app.config["READERS"] = readers

    def bad(msg: str, code: int = 400):
        return jsonify({"error": msg}), code

    class BadRequest(ValueError):
        pass

    @app.errorhandler(BadRequest)
    def _bad(exc):
        return bad(str(exc))

    def reader_arg() -> tuple[str, CacheReader]:
        v = request.args.get("v") or default
        if v not in readers:
            raise BadRequest(f"v must be one of {sorted(readers)}")
        return v, readers[v]

    def t_arg():
        raw = request.args.get("t")
        if raw in (None, ""):
            return None
        try:
            return int(raw)
        except ValueError:
            raise BadRequest("t must be epoch seconds")

    def tab_kind():
        tab = request.args.get("tab", "major")
        kind = request.args.get("kind", "all")
        if tab not in TABS:
            raise BadRequest(f"tab must be one of {TABS}")
        if kind not in KINDS:
            raise BadRequest(f"kind must be one of {KINDS}")
        return tab, kind

    def key_arg(raw: str) -> str:
        if len(raw) < 3 or raw[1] != ":" or raw[0] not in "POL":
            raise BadRequest("key must look like P:name, O:name or L:name")
        return raw

    @app.get("/")
    def index():
        return render_template("gkg.html", version=VERSION)

    @app.get("/api/gkg/info")
    def info():
        v, reader = reader_arg()
        m = reader.meta
        return jsonify({
            "version": VERSION, "variant": v, "default_variant": default,
            "variants": [{"name": name, "theta": r.meta["config"].get("theta"), "range": r.meta["range"],
                          "articles": r.meta["articles"], "snapshots": len(r.times), "built_utc": r.meta["built_utc"]}
                         for name, r in readers.items()],
            "range": m["range"], "articles": m["articles"], "snapshots": reader.times,
            "config": m["config"], "engine_config": m["engine_config"],
            "built_utc": m["built_utc"], "build_seconds": m["seconds"], "articles_per_s": m.get("articles_per_s"),
            "peak_rss_mb": m["peak_rss_mb"], "fingerprint": m["fingerprint"], "kinds": KIND_KO,
            "days": m.get("days", []), "events": catalog,
            "solar_enabled": public_provider()["enabled"], "llm": public_provider(),
        })

    @app.get("/api/gkg/snapshot")
    def snapshot():
        v, reader = reader_arg()
        t = t_arg()
        tab, kind = tab_kind()
        s = reader.snapshot(t)
        tb = s["tabs"][tab]
        return jsonify({"t": s["t"], "articles": s["articles"], "variant": s["variant"], "tab": tab,
                        "kind": kind, "window": tb["window"], "status": tb["status"],
                        "status_ko": tb.get("label_ko"), "qualified": tb.get("qualified"),
                        "candidates": tb.get("candidates"),
                        "elapsed_days": tb.get("elapsed_days"), "rows": tb["rows"][kind],
                        "gaps": s["gaps"], "countries": s["countries"], "events": s["events"]})

    @app.get("/api/gkg/state")
    def state():
        """Everything one screen needs at time t: rows with rank changes and sparklines, rail lists,
        KPIs, entry events up to t and (race=1) the rank race of the current list."""
        v, reader = reader_arg()
        t = t_arg()
        tab, kind = tab_kind()
        s = reader.snapshot(t)
        t = s["t"]
        idx = reader.times.index(t)
        tb = s["tabs"][tab]
        rows = [dict(r) for r in tb["rows"][kind]]
        prev_t = reader.prev_time(t)
        prev = reader.ranks(prev_t, tab, kind) if prev_t is not None else None
        exact = readers.get("exact") if v != "exact" else None
        exact_ranks = exact.ranks(t, tab, kind) if exact is not None and t in exact.articles else None
        field = "r72" if tab == "new" else "r168"
        start = reader.times[max(0, idx - SPARK_N + 1)]
        spark = reader.series([r["key"] for r in rows], t, start)["series"] if rows else {}
        gi, last = 0, None
        for i, r in enumerate(rows, 1):
            grp = r.get("group") or ""
            gi = gi + 1 if grp == last else 1
            last = grp
            r["rank"] = gi if tab == "trend" else i
            p = prev.get(r["key"]) if prev is not None else None
            r["prev_rank"] = p[0] if p and p[1] == grp else None
            r["delta"] = None if r["prev_rank"] is None else r["prev_rank"] - r["rank"]
            r["spark"] = spark.get(r["key"], {}).get(field, [])
            if exact_ranks is not None:
                e = exact_ranks.get(r["key"])
                r["exact_rank"] = e[0] if e and e[1] == grp else None
        new_tab = s["tabs"]["new"]
        major_all = {r["key"]: i for i, r in enumerate(s["tabs"]["major"]["rows"]["all"], 1)}
        burst = [{"key": r["key"], "name": r["name"], "kind": r["kind"], "lift": r.get("lift"),
                  "rate": r.get("rate"), "rate_168h": r.get("rate_168h"), "articles_72h": r.get("articles_72h"),
                  "outlets": r.get("outlets"), "evidence": r.get("evidence"), "major_rank": major_all.get(r["key"])}
                 for r in new_tab["rows"]["all"][:10]]
        trend = s["tabs"]["trend"]
        out = {
            "t": t, "idx": idx, "n": len(reader.times), "articles": s["articles"], "variant": s["variant"],
            "tab": tab, "kind": kind, "window": tb["window"], "status": tb["status"],
            "status_ko": tb.get("label_ko"), "elapsed_days": trend.get("elapsed_days"),
            "candidates": tb.get("candidates"), "qualified": new_tab.get("qualified"),
            "rows": rows, "exact_compared": exact_ranks is not None,
            "burst": {"status": new_tab["status"], "rows": burst},
            "events": reader.events_upto(t, 150),
            "kpi": {"articles": s["articles"], "articles_total": reader.meta["articles"], "stats": s.get("stats", {}),
                    "gaps": s["gaps"], "new_status": new_tab["status"], "new_qualified": new_tab.get("qualified"),
                    "new_shown": len(new_tab["rows"]["all"]), "trend_status": trend["status"],
                    "elapsed_days": trend.get("elapsed_days")},
            "countries": s["countries"],
        }
        if request.args.get("race") == "1":
            grp = request.args.get("grp", "rising") if tab == "trend" else ""
            if tab == "trend" and grp not in GROUPS:
                raise BadRequest(f"grp must be one of {GROUPS}")
            try:
                k = max(3, min(int(request.args.get("k", 10)), 10))
            except ValueError:
                raise BadRequest("k must be an integer")
            out["race"] = {**reader.race(t, tab, kind, grp, SPARK_N, k), "grp": grp}
        return jsonify(out)

    @app.get("/api/gkg/series")
    def series():
        v, reader = reader_arg()
        t = t_arg()
        keys = [key_arg(k) for k in request.args.getlist("key")][:5]
        if not keys:
            raise BadRequest("key required (repeat key=... up to 5)")
        return jsonify(series_payload(reader, keys, t))

    @app.get("/api/gkg/search")
    def search():
        v, reader = reader_arg()
        return jsonify({"q": request.args.get("q", ""), "keys": reader.search(request.args.get("q", ""), 20)})

    @app.get("/api/gkg/key")
    def key_detail():
        v, reader = reader_arg()
        t = t_arg()
        key = key_arg(request.args.get("key", ""))
        try:
            limit = max(1, min(int(request.args.get("limit", 20)), 50))
        except ValueError:
            raise BadRequest("limit must be an integer")
        return jsonify(key_payload(reader, key, t, limit, request.args.get("full") == "1"))

    @app.get("/api/gkg/e1")
    def e1():
        return jsonify(load_e1(results_path))

    @app.post("/api/gkg/ask")
    def ask_agent():
        body = json_body()
        q = text(body.get("question"), "question", 1000)
        if not q:
            return bad("question required")
        t = body.get("t")
        try:
            t = int(t) if t not in (None, "") else None
        except (TypeError, ValueError):
            return bad("t must be epoch seconds")
        v = text(body.get("v"), "v", 80) or default
        if v not in readers:
            return bad(f"v must be one of {sorted(readers)}")
        key = text(body.get("key"), "key", 200) or None
        return jsonify(gkg_ask(readers[v], q, t, key))

    return app


LIVE_ROOT = os.path.join(REPO_ROOT, "data", "gdelt_live")
FROZEN_ROOT = os.path.join(REPO_ROOT, "data", "frozen")
FROZEN_FILES = ("cards.json", "snapshot.json", "status.json")
FROZEN_META = "frozen.json"           # written by scripts/freeze_snapshot.py
LIVE_VERSION = "1.0"           # shown as "Trend Pulse v1.0" (the live screen is the 1.0 release)
LIVE_FILTERS = ("uncovered", "all")


def _read_json(path: str):
    """Parsed JSON, or None if the file is missing; a half-written file cannot be read because
    cards.json / status.json are replaced atomically by scripts/gkg_live_update.py."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


LIVE_TABS = ("new", "trend")


def kst_text(iso_utc: str | None) -> str | None:
    """'2026-12-01T12:42:34Z' -> '2026-12-01 21:42 KST' (UTC+9, no DST)."""
    if not iso_utc:
        return None
    from datetime import datetime, timedelta, timezone
    t = datetime.strptime(iso_utc[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return (t + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M") + " KST"


def frozen_info(root: str = FROZEN_ROOT) -> dict:
    """What the --frozen banner shows: data/frozen/frozen.json if present, else status.json's updated_utc.
    ``generated_utc`` = when the live update wrote the snapshot; ``frozen_utc`` = when it was copied."""
    meta = _read_json(os.path.join(root, FROZEN_META)) or {}
    gen = meta.get("generated_utc") or (_read_json(os.path.join(root, "status.json")) or {}).get("updated_utc")
    return {"generated_utc": gen, "generated_kst": kst_text(gen), "frozen_utc": meta.get("frozen_utc"),
            "frozen_kst": kst_text(meta.get("frozen_utc")), "source": meta.get("source")}


class _SnapshotFile:
    """snapshot.json parsed once per version (mtime, size); the file is replaced atomically."""

    def __init__(self, path: str) -> None:
        self.path, self.sig, self.reader = path, None, None

    def get(self):
        from trendpulse.gkg_live_snapshot import LiveReader
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return None
        sig = (st.st_mtime_ns, st.st_size)
        if sig != self.sig:
            self.reader, self.sig = LiveReader(_read_json(self.path)), sig
        return self.reader


def create_live_app(cards_path: str | None = None, status_path: str | None = None, *, demo: bool = False,
                    snapshot_path: str | None = None, frozen: bool = False, frozen_root: str = FROZEN_ROOT) -> Flask:
    """Live mode: the "한국 미보도" tab reads data/gdelt_live/cards.json and status.json; the "신규 이슈" and
    "반짝·꾸준" tabs, key detail (/api/live/key, /api/live/series) and the question box (/api/live/ask)
    read only data/gdelt_live/snapshot.json (all written by scripts/gkg_live_update.py).
    ``demo``: made-up cards and snapshot (gkg_cards.demo_payload, gkg_live_snapshot.demo_snapshot), marked DEMO.
    ``frozen``: the same screen from ``frozen_root`` (data/frozen, committed) with a "고정 스냅샷 · 실시간 아님"
    banner; the question box never calls a model API (offline summary), so no network or key is needed."""
    from trendpulse.gkg_cards import demo_payload
    from trendpulse.gkg_live_snapshot import LiveReader, demo_snapshot
    if demo and frozen:
        raise ValueError("demo and frozen cannot be combined")
    root = frozen_root if frozen else LIVE_ROOT
    cards_path = cards_path or os.path.join(root, "cards.json")
    status_path = status_path or os.path.join(root, "status.json")
    snap_file = _SnapshotFile(snapshot_path or os.path.join(root, "snapshot.json"))
    fz = frozen_info(frozen_root) if frozen else None
    demo_reader = LiveReader(demo_snapshot()) if demo else None
    from trendpulse.gkg_eval import load_posthoc
    major_n = load_posthoc(os.path.join(REPO_ROOT, "rules", "live_rules_posthoc_v1.yaml"))["default"]
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.json.ensure_ascii = False
    webguard.install(app)
    app.config["LIVE_DEMO"] = demo
    app.config["LIVE_FROZEN"] = fz

    def load():
        if demo:
            return demo_payload()
        return _read_json(cards_path), _read_json(status_path)

    def live_reader():
        return demo_reader if demo else snap_file.get()

    from trendpulse.features import alerts, site_keywords
    from trendpulse.gkg_alerts import GkgAlertSource
    alert_lock = threading.RLock()
    alert_source = GkgAlertSource(live_reader)
    if frozen:
        alert_source.monitoring = False
        alert_source.description = ("고정 스냅샷에서 알림 조건을 해석하고 확인할 수 있습니다. "
                                    "새 데이터가 도착하지 않으므로 새 알림은 발생하지 않습니다. "
                                    "조건 해석도 외부 API 없이 처리합니다.")
    app.config["GKG_ALERT_SOURCE"] = alert_source
    app.config["ALERTS"] = alerts.install(app, alert_source, alert_lock, allow_llm=not frozen)
    site_keywords.install(app, allow_network=not frozen)

    @app.before_request
    def refresh_alerts():
        if request.path.startswith("/api/alerts"):
            with alert_lock:
                alert_source.refresh()

    @app.get("/api/live/resolve")
    def resolve_alert_keyword():
        keyword = text(request.args.get("keyword"), "keyword", 200).lower()
        with alert_lock:
            alert_source.refresh()
            return jsonify({"key": alert_source.resolve(keyword)})

    def waiting(**extra):
        return jsonify({"status": "waiting", "demo": demo, "frozen": fz, **extra,
                        "message": ("data/frozen/snapshot.json 없음: python scripts/freeze_snapshot.py 를 먼저 실행" if fz
                                    else "snapshot.json 없음: python scripts/gkg_live_update.py 를 먼저 실행")})

    def key_ok(raw: str) -> bool:
        return len(raw) >= 3 and raw[1] == ":" and raw[0] in "POL"

    @app.get("/")
    def live_index():
        return render_template("gkg_live.html", version=LIVE_VERSION, demo=demo, frozen=fz)

    @app.get("/api/live/status")
    def live_status():
        _, status = load()
        if status is None:
            return jsonify({"status": "waiting", "demo": demo, "frozen": fz,
                            "message": ("data/frozen/status.json 없음: python scripts/freeze_snapshot.py 를 먼저 실행" if fz
                                        else "status.json 없음: python scripts/gkg_live_update.py 를 먼저 실행")})
        return jsonify({**status, "status": "ok", "demo": demo, "frozen": fz})

    @app.get("/api/live/cards")
    def live_cards():
        flt = request.args.get("filter", "uncovered")
        if flt not in LIVE_FILTERS:
            return jsonify({"error": f"filter must be one of {LIVE_FILTERS}"}), 400
        major = request.args.get("major", "1" if flt == "uncovered" else "0") == "1"
        cards, _ = load()
        if cards is None:
            return jsonify({"status": "waiting", "demo": demo, "cards": [], "total": 0, "filter": flt,
                            "major": major, "major_n": major_n})
        allc = decorate_cards(cards.get("cards", []))    # display-only headline / caution / related
        shown = allc if flt == "all" else [c for c in allc if c["korean"]["class"] == "uncovered"]
        hidden = 0
        if flt == "uncovered":
            # post-hoc analysis (rules/live_rules_posthoc_v1.yaml): major events only, most outlets first
            if major:
                kept = [c for c in shown if (c.get("outlets") or 0) >= major_n]
                hidden = len(shown) - len(kept)
                shown = kept
            shown = sorted(shown, key=lambda c: (-(c.get("outlets") or 0), -c["surge_time"], c.get("card_id") or ""))
        return jsonify({"status": "ok", "demo": demo, "filter": flt, "built_utc": cards.get("built_utc"),
                        "total": len(allc), "uncovered": sum(c["korean"]["class"] == "uncovered" for c in allc),
                        "major": major and flt == "uncovered", "major_n": major_n, "hidden": hidden,
                        "cards": shown, "note": cards.get("note")})

    @app.get("/api/live/tab")
    def live_tab():
        tab = request.args.get("tab", "new")
        kind = request.args.get("kind", "all")
        if tab not in LIVE_TABS:
            return jsonify({"error": f"tab must be one of {LIVE_TABS}"}), 400
        if kind not in KINDS:
            return jsonify({"error": f"kind must be one of {KINDS}"}), 400
        reader = live_reader()
        if reader is None:
            return waiting(tab=tab, kind=kind, rows=[])
        snap = reader.snap
        tb = snap["tabs"][tab]
        return jsonify({"status": "ok", "demo": demo, "tab": tab, "kind": kind, "t": snap.get("t"),
                        "t_utc": snap.get("t_utc"), "built_utc": snap.get("built_utc"), "articles": snap.get("articles"),
                        **{k: v for k, v in tb.items() if k != "rows"}, "rows": tb["rows"][kind],
                        "llm": public_provider(offline=bool(fz))})

    @app.get("/api/live/key")
    def live_key():
        key = request.args.get("key", "")
        if not key_ok(key):
            return jsonify({"error": "key must look like P:name, O:name or L:name"}), 400
        try:
            limit = max(1, min(int(request.args.get("limit", 20)), 50))
        except ValueError:
            return jsonify({"error": "limit must be an integer"}), 400
        reader = live_reader()
        if reader is None:
            return waiting(key=key)
        out = key_payload(reader, key, None, limit, request.args.get("full") == "1")
        out["hourly"] = reader.hourly([key])
        return jsonify({**out, "status": "ok", "demo": demo})

    @app.get("/api/live/series")
    def live_series():
        keys = [k for k in request.args.getlist("key")][:5]
        if not keys or not all(key_ok(k) for k in keys):
            return jsonify({"error": "key required (repeat key=... up to 5), like P:name"}), 400
        reader = live_reader()
        if reader is None:
            return waiting(keys=keys)
        return jsonify({**series_payload(reader, keys, None), "hourly": reader.hourly(keys),
                        "status": "ok", "demo": demo})

    @app.post("/api/live/ask")
    def live_ask():
        body = json_body()
        q = text(body.get("question"), "question", 1000)
        if not q:
            return jsonify({"error": "question required"}), 400
        reader = live_reader()
        if reader is None or reader.t is None:
            return waiting()
        key = text(body.get("key"), "key", 200) or None
        return jsonify({**gkg_ask(reader, q, None, key, offline=frozen), "demo": demo})

    return app


# The fixed 2024 data. The cache fingerprint includes the config, so the default range must be written
# out (start=None would not match the cache built with --start/--end and would start a full replay).
ARCHIVE_RANGE = ("2024-09-15", "2024-11-14")


def parse_args(argv=None):
    """(args, mode) with mode "live" (the default, also --live), "demo", "frozen" or "archive" (--archive-2024)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archive-2024", dest="archive", action="store_true",
                    help="earlier validation screen on the fixed 2024 data (replay; the default is the live screen)")
    ap.add_argument("--start", default=ARCHIVE_RANGE[0], help=f"--archive-2024: first day (default {ARCHIVE_RANGE[0]})")
    ap.add_argument("--end", default=ARCHIVE_RANGE[1], help=f"--archive-2024: last day (default {ARCHIVE_RANGE[1]})")
    ap.add_argument("--theta", type=float, default=None,
                    help="--archive-2024: deletion threshold of the default variant (default: exact)")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--rebuild", action="store_true", help="--archive-2024: force a new full replay")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", PORT)))
    ap.add_argument("--live", action="store_true", help="the live screen (the default; kept for compatibility)")
    ap.add_argument("--demo", action="store_true", help="live screen with made-up cards to check it (DEMO)")
    ap.add_argument("--frozen", action="store_true",
                    help="live screen from the committed snapshot in data/frozen (no network, no LLM key)")
    args = ap.parse_args(argv)
    if args.archive and (args.live or args.demo or args.frozen):
        ap.error("--archive-2024 cannot be combined with --live, --demo or --frozen")
    if args.frozen and (args.live or args.demo):
        ap.error("--frozen cannot be combined with --live or --demo")
    return args, ("archive" if args.archive else "demo" if args.demo else "frozen" if args.frozen else "live")


def main(argv=None) -> None:
    args, mode = parse_args(argv)
    if mode == "frozen":
        missing = [n for n in FROZEN_FILES if not os.path.exists(os.path.join(FROZEN_ROOT, n))]
        if missing:
            raise SystemExit(f"data/frozen 에 {', '.join(missing)} 없음: python scripts/freeze_snapshot.py 를 먼저 실행")
        app = create_live_app(frozen=True)
        fz = app.config["LIVE_FROZEN"]
        print(f"Trend Pulse GKG 고정 스냅샷 ({fz['generated_kst']}, 실시간 아님): http://127.0.0.1:{args.port}")
        app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
        return
    if mode != "archive":
        app = create_live_app(demo=args.demo)
        print(f"Trend Pulse GKG live{' DEMO' if args.demo else ''}: http://127.0.0.1:{args.port}")
        app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
        return
    cfg = CacheConfig(start=args.start, end=args.end, theta=args.theta)
    meta = ensure_cache(cfg, root=args.root, rebuild=args.rebuild)
    app = create_app(default_variant="exact" if args.theta is None else f"theta={args.theta:g}")
    for name, r in app.config["READERS"].items():
        if r.meta["range"] != meta["range"]:
            print(f"note: variant {name} covers {r.meta['range']} (default covers {meta['range']})")
    print(f"Trend Pulse GKG: http://127.0.0.1:{args.port}")
    app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
