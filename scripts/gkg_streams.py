"""Build two GKG slim streams for a UTC date range: overseas English (en) and Korean (ko).

  en  English GKG (*.gkg.csv.zip) minus Korean outlets.
      Korean outlet = SourceCommonName ending in .kr, or one of KOREAN_DOMAINS (or a subdomain).
  ko  Translation GKG (*.translation.gkg.csv.zip) rows whose V2.1TRANSLATIONINFO has srclc:kor.

Both keep only web articles (V2SOURCECOLLECTIONIDENTIFIER == 1), as scripts/gdelt_download.py does,
and reuse its parse_row, so the output is the slim format trendpulse/gkg.py (iter_articles,
build_manifest) reads, with one addition (2026-11-30): each place carries its coordinates,
  places  [[name, type, country, lat, lon], ...]   lat / lon float, or null when GKG has none
(V1LOCATIONS type#name#country#adm1#lat#long#featureid). Files written before that have
[name, type, country]; trendpulse.gkg_truth.place_coords() returns None for them.

  data/gdelt_live/<stream>/slim/YYYY-MM-DD/HHMM.jsonl.gz   one article per line
  data/gdelt_live/<stream>/slim/YYYY-MM-DD/HHMM.missing    server had no file (HTTP 404)
  data/gdelt_live/<stream>/download_log.csv                same columns as gdelt_download.py
  data/gdelt_live/<stream>/raw_manifest.jsonl              one line per processed source zip:
                                                           stamp, url, bytes, sha256, counts

Translation zips (about 540 MB a day) are written to data/gdelt_live/_raw/, hashed, filtered,
and deleted; the sha256 line is flushed to raw_manifest.jsonl before the delete. English zips
are processed in memory (never written); their sha256 is recorded the same way.
Like gdelt_download.py, a download that keeps failing is logged as "error" without a .missing
mark, so re-running the same command retries it; finished slots are skipped (resumable).

  python scripts/gkg_streams.py --start 2026-11-27 --end 2026-11-29
  python scripts/gkg_streams.py --start 2026-11-27 --end 2026-11-29 --compare-day 2026-11-27 --compare-en 52862
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gdelt_download as gd  # noqa: E402  (reused: parse_row, fetch, write_atomic_gz, slots, LOG_FIELDS)

KOREAN_DOMAINS = ("koreaherald.com", "koreatimes.co.kr", "koreabizwire.com",
                  "koreajoongangdaily.joins.com")
SUFFIX = {"en": ".gkg.csv.zip", "ko": ".translation.gkg.csv.zip"}
STREAMS = ("en", "ko")
C_TRANSLATION = 25            # V2.1TRANSLATIONINFO (0-based, GKG 2.1)
_MANIFEST_LOCK = threading.Lock()   # worker threads append to the same manifest


# ---------------------------------------------------------------- pure helpers

def is_korean_domain(domain: str) -> bool:
    d = (domain or "").strip().lower().rstrip(".")
    if not d:
        return False
    if d.endswith(".kr"):
        return True
    return any(d == k or d.endswith("." + k) for k in KOREAN_DOMAINS)


def source_lang(translation_info: str) -> str:
    """'srclc:kor;eng:GT-KOR 1.0' -> 'kor' ('' if absent)."""
    for part in (translation_info or "").split(";"):
        part = part.strip()
        if part.startswith("srclc:"):
            return part[6:].strip().lower()
    return ""


def _coord(x: str) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None                        # NaN -> None


def split_places_geo(field: str) -> list[list]:
    """V1LOCATIONS -> [[name, type, country, lat, lon], ...]. Same rules as
    gdelt_download.split_places (empty names skipped, duplicate names removed, order kept)."""
    seen, out = set(), []
    for block in field.split(";"):
        parts = block.split("#")
        if len(parts) < 3 or not parts[1].strip():
            continue
        name = parts[1].strip()
        if name in seen:
            continue
        seen.add(name)
        try:
            kind = int(parts[0])
        except ValueError:
            kind = 0
        lat = _coord(parts[4]) if len(parts) > 5 else None
        lon = _coord(parts[5]) if len(parts) > 5 else None
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            lat = lon = None
        out.append([name, kind, parts[2].strip(), lat, lon])
    return out


def slim_record(cols: list[str]) -> dict:
    rec = gd.parse_row(cols)
    rec["places"] = split_places_geo(cols[gd.COL["locations"]])
    return rec


def en_lines(lines) -> tuple[list[dict], dict]:
    """English GKG text lines -> overseas slim records (web rows, Korean outlets removed)."""
    st = {"rows": 0, "kept": 0, "malformed": 0, "not_web": 0, "with_title": 0, "korean_excluded": 0}
    records = []
    for line in lines:
        line = line.rstrip("\r\n")
        if not line:
            continue
        st["rows"] += 1
        cols = line.split("\t")
        if len(cols) != gd.N_COLS:
            st["malformed"] += 1
            continue
        if cols[gd.COL["collection"]].strip() != "1":
            st["not_web"] += 1
            continue
        if is_korean_domain(cols[gd.COL["domain"]]):
            st["korean_excluded"] += 1
            continue
        rec = slim_record(cols)
        st["kept"] += 1
        st["with_title"] += bool(rec["title"])
        records.append(rec)
    return records, st


def en_records(raw: bytes) -> tuple[list[dict], dict]:
    """English zip (bytes) -> overseas records."""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        with zf.open(zf.namelist()[0]) as fh:
            return en_lines(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"))


def ko_lines(lines) -> tuple[list[dict], dict]:
    """Translation GKG text lines -> slim records of srclc:kor web rows (parse_row reused)."""
    st = {"rows": 0, "kept": 0, "malformed": 0, "not_web": 0, "with_title": 0, "other_lang": 0}
    records = []
    for line in lines:
        line = line.rstrip("\r\n")
        if not line:
            continue
        st["rows"] += 1
        cols = line.split("\t")
        if len(cols) != gd.N_COLS:
            st["malformed"] += 1
            continue
        if source_lang(cols[C_TRANSLATION]) != "kor":
            st["other_lang"] += 1
            continue
        if cols[gd.COL["collection"]].strip() != "1":
            st["not_web"] += 1
            continue
        rec = slim_record(cols)
        st["kept"] += 1
        st["with_title"] += bool(rec["title"])
        records.append(rec)
    return records, st


def ko_records_from_zip(path: str) -> tuple[list[dict], dict]:
    with zipfile.ZipFile(path) as zf:
        with zf.open(zf.namelist()[0]) as fh:
            return ko_lines(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"))


def sha256_file(path: str) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def append_manifest(path: str, entry: dict) -> None:
    """Append one JSON line and force it to disk."""
    with _MANIFEST_LOCK, open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def consume_raw(raw_path: str, manifest_path: str, process, entry: dict) -> tuple[list[dict], dict]:
    """Hash raw_path, run process(raw_path), record sha256 in the manifest, then delete raw_path.
    If processing or the manifest write fails, the raw file is kept (nothing is lost)."""
    digest, size = sha256_file(raw_path)
    records, st = process(raw_path)
    append_manifest(manifest_path, {**entry, "bytes": size, "sha256": digest,
                                    "raw_deleted": True, **st})
    os.remove(raw_path)
    return records, st


# ---------------------------------------------------------------- per slot

class Stream:
    def __init__(self, name: str, root: str) -> None:
        self.name, self.root = name, os.path.join(root, name)
        self.slim = os.path.join(self.root, "slim")
        self.manifest = os.path.join(self.root, "raw_manifest.jsonl")
        os.makedirs(self.slim, exist_ok=True)
        log_path = os.path.join(self.root, "download_log.csv")
        new = not os.path.exists(log_path)
        self._logf = open(log_path, "a", newline="", encoding="utf-8")
        self.log = csv.DictWriter(self._logf, fieldnames=gd.LOG_FIELDS)
        if new:
            self.log.writeheader()

    def paths(self, t: datetime) -> tuple[str, str]:
        d = os.path.join(self.slim, t.strftime("%Y-%m-%d"))
        os.makedirs(d, exist_ok=True)
        hm = t.strftime("%H%M")
        return os.path.join(d, hm + ".jsonl.gz"), os.path.join(d, hm + ".missing")

    def write_log(self, row: dict) -> None:
        self.log.writerow({k: row.get(k, "") for k in gd.LOG_FIELDS})
        self._logf.flush()

    def close(self) -> None:
        self._logf.close()


def do_slot(stream: Stream, t: datetime, base: str, raw_dir: str) -> dict:
    stamp = t.strftime("%Y%m%d%H%M%S")
    out_path, miss_path = stream.paths(t)
    if os.path.exists(out_path) or os.path.exists(miss_path):
        return {"file": stamp, "status": "skipped"}
    url = f"{base}{stamp}{SUFFIX[stream.name]}"
    row = {"file": stamp}
    t1 = time.time()
    try:
        raw = gd.fetch(url)
        if raw is None:
            open(miss_path, "w").close()
            row["status"] = "missing"
        else:
            entry = {"stamp": stamp, "url": url,
                     "at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            if stream.name == "en":
                records, st = en_records(raw)
                append_manifest(stream.manifest, {**entry, "bytes": len(raw),
                                                  "sha256": hashlib.sha256(raw).hexdigest(),
                                                  "raw_deleted": False, **st})
            else:
                os.makedirs(raw_dir, exist_ok=True)      # a fresh clone has no data/gdelt_live/_raw yet
                raw_path = os.path.join(raw_dir, url.rsplit("/", 1)[-1])
                tmp = raw_path + ".part"
                with open(tmp, "wb") as f:
                    f.write(raw)
                os.replace(tmp, raw_path)
                records, st = consume_raw(raw_path, stream.manifest, ko_records_from_zip, entry)
            zip_bytes = len(raw)
            del raw
            size = gd.write_atomic_gz(out_path, records)
            row.update({k: v for k, v in st.items() if k in gd.LOG_FIELDS},
                       status="ok", zip_bytes=zip_bytes, slim_bytes=size)
            row["_extra"] = st
    except Exception as e:  # retried on the next run, like gdelt_download.py
        row.update(status="error", error=str(e)[:200])
    row["seconds"] = round(time.time() - t1, 2)
    return row


# ---------------------------------------------------------------- report

def dir_bytes(path: str) -> int:
    return sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(path) for f in fs)


def day_counts(stream: Stream, day: str) -> dict:
    """Articles, missing slots and slim bytes for one day, read back from disk (resume-safe)."""
    import gzip
    d = os.path.join(stream.slim, day)
    out = {"articles": 0, "files": 0, "missing_404": 0, "slim_bytes": 0}
    if not os.path.isdir(d):
        out["not_done"] = 96
        return out
    names = os.listdir(d)
    for n in names:
        p = os.path.join(d, n)
        if n.endswith(".jsonl.gz"):
            out["files"] += 1
            out["slim_bytes"] += os.path.getsize(p)
            with gzip.open(p, "rt", encoding="utf-8") as fh:
                out["articles"] += sum(1 for line in fh if line.strip())
        elif n.endswith(".missing"):
            out["missing_404"] += 1
    out["not_done"] = 96 - out["files"] - out["missing_404"]
    out["missing_slots"] = out["missing_404"] + out["not_done"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--out", default=os.path.join("data", "gdelt_live"))
    ap.add_argument("--base-url", default=gd.BASE_URL)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-files", type=int, default=0, help="slots per stream (0 = all; for trials)")
    ap.add_argument("--results", default=os.path.join("experiments", "results", "gkg", "live"))
    ap.add_argument("--compare-day", help="day whose en count is compared with --compare-en")
    ap.add_argument("--compare-en", type=int, help="reference en article count (e.g. L0 2026-11-29)")
    ap.add_argument("--compare-label", default="L0 2026-11-29 (Sun), all English GKG rows")
    args = ap.parse_args()

    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    base = args.base_url.rstrip("/") + "/"
    raw_dir = os.path.join(args.out, "_raw")
    os.makedirs(raw_dir, exist_ok=True)
    streams = {s: Stream(s, args.out) for s in STREAMS}
    slots = list(gd.slots(start, end))
    if args.max_files:
        slots = slots[: args.max_files]

    t0 = time.time()
    status = {s: {} for s in STREAMS}
    jobs = [(s, t) for t in slots for s in STREAMS]
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, row in enumerate(ex.map(lambda j: (j[0], do_slot(streams[j[0]], j[1], base, raw_dir)), jobs), 1):
            s, r = row
            status[s][r["status"]] = status[s].get(r["status"], 0) + 1
            if r["status"] != "skipped":
                r.pop("_extra", None)
                streams[s].write_log(r)
            print(f"\r{i}/{len(jobs)} {s} {r['file']} {r['status']:<8}", end="", flush=True)
    print()
    for s in streams.values():
        s.close()

    days = sorted({t.strftime("%Y-%m-%d") for t in slots})
    per_day = {d: {s: day_counts(streams[s], d) for s in STREAMS} for d in days}
    # Korean outlets removed from en (from raw_manifest, latest entry per slot)
    excl = {d: 0 for d in days}
    seen = {}
    if os.path.exists(streams["en"].manifest):
        with open(streams["en"].manifest, encoding="utf-8") as f:
            for line in f:
                e = json.loads(line)
                seen[e["stamp"]] = e
    for stamp, e in seen.items():
        d = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
        if d in excl:
            excl[d] += e.get("korean_excluded", 0)
    leftovers = [n for n in os.listdir(raw_dir)]

    report = {
        "command": " ".join([os.path.basename(sys.executable)] + sys.argv),
        "run_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "range": [args.start, args.end], "out": args.out.replace(os.sep, "/"),
        "korean_rule": {"suffix": ".kr", "domains": list(KOREAN_DOMAINS)},
        "status_this_run": status, "seconds": round(time.time() - t0, 1),
        "per_day": {d: {**v, "en_korean_excluded": excl[d]} for d, v in per_day.items()},
        "stream_bytes": {s: dir_bytes(streams[s].slim) for s in STREAMS},
        "raw_left_undeleted": leftovers,
        "raw_manifest_sha256": {s: gd_sha(streams[s].manifest) for s in STREAMS},
    }
    if args.compare_day and args.compare_en and args.compare_day in per_day:
        c = per_day[args.compare_day]["en"]["articles"] + excl[args.compare_day]
        report["compare"] = {"day": args.compare_day, "en_all_rows_incl_korean": c,
                             "reference": args.compare_en, "reference_label": args.compare_label,
                             "ratio": round(c / args.compare_en, 3)}

    print("\nday          en(overseas)  (KR excl)   ko   missing en/ko   slim en / ko")
    for d, v in per_day.items():
        print(f"{d}  {v['en']['articles']:>11,}  {excl[d]:>9,}  {v['ko']['articles']:>5,}"
              f"   {v['en'].get('missing_slots', 96):>5} / {v['ko'].get('missing_slots', 96):<5}"
              f"   {v['en']['slim_bytes']/1e6:6.1f} / {v['ko']['slim_bytes']/1e6:.1f} MB")
    print(f"stream size (slim): en {report['stream_bytes']['en']/1e6:,.1f} MB, "
          f"ko {report['stream_bytes']['ko']/1e6:,.1f} MB")
    print(f"raw zips left undeleted: {len(leftovers)}")
    if "compare" in report:
        c = report["compare"]
        print(f"{c['day']} en (overseas + KR excluded = all web rows) {c['en_all_rows_incl_korean']:,} "
              f"vs {c['reference_label']} {c['reference']:,} -> x{c['ratio']}")
    os.makedirs(args.results, exist_ok=True)
    out = os.path.join(args.results, f"streams_{args.start}_{args.end}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"saved {out}")
    errors = sum(v.get("error", 0) for v in status.values())
    return 1 if errors else 0


def gd_sha(path: str) -> str | None:
    return sha256_file(path)[0] if os.path.exists(path) else None


if __name__ == "__main__":
    sys.exit(main())
