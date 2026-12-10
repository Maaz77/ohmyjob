"""`ohmyjob tracker`: the tracker's rows as one JSON list on stdout, for the ohmyjob app. Read-only.

Each row has the tracker's columns by header name, plus `_key` (the job id the folder name starts with). The sheet
index is left out: no caller may write by it. Errors are one `ohmyjob: ` line, exit 3.
"""

from __future__ import annotations

import json
import sys

import workspace as W
from tracker import Tracker, TrackerError


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows defaults a pipe to the ANSI code page
    if len(sys.argv) > 1:
        print("ohmyjob: tracker takes no arguments")
        return 3
    try:
        rows = Tracker(W.TRACKER).rows()
    except TrackerError as exc:
        print(f"ohmyjob: {exc}")
        return 3
    print(json.dumps([{k: v for k, v in r.items() if k != "_index"} for r in rows], default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
