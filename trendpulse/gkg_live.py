"""Live GKG: read one 15-minute slim file at a time, and save / load the whole engine state.

SlotReader
----------
  The per-file form of ``gkg.iter_articles``: same parsing, same URL de-duplication, same
  article numbering, but the URL hash set, the next ``idx`` and the counters persist between
  calls (and in the state file), so feeding day 1 then day 2 gives exactly the articles one
  ``iter_articles(day1, day2)`` would give.

State file
----------
  ``save_state`` writes one pickle of **plain builtins only** (dict, list, tuple, set,
  bytearray, bytes, str, int, float, bool, None); ``load_state`` reads it with an unpickler
  that refuses every class lookup, so a state file cannot run code when loaded.
  Contents: format version, stream name, last processed slot, GkgConfig, GkgEngineConfig,
  every TimeDecayWindow (scores, reference time, Top M, pending keys, prune clock, counters),
  ActivityTracker, SlotCoverage, engine counters / batch clock / detection memory, and the
  reader (URL hash table bytes, next idx, counters).
  Writing goes to ``<path>.tmp`` (flushed, fsynced) and then ``os.replace`` (atomic).

  The state is taken mid-stream: ``finish()`` is NOT called before saving, so the open
  batch (the last slot's ts) stays open and is closed by the next slot's first article,
  exactly as in one continuous run. Consequence: the latest slot is not in a snapshot until
  the next slot arrives (snapshots are hourly in stream time anyway).

  Live engines must not use the evidence store (``evidence_path`` must be None): its sqlite
  file is not part of the state.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import pickle
from array import array
from dataclasses import asdict

from trendpulse.gkg import (GkgArticle, GkgConfig, U64Set, h64, make_keys, ts_to_epoch)
from trendpulse.gkg_engine import (ActivityTracker, GkgEngine, GkgEngineConfig, KeyActivity)

STATE_VERSION = 1
_ENGINE_SKIP = {"config", "windows", "evidence", "on_snapshot", "_w72", "_w168", "_w720",
                "coverage", "activity", "half_lives", "interval"}


# --------------------------------------------------------------------------- reader
class SlotReader:
    COUNTERS = ("files_read", "lines", "bad_lines", "articles", "duplicate_urls", "empty_urls",
                "self_orgs_dropped", "country_orgs_dropped", "ts_out_of_order")

    def __init__(self, config: GkgConfig | None = None) -> None:
        self.config = config or GkgConfig()
        self.seen = U64Set(1 << 16) if self.config.dedup_urls else None
        self.idx = 0
        self.last_ts = -1
        self.stats = {k: 0 for k in self.COUNTERS}

    def read(self, path: str) -> list[GkgArticle]:
        """Articles of one HHMM.jsonl.gz file, in file order (same rules as iter_articles)."""
        cfg, st, out = self.config, self.stats, []
        with open(path, "rb") as fh:
            text = gzip.decompress(fh.read()).decode("utf-8")
        st["files_read"] += 1
        for line in text.splitlines():
            if not line.strip():
                continue
            st["lines"] += 1
            try:
                rec = json.loads(line)
                ts = ts_to_epoch(rec["ts"])
            except (ValueError, KeyError, TypeError):
                st["bad_lines"] += 1
                continue
            url = (rec.get("url") or "").strip()
            if self.seen is not None:
                if not url:
                    st["empty_urls"] += 1
                elif not self.seen.add(h64(url)):
                    st["duplicate_urls"] += 1
                    continue
            keys, countries, dropped, cdropped = make_keys(rec, cfg)
            st["self_orgs_dropped"] += dropped
            st["country_orgs_dropped"] += cdropped
            if ts < self.last_ts:
                st["ts_out_of_order"] += 1
            self.last_ts = ts
            tone = rec.get("tone")
            out.append(GkgArticle(idx=self.idx, ts=ts, domain=rec.get("domain") or "", url=url,
                                  title=rec.get("title") or "", keys=keys, countries=countries,
                                  tone=float(tone) if tone is not None else None))
            self.idx += 1
            st["articles"] += 1
        return out

    def to_state(self) -> dict:
        seen = None
        if self.seen is not None:
            seen = {"table": self.seen._t.tobytes(), "mask": self.seen._mask, "n": self.seen._n}
        return {"config": asdict(self.config), "seen": seen, "idx": self.idx,
                "last_ts": self.last_ts, "stats": dict(self.stats)}

    @classmethod
    def from_state(cls, s: dict) -> "SlotReader":
        r = cls(GkgConfig(**s["config"]))
        if s["seen"] is not None:
            t = array("Q")
            t.frombytes(s["seen"]["table"])
            r.seen._t, r.seen._mask, r.seen._n = t, s["seen"]["mask"], s["seen"]["n"]
        r.idx, r.last_ts, r.stats = s["idx"], s["last_ts"], dict(s["stats"])
        return r


# --------------------------------------------------------------------------- engine state
def engine_to_state(eng: GkgEngine) -> dict:
    if eng.evidence is not None:
        raise ValueError("live engine state does not include the evidence store; use evidence_path=None")
    act = None
    if eng.activity is not None:
        a = eng.activity
        act = {"window_hours": a.window_hours, "activate_score": a.activate_score,
               "max_outlets": a.max_outlets, "activations": a.activations, "swept": a.swept,
               "items": {k: ([list(h) for h in v.hours], dict(v.outlets)) for k, v in a.items.items()}}
    return {
        "config": asdict(eng.config),
        "windows": [[name, variant, dict(w.__dict__)] for (name, variant), w in eng.windows.items()],
        "coverage": dict(eng.coverage.__dict__),
        "activity": act,
        "engine": {k: v for k, v in eng.__dict__.items() if k not in _ENGINE_SKIP},
    }


def engine_from_state(s: dict) -> GkgEngine:
    cfg = GkgEngineConfig(**{k: _tuplify(v) if isinstance(v, list) else v for k, v in s["config"].items()})
    eng = GkgEngine(cfg)
    names = [[n, v] for (n, v) in eng.windows]
    if names != [[n, v] for n, v, _ in s["windows"]]:
        raise ValueError("window layout in the state does not match its config")
    for name, variant, d in s["windows"]:
        eng.windows[(name, variant)].__dict__.update(d)
    eng.coverage.__dict__.update(s["coverage"])
    if s["activity"] is not None:
        a = eng.activity
        sa = s["activity"]
        a.window_hours, a.activate_score, a.max_outlets = sa["window_hours"], sa["activate_score"], sa["max_outlets"]
        a.activations, a.swept = sa["activations"], sa["swept"]
        items = {}
        for k, (hours, outlets) in sa["items"].items():
            ka = KeyActivity()
            ka.hours, ka.outlets = [list(h) for h in hours], dict(outlets)
            items[k] = ka
        a.items = items
    eng.__dict__.update(s["engine"])
    return eng


def _tuplify(x):
    return tuple(_tuplify(i) if isinstance(i, list) else i for i in x)


# --------------------------------------------------------------------------- file I/O
class _PlainUnpickler(pickle.Unpickler):
    def find_class(self, module, name):  # noqa: D401
        raise pickle.UnpicklingError(f"state file may not reference {module}.{name}")


def dumps_state(engine: GkgEngine, reader: SlotReader, meta: dict) -> bytes:
    payload = {"version": STATE_VERSION, "meta": dict(meta), "engine": engine_to_state(engine),
               "reader": reader.to_state()}
    data = pickle.dumps(payload, protocol=5)
    _PlainUnpickler(io.BytesIO(data)).load()          # refuse to write anything we could not read back
    return data


def loads_state(data: bytes) -> tuple[GkgEngine, SlotReader, dict]:
    payload = _PlainUnpickler(io.BytesIO(data)).load()
    if payload.get("version") != STATE_VERSION:
        raise ValueError(f"state version {payload.get('version')} != {STATE_VERSION}")
    return engine_from_state(payload["engine"]), SlotReader.from_state(payload["reader"]), payload["meta"]


def save_state(path: str, engine: GkgEngine, reader: SlotReader, meta: dict) -> int:
    """Atomic write (tmp + fsync + replace). Returns the file size in bytes."""
    data = dumps_state(engine, reader, meta)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return len(data)


def load_state(path: str) -> tuple[GkgEngine, SlotReader, dict]:
    with open(path, "rb") as f:
        return loads_state(f.read())


def state_digest(engine: GkgEngine, reader: SlotReader | None = None) -> str:
    """SHA-256 of a canonical JSON of the state (sets sorted, bytes hex) for equality checks."""
    s = {"engine": engine_to_state(engine), "reader": reader.to_state() if reader else None}
    return hashlib.sha256(json.dumps(_canon(s), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _canon(x):
    if isinstance(x, dict):
        return {str(k): _canon(v) for k, v in x.items()}
    if isinstance(x, (set, frozenset)):
        return sorted((_canon(v) for v in x), key=repr)
    if isinstance(x, (list, tuple)):
        return [_canon(v) for v in x]
    if isinstance(x, (bytes, bytearray)):
        return hashlib.sha256(bytes(x)).hexdigest()
    if isinstance(x, float):
        return repr(x)
    return x
