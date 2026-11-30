"""L0 data check: one UTC day of GDELT GKG 2.1, English stream + translation stream.

Standard library only. Does not touch any existing Trend Pulse code or data.

Steps
  1. Build the file list for the day from masterfilelist.txt (English *.gkg.csv.zip)
     and masterfilelist-translation.txt (*.translation.gkg.csv.zip). The master lists
     are sorted by time, so only their tail is fetched (HTTP Range) until the day is covered.
  2. Download every listed zip to data/l0/YYYY-MM-DD/{en,translation}/, verifying the
     MD5 from the master list (resumable: a file whose MD5 already matches is skipped).
     Missing = 96 expected 15-minute slots minus listed files, plus failed downloads.
  3. In the translation GKG, keep rows whose V2.1TRANSLATIONINFO has srclc:kor.
  4. Print and save: file counts, English article count, Korean article count,
     top-30 SourceCommonName of Korean articles, Korean articles per UTC hour.

Usage
  python scripts/l0_check.py                    # yesterday (UTC)
  python scripts/l0_check.py --day 2026-11-29
  python scripts/l0_check.py --list-only        # step 1 only
  python scripts/l0_check.py --max-files 2      # quick trial (2 files per stream)

Output JSON: experiments/results/gkg/l0/l0_check_YYYY-MM-DD.json
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = "http://data.gdeltproject.org/gdeltv2/"
LISTS = {"en": "masterfilelist.txt", "translation": "masterfilelist-translation.txt"}
SUFFIX = {"en": ".gkg.csv.zip", "translation": ".translation.gkg.csv.zip"}
N_COLS = 27
C_DATE, C_COLLECTION, C_SOURCE, C_TRANSLATION = 1, 2, 3, 25
UA = {"User-Agent": "TrendPulse-course-project"}
# Step 5: Korean outlets' English editions, matched exactly on English GKG SourceCommonName.
KOREAN_EN_DOMAINS = ("koreaherald.com", "koreatimes.co.kr", "en.yna.co.kr",
                     "koreajoongangdaily.joins.com", "koreabizwire.com")


# ---------- pure helpers (unit-tested) ----------

def parse_list_line(line: str):
    """'size md5 url' -> (size:int, md5:str, url:str), or None for a malformed line."""
    parts = line.split()
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]), parts[1].lower(), parts[2]
    except ValueError:
        return None


def file_stamp(url: str) -> str:
    """'.../20261129001500.gkg.csv.zip' -> '20261129001500'."""
    return url.rsplit("/", 1)[-1].split(".", 1)[0]


def select_day(lines, day: str, stream: str) -> list[tuple[int, str, str]]:
    """Entries of one stream whose file stamp starts with day 'YYYYMMDD'. Sorted, de-duplicated."""
    suffix = SUFFIX[stream]
    seen, out = set(), []
    for line in lines:
        e = parse_list_line(line)
        if not e:
            continue
        name = e[2].rsplit("/", 1)[-1]
        # English list also contains *.translation.* nowhere, but guard anyway.
        if not name.endswith(suffix) or (stream == "en" and ".translation." in name):
            continue
        if file_stamp(e[2]).startswith(day) and e[2] not in seen:
            seen.add(e[2])
            out.append(e)
    out.sort(key=lambda e: e[2])
    return out


def expected_slots(day: str) -> list[str]:
    """96 stamps YYYYMMDDHHMM00 for a day."""
    t = datetime.strptime(day, "%Y%m%d")
    return [(t + timedelta(minutes=15 * i)).strftime("%Y%m%d%H%M%S") for i in range(96)]


def source_lang(translation_info: str) -> str:
    """V2.1TRANSLATIONINFO 'srclc:kor;eng:GT-KOR 1.0' -> 'kor' ('' if absent)."""
    for part in translation_info.split(";"):
        part = part.strip()
        if part.startswith("srclc:"):
            return part[6:].strip().lower()
    return ""


def scan_rows(lines, korean_only: bool, domains=()):
    """Count rows from GKG text lines. Returns a stats dict (Counters for Korean rows).
    `domains`: SourceCommonName values (exact, lower-case) counted into st["domains"]."""
    st = {"rows": 0, "malformed": 0, "web": 0, "kor": 0, "kor_web": 0,
          "kor_sources": Counter(), "kor_hours": Counter(), "domains": Counter()}
    domains = frozenset(domains)
    for line in lines:
        line = line.rstrip("\r\n")
        if not line:
            continue
        st["rows"] += 1
        cols = line.split("\t")
        if len(cols) != N_COLS:
            st["malformed"] += 1
            continue
        web = cols[C_COLLECTION].strip() == "1"
        st["web"] += web
        src = cols[C_SOURCE].strip().lower()
        if src in domains:
            st["domains"][src] += 1
        if korean_only and source_lang(cols[C_TRANSLATION]) == "kor":
            st["kor"] += 1
            st["kor_web"] += web
            st["kor_sources"][src] += 1
            st["kor_hours"][cols[C_DATE][8:10]] += 1
    return st


# ---------- network ----------

def http_get(url: str, headers=None, retries: int = 3, timeout: int = 120) -> bytes | None:
    """Body, or None on 404. Retries other errors with backoff."""
    err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            err = e
        if attempt < retries:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{url}: failed after {retries} tries: {err}")


def fetch_list_tail(name: str, day: str, start_bytes: int = 2_000_000) -> tuple[list[str], int]:
    """Fetch the tail of a time-sorted master list, doubling until its first full line predates `day`."""
    n = start_bytes
    while True:
        body = http_get(BASE + name, headers={"Range": f"bytes=-{n}"})
        if body is None:
            raise RuntimeError(f"{name}: 404")
        lines = body.decode("utf-8", "replace").splitlines()
        full = lines[1:] if len(body) >= n else lines  # first line may be cut by the range
        first = next((parse_list_line(l) for l in full if parse_list_line(l)), None)
        if len(body) < n or (first and file_stamp(first[2])[:8] < day):
            return full, len(body)
        n *= 2
        if n > 200_000_000:
            raise RuntimeError(f"{name}: day {day} not reached")


def md5_file(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(entry, folder: str) -> dict:
    size, md5, url = entry
    path = os.path.join(folder, url.rsplit("/", 1)[-1])
    if os.path.exists(path) and md5_file(path) == md5:
        return {"url": url, "status": "cached", "path": path}
    try:
        body = http_get(url)
    except RuntimeError as e:
        return {"url": url, "status": "error", "error": str(e)}
    if body is None:
        return {"url": url, "status": "404"}
    if hashlib.md5(body).hexdigest() != md5:
        return {"url": url, "status": "md5_mismatch"}
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, path)
    return {"url": url, "status": "ok", "path": path}


def zip_lines(path: str):
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            with zf.open(name) as fh:
                yield from io.TextIOWrapper(fh, encoding="utf-8", errors="replace")


# ---------- main ----------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    ap.add_argument("--day", default=yesterday, help="UTC day YYYY-MM-DD (default: yesterday UTC)")
    ap.add_argument("--out", default=os.path.join("data", "l0"))
    ap.add_argument("--results", default=os.path.join("experiments", "results", "gkg", "l0"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-files", type=int, default=0, help="per stream, 0 = all (trial runs)")
    ap.add_argument("--list-only", action="store_true")
    args = ap.parse_args()

    day = args.day.replace("-", "")
    root = os.path.join(args.out, args.day)
    report = {"day_utc": args.day, "command": " ".join([os.path.basename(sys.executable)] + sys.argv),
              "run_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "max_files": args.max_files, "streams": {}}

    # 1. file lists
    entries = {}
    for stream, name in LISTS.items():
        lines, nbytes = fetch_list_tail(name, day)
        sel = select_day(lines, day, stream)
        listed = {file_stamp(e[2]) for e in sel}
        not_listed = [s for s in expected_slots(day) if s not in listed]
        entries[stream] = sel[: args.max_files] if args.max_files else sel
        os.makedirs(os.path.join(root, stream), exist_ok=True)
        list_path = os.path.join(root, f"{stream}_filelist.txt")
        with open(list_path, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{s} {m} {u}\n" for s, m, u in sel)
        report["streams"][stream] = {
            "master_list": BASE + name, "tail_bytes_read": nbytes,
            "filelist": list_path.replace(os.sep, "/"), "filelist_sha256": hashlib.sha256(
                open(list_path, "rb").read()).hexdigest(),
            "expected_slots": 96, "listed_files": len(sel), "listed_bytes": sum(e[0] for e in sel),
            "not_listed_slots": len(not_listed), "not_listed": not_listed,
        }
        print(f"[{stream}] listed {len(sel)}/96 files, {sum(e[0] for e in sel)/1e6:,.1f} MB, "
              f"not listed {len(not_listed)}")
    if args.list_only:
        return 0

    # 2. download
    paths = {}
    for stream, sel in entries.items():
        folder = os.path.join(root, stream)
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            res = list(ex.map(lambda e: download(e, folder), sel))
        status = Counter(r["status"] for r in res)
        failed = [r for r in res if r["status"] not in ("ok", "cached")]
        paths[stream] = sorted(r["path"] for r in res if "path" in r)
        r = report["streams"][stream]
        r.update({"attempted": len(sel), "download_status": dict(status), "failed": failed,
                  "downloaded_files": len(paths[stream]),
                  "missing_files": r["not_listed_slots"] + len(failed),
                  "download_seconds": round(time.time() - t0, 1)})
        print(f"[{stream}] downloaded {len(paths[stream])}, status {dict(status)}, "
              f"missing total {r['missing_files']}")

    # 3. count
    en, en_dom = Counter(), Counter()
    for p in paths["en"]:
        st = scan_rows(zip_lines(p), korean_only=False, domains=KOREAN_EN_DOMAINS)
        for k in ("rows", "malformed", "web"):
            en[k] += st[k]
        en_dom.update(st["domains"])
    ko_en = {d: en_dom.get(d, 0) for d in KOREAN_EN_DOMAINS}
    tr = {"rows": 0, "malformed": 0, "web": 0, "kor": 0, "kor_web": 0,
          "kor_sources": Counter(), "kor_hours": Counter()}
    for p in paths["translation"]:
        st = scan_rows(zip_lines(p), korean_only=True)
        for k in tr:
            tr[k] += st[k]
    hours = {f"{h:02d}": tr["kor_hours"].get(f"{h:02d}", 0) for h in range(24)}
    top30 = tr["kor_sources"].most_common(30)

    report["result"] = {
        "en_files": len(paths["en"]), "translation_files": len(paths["translation"]),
        "en_rows": en["rows"], "en_web_articles": en["web"], "en_malformed": en["malformed"],
        "translation_rows": tr["rows"], "translation_malformed": tr["malformed"],
        "korean_rows": tr["kor"], "korean_web_articles": tr["kor_web"],
        "korean_distinct_sources": len(tr["kor_sources"]),
        "korean_top30_sources": top30, "korean_by_utc_hour": hours,
        "en_korean_outlets": ko_en, "en_korean_outlets_total": sum(ko_en.values()),
        "en_korean_outlets_match": "exact SourceCommonName (lower-case)",
        "note": "article = GKG row; *_web_articles = rows with V2SOURCECOLLECTIONIDENTIFIER == 1",
    }
    os.makedirs(args.results, exist_ok=True)
    out = os.path.join(args.results, f"l0_check_{args.day}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    R = report["result"]
    print(f"\n== L0 {args.day} (UTC)")
    print(f"files      en {R['en_files']}  translation {R['translation_files']}")
    print(f"missing    en {report['streams']['en']['missing_files']}  "
          f"translation {report['streams']['translation']['missing_files']}")
    print(f"en articles {R['en_rows']:,} (web {R['en_web_articles']:,})")
    print(f"ko articles {R['korean_rows']:,} (web {R['korean_web_articles']:,}) "
          f"of {R['translation_rows']:,} translated rows, {R['korean_distinct_sources']} sources")
    print("\ntop 30 Korean SourceCommonName")
    for i, (s, c) in enumerate(top30, 1):
        print(f"{i:>3}. {s:<40} {c:>6,}")
    print("\nKorean articles by UTC hour")
    for h, c in hours.items():
        print(f"  {h}h {c:>6,}")
    print("\nKorean outlets' English editions in English GKG")
    for d, c in ko_en.items():
        print(f"  {d:<30} {c:>6,}")
    print(f"  {'total':<30} {R['en_korean_outlets_total']:>6,}")
    print(f"\nsaved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
