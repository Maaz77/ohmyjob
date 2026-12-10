"""`ohmyjob tracker`: the tracker's rows as JSON, through the real launcher on a fixture workspace."""

import json
import os
import subprocess
import sys

from conftest import BASH, REPO
from tracker import Tracker

URL = "https://www.linkedin.com/jobs/view/4399000001"


def tracker_cmd(workspace, *args):
    env = {**os.environ, "OHMYJOB_PY": sys.executable, "OHMYJOB_WORKSPACE": str(workspace)}
    return subprocess.run(
        [BASH, str(REPO / "bin" / "ohmyjob"), "tracker", *args], capture_output=True, text=True, env=env, timeout=60
    )


def test_prints_every_row_as_json_and_changes_nothing(workspace):
    path = workspace / "Job_Tracker.xlsx"
    t = Tracker.create(path)
    t.add_row(
        {"Job URL": URL, "Status": "Found", "Company": "Lumenfield", "Job Title": "Analyst", "Match Score": "7.5"}
    )
    t.add_row({"Job URL": URL + "2", "Status": "Submitted", "Company": "Acme", "Notes": "applied by hand"})
    t.save()
    before = path.read_bytes()
    proc = tracker_cmd(workspace)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = json.loads(proc.stdout)
    assert [r["Company"] for r in rows] == ["Lumenfield", "Acme"]
    assert rows[0]["Status"] == "Found" and rows[0]["Match Score"] == "7.5" and rows[0]["_key"] == "4399000001"
    assert rows[1]["Notes"] == "applied by hand"
    assert "_index" not in rows[0]
    assert path.read_bytes() == before


def test_a_missing_tracker_is_one_ohmyjob_line(workspace):
    proc = tracker_cmd(workspace)
    assert proc.returncode == 3
    assert proc.stdout.startswith("ohmyjob: Tracker not found")


def test_it_takes_no_arguments(workspace):
    assert tracker_cmd(workspace, "--x").returncode == 3
