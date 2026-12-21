"""One live update of the en / ko GKG engines, then exit (run it every 15 minutes from outside).

For each stream (en = overseas English GKG, ko = srclc:kor rows of the translation GKG):
  1. load data/gdelt_live/state/<stream>.pkl (trendpulse/gkg_live.py; first run: --init-start)
  2. read the newest slot from lastupdate.txt / lastupdate-translation.txt
  3. every slot after the state's last processed slot up to the newest (at most --max-days,
     default 7, per run) is fetched with scripts/gkg_streams.py (do_slot: same filters, 404 ->
     .missing, translation zips hashed into raw_manifest.jsonl and deleted) unless its slim
     file or .missing mark already exists, then fed to the engine in time order
  4. the state is saved atomically.

A slot is fed at most once: only slots strictly after ``last_slot`` are read, and
``last_slot`` advances only after a slot was fed (or found .missing).

Late slots (step 12 follow-up): GDELT sometimes publishes a 15-minute file after a later one, so a
slot can be 404 (.missing) when first asked and appear later. Every run first asks again for each
.missing slot of the last 24 hours before the server's newest slot (retry_missing). A slot that is
there now is fed only if no later slot has been fed yet (every processed slot after it is .missing
too), so the engine still receives articles in time order; its .missing mark becomes a slim file.
Otherwise it is downloaded to <stream>/late/ (not slim/, which holds exactly what the engine was fed),
the engine is not changed, and <stream>/late_slots.jsonl records it as "늦게 도착, 미반영"
(status late_not_applied). Both cases are also in the run report (missing_retry).

A slot whose download failed (not 404) stops that stream at that slot; the next run retries it.
An OS lock on data/gdelt_live/live_update.lock.guard keeps two runs from overlapping, including long
catch-ups. live_update.lock records its owner; a dead owner's metadata can be recovered immediately,
and metadata without a PID after --stale-minutes (default 30). A live owner's lock is never reclaimed
because of its age. The guard file stays on disk; the OS releases its lock when the process exits.

  python scripts/gkg_live_update.py --init-start 2026-11-27      # first run (no state yet)
  python scripts/gkg_live_update.py                              # every later run

Writes experiments/results/gkg/live/live_update_<UTC time>.json. At the end (unless --no-cards)
the en state is turned into dashboard cards (trendpulse/gkg_cards.py: event grouping, Google News
Korea period search of at most --recheck-max events (default 0 = off) -> 보도 추정 / 미보도 추정; the ko stream is
collected for reproducing the evaluation only and is not used by the cards; with
UPSTAGE_API_KEY set and no --no-llm, Solar Korean search terms for the recheck and Korean card
summaries, trendpulse/gkg_llm.py, at most 50 calls each per run), the en state
into the 신규 이슈 / 반짝·꾸준 tab snapshot with evidence, hourly counts and rate history
(trendpulse/gkg_live_snapshot.py), and data/gdelt_live/cards.json, snapshot.json and status.json
are written atomically (python app_gkg.py reads only these files).
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import gkg_streams as gs  # noqa: E402
from trendpulse.gkg_engine import GkgEngine, GkgEngineConfig  # noqa: E402
from trendpulse.gkg_live import SlotReader, load_state, save_state  # noqa: E402

SLOT = timedelta(minutes=15)
LASTUPDATE = {"en": "lastupdate.txt", "ko": "lastupdate-translation.txt"}
STALE_MINUTES = 30.0      # recovery age for legacy lock metadata without a readable owner PID
RETRY_HOURS = 24          # .missing slots this recent are asked for again on every run


class LockBusy(RuntimeError):
    pass


def pid_alive(pid: int) -> bool:
    """True if a process with this id is running. Windows: OpenProcess + GetExitCodeProcess
    (os.kill(pid, 0) would send CTRL_C_EVENT there); elsewhere os.kill(pid, 0)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        k32.CloseHandle.restype = wintypes.BOOL
        h = k32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() != 87          # ERROR_INVALID_PARAMETER: no such process
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True                              # uncertain ownership: do not steal the lock
            return code.value == 259                      # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_pid(path: str) -> int | None:
    """The pid written in a lock file ("pid <n> at <time>"), or None."""
    try:
        with open(path, encoding="utf-8") as f:
            parts = f.read().split()
        return int(parts[1]) if len(parts) > 1 and parts[0] == "pid" else None
    except (OSError, ValueError):
        return None


class Lock:
    """OS-backed exclusion plus owner metadata, with legacy stale-lock recovery.

    The guard is never unlinked: deleting an OS-locked file could let a contender lock a different
    inode on POSIX. A unique metadata token prevents a former owner from deleting a replacement.
    """

    def __init__(self, path: str, stale_minutes: float = STALE_MINUTES, stale_hours: float | None = None) -> None:
        self.path = path
        self.stale = stale_hours * 3600 if stale_hours is not None else stale_minutes * 60
        self.held = False
        self._guard = None
        self._owner = None

    def _acquire_guard(self):
        guard = open(self.path + ".guard", "a+b")
        try:
            guard.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            guard.close()
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise LockBusy(f"another update is running (lock {self.path})") from exc
            raise
        self._guard = guard

    def _release_guard(self):
        guard, self._guard = self._guard, None
        if guard is not None:
            try:
                guard.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(guard.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(guard.fileno(), fcntl.LOCK_UN)
            finally:
                guard.close()

    def __enter__(self):
        if self.held:
            raise LockBusy(f"this lock is already held ({self.path})")
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._acquire_guard()
        try:
            for attempt in (1, 2):
                try:
                    fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except FileExistsError:
                    try:
                        age = time.time() - os.path.getmtime(self.path)
                    except FileNotFoundError:
                        continue
                    pid = lock_pid(self.path)
                    dead = pid is not None and not pid_alive(pid)
                    if attempt == 1 and (dead or (pid is None and age > self.stale)):
                        why = f"pid {pid} not running" if dead else f"unowned, {age / 60:.0f} min old"
                        print(f"[lock] replacing stale lock ({why})")
                        os.remove(self.path)
                        continue
                    raise LockBusy(f"another update is running (lock {self.path}, pid {pid}, {age:.0f} s old)")
                self._owner = f"pid {os.getpid()} at {datetime.now(timezone.utc).isoformat()} token {uuid.uuid4().hex}\n"
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(self._owner)
                self.held = True
                return self
            raise LockBusy(f"lock changed while acquiring it ({self.path})")
        except BaseException:
            self._release_guard()
            raise

    def __exit__(self, *exc):
        try:
            if self.held:
                try:
                    with open(self.path, encoding="utf-8") as f:
                        owned = f.read() == self._owner
                    if owned:
                        os.remove(self.path)
                except FileNotFoundError:
                    pass
        finally:
            self.held = False
            self._release_guard()


def stamp_of(t: datetime) -> str:
    return t.strftime("%Y%m%d%H%M%S")


def parse_stamp(s: str) -> datetime:
    return datetime.strptime(s, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


def latest_slot(stream: str, base: str) -> datetime:
    body = gs.gd.fetch(base + LASTUPDATE[stream])
    if body is None:
        raise RuntimeError(f"{LASTUPDATE[stream]}: 404")
    for line in body.decode("utf-8", "replace").splitlines():
        url = line.split()[-1] if line.split() else ""
        if url.endswith(gs.SUFFIX[stream]) and (stream != "en" or ".translation." not in url):
            return parse_stamp(url.rsplit("/", 1)[-1].split(".", 1)[0])
    raise RuntimeError(f"{LASTUPDATE[stream]}: no {gs.SUFFIX[stream]} line")


class LateStream:
    """Where a late slot that is not fed is kept: <stream>/late/YYYY-MM-DD/HHMM.jsonl.gz
    (same layout as slim/, so do_slot can write it; slim/ keeps only what the engine was fed)."""

    def __init__(self, stream) -> None:
        self.name, self.manifest = stream.name, stream.manifest
        self.root = os.path.join(stream.root, "late")

    def paths(self, t: datetime) -> tuple[str, str]:
        d = os.path.join(self.root, t.strftime("%Y-%m-%d"))
        os.makedirs(d, exist_ok=True)
        hm = t.strftime("%H%M")
        return os.path.join(d, hm + ".jsonl.gz"), os.path.join(d, hm + ".missing")


def _record_late(stream, entry: dict) -> None:
    with open(os.path.join(stream.root, "late_slots.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def retry_missing(stream, eng, reader, meta: dict, latest: datetime, dl, hours: float = RETRY_HOURS) -> dict:
    """Ask the server again for every slot marked .missing in [latest - hours, last_slot].

    A slot that is there now is downloaded. It is fed to the engine only if no slot after it was fed
    (every processed slot after it is .missing too), so the engine still sees articles in time order;
    the .missing mark is then replaced by the slim file. Otherwise it is kept in <stream>/late/,
    the engine is not touched, and late_slots.jsonl records it as "늦게 도착, 미반영"."""
    res = {"retried": 0, "fed": [], "late_not_applied": [], "still_missing": 0, "errors": 0, "articles_fed": 0}
    if not meta.get("last_slot"):
        return res
    last_t = parse_stamp(meta["last_slot"])
    lo = latest - timedelta(hours=hours)

    def slot_paths(t):                                      # like stream.paths() but creates no folder
        base = os.path.join(stream.slim, t.strftime("%Y-%m-%d"), t.strftime("%H%M"))
        return base + ".jsonl.gz", base + ".missing"

    # walk back from last_slot: .missing slots inside the window are candidates; the newest slot
    # with a slim file is the last fed one (stop once it is found and the window is passed)
    cands, last_fed, t = [], None, last_t
    for _ in range(int(8 * 96)):
        gz, miss = slot_paths(t)
        if os.path.exists(gz):
            last_fed = last_fed or t
        elif os.path.exists(miss):
            if t >= lo:
                cands.append(t)
        else:
            break                                           # never processed (before the stream start)
        if t < lo and last_fed is not None:
            break
        t -= SLOT
    late = LateStream(stream)
    for t in sorted(cands):
        stamp = stamp_of(t)
        gz, miss = stream.paths(t)
        res["retried"] += 1
        if last_fed is None or t > last_fed:
            os.remove(miss)
            row = dl(stream, t)
            row.pop("_extra", None)
            if row.get("status") != "skipped":
                stream.write_log(row)
            if row.get("status") == "ok" and os.path.exists(gz):
                n = 0
                for a in reader.read(gz):
                    eng.process(a)
                    n += 1
                last_fed = t
                meta["slots_fed"] = meta.get("slots_fed", 0) + 1
                meta["slots_missing"] = max(0, meta.get("slots_missing", 0) - 1)
                res["fed"].append(stamp)
                res["articles_fed"] += n
                _record_late(stream, {"slot": stamp, "found_utc": _now(), "status": "fed", "articles": n})
            else:
                if not os.path.exists(miss):
                    open(miss, "w").close()                 # error: keep the mark, retried next run
                res["errors" if row.get("status") == "error" else "still_missing"] += 1
        else:
            lgz, lmiss = late.paths(t)
            if os.path.exists(lgz):
                continue                                    # already kept on an earlier run
            row = dl(late, t)
            row.pop("_extra", None)
            if os.path.exists(lmiss):
                os.remove(lmiss)                            # still 404: ask again next run
            if row.get("status") == "ok" and os.path.exists(lgz):
                res["late_not_applied"].append(stamp)
                _record_late(stream, {"slot": stamp, "found_utc": _now(), "status": "late_not_applied",
                                      "status_ko": "늦게 도착, 미반영", "after_fed_slot": stamp_of(last_fed),
                                      "file": os.path.relpath(lgz, stream.root).replace(os.sep, "/")})
            else:
                res["errors" if row.get("status") == "error" else "still_missing"] += 1
    return res


def update_stream(name: str, out: str, latest: datetime, *, init_start: datetime | None = None,
                  max_days: float = 7, downloader=None, workers: int = 4,
                  engine_config: GkgEngineConfig | None = None) -> dict:
    """Catch one stream up to ``latest`` (inclusive). ``downloader(stream, t) -> log row``."""
    t0 = time.time()
    stream = gs.Stream(name, out)
    state_path = os.path.join(out, "state", f"{name}.pkl")
    # A first run that feeds no slot (its first download failed) saves no state; <state>.init keeps its start
    # slot so the next run (without --init-start, e.g. the scheduled task) continues from there.
    init_path = state_path + ".init"
    try:
        if os.path.exists(state_path):
            eng, reader, meta = load_state(state_path)
            next_t = parse_stamp(meta["last_slot"]) + SLOT
        else:
            if init_start is None and os.path.exists(init_path):
                with open(init_path, encoding="utf-8") as f:
                    init_start = parse_stamp(f.read().strip())
            if init_start is None:
                raise RuntimeError(f"no state at {state_path}; pass --init-start for the first run")
            eng, reader = GkgEngine(engine_config or GkgEngineConfig()), SlotReader()
            meta = {"stream": name, "last_slot": None, "created_utc": _now(), "slots_fed": 0,
                    "slots_missing": 0}
            next_t = init_start
        dl = downloader or (lambda s, t: gs.do_slot(s, t, gs.gd.BASE_URL, os.path.join(out, "_raw")))
        retry = retry_missing(stream, eng, reader, meta, latest, dl)
        cap_end = next_t + SLOT * (int(max_days * 96) - 1)
        end = min(latest, cap_end)
        slots = []
        t = next_t
        while t <= end:
            slots.append(t)
            t += SLOT
        backlog = max(0, int((latest - end) / SLOT)) if latest > end else 0

        # download what is not on disk yet (parallel), then feed strictly in time order
        need = [t for t in slots if not any(os.path.exists(p) for p in stream.paths(t))]
        if need:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                for row in ex.map(lambda t: dl(stream, t), need):
                    row.pop("_extra", None)
                    if row.get("status") != "skipped":
                        stream.write_log(row)
        fed = missing = articles = 0
        stop = None
        prev = meta["last_slot"]
        for t in slots:
            stamp = stamp_of(t)
            if prev is not None and stamp <= prev:        # never feed a slot twice
                raise AssertionError(f"slot {stamp} <= last processed {prev}")
            out_path, miss_path = stream.paths(t)
            if os.path.exists(out_path):
                for a in reader.read(out_path):
                    eng.process(a)
                    articles += 1
                fed += 1
            elif os.path.exists(miss_path):
                missing += 1
            else:
                stop = f"{stamp}: not downloaded (error); retried next run"
                break
            meta["last_slot"] = prev = stamp
        meta["slots_fed"] += fed
        meta["slots_missing"] += missing
        meta["updated_utc"] = _now()
        size = 0
        if meta["last_slot"]:
            size = save_state(state_path, eng, reader, meta)
            if os.path.exists(init_path):
                os.remove(init_path)
        elif not os.path.exists(state_path):
            os.makedirs(os.path.dirname(init_path), exist_ok=True)
            with open(init_path + ".tmp", "w", encoding="utf-8") as f:
                f.write(stamp_of(next_t) + "\n")
            os.replace(init_path + ".tmp", init_path)
        return {"stream": name, "from": stamp_of(next_t), "to": stamp_of(end) if slots else None,
                "latest_on_server": stamp_of(latest), "slots_in_range": len(slots),
                "downloaded": len(need), "slots_fed": fed, "slots_missing_404": missing,
                "articles_fed": articles, "last_slot": meta["last_slot"], "stopped": stop,
                "missing_retry": retry,
                "backlog_slots_left": backlog + (len(slots) - fed - missing if stop else 0),
                "engine_articles_total": eng.articles, "engine_snapshots_total": eng.snapshots,
                "state_path": state_path.replace(os.sep, "/"), "state_bytes": size,
                "seconds": round(time.time() - t0, 1)}
    finally:
        stream.close()


def write_cards(out: str, reports: dict, recheck_max: int = 0, now: float | None = None, llm=None) -> dict:
    """Build cards from the saved en / ko states and the tab snapshot from the en state
    (trendpulse/gkg_live_snapshot.py), and write cards.json, snapshot.json and status.json
    atomically. A failure here is recorded in status.json; the engine states are already saved.
    ``llm``: trendpulse.gkg_llm.CardLlm (Korean search terms for the recheck, card summaries) or None."""
    from trendpulse import gkg_cards, gkg_live_snapshot
    from trendpulse.gkg_recheck import Rechecker
    t0 = time.time()
    engines, metas = {}, {}
    for name in ("en", "ko"):
        path = os.path.join(out, "state", f"{name}.pkl")
        if os.path.exists(path):
            engines[name], _, metas[name] = load_state(path)
    cards = None
    try:
        if "en" not in engines:          # the ko stream is collected for the evaluation only; cards use en
            raise RuntimeError("the en state is needed for cards")
        rc = Rechecker(os.path.join(out, "recheck"), max_events=recheck_max, llm=llm) if recheck_max > 0 else None
        cards = gkg_cards.build_cards(engines["en"], engines.get("ko"), out, now, recheck=rc, llm=llm)
        gkg_cards.write_json_atomic(os.path.join(out, "cards.json"), cards)
        error = None
    except Exception as e:  # noqa: BLE001 - keep the update; show the error on the status bar
        error = f"{type(e).__name__}: {e}"[:300]
    snap, snap_error = None, None
    try:
        if "en" not in engines:
            raise RuntimeError("the en state is needed for snapshot.json")
        snap_path = os.path.join(out, "snapshot.json")
        prev = None
        if os.path.exists(snap_path):
            try:
                with open(snap_path, encoding="utf-8") as f:
                    prev = json.load(f)
            except (OSError, ValueError):
                prev = None          # unreadable previous file: rate history starts again
        snap = gkg_live_snapshot.build_snapshot(engines["en"], os.path.join(out, "en"), now, prev)
        gkg_cards.write_json_atomic(snap_path, snap)
    except Exception as e:  # noqa: BLE001 - keep the update; show the error on the status bar
        snap_error = f"{type(e).__name__}: {e}"[:300]
    status = gkg_cards.build_status(engines, metas, reports, now, cards=cards)
    status["cards_error"] = error
    status["snapshot_error"] = snap_error
    if snap is not None:
        status["snapshot"] = {"t_utc": snap.get("t_utc"), "built_utc": snap["built_utc"], "seconds": snap["seconds"],
                              "new_status": snap["tabs"]["new"]["status"],
                              "trend_status": snap["tabs"]["trend"]["status"]}
    gkg_cards.write_json_atomic(os.path.join(out, "status.json"), status)
    res = {"events": cards["events"] if cards else None, "error": error,
           "snapshot": None if snap is None else {"t_utc": snap.get("t_utc"), "keys": len(snap["evidence"]),
                                                  "seconds": snap["seconds"]},
           "snapshot_error": snap_error, "llm": llm.public() if llm is not None else None,
           "seconds": round(time.time() - t0, 1)}
    print(f"[cards] {res}")
    return res


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


RECHECK_WARNING = ("[warning] --recheck-max > 0: news.google.com robots.txt·Google 약관상 "
                   "자동 접근 금지 소지가 있음 (Google News RSS automated access may be disallowed)")


def recheck_warning(recheck_max: int) -> str | None:
    """Warning text when Google News rechecks are enabled, else None."""
    return RECHECK_WARNING if recheck_max > 0 else None


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join("data", "gdelt_live"))
    ap.add_argument("--init-start", help="YYYY-MM-DD: first slot for a stream that has no state yet")
    ap.add_argument("--max-days", type=float, default=7.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--stale-minutes", type=float, default=STALE_MINUTES)
    ap.add_argument("--streams", default="en,ko")
    ap.add_argument("--results", default=os.path.join("experiments", "results", "gkg", "live"))
    ap.add_argument("--no-cards", action="store_true", help="skip cards.json / snapshot.json / status.json")
    ap.add_argument("--recheck-max", type=int, default=0,
                    help="Google News rechecks per run (default 0 = none; >0 prints a robots.txt/terms warning)")
    ap.add_argument("--no-llm", action="store_true", help="no Solar terms / summaries (Wikidata terms, offline summaries)")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    warn = recheck_warning(args.recheck_max)
    if warn:
        print(warn, file=sys.stderr)

    init = None
    if args.init_start:
        init = datetime.fromisoformat(args.init_start).replace(tzinfo=timezone.utc)
    t0 = time.time()
    report = {"command": " ".join([os.path.basename(sys.executable)] + sys.argv), "run_at_utc": _now(),
              "streams": {}}
    try:
        with Lock(os.path.join(args.out, "live_update.lock"), args.stale_minutes):
            for name in args.streams.split(","):
                latest = latest_slot(name, gs.gd.BASE_URL)
                r = update_stream(name, args.out, latest, init_start=init, max_days=args.max_days,
                                  workers=args.workers)
                report["streams"][name] = r
                print(f"[{name}] {r['from']} .. {r['to']} (server latest {r['latest_on_server']}): "
                      f"fed {r['slots_fed']} slots, 404 {r['slots_missing_404']}, downloaded {r['downloaded']}, "
                      f"articles {r['articles_fed']:,}, state {r['state_bytes'] / 1e6:.1f} MB, "
                      f"{r['seconds']} s" + (f"  STOPPED {r['stopped']}" if r["stopped"] else "")
                      + (f"  backlog left {r['backlog_slots_left']}" if r["backlog_slots_left"] else ""))
            if not args.no_cards:
                llm = None
                if not args.no_llm:
                    from trendpulse.gkg_llm import CardLlm
                    llm = CardLlm.from_env(args.out)       # None without UPSTAGE_API_KEY
                report["cards"] = write_cards(args.out, report["streams"], args.recheck_max, llm=llm)
    except LockBusy as e:
        print(f"[lock] {e}")
        return 3
    report["seconds_total"] = round(time.time() - t0, 1)
    print(f"total {report['seconds_total']} s")
    os.makedirs(args.results, exist_ok=True)
    path = os.path.join(args.results, f"live_update_{report['run_at_utc'].replace(':', '').replace('-', '')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")
    return 1 if any(r["stopped"] for r in report["streams"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
