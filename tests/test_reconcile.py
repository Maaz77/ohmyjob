"""scripts/reconcile.py: the new rule per folder location, dry run, --apply, exit codes and the invariant."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from job_key import job_key
from tracker import Tracker

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
OTHER_URL = "https://jobs.example.com/careers/opening?id=42&utm_source=x"


def url(n):
    return f"https://www.linkedin.com/jobs/view/{n}"


def run(workspace, *args):
    env = {**os.environ, "OHMYJOB_WORKSPACE": str(workspace)}
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "reconcile.py"), *args], capture_output=True, text=True, env=env
    )


def make(workspace, rows):
    """rows: [(job url, status)]. Returns the tracker."""
    shutil.rmtree(workspace / "Applications")  # the fixture's two sample folders have no rows here
    (workspace / "Applications").mkdir()
    t = Tracker.create(workspace / "Job_Tracker.xlsx")
    for u, status in rows:
        t.add_row({"Job URL": u, "Status": status, "Company": "Acme", "Job Title": "Analyst"})
    t.save()
    return Tracker(workspace / "Job_Tracker.xlsx")


def folder(workspace, where, key, name="Acme_Analyst"):
    path = workspace / where / f"{key}_{name}"
    path.mkdir(parents=True)
    (path / "job.md").write_text("x")
    return path


def status(workspace, n):
    return {r["_index"]: r for r in Tracker(workspace / "Job_Tracker.xlsx").rows()}[n]


def test_pending_review_folder_becomes_submitted_and_moves(workspace):
    make(workspace, [(url(1001), "Pending Review")])
    folder(workspace, "Pending-Review", 1001)
    r = run(workspace, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert status(workspace, 1)["Status"] == "Submitted"
    assert "folder found in Pending-Review/" in status(workspace, 1)["Notes"]
    assert (workspace / "Submitted" / "1001_Acme_Analyst" / "job.md").exists()
    assert not (workspace / "Pending-Review" / "1001_Acme_Analyst").exists()


def test_needs_attention_folder_becomes_submitted_and_moves(workspace):
    make(workspace, [(url(1002), "Needs Attention")])
    folder(workspace, "Needs-Attention", 1002)
    assert run(workspace, "--apply").returncode == 0
    assert status(workspace, 1)["Status"] == "Submitted"
    assert (workspace / "Submitted" / "1002_Acme_Analyst").is_dir()


def test_other_board_key_matches_its_folder(workspace):
    make(workspace, [(OTHER_URL, "Pending Review")])
    folder(workspace, "Pending-Review", job_key(OTHER_URL))
    assert run(workspace, "--apply").returncode == 0
    assert status(workspace, 1)["Status"] == "Submitted"


def test_no_folder_becomes_deleted(workspace):
    make(workspace, [(url(1003), "Resume Built")])
    assert run(workspace, "--apply").returncode == 0
    row = status(workspace, 1)
    assert row["Status"] == "Deleted"
    assert "no folder found" in row["Notes"]


def test_applications_folder_is_left_alone(workspace):
    make(workspace, [(url(1004), "Resume Built")])
    path = folder(workspace, "Applications", 1004)
    r = run(workspace, "--apply")
    assert r.returncode == 0
    assert status(workspace, 1)["Status"] == "Resume Built"
    assert status(workspace, 1)["Notes"] is None
    assert path.is_dir()


def test_resume_built_row_moved_by_hand_to_submitted(workspace):
    make(workspace, [(url(1021), "Resume Built")])
    path = folder(workspace, "Submitted", 1021)
    r = run(workspace, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert status(workspace, 1)["Status"] == "Submitted"
    assert "Invariant: 1 Submitted rows == 1 Submitted folders  PASS" in r.stdout
    assert path.is_dir()


def test_open_row_with_folder_already_in_submitted(workspace):
    make(workspace, [(url(1005), "Pending Review")])
    folder(workspace, "Submitted", 1005)
    assert run(workspace, "--apply").returncode == 0
    assert status(workspace, 1)["Status"] == "Submitted"
    assert (workspace / "Submitted" / "1005_Acme_Analyst").is_dir()


def test_terminal_rows_are_never_written(workspace):
    make(workspace, [(url(1006), "Skipped-LowFit"), (url(1007), "Deleted")])
    before = (workspace / "Job_Tracker.xlsx").read_bytes()
    assert run(workspace, "--apply").returncode == 0
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == before


def test_dry_run_is_the_default_and_writes_nothing(workspace):
    make(workspace, [(url(1008), "Pending Review"), (url(1009), "Matched")])
    folder(workspace, "Pending-Review", 1008)
    before = (workspace / "Job_Tracker.xlsx").read_bytes()
    for args in ((), ("--dry-run",)):
        r = run(workspace, *args)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "DRY RUN" in r.stdout
        assert "Rows -> Submitted: 1" in r.stdout and "Rows -> Deleted:   1" in r.stdout
        assert (workspace / "Job_Tracker.xlsx").read_bytes() == before
        assert (workspace / "Pending-Review" / "1008_Acme_Analyst").is_dir()
        assert not (workspace / "Submitted" / "1008_Acme_Analyst").exists()


def test_apply_and_dry_run_together_are_refused(workspace):
    make(workspace, [(url(1010), "Found")])
    assert run(workspace, "--apply", "--dry-run").returncode == 2


def test_second_apply_changes_nothing(workspace):
    make(workspace, [(url(1011), "Pending Review"), (url(1012), "Found")])
    folder(workspace, "Pending-Review", 1011)
    assert run(workspace, "--apply").returncode == 0
    after = (workspace / "Job_Tracker.xlsx").read_bytes()
    r = run(workspace, "--apply")
    assert r.returncode == 0 and "no changes planned" in r.stdout
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == after


def test_unresolved_folder_exits_1_but_applies_the_rest(workspace):
    make(workspace, [(url(1013), "Pending Review")])
    folder(workspace, "Pending-Review", 1013)
    folder(workspace, "Pending-Review", 5555)  # no row has this id
    r = run(workspace, "--apply")
    assert r.returncode == 1
    assert "unresolved (no-match)" in r.stdout and "Unresolved folders: 1" in r.stdout
    assert status(workspace, 1)["Status"] == "Submitted"
    assert (workspace / "Pending-Review" / "5555_Acme_Analyst").is_dir()


def test_folder_without_a_leading_id_is_ignored(workspace):
    make(workspace, [(url(1014), "Found")])
    (workspace / "Pending-Review" / "Acme_Analyst").mkdir()
    r = run(workspace)
    assert "Unresolved folders: 0" in r.stdout


def test_duplicate_rows_are_left_untouched_and_exit_1(workspace):
    make(workspace, [(url(1015), "Pending Review"), (url(1015), "Pending Review")])
    folder(workspace, "Pending-Review", 1015)
    r = run(workspace, "--apply")
    assert r.returncode == 1 and "ambiguous-row" in r.stdout
    assert status(workspace, 1)["Status"] == "Pending Review"
    assert status(workspace, 2)["Status"] == "Pending Review"
    assert (workspace / "Pending-Review" / "1015_Acme_Analyst").is_dir()


def test_duplicate_note_goes_on_the_newer_row_once(workspace):
    t = Tracker.create(workspace / "Job_Tracker.xlsx")
    t.add_row({"Job URL": url(1020), "Status": "Submitted", "Date Found": "2026-01-01"})
    t.add_row({"Job URL": url(1020), "Status": "Matched", "Date Found": "2026-02-01"})
    t.save()
    shutil.rmtree(workspace / "Applications")
    folder(workspace, "Submitted", 1020)
    assert run(workspace, "--apply").returncode == 1
    older, newer = status(workspace, 1), status(workspace, 2)
    assert older["Notes"] is None
    assert newer["Notes"].count("previously exists with status=Submitted") == 1
    after = (workspace / "Job_Tracker.xlsx").read_bytes()
    run(workspace, "--apply")
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == after


def test_invariant_failure_exits_2_and_writes_nothing(workspace):
    # A Submitted row without a Submitted folder.
    make(workspace, [(url(1016), "Submitted"), (url(1017), "Pending Review")])
    folder(workspace, "Pending-Review", 1017)
    before = (workspace / "Job_Tracker.xlsx").read_bytes()
    r = run(workspace, "--apply")
    assert r.returncode == 2
    assert "2 Submitted rows == 1 Submitted folders  FAIL" in r.stdout
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == before
    assert (workspace / "Pending-Review" / "1017_Acme_Analyst").is_dir()


def test_missing_tracker_is_fatal(workspace):
    r = run(workspace)
    assert r.returncode == 3 and r.stderr.startswith("FATAL")


def test_stale_tracker_is_fatal_and_nothing_moves(workspace, monkeypatch):
    make(workspace, [(url(1018), "Pending Review")])
    folder(workspace, "Pending-Review", 1018)
    monkeypatch.setenv("OHMYJOB_WORKSPACE", str(workspace))
    monkeypatch.syspath_prepend(str(SCRIPTS))
    for name in ("workspace", "reconcile"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import reconcile as rc

    # Another run saves the tracker after this run loaded it.
    original = rc.Tracker

    class Racing(original):
        def save(self):
            other = original(self.path)
            other.set_cell(1, "Notes", "edited elsewhere")
            other.save()
            super().save()

    rc.Tracker = Racing
    try:
        code = rc.main(["--apply"])
    except SystemExit as exc:
        code = exc.code
    finally:
        rc.Tracker = original
        sys.modules.pop("reconcile", None)
        sys.modules.pop("workspace", None)
    assert code == 3
    assert status(workspace, 1)["Status"] == "Pending Review"
    assert (workspace / "Pending-Review" / "1018_Acme_Analyst").is_dir()


def test_one_job_in_two_folders_is_left_alone(workspace):
    make(workspace, [(url(1019), "Pending Review")])
    folder(workspace, "Pending-Review", 1019)
    (workspace / "Submitted" / "1019_Acme_Analyst").mkdir()
    # two folders for one row: the row stays, and the invariant (0 Submitted rows, 1 Submitted folder) stops the run
    r = run(workspace, "--apply")
    assert r.returncode == 2 and "shared-folder" in r.stdout
    assert status(workspace, 1)["Status"] == "Pending Review"


def test_terminal_row_with_a_reviewed_folder_only_moves_the_folder(workspace):
    make(workspace, [(url(1021), "Submitted")])
    folder(workspace, "Needs-Attention", 1021)
    before = status(workspace, 1)
    r = run(workspace)
    assert "already Submitted, folder moves from Needs-Attention/ to Submitted/" in r.stdout
    assert run(workspace, "--apply").returncode == 0
    assert (workspace / "Submitted" / "1021_Acme_Analyst").is_dir()
    assert status(workspace, 1)["Notes"] == before["Notes"]


def test_created_submitted_dir(workspace):
    make(workspace, [(url(1022), "Pending Review")])
    folder(workspace, "Pending-Review", 1022)
    shutil.rmtree(workspace / "Submitted")
    assert run(workspace, "--apply").returncode == 0
    assert (workspace / "Submitted" / "1022_Acme_Analyst").is_dir()


@pytest.fixture
def rc(workspace, monkeypatch):
    monkeypatch.setenv("OHMYJOB_WORKSPACE", str(workspace))
    monkeypatch.syspath_prepend(str(SCRIPTS))
    # Put the originals back: other test files hold them and their exception classes. Not with monkeypatch.delitem,
    # because a test that calls monkeypatch.undo() would restore them early and the pops below would drop them.
    originals = {name: sys.modules.pop(name) for name in ("workspace", "reconcile") if name in sys.modules}
    import reconcile

    yield reconcile
    for name in ("workspace", "reconcile"):
        sys.modules.pop(name, None)
    sys.modules.update(originals)


def test_failed_move_after_save_is_healed_by_the_next_run(workspace, rc, monkeypatch, capsys):
    make(workspace, [(url(1023), "Pending Review"), (url(1024), "Pending Review")])
    folder(workspace, "Pending-Review", 1023)
    folder(workspace, "Pending-Review", 1024)

    def broken(src, dest):
        raise PermissionError("denied")

    monkeypatch.setattr(rc.shutil, "move", broken)
    rc.main(["--apply"])
    out = capsys.readouterr().out
    assert "2 folder(s) were not moved" in out and "1023_Acme_Analyst (denied)" in out
    assert status(workspace, 1)["Status"] == "Submitted"  # saved, folders not moved
    monkeypatch.undo()
    r = run(workspace)
    assert r.returncode == 0, r.stdout
    assert r.stdout.count("already Submitted, folder moves") == 2
    r = run(workspace, "--apply")
    assert r.returncode == 0, r.stdout
    assert (workspace / "Submitted" / "1023_Acme_Analyst").is_dir()
    assert (workspace / "Submitted" / "1024_Acme_Analyst").is_dir()
    assert "Invariant: 2 Submitted rows == 2 Submitted folders  PASS" in run(workspace).stdout


def test_a_tracker_save_that_fails_moves_no_folder(workspace, rc, monkeypatch, capsys):
    """Spec 5: the tracker is saved first, so a failed save leaves every folder where it is."""
    make(workspace, [(url(1123), "Pending Review")])
    src = folder(workspace, "Pending-Review", 1123)

    def broken(self):
        raise rc.TrackerError("the workbook is open elsewhere")

    monkeypatch.setattr(rc.Tracker, "save", broken)
    with pytest.raises(SystemExit) as exc:
        rc.main(["--apply"])
    assert exc.value.code == 3
    assert "the workbook is open elsewhere" in capsys.readouterr().err
    assert src.is_dir() and not (workspace / "Submitted" / src.name).exists()


def test_collision_precheck_refuses_before_any_write(workspace, rc, capsys):
    t = make(workspace, [(url(1025), "Pending Review")])
    src = folder(workspace, "Pending-Review", 1025)
    (workspace / "Submitted" / src.name).mkdir()
    entry = rc.FolderEntry(path=src, root=workspace / "Pending-Review", key="1025")
    row = t.rows()[0]
    before = (workspace / "Job_Tracker.xlsx").read_bytes()
    with pytest.raises(SystemExit) as exc:
        rc.apply_changes(t, [rc.Change(row, "Submitted", "note", entry)])
    assert exc.value.code == 3 and "already exists" in capsys.readouterr().err
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == before
    assert src.is_dir()


def test_digest_guards_apply(workspace):
    make(workspace, [(url(1026), "Pending Review"), (url(1027), "Matched")])
    folder(workspace, "Pending-Review", 1026)
    out = run(workspace).stdout
    digest = out.split("Plan digest: ")[1].split()[0]
    assert run(workspace).stdout == out  # stable
    # a folder is deleted after the dry run: the plan changes
    shutil.rmtree(workspace / "Pending-Review" / "1026_Acme_Analyst")
    before = (workspace / "Job_Tracker.xlsx").read_bytes()
    r = run(workspace, "--apply", "--expect", digest)
    assert r.returncode == 3 and "plan changed" in r.stderr
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == before
    assert run(workspace, "--expect", digest).returncode == 2  # needs --apply


def test_matching_digest_applies(workspace):
    make(workspace, [(url(1028), "Pending Review")])
    folder(workspace, "Pending-Review", 1028)
    digest = run(workspace).stdout.split("Plan digest: ")[1].split()[0]
    assert run(workspace, "--apply", "--expect", digest).returncode == 0
    assert status(workspace, 1)["Status"] == "Submitted"


def test_invariant_failure_names_rows_and_folders_and_says_nothing_applied(workspace):
    make(workspace, [(url(1029), "Submitted"), (url(1030), "Submitted")])
    folder(workspace, "Submitted", 7777)  # a Submitted folder with no row
    r = run(workspace, "--apply")
    assert r.returncode == 2
    assert "NOTHING APPLIED" in r.stdout and "Folders moved" not in r.stdout
    assert "Submitted row without a folder in Submitted/: sheet row 2" in r.stdout
    assert "folder in Submitted/ without a Submitted row: 7777_Acme_Analyst" in r.stdout


def test_report_lines_show_sheet_rows_and_locations(workspace):
    make(workspace, [(url(1031), "Pending Review"), (url(1032), "Pending Review"), (url(1033), "Found")])
    folder(workspace, "Pending-Review", 1031)
    folder(workspace, "Submitted", 1032)
    out = run(workspace).stdout
    assert (
        "sheet row 2: Acme - Analyst: Pending Review -> Submitted (folder in Pending-Review/ moves to Submitted/)"
        in out
    )
    assert "sheet row 3: Acme - Analyst: Pending Review -> Submitted (already in Submitted/)" in out
    assert "sheet row 4: Acme - Analyst: Found -> Deleted (no folder)" in out


def test_unexpected_error_is_fatal_not_exit_1(workspace, rc, monkeypatch, capsys):
    make(workspace, [(url(1034), "Found")])

    def boom():
        raise PermissionError("no access")

    monkeypatch.setattr(rc, "scan_folders", boom)
    with pytest.raises(SystemExit) as exc:
        rc.main([])
    assert exc.value.code == 3 and "FATAL: PermissionError" in capsys.readouterr().err


def questions_file(workspace, items=("Which visa do you hold?",)):
    path = workspace / ".ohmyjob" / "questions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{"q": q, "jobs": ["Acme | Analyst"], "asked": "2026-01-01"} for q in items]))
    return path


def test_dry_run_keeps_the_waiting_questions(workspace):
    make(workspace, [(url(1040), "Pending Review")])
    folder(workspace, "Pending-Review", 1040)
    path = questions_file(workspace)
    out = run(workspace).stdout
    assert "Unanswered questions to clear: 1" in out
    assert path.exists()


def test_apply_clears_the_waiting_questions_even_with_no_row_change(workspace):
    make(workspace, [(url(1041), "Deleted")])  # nothing to change in the tracker
    path = questions_file(workspace, ("Q one?", "Q two?"))
    r = run(workspace, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Unanswered questions cleared: 2" in r.stdout
    assert not path.exists()


def test_invariant_failure_keeps_the_waiting_questions(workspace):
    make(workspace, [(url(1042), "Submitted"), (url(1043), "Pending Review")])
    folder(workspace, "Pending-Review", 1043)
    path = questions_file(workspace)
    r = run(workspace, "--apply")
    assert r.returncode == 2
    assert path.exists()


def test_a_damaged_questions_file_is_not_fatal(workspace):
    make(workspace, [(url(1044), "Pending Review")])
    folder(workspace, "Pending-Review", 1044)
    questions_file(workspace).write_text("{ not json")
    r = run(workspace, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Unanswered questions cleared: 0" in r.stdout


def test_undo_find_jobs_backups_are_listed_by_dry_run_and_deleted_by_apply(workspace):
    make(workspace, [(url(1001), "Found")])
    backup_dir = workspace / ".ohmyjob" / "backup"
    backup_dir.mkdir(parents=True)
    undo = backup_dir / "Job_Tracker-20261117T090000Z.pre-undo.xlsx"
    profile = backup_dir / "Profile-20261117T090000Z.md"
    undo.write_text("x")
    profile.write_text("x")
    out = run(workspace).stdout
    assert undo.name in out and "to delete" in out and undo.exists()
    run(workspace, "--apply")
    assert not undo.exists() and profile.exists()


def snapshot_tree(workspace):
    """The tracker bytes, the questions and every path in the job folders: what a refusal must not touch."""
    roots = ("Applications", "Pending-Review", "Needs-Attention", "Submitted", ".ohmyjob")
    paths = sorted(p.relative_to(workspace).as_posix() for r in roots for p in (workspace / r).rglob("*"))
    return (workspace / "Job_Tracker.xlsx").read_bytes(), paths


def undo_backup(workspace):
    path = workspace / ".ohmyjob" / "backup" / "Job_Tracker-20261117T090000Z.pre-undo.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    return path


@pytest.mark.parametrize("option", ["--submitted=", "--dropped="])
def test_an_empty_answer_keeps_the_reviewed_jobs(workspace, option):
    make(workspace, [(url(2001), "Pending Review"), (url(2002), "Needs Attention"), (url(2003), "Found")])
    a = folder(workspace, "Pending-Review", 2001)
    b = folder(workspace, "Needs-Attention", 2002)
    r = run(workspace, "--apply", option)
    assert r.returncode == 0, r.stdout + r.stderr
    assert a.is_dir() and b.is_dir()
    assert [status(workspace, n)["Status"] for n in (1, 2, 3)] == ["Pending Review", "Needs Attention", "Deleted"]
    assert "Jobs kept: 2" in r.stdout


def test_an_unnamed_job_is_kept_while_named_jobs_change(workspace):
    make(workspace, [(url(2004), "Pending Review"), (url(2005), "Pending Review")])
    folder(workspace, "Pending-Review", 2004)
    unnamed = folder(workspace, "Pending-Review", 2005)
    r = run(workspace, "--apply", "--submitted", "2004")
    assert r.returncode == 0, r.stdout + r.stderr
    assert status(workspace, 1)["Status"] == "Submitted" and status(workspace, 2)["Status"] == "Pending Review"
    assert unnamed.is_dir() and (workspace / "Submitted" / "2004_Acme_Analyst").is_dir()


def test_submitted_from_applications_moves_the_folder(workspace):
    make(workspace, [(url(2006), "Resume Built")])
    src = folder(workspace, "Applications", 2006)
    r = run(workspace, "--apply", "--submitted=2006")
    assert r.returncode == 0, r.stdout + r.stderr
    assert status(workspace, 1)["Status"] == "Submitted"
    assert not src.exists() and (workspace / "Submitted" / src.name / "job.md").exists()


def test_a_failed_move_out_of_applications_is_finished_by_the_next_answer(workspace, rc, monkeypatch, capsys):
    make(workspace, [(url(2007), "Resume Built")])
    folder(workspace, "Applications", 2007)

    def broken(src, dest):
        raise PermissionError("denied")

    monkeypatch.setattr(rc.shutil, "move", broken)
    assert rc.main(["--apply", "--submitted=2007", "--json"]) == 0
    assert "with --submitted or --dropped moves them" in json.loads(capsys.readouterr().out)["warnings"][0]
    monkeypatch.undo()
    r = run(workspace, "--apply", "--submitted=")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (workspace / "Submitted" / "2007_Acme_Analyst").is_dir()


@pytest.mark.parametrize("where", ["Applications", "Pending-Review", "Needs-Attention", None])
def test_dropped_deletes_the_folder(workspace, where):
    make(workspace, [(url(2008), "Pending Review")])
    path = folder(workspace, where, 2008) if where else None
    preview = run(workspace, "--dropped=2008").stdout  # all the candidate sees before a permanent delete
    if where:
        assert f"Pending Review -> Deleted (folder in {where}/ is deleted)" in preview
        assert "Folders deleted:   1" in preview and path.is_dir()
    r = run(workspace, "--apply", "--dropped=2008")
    assert r.returncode == 0, r.stdout + r.stderr
    assert status(workspace, 1)["Status"] == "Deleted"
    assert path is None or not path.exists()
    assert "Invariant: 0 Submitted rows == 0 Submitted folders  PASS" in r.stdout


def test_dropped_with_a_folder_in_submitted_is_refused(workspace):
    # a second Submitted row without a folder makes the counts match: the invariant alone would let it through
    make(workspace, [(url(2009), "Pending Review"), (url(2027), "Submitted")])
    folder(workspace, "Submitted", 2009)
    before = snapshot_tree(workspace)
    r = run(workspace, "--apply", "--dropped=2009")
    assert r.returncode == 3 and "so it was sent" in r.stderr
    assert snapshot_tree(workspace) == before


@pytest.mark.parametrize(
    "options, message",
    [
        (["--submitted=abc"], "not a job key"),
        (["--dropped=2010,x"], "not a job key"),
        (["--submitted=2010", "--dropped=2010"], "both"),
        (["--dropped=9999"], "No tracker row"),
        (["--dropped=2011"], "not open"),
        (["--submitted=2012"], "has no folder"),
        (["--submitted=2011"], "not open"),
        (["--dropped=2028"], "not open (status: blank)"),
        (["--dropped=2029"], "not open (status: applied)"),
    ],
)
def test_refusals_exit_3_and_write_nothing(workspace, options, message):
    rows = [(url(2010), "Pending Review"), (url(2011), "Submitted"), (url(2012), "Found")]
    t = make(workspace, rows + [(url(2028), None), (url(2029), None)])
    t.set_cell(5, "Status", "applied")  # typed by hand
    t.save()
    folder(workspace, "Pending-Review", 2010)
    folder(workspace, "Submitted", 2011)
    questions_file(workspace)
    undo_backup(workspace)
    before = snapshot_tree(workspace)
    r = run(workspace, "--apply", "--json", *options)
    assert r.returncode == 3 and r.stdout == ""
    assert r.stderr.startswith("FATAL: ") and message in r.stderr and len(r.stderr.strip().splitlines()) == 1
    assert snapshot_tree(workspace) == before


def test_a_named_ambiguous_row_stays_untouched(workspace):
    make(workspace, [(url(2013), "Pending Review"), (url(2013), "Matched")])
    path = folder(workspace, "Pending-Review", 2013)
    r = run(workspace, "--apply", "--dropped=2013", "--json")
    assert r.returncode == 1, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["unresolved"] == [{"folder": f"Pending-Review/{path.name}", "reason": "ambiguous-row"}]
    assert out["dropped"] == [] and path.is_dir()
    assert status(workspace, 1)["Status"] == "Pending Review"


@pytest.mark.parametrize("option", ["--submitted=2025", "--dropped=2025"])
def test_a_named_job_with_two_folders_stays_untouched(workspace, option):
    make(workspace, [(url(2025), "Pending Review")])
    folder(workspace, "Pending-Review", 2025)
    folder(workspace, "Applications", 2025)
    before = snapshot_tree(workspace)
    r = run(workspace, "--apply", option, "--json")
    assert r.returncode == 1, r.stdout + r.stderr
    assert {u["reason"] for u in json.loads(r.stdout)["unresolved"]} == {"shared-folder"}
    assert snapshot_tree(workspace)[1] == before[1] and status(workspace, 1)["Status"] == "Pending Review"


def test_digest_covers_the_folders_to_delete(workspace):
    make(workspace, [(url(2014), "Pending Review")])
    path = folder(workspace, "Pending-Review", 2014)
    digest = json.loads(run(workspace, "--dropped=2014", "--json").stdout)["digest"]
    shutil.rmtree(path)  # same row change, but nothing left to delete
    before = (workspace / "Job_Tracker.xlsx").read_bytes()
    r = run(workspace, "--apply", "--expect", digest, "--dropped=2014")
    assert r.returncode == 3 and "plan changed" in r.stderr
    assert (workspace / "Job_Tracker.xlsx").read_bytes() == before


@pytest.mark.parametrize("other_change", [True, False])
def test_a_kept_job_keeps_the_round_open(workspace, other_change):
    rows = [(url(2015), "Pending Review")] + ([(url(2016), "Found")] if other_change else [])
    make(workspace, rows)
    folder(workspace, "Pending-Review", 2015)
    questions, backup = questions_file(workspace), undo_backup(workspace)
    r = run(workspace, "--apply", "--submitted=")
    assert r.returncode == 0, r.stdout + r.stderr
    assert questions.exists() and backup.exists()
    assert "the round stays open" in r.stdout and "backups kept (1)" in r.stdout
    r = run(workspace, "--apply", "--submitted=2015")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not questions.exists() and not backup.exists()


def test_json_dry_run_and_apply(workspace):
    make(
        workspace,
        [(url(2017), "Pending Review"), (url(2018), "Found"), (url(2019), "Matched"), (url(2020), "Pending Review")],
    )
    folder(workspace, "Pending-Review", 2017)
    folder(workspace, "Applications", 2018)
    folder(workspace, "Pending-Review", 2020)
    questions_file(workspace)
    undo_backup(workspace)

    def job(n, was):
        return {"key": str(n), "company": "Acme", "title": "Analyst", "status": was}

    dry = run(workspace, "--submitted=2017", "--dropped=2018", "--json")
    assert dry.returncode == 0, dry.stderr
    plan = json.loads(dry.stdout)
    assert plan == {
        "applied": False,
        "ok": True,
        "digest": plan["digest"],
        "changes": 3,
        "closes_round": False,
        "submitted": [job(2017, "Pending Review")],
        "dropped": [job(2018, "Found")],
        "missing": [job(2019, "Matched")],
        "kept": [job(2020, "Pending Review")],
        "unresolved": [],
        "questions": 1,
        "backups": 1,
        "problems": [],
        "warnings": [],
    }
    done = run(workspace, "--apply", "--expect", plan["digest"], "--submitted=2017", "--dropped=2018", "--json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {**plan, "applied": True}


def test_json_without_answers_closes_the_round(workspace):
    make(workspace, [(url(2021), "Pending Review")])
    folder(workspace, "Pending-Review", 2021)
    out = json.loads(run(workspace, "--apply", "--json").stdout)
    assert out["applied"] and out["closes_round"] and out["kept"] == [] and out["changes"] == 1


def test_json_when_the_invariant_fails(workspace):
    make(workspace, [(url(2022), "Submitted")])
    r = run(workspace, "--apply", "--json")
    assert r.returncode == 2
    out = json.loads(r.stdout)
    assert not out["ok"] and not out["applied"] and not out["closes_round"]
    assert out["problems"] == ["Submitted row without a folder in Submitted/: sheet row 2, Acme - Analyst"]


def test_a_folder_that_cannot_be_deleted_is_a_warning(workspace, rc, monkeypatch, capsys):
    make(workspace, [(url(2023), "Pending Review")])
    path = folder(workspace, "Pending-Review", 2023)

    def broken(target):
        raise PermissionError("denied")

    monkeypatch.setattr(rc.shutil, "rmtree", broken)
    assert rc.main(["--apply", "--dropped=2023"]) == 0
    assert f"WARNING 1 folder(s) were not deleted; delete them by hand: Pending-Review/{path.name}" in (
        capsys.readouterr().out
    )
    assert status(workspace, 1)["Status"] == "Deleted"


def test_a_failed_save_deletes_nothing(workspace, rc, monkeypatch):
    make(workspace, [(url(2024), "Pending Review")])
    path = folder(workspace, "Pending-Review", 2024)

    def broken(self):
        raise rc.TrackerError("the workbook is open elsewhere")

    monkeypatch.setattr(rc.Tracker, "save", broken)
    with pytest.raises(SystemExit) as exc:
        rc.main(["--apply", "--dropped=2024"])
    assert exc.value.code == 3 and path.is_dir()


def test_apply_refuses_when_a_kept_job_is_gone(workspace):
    make(workspace, [(url(2030), "Pending Review"), (url(2031), "Needs Attention")])
    folder(workspace, "Pending-Review", 2030)
    kept = folder(workspace, "Needs-Attention", 2031)
    questions, backup = questions_file(workspace), undo_backup(workspace)
    digest = json.loads(run(workspace, "--submitted=2030", "--json").stdout)["digest"]
    shutil.move(kept, workspace / "Applications" / kept.name)  # the same row changes, but the round would now close
    r = run(workspace, "--apply", "--expect", digest, "--submitted=2030")
    assert r.returncode == 3 and "plan changed" in r.stderr
    assert questions.exists() and backup.exists()


def lock(monkeypatch, name):
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self.name == name:
            raise PermissionError("denied")
        real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)


@pytest.mark.parametrize("locked", ["questions.json", "Job_Tracker-20261117T090000Z.pre-undo.xlsx"])
def test_json_still_reports_when_clearing_up_fails(workspace, rc, monkeypatch, capsys, locked):
    make(workspace, [(url(2032), "Pending Review")])
    path = folder(workspace, "Pending-Review", 2032)
    questions_file(workspace)
    undo_backup(workspace)
    lock(monkeypatch, locked)
    assert rc.main(["--apply", "--dropped=2032", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["applied"] and not path.exists()
    assert out["warnings"] == [f"{locked} could not be deleted; delete it by hand (denied)"]


def test_text_warnings_come_out_before_a_failed_clear_up(workspace, rc, monkeypatch, capsys):
    make(workspace, [(url(2033), "Pending Review")])
    folder(workspace, "Pending-Review", 2033)
    questions_file(workspace)

    def broken(src, dest):
        raise PermissionError("denied")

    monkeypatch.setattr(rc.shutil, "move", broken)
    lock(monkeypatch, "questions.json")
    with pytest.raises(SystemExit) as exc:
        rc.main(["--apply"])
    captured = capsys.readouterr()
    assert exc.value.code == 3 and "were not moved" in captured.out and "FATAL: PermissionError" in captured.err
