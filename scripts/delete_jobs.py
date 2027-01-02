"""Delete the jobs the candidate ticked in the app: each row becomes Deleted with a note, and its folder is deleted.

Not `reconcile --dropped`: that also closes the round (questions.json and the undo backups go), marks other rows that
have no folder Deleted, moves other folders and refuses on an unrelated folder in Submitted/. A delete touches only the
named jobs. The row stays in the tracker, so a later search does not add the job again.

All or nothing: every key is checked before anything is written. A key that is not a number, has no tracker row or no
open row, has its folder in Submitted/, is in the tracker twice or has two folders is refused.

Prints one JSON object, {"deleted": 2, "warnings": []}; a warning names a folder that could not be deleted.
Exit codes: 0 done, 3 fatal (one FATAL line on stderr).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from typing import Optional

import workspace as W
from reconcile import Change, apply_changes, fatal, read_answers, resolve, scan_folders
from tracker import Tracker, TrackerError


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="delete_jobs")
    parser.add_argument("keys", metavar="KEYS", help="comma-separated job keys")
    args = parser.parse_args(argv)
    try:
        tracker = Tracker(W.TRACKER)
        rows = tracker.rows()
        entries = scan_folders()
        entangled = resolve(entries, rows)[2]
        keys = read_answers(argparse.Namespace(submitted=None, dropped=args.keys), rows, entries)
        note = f"Deleted {date.today().isoformat()}: the user deleted it in the app"
        changes = []
        for key in sorted(keys):
            matches = [r for r in rows if r["_key"] == key]
            # the rows are counted here: two rows with one key and no folder are not in `entangled`
            if len(matches) > 1 or matches[0]["_index"] in entangled:
                fatal(f"job key {key} is in the tracker twice, or has two folders")
            folder = next((e for e in entries if e.key == key), None)
            changes.append(Change(matches[0], "Deleted", note, None, folder))
        warnings = apply_changes(tracker, changes)  # saves the tracker before any folder goes
    except (TrackerError, OSError) as exc:
        fatal(str(exc))
    print(json.dumps({"deleted": len(changes), "warnings": warnings}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
