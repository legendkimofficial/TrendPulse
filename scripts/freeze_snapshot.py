"""Copy the live screen's three result files into data/frozen/ (committed) for python app_gkg.py --frozen.

  python scripts/freeze_snapshot.py                       # data/gdelt_live -> data/frozen
  python scripts/freeze_snapshot.py --src DIR --dst DIR

cards.json, snapshot.json and status.json are read from --src, checked to parse as JSON, and written to
--dst atomically (temporary file + os.replace) with LF line endings (.gitattributes: *.json eol=lf), so the
sha256 recorded here is also the sha256 of a fresh clone on any OS. data/frozen/frozen.json records:
  generated_utc  status.json updated_utc = when scripts/gkg_live_update.py wrote the snapshot (banner time)
  frozen_utc     when this script copied the files
  files          sha256 and bytes of each copied file, and the cards / snapshot build times
  command, source
Nothing else is copied (no engine state, no LLM log, no slim articles). The three files hold article
titles, URLs and outlet names from GDELT and Google News, counts and LLM card summaries; no keys.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FILES = ("cards.json", "snapshot.json", "status.json")
META = "frozen.json"


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def freeze(src: str, dst: str, now: float | None = None, command: str | None = None) -> dict:
    """Copy FILES from src to dst and write dst/frozen.json; returns the metadata. Raises
    FileNotFoundError if a file is missing and ValueError if one does not parse (dst is then unchanged)."""
    raw, parsed = {}, {}
    for name in FILES:
        p = os.path.join(src, name)
        if not os.path.exists(p):
            raise FileNotFoundError(f"{p} 없음: python scripts/gkg_live_update.py 를 먼저 실행")
        with open(p, "rb") as f:
            raw[name] = f.read().replace(b"\r\n", b"\n")
        try:
            parsed[name] = json.loads(raw[name].decode("utf-8"))
        except ValueError as exc:
            raise ValueError(f"{p}: not valid JSON ({exc})") from exc
    os.makedirs(dst, exist_ok=True)
    for name in FILES:
        _write_atomic(os.path.join(dst, name), raw[name])
    snap = parsed["snapshot.json"]
    meta = {
        "generated_utc": parsed["status.json"].get("updated_utc"),
        "frozen_utc": iso(time.time() if now is None else now),
        "source": os.path.relpath(os.path.abspath(src), REPO).replace(os.sep, "/")
        if os.path.abspath(src).startswith(REPO) else os.path.basename(os.path.abspath(src)),
        "command": command,
        "files": {name: {"sha256": hashlib.sha256(raw[name]).hexdigest(), "bytes": len(raw[name])} for name in FILES},
        "cards_built_utc": parsed["cards.json"].get("built_utc"),
        "cards": len(parsed["cards.json"].get("cards") or []),
        "snapshot_built_utc": snap.get("built_utc"),
        "snapshot_t_utc": snap.get("t_utc"),
    }
    _write_atomic(os.path.join(dst, META), (json.dumps(meta, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default=os.path.join(REPO, "data", "gdelt_live"))
    ap.add_argument("--dst", default=os.path.join(REPO, "data", "frozen"))
    args = ap.parse_args(argv)
    cmd = " ".join(["python", "scripts/freeze_snapshot.py"] + (sys.argv[1:] if argv is None else list(argv)))
    meta = freeze(args.src, args.dst, command=cmd)
    print(f"frozen {meta['cards']} cards, snapshot {meta['snapshot_t_utc']}, generated {meta['generated_utc']} "
          f"-> {args.dst} ({sum(f['bytes'] for f in meta['files'].values()):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
