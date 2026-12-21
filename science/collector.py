"""Run science collection independently of the local dashboard."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--interval-minutes", type=int, default=60)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval_minutes < 1:
        parser.error("--interval-minutes must be positive.")
    try:
        while True:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            output = args.output_root / f"run-{stamp}"
            result = subprocess.run(
                [sys.executable, "-m", "science.pipeline", "run", "--output-dir", str(output)],
                check=False,
            )
            if args.once:
                return result.returncode
            if result.returncode:
                print(f"Collection exited with {result.returncode}. See {output}.", file=sys.stderr)
            time.sleep(args.interval_minutes * 60)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
