"""scripts/delete_jobs.py: only the named jobs change, all or nothing, and no folder goes before its row is saved."""

import json
import os
import subprocess
import sys

import pytest
from test_reconcile import SCRIPTS, folder, questions_file, status, undo_backup, url
from tracker import Tracker


def run(workspace, keys):
    env = {**os.environ, "OHMYJOB_WORKSPACE": str(workspace)}
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "delete_jobs.py"), keys], capture_output=True, text=True, env=env
    )


def make(workspace, rows):
    """rows: [(job key, status)] or [(job key, status, notes)]."""
    t = Tracker.create(workspace / "Job_Tracker.xlsx")
    for key, state, *notes in rows:
        row = {"Job URL": url(key), "Status": state, "Company": "Acme", "Job Title": "Analyst"}
        t.add_row({**row, "Notes": notes[0]} if notes else row)
    t.save()


def snapshot(workspace):
    return {str(p): p.read_bytes() if p.is_file() else None for p in workspace.rglob("*")}


def test_only_the_named_jobs_change(workspace):
    make(
        workspace,
        [(1001, "Found", "old note"), (1002, "Needs Attention"), (1003, "Matched"), (1004, "Pending Review")],
    )
    found = folder(workspace, "Applications", 1001)
    blocked = folder(workspace, "Needs-Attention", 1002)
    pending = folder(workspace, "Pending-Review", 1004)
    stray = folder(workspace, "Submitted", 9999)
    questions, backup = questions_file(workspace), undo_backup(workspace)
    r = run(workspace, "1001,1002")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"deleted": 2, "warnings": []}
    assert status(workspace, 1)["Status"] == status(workspace, 2)["Status"] == "Deleted"
    notes = status(workspace, 1)["Notes"].splitlines()
    assert notes[0] == "old note" and notes[-1].endswith(": the user deleted it in the app")
    assert notes[-1].startswith("Deleted 2")
    assert not found.exists() and not blocked.exists()
    assert status(workspace, 3)["Status"] == "Matched" and status(workspace, 4)["Status"] == "Pending Review"
    assert pending.is_dir() and stray.is_dir() and questions.exists() and backup.exists()


GOOD = (1001, "Found")


@pytest.mark.parametrize(
    "key, rows, folders",
    [
        ("abc", [], []),
        ("4040", [], []),
        ("1002", [(1002, "Submitted")], []),
        ("1002", [(1002, "Deleted")], []),
        ("1002", [(1002, "")], []),
        ("1002", [(1002, "Found")], [("Submitted", "Acme_Analyst")]),
        ("1002", [(1002, "Found"), (1002, "Found")], [("Applications", "Acme_Analyst")]),
        ("1002", [(1002, "Found"), (1002, "Found")], []),
        ("1002", [(1002, "Found"), (1002, "Deleted")], []),
        ("1002", [(1002, "Found")], [("Applications", "Acme_Analyst"), ("Needs-Attention", "Acme_Again")]),
    ],
    ids=[
        "not-a-number",
        "unknown",
        "submitted",
        "deleted",
        "blank-status",
        "folder-in-submitted",
        "two-rows",
        "two-rows-no-folder",
        "one-open-one-deleted-row",
        "two-folders",
    ],
)
def test_one_refused_key_writes_nothing(workspace, key, rows, folders):
    make(workspace, [GOOD, *rows])
    folder(workspace, "Applications", 1001)
    for where, name in folders:
        folder(workspace, where, key, name)
    before = snapshot(workspace)
    r = run(workspace, f"1001,{key}")
    assert r.returncode == 3, r.stdout + r.stderr
    assert r.stdout == "" and r.stderr.startswith("FATAL: ") and len(r.stderr.splitlines()) == 1
    assert snapshot(workspace) == before


def test_an_open_job_without_a_folder(workspace):
    make(workspace, [(1001, "Resume Failed")])
    r = run(workspace, "1001")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["deleted"] == 1
    assert status(workspace, 1)["Status"] == "Deleted"


def test_the_tracker_open_in_excel_deletes_nothing(workspace):
    make(workspace, [GOOD, (1002, "Needs Attention")])
    folder(workspace, "Applications", 1001)
    folder(workspace, "Needs-Attention", 1002)
    (workspace / "~$Job_Tracker.xlsx").write_text("x")
    before = snapshot(workspace)
    r = run(workspace, "1001,1002")
    assert r.returncode == 3 and r.stdout == ""
    assert r.stderr.startswith("FATAL: Close the tracker") and len(r.stderr.splitlines()) == 1
    assert snapshot(workspace) == before


@pytest.fixture
def dj(workspace, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    # the modules read the workspace when imported; the originals go back for the other test files
    names = ("workspace", "reconcile", "delete_jobs")
    originals = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    import delete_jobs

    yield delete_jobs
    for name in names:
        sys.modules.pop(name, None)
    sys.modules.update(originals)


def test_a_folder_that_cannot_be_deleted_is_a_warning(workspace, dj, monkeypatch, capsys):
    make(workspace, [GOOD])
    path = folder(workspace, "Applications", 1001)

    def broken(target):
        raise PermissionError("denied")

    monkeypatch.setattr(sys.modules["reconcile"].shutil, "rmtree", broken)
    assert dj.main(["1001"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["deleted"] == 1 and f"Applications/{path.name}" in out["warnings"][0]
    assert status(workspace, 1)["Status"] == "Deleted"
