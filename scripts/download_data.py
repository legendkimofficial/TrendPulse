"""Download the datasets used by Trend Pulse.

    python scripts/download_data.py                      # EurekAlert! (science, default)
    python scripts/download_data.py --dataset huffpost   # HuffPost (v0.4 / huffpost-science)
    python scripts/download_data.py --dataset all

EurekAlert!  (science scope, default on the science-scope branch)
  Zhang, Dudek, Orduña-Malea, Mazoni, Costas (2025). "EurekAlert!: An open dataset
  for science communication research". DataverseNL, doi:10.34894/EZO4JE, CC BY-NC 4.0.
  566,566 AAAS EurekAlert! press releases, 1996-01 ~ 2025-03 (title, description,
  post date, subject keywords, institution, release type ...). No login needed.
  The 326 MB zip holds one 2.9 GB pretty-printed JSON array; this script streams
  it once and keeps only the fields the app uses in
  data/raw/eurekalert_2025.jsonl.gz (~110 MB). The zip is deleted afterwards
  unless --keep-zip is given.

HuffPost News Category Dataset  (v3, 209,527 articles, CC BY 4.0)
  Rishabh Misra, Kaggle "News Category Dataset"
  https://www.kaggle.com/datasets/rmisra/news-category-dataset
  Mirror used here (no Kaggle login needed): Hugging Face heegyu/news-category-dataset
"""
from __future__ import annotations

import argparse
import codecs
import gzip
import hashlib
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"

HUFFPOST_URL = "https://huggingface.co/datasets/heegyu/news-category-dataset/resolve/main/data.json"
HUFFPOST_DEST = RAW / "News_Category_Dataset_v3.json"
HUFFPOST_LINES = 209_527

EUREKALERT_URL = "https://dataverse.nl/api/access/datafile/494966"   # EurekAlert_dataset_2025.zip
EUREKALERT_SHA1 = "7619dcf0d7adcfa1fe27d36fd1a079b07b74b278"
EUREKALERT_ZIP = RAW / "EurekAlert_dataset_2025.zip"
EUREKALERT_DEST = RAW / "eurekalert_2025.jsonl.gz"
EUREKALERT_ROWS = 566_566


def _fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url}\n -> {dest}")

    def progress(blocks, bsize, total):
        if total > 0:
            done = min(100, blocks * bsize * 100 // total)
            print(f"\r  {done:3d}%", end="", flush=True)

    urllib.request.urlretrieve(url, tmp, progress)
    print()
    tmp.replace(dest)


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------- HuffPost
def huffpost() -> int:
    if HUFFPOST_DEST.exists():
        print(f"already present: {HUFFPOST_DEST}")
        return 0
    _fetch(HUFFPOST_URL, HUFFPOST_DEST)
    with HUFFPOST_DEST.open(encoding="utf-8") as fh:
        lines = sum(1 for _ in fh)
    if lines != HUFFPOST_LINES:
        print(f"warning: expected {HUFFPOST_LINES} lines, got {lines}")
    print(f"ok: {lines:,} articles")
    return 0


# --------------------------------------------------------------------- EurekAlert!
def iter_json_array(text_stream, chunk: int = 1 << 20):
    """Yield the objects of a (huge) top-level JSON array without loading it whole."""
    dec = json.JSONDecoder()
    buf, started = "", False
    while True:
        data = text_stream.read(chunk)
        buf += data
        i, n = 0, len(buf)
        while True:
            while i < n and buf[i] in " \t\r\n,":
                i += 1
            if not started and i < n:
                if buf[i] != "[":
                    raise ValueError("expected a JSON array")
                started, i = True, i + 1
                continue
            if i < n and buf[i] == "]":
                return
            try:
                obj, i2 = dec.raw_decode(buf, i)
            except json.JSONDecodeError:
                break          # object continues in the next chunk
            yield obj
            i = i2
        buf = buf[i:]
        if not data:
            if buf.strip():
                raise ValueError("truncated JSON array")
            return


def subjects(keywords: str | None) -> list[str]:
    """'Stem cells/Life sciences/Cell biology/Cells/,...' -> ['Life sciences/Cell biology', ...].

    Each comma-separated entry is 'leaf/top/second/.../'; we keep 'top/second'
    (distinct, first-appearance order) as the article's subject areas."""
    out: dict[str, None] = {}
    for entry in (keywords or "").split(","):
        parts = [p.strip() for p in entry.split("/") if p.strip()]
        if len(parts) >= 2:
            out.setdefault("/".join(parts[1:3]), None)
    return list(out)


def slim(r: dict) -> dict:
    return {
        "euid": r.get("euid"),
        "date": (r.get("post_time") or "")[:10],
        "title": (r.get("title") or "").strip(),
        "description": (r.get("description") or "").strip(),
        "type": r.get("type") or "",
        "subjects": subjects(r.get("keywords")),
        "institution": (r.get("institution") or "").strip(),
        "journal": (r.get("journal") or "").strip(),
        "link": (r.get("eurekalert_link") or "").replace("http://", "https://", 1),
    }


def eurekalert(keep_zip: bool = False) -> int:
    if EUREKALERT_DEST.exists():
        print(f"already present: {EUREKALERT_DEST}")
        return 0
    if not EUREKALERT_ZIP.exists():
        _fetch(EUREKALERT_URL, EUREKALERT_ZIP)
    digest = _sha1(EUREKALERT_ZIP)
    if digest != EUREKALERT_SHA1:
        print(f"error: SHA-1 mismatch ({digest}); delete {EUREKALERT_ZIP} and retry")
        return 1
    print(f"converting -> {EUREKALERT_DEST}")
    tmp = EUREKALERT_DEST.with_suffix(".gz.part")
    n = 0
    with zipfile.ZipFile(EUREKALERT_ZIP) as z, \
            z.open("EurekAlert_dataset_2025.json") as raw, \
            gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as out:
        for r in iter_json_array(codecs.getreader("utf-8")(raw)):
            out.write(json.dumps(slim(r), ensure_ascii=False) + "\n")
            n += 1
            if n % 50_000 == 0:
                print(f"\r  {n:,}", end="", flush=True)
    print()
    if n != EUREKALERT_ROWS:
        print(f"warning: expected {EUREKALERT_ROWS:,} rows, got {n:,}")
    tmp.replace(EUREKALERT_DEST)
    if not keep_zip:
        EUREKALERT_ZIP.unlink()
    print(f"ok: {n:,} press releases")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", choices=["eurekalert", "huffpost", "all"], default="eurekalert")
    ap.add_argument("--keep-zip", action="store_true", help="keep the EurekAlert! zip after conversion")
    args = ap.parse_args()
    rc = 0
    if args.dataset in ("eurekalert", "all"):
        rc |= eurekalert(args.keep_zip)
    if args.dataset in ("huffpost", "all"):
        rc |= huffpost()
    return rc


if __name__ == "__main__":
    sys.exit(main())
