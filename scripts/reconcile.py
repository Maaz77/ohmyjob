"""Deterministic reconciliation of Job_Tracker.xlsx against the workspace folders.

Every job folder is named `<job_key>_<company>_<title>` by the tooling that creates it: a LinkedIn job id, or the
15-digit number job_key() makes from the address of a job found on another board. A folder is matched to a tracker row
by comparing that leading id with job_key() of the row's Job URL. Folders without a leading id are ignored.

The rule, for every OPEN row (Found, Matched, Resume Built, Resume Failed, Pending Review, Needs Attention):
  - its folder is in Pending-Review/ or Needs-Attention/: the row becomes Submitted and the folder moves to Submitted/;
  - its folder is already in Submitted/: the row becomes Submitted (nothing to move);
  - its folder is in Applications/: the row is left alone (the job is not reviewed yet);
  - no folder anywhere: the row becomes Deleted.
With --submitted and/or --dropped (comma-separated job keys; an empty list counts as given) the candidate answers per job:
  - a --submitted job becomes Submitted; its folder moves to Submitted/, also out of Applications/;
  - a --dropped job becomes Deleted; its folder in Applications/, Pending-Review/ or Needs-Attention/ is deleted after
    the tracker is saved;
  - a job that is not named and has its folder in Pending-Review/ or Needs-Attention/ is kept: nothing changes;
  - every other row follows the rule above. A Submitted row whose folder is still in Applications/ gets it moved.
A key that is not a number, is in both lists, has no tracker row or no open row, a --submitted key without a folder, or a
--dropped key whose only folder is in Submitted/ is refused (exit 3, nothing written).
While a job is kept the round stays open: the questions and undo backups stay.
--json prints one JSON object instead of the text report.

Rows that are already Deleted or Skipped-LowFit, and rows with a blank or hand-typed status, are never written. A Submitted row whose folder is still in
Pending-Review/ or Needs-Attention/ (an earlier run stopped after saving) only gets the folder moved. All terminal rows
take part in matching and in the invariant. A row whose id is shared by several rows, or whose folder is claimed twice, is left untouched.

The round is closed by an apply, so every question still waiting for the candidate in .ohmyjob/questions.json is
dropped: an unanswered or skipped question never carries over into the next round. A job that runs again asks it again.

Any undo-find-jobs tracker backup (.ohmyjob/backup/Job_Tracker-*.pre-undo.xlsx) is listed by the dry run and deleted by --apply.

Invariant: the number of Submitted rows equals the number of folders in Submitted/ (after the planned changes).
Default is a dry run; --apply writes the tracker, moves the folders and deletes the dropped ones. The dry run prints a plan digest; with
`--apply --expect <digest>` the run refuses (nothing written) when the plan has changed since.

Exit codes: 0 clean, 1 done but some folder is unresolved, 2 invariant failed (nothing written), 3 fatal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import workspace as W
from tracker import STATUSES, TERMINAL_STATUSES, Tracker, TrackerError

SCAN_ROOTS = [W.APPLICATIONS, W.PENDING_REVIEW, W.NEEDS_ATTENTION, W.SUBMITTED]
REVIEWED_ROOTS = (W.PENDING_REVIEW, W.NEEDS_ATTENTION)  # a folder here means the user reviewed and submitted it

OPEN_STATUSES = set(STATUSES) - TERMINAL_STATUSES

FOLDER_ID_RE = re.compile(r"^(\d+)_")
UNDO_BACKUPS = (
    "Job_Tracker-*.pre-undo.xlsx"  # in .ohmyjob/backup/, written by undo-find-jobs; this round's close deletes them
)


def pending_questions() -> int:
    """How many questions still wait for the candidate in questions.json (a damaged file counts as none)."""
    try:
        data = json.loads(W.QUESTIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return len(data) if isinstance(data, list) else 0


def fatal(message: str) -> None:
    print(f"FATAL: {message}", file=sys.stderr)
    sys.exit(3)


def date_found_sort_key(row: dict) -> datetime:
    value = row.get("Date Found")
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value or "").strip(), fmt)
        except ValueError:
            continue
    return datetime.max


@dataclass
class FolderEntry:
    path: Path
    root: Path
    key: str


@dataclass
class UnresolvedFolder:
    path: Path
    reason: str


def scan_folders() -> list[FolderEntry]:
    entries: list[FolderEntry] = []
    for base in SCAN_ROOTS:
        if not base.is_dir():
            continue
        for sub in sorted(p for p in base.iterdir() if p.is_dir()):
            m = FOLDER_ID_RE.match(sub.name)
            if m is not None:
                entries.append(FolderEntry(path=sub, root=base, key=m.group(1)))
    return entries


def resolve(entries: list[FolderEntry], rows: list[dict]):
    """Match folders to rows. Returns (folder -> row, unresolved folders, entangled row indices, duplicate-row notes)."""
    by_key: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_key[row["_key"]].append(row)

    resolved: dict[Path, dict] = {}
    unresolved: list[UnresolvedFolder] = []
    entangled: set[int] = set()
    duplicate_notes: list[tuple[dict, str]] = []
    seen_duplicate_keys: set[str] = set()

    for entry in entries:
        matches = by_key.get(entry.key, [])
        if len(matches) == 1:
            resolved[entry.path] = matches[0]
        elif not matches:
            unresolved.append(UnresolvedFolder(entry.path, "no-match"))
        else:
            unresolved.append(UnresolvedFolder(entry.path, "ambiguous-row"))
            entangled.update(r["_index"] for r in matches)
            if entry.key not in seen_duplicate_keys:
                seen_duplicate_keys.add(entry.key)
                oldest = min(matches, key=date_found_sort_key)
                for row in matches:
                    if row is not oldest and row["Status"] in OPEN_STATUSES:
                        duplicate_notes.append((row, oldest["Status"] or ""))

    # A row claimed by two folders (two folders with the same job id: reported as shared-folder).
    row_to_folders: dict[int, list[Path]] = defaultdict(list)
    for folder, row in resolved.items():
        row_to_folders[row["_index"]].append(folder)
    final: dict[Path, dict] = {}
    for folder, row in resolved.items():
        if len(row_to_folders[row["_index"]]) > 1:
            entangled.add(row["_index"])
            unresolved.append(UnresolvedFolder(folder, "shared-folder"))
        else:
            final[folder] = row
    return final, unresolved, entangled, duplicate_notes


@dataclass
class Change:
    row: dict
    new_status: Optional[str]  # None: leave Status alone, append the note only
    note_line: str
    move_entry: Optional[FolderEntry]
    delete_entry: Optional[FolderEntry] = None  # not a move: the invariant counts every move as a folder in Submitted/


def parse_keys(option: str, value: Optional[str]) -> set[str]:
    keys = {k.strip() for k in (value or "").split(",") if k.strip()}
    for key in sorted(keys):
        if not key.isdigit():
            fatal(f"{option}: '{key}' is not a job key (a number)")
    return keys


def read_answers(args, rows, entries) -> Optional[dict[str, str]]:
    """{job key: new status} from --submitted and --dropped, or None when neither is given."""
    if args.submitted is None and args.dropped is None:  # an empty list is an answer too: "none"
        return None
    submitted = parse_keys("--submitted", args.submitted)
    dropped = parse_keys("--dropped", args.dropped)
    if submitted & dropped:
        fatal(f"In both --submitted and --dropped: {', '.join(sorted(submitted & dropped))}")
    folder_roots = defaultdict(list)
    for e in entries:
        folder_roots[e.key].append(e.root)
    for key in sorted(submitted | dropped):
        statuses = [r["Status"] for r in rows if r["_key"] == key]
        if not statuses:
            fatal(f"No tracker row for job key {key}")
        if not OPEN_STATUSES.intersection(statuses):
            fatal(f"Job key {key} is not open (status: {statuses[0] or 'blank'})")
        if key in submitted and key not in folder_roots:
            fatal(f"--submitted: job key {key} has no folder")
        # two rows with one id are ambiguous: they stay unresolved, like a job with two folders
        if key in dropped and len(statuses) == 1 and folder_roots.get(key) == [W.SUBMITTED]:
            fatal(f"--dropped: job key {key} has its folder in {W.SUBMITTED.name}/, so it was sent")
    return {**dict.fromkeys(submitted, "Submitted"), **dict.fromkeys(dropped, "Deleted")}


def plan_changes(rows, final_resolved, entangled, entry_by_path, duplicate_notes, answers=None):
    """Returns (changes, kept rows). `answers` is read_answers(); None keeps nothing."""
    row_to_folder = {row["_index"]: path for path, row in final_resolved.items()}
    today = date.today().isoformat()
    changes: list[Change] = []
    kept: list[dict] = []
    # --submitted moves folders out of Applications/ too, so a move that failed there is finished like any other
    unfinished_roots = REVIEWED_ROOTS if answers is None else (*REVIEWED_ROOTS, W.APPLICATIONS)

    for row in rows:
        if row["_index"] in entangled:
            continue
        folder = row_to_folder.get(row["_index"])
        if row["Status"] == "Submitted":
            # An earlier run saved the tracker but did not finish the move: finish it now.
            if folder is not None and entry_by_path[folder].root in unfinished_roots:
                changes.append(Change(row, None, "", entry_by_path[folder]))
            continue
        if row["Status"] not in OPEN_STATUSES:
            continue
        entry = entry_by_path[folder] if folder is not None else None
        answer = (answers or {}).get(row["_key"])
        if answer == "Deleted":
            note = f"Reconciled {today}: dropped by the candidate, marked Deleted"
            changes.append(Change(row, "Deleted", note, None, entry))  # read_answers refused Submitted/
            continue
        if entry is None:
            changes.append(Change(row, "Deleted", f"Reconciled {today}: no folder found, marked Deleted", None))
            continue
        if answer is None:
            if entry.root == W.APPLICATIONS:
                continue  # not reviewed yet
            if answers is not None and entry.root in REVIEWED_ROOTS:
                kept.append(row)
                continue
        move = entry if entry.root != W.SUBMITTED else None
        changes.append(
            Change(row, "Submitted", f"Reconciled {today}: folder found in {entry.root.name}/, marked Submitted", move)
        )

    for row, older_status in duplicate_notes:
        stamp = f"the row previously exists with status={older_status}"
        if stamp in (row["Notes"] or ""):
            continue  # already annotated; do not repeat on every run
        changes.append(Change(row, None, f"Reconciled {today}: {stamp}", None))
    return changes, kept


def compute_invariant(rows, changes, entries, final_resolved):
    new_status = {c.row["_index"]: c.new_status for c in changes if c.new_status is not None}
    submitted_rows = [r for r in rows if new_status.get(r["_index"], r["Status"]) == "Submitted"]
    final_folders = {e.path for e in entries if e.root == W.SUBMITTED} | {
        c.move_entry.path for c in changes if c.move_entry is not None
    }
    submitted_ids = {r["_index"] for r in submitted_rows}
    folder_of = {row["_index"]: path for path, row in final_resolved.items()}
    rows_without_folder = [r for r in submitted_rows if folder_of.get(r["_index"]) not in final_folders]
    folders_without_row = sorted(
        f for f in final_folders if f not in final_resolved or final_resolved[f]["_index"] not in submitted_ids
    )
    return (
        len(submitted_rows),
        len(final_folders),
        len(submitted_rows) == len(final_folders),
        rows_without_folder,
        folders_without_row,
    )


def plan_digest(changes: list[Change], kept: list[dict]) -> str:
    """A short hash of what the plan would do (rows, statuses, moves), not of the dated note text. A kept job counts
    too: it decides whether the round closes."""
    parts = sorted(
        f"{c.row['_index']}|{c.new_status}|{c.move_entry.path if c.move_entry else ''}|{'n' if c.note_line else ''}"
        + (f"|delete {c.delete_entry.path}" if c.delete_entry else "")
        for c in changes
    )
    if kept:
        parts.append("kept")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:12]


def invariant_problems(invariant) -> list[str]:
    """The lines that name the rows and folders that break the invariant."""
    _, _, _, rows_without_folder, folders_without_row = invariant
    return [
        f"Submitted row without a folder in {W.SUBMITTED.name}/: sheet row {r['_index'] + 1}, "
        f"{r['Company'] or '?'} - {r['Job Title'] or '?'}"
        for r in rows_without_folder
    ] + [f"folder in {W.SUBMITTED.name}/ without a Submitted row: {f.name}" for f in folders_without_row]


def build_report(apply_mode, applied, changes, unresolved, invariant, questions, kept) -> str:
    count_rows, count_folders, passed, _, _ = invariant
    lines: list[str] = []
    if not apply_mode:
        lines.append("DRY RUN - no changes written")
    elif not applied:
        lines.append("NOTHING APPLIED - " + ("the invariant failed" if not passed else "no changes planned"))
    for c in changes:
        who = f"  sheet row {c.row['_index'] + 1}: {c.row['Company'] or '?'} - {c.row['Job Title'] or '?'}: "
        if c.new_status is None and c.move_entry is not None:
            lines.append(who + f"already Submitted, folder moves from {c.move_entry.root.name}/ to {W.SUBMITTED.name}/")
        elif c.new_status is None:
            continue
        elif c.move_entry is not None:
            lines.append(
                who
                + f"{c.row['Status']} -> {c.new_status} (folder in {c.move_entry.root.name}/ moves to {W.SUBMITTED.name}/)"
            )
        elif c.delete_entry is not None:
            lines.append(
                who + f"{c.row['Status']} -> {c.new_status} (folder in {c.delete_entry.root.name}/ is deleted)"
            )
        elif c.new_status == "Submitted":
            lines.append(who + f"{c.row['Status']} -> Submitted (already in {W.SUBMITTED.name}/)")
        else:
            lines.append(who + f"{c.row['Status']} -> {c.new_status} (no folder)")
    for u in unresolved:
        lines.append(f"  unresolved ({u.reason}): {u.path.parent.name}/{u.path.name}")
    for r in kept:
        lines.append(
            f"  kept (not named): sheet row {r['_index'] + 1}: {r['Company'] or '?'} - {r['Job Title'] or '?'}: "
            f"stays {r['Status']}"
        )
    if kept:
        lines.append(f"Jobs kept: {len(kept)} (the round stays open: questions and undo backups are not cleared)")
    if not apply_mode or applied:
        lines.append(f"Rows -> Submitted: {sum(1 for c in changes if c.new_status == 'Submitted')}")
        lines.append(f"Rows -> Deleted:   {sum(1 for c in changes if c.new_status == 'Deleted')}")
        lines.append(f"Folders moved:     {sum(1 for c in changes if c.move_entry is not None)}")
        deleted = sum(1 for c in changes if c.delete_entry is not None)
        if deleted:
            lines.append(f"Folders deleted:   {deleted}")
        lines.append(
            f"Duplicate-row notes added: {sum(1 for c in changes if c.new_status is None and c.move_entry is None)}"
        )
        if kept:
            lines.append(f"Unanswered questions kept: {questions}")
        else:
            lines.append(
                f"Unanswered questions {'cleared' if applied else 'to clear'}: {questions}"
                + ("  (they are dropped with the round; a job that runs again asks again)" if questions else "")
            )
    lines.append(
        f"Invariant: {count_rows} Submitted rows == {count_folders} Submitted folders  {'PASS' if passed else 'FAIL'}"
    )
    lines += [f"  {line}" for line in invariant_problems(invariant)]
    lines.append(f"Unresolved folders: {len(unresolved)}")
    lines.append(f"Plan digest: {plan_digest(changes, kept)}")
    return "\n".join(lines)


def json_report(applied, changes, kept, unresolved, invariant, questions, backups, warnings, answers) -> str:
    def job(row: dict) -> dict:
        return {
            "key": row["_key"],
            "company": str(row["Company"] or ""),
            "title": str(row["Job Title"] or ""),
            "status": row["Status"],  # the status before the change
        }

    submitted, dropped, missing = [], [], []
    for c in changes:
        if c.new_status == "Submitted":
            submitted.append(job(c.row))
        elif c.new_status == "Deleted":
            (dropped if (answers or {}).get(c.row["_key"]) == "Deleted" else missing).append(job(c.row))
    ok = invariant[2]
    return json.dumps(
        {
            "applied": applied,
            "ok": ok,
            "digest": plan_digest(changes, kept),
            "changes": len(changes),
            "closes_round": ok and not kept,
            "submitted": submitted,
            "dropped": dropped,
            "missing": missing,
            "kept": [job(r) for r in kept],
            "unresolved": [{"folder": f"{u.path.parent.name}/{u.path.name}", "reason": u.reason} for u in unresolved],
            "questions": questions,
            "backups": backups,
            "problems": invariant_problems(invariant),
            "warnings": warnings,
        }
    )


def apply_changes(tracker: Tracker, changes: list[Change]) -> list[str]:
    """Save the tracker first (a stale file stops the run with nothing moved or deleted), then move the folders and
    delete the dropped ones. Returns what could not be moved or deleted."""
    moves = [(c.move_entry.path, W.SUBMITTED / c.move_entry.path.name) for c in changes if c.move_entry is not None]
    for _, dest in moves:
        if dest.exists():
            fatal(f"Move destination already exists, refusing to overwrite: {dest}")
    edited = False
    for c in changes:
        if c.new_status is not None:
            tracker.set_status(c.row["_index"], c.new_status, c.note_line)
            edited = True
        elif c.note_line:
            tracker.set_status(c.row["_index"], c.row["Status"], c.note_line)
            edited = True
    if edited:
        tracker.save()
    if moves:
        W.SUBMITTED.mkdir(parents=True, exist_ok=True)
    warnings = []
    left, left_applications = [], False
    for src, dest in moves:
        try:
            shutil.move(str(src), str(dest))
        except OSError as exc:
            # the tracker is saved already: the folders that stayed are listed, and the next run moves them
            left.append(f"{src.name} ({exc.strerror or exc})")
            left_applications = left_applications or src.parent == W.APPLICATIONS
    if left:
        again = "the next reconcile" + (" with --submitted or --dropped" if left_applications else "")
        warnings.append(
            f"{len(left)} folder(s) were not moved to Submitted/ and stay where they are; {again} moves them: "
            f"{', '.join(left)}"
        )
    stuck = []
    for path in (c.delete_entry.path for c in changes if c.delete_entry is not None):
        try:
            shutil.rmtree(path)
        except OSError as exc:
            stuck.append(f"{path.parent.name}/{path.name} ({exc.strerror or exc})")
    if stuck:
        # their rows are Deleted already, so no later run comes back for them
        warnings.append(f"{len(stuck)} folder(s) were not deleted; delete them by hand: {', '.join(stuck)}")
    return warnings


def run(args) -> int:
    try:
        tracker = Tracker(W.TRACKER)
    except TrackerError as exc:
        fatal(str(exc))
    rows = tracker.rows()
    entries = scan_folders()
    entry_by_path = {e.path: e for e in entries}

    final_resolved, unresolved, entangled, duplicate_notes = resolve(entries, rows)
    answers = read_answers(args, rows, entries)
    changes, kept = plan_changes(rows, final_resolved, entangled, entry_by_path, duplicate_notes, answers)
    invariant = compute_invariant(rows, changes, entries, final_resolved)

    if args.apply and args.expect is not None and args.expect != plan_digest(changes, kept):
        fatal(
            f"The plan changed since the dry run (expected digest {args.expect}, now {plan_digest(changes, kept)}). "
            "Nothing was applied; run the dry run again."
        )
    questions = pending_questions()
    applied = False
    warnings: list[str] = []

    def clear(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            if not args.json:
                raise
            # the tracker is saved by now: the object must still say what was done
            warnings.append(f"{path.name} could not be deleted; delete it by hand ({exc.strerror or exc})")

    if invariant[2] and args.apply and (changes or (questions and not kept)):
        try:
            warnings = apply_changes(tracker, changes)
        except (TrackerError, OSError) as exc:
            fatal(str(exc))
        if not args.json:  # at once: an error below must not swallow them
            for warning in warnings:
                print(f"WARNING {warning}")
        if not kept:
            # the tracker is written: the round is closed, so the questions nobody answered do not reach the next round
            clear(W.QUESTIONS_FILE)
        applied = True

    backups = sorted((W.STATE_DIR / "backup").glob(UNDO_BACKUPS))
    done = args.apply and invariant[2] and not kept
    if done:  # the round is closed (or nothing was left to close): the undo backups go with it
        for b in backups:
            clear(b)
    if args.json:
        print(json_report(applied, changes, kept, unresolved, invariant, questions, len(backups), warnings, answers))
    else:
        print(build_report(args.apply, applied, changes, unresolved, invariant, questions, kept))
    if backups and not args.json:
        state, hint = "to delete", "  (reconcile --apply deletes them for good)"
        if done:
            state, hint = "deleted", ""
        elif kept:
            state, hint = "kept", "  (the round stays open)"
        print(f"Undo-find-jobs tracker backups {state} ({len(backups)}): {', '.join(b.name for b in backups)}{hint}")
    if not invariant[2]:
        return 2
    return 1 if unresolved else 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="reconcile")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="report only (the default)")
    mode.add_argument("--apply", action="store_true", help="write the tracker and move the folders")
    parser.add_argument("--expect", metavar="DIGEST", help="with --apply: refuse when the plan digest differs")
    parser.add_argument("--submitted", metavar="KEYS", help="comma-separated job keys you submitted")
    parser.add_argument("--dropped", metavar="KEYS", help="comma-separated job keys you gave up")
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of the text report")
    args = parser.parse_args(argv)
    if args.expect is not None and not args.apply:
        parser.error("--expect needs --apply")
    try:
        return run(args)
    except Exception as exc:  # noqa: BLE001 - exit 1 means "unresolved folders", so an error must not look like it
        fatal(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
