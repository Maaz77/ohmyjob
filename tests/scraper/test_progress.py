"""<workspace>/.ohmyjob/run/scrape.json: what a reader sees while scrape.run searches."""

import json
import time

import pytest

import freehire_source
import scrape
import workspace as W
from conftest import frame, post


def progress_writes(monkeypatch):
    """Every content scrape.json was replaced with, in order."""
    writes = []
    real = W.replace_file

    def spy(src, dst, *args, **kwargs):
        real(src, dst, *args, **kwargs)
        if dst.name == "scrape.json":
            writes.append(json.loads(dst.read_text(encoding="utf-8")))

    monkeypatch.setattr(W, "replace_file", spy)
    return writes


def seen(writes):
    return [[(b["board"], b["state"], b["done"], b["read"]) for b in w["boards"]] for w in writes]


def test_progress_goes_through_waiting_searching_and_done(setup, monkeypatch):
    root, boards, calls, configure = setup
    boards["linkedin"] = frame(post())
    writes = progress_writes(monkeypatch)
    before = time.time()
    search = configure(sources=["linkedin", "indeed"], search_query=["Operations Analyst", "Data Analyst"])
    assert scrape.run(root, search) == 0

    waiting = ("indeed", "waiting", 0, 0)
    li = ("linkedin", "done", 2, 2)
    assert seen(writes) == [
        [("linkedin", "waiting", 0, 0), waiting],
        [("linkedin", "searching", 0, 0), waiting],
        [("linkedin", "searching", 1, 1), waiting],
        [("linkedin", "searching", 2, 2), waiting],
        [li, waiting],
        [li, ("indeed", "searching", 0, 0)],
        [li, ("indeed", "searching", 1, 0)],
        [li, ("indeed", "searching", 2, 0)],
        [li, ("indeed", "done", 2, 0)],
    ]
    assert before <= writes[0]["started"] <= time.time()
    assert {w["started"] for w in writes} == {writes[0]["started"]}
    assert all(b["terms"] == 2 for w in writes for b in w["boards"])
    assert json.loads((root / ".ohmyjob" / "run" / "scrape.json").read_text(encoding="utf-8")) == writes[-1]


def test_a_board_that_returned_only_an_error_is_failed(setup, monkeypatch):
    root, boards, calls, configure = setup

    def blocked(kwargs):
        raise RuntimeError("blocked")

    boards["linkedin"] = blocked
    boards["indeed"] = frame(post(), errors={"indeed": "one page failed"})  # rows and an error: done
    writes = progress_writes(monkeypatch)
    assert scrape.run(root, configure(sources=["linkedin", "indeed"])) == 2
    assert seen(writes)[-1] == [("linkedin", "failed", 1, 0), ("indeed", "done", 1, 1)]


def test_freehire_reports_all_terms_at_once(setup, monkeypatch):
    root, boards, calls, configure = setup
    monkeypatch.setattr(
        freehire_source, "search_freehire_jobs", lambda *a: freehire_source.Result([], 7, 7, 0, None, [])
    )
    writes = progress_writes(monkeypatch)
    assert scrape.run(root, configure(sources=["freehire"], search_query=["A", "B"])) == 0
    assert seen(writes)[-1] == [("freehire", "done", 2, 7)]


def test_a_dry_run_writes_no_progress_file(setup):
    root, boards, calls, configure = setup
    boards["linkedin"] = frame(post())
    assert scrape.run(root, configure(), dry_run=True) == 0
    assert not (root / ".ohmyjob" / "run").exists()


@pytest.mark.parametrize("failing", ["mkdir", "replace"])  # replace: Windows, while a reader holds the file
def test_a_write_error_changes_neither_the_exit_code_nor_the_output(setup, monkeypatch, capsys, failing):
    root, boards, calls, configure = setup
    boards["linkedin"] = frame(post())
    search = configure()
    tracker = (root / "Job_Tracker.xlsx").read_bytes()
    assert scrape.run(root, search) == 0
    usual = capsys.readouterr()
    # the same run again from the start, with a file where the run folder has to be
    (root / "Job_Tracker.xlsx").write_bytes(tracker)
    for path in (root / "Applications").glob("111_*"):
        (path / "job.md").unlink()
        path.rmdir()
    refused = []
    if failing == "mkdir":
        (root / ".ohmyjob" / "run" / "scrape.json").unlink()
        (root / ".ohmyjob" / "run").rmdir()
        (root / ".ohmyjob" / "run").write_text("not a folder")
    else:
        real = W.replace_file

        def held_open(src, dst, *args, **kwargs):
            if dst.name != "scrape.json":
                return real(src, dst, *args, **kwargs)
            refused.append(dst)
            raise PermissionError("held open")

        monkeypatch.setattr(W, "replace_file", held_open)
    assert scrape.run(root, search) == 0
    assert bool(refused) == (failing == "replace")
    assert capsys.readouterr() == usual
