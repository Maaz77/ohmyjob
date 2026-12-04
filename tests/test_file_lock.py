"""The one cross-platform file lock (workspace.file_lock): a second process waits for the holder, then gets it."""

from __future__ import annotations

import subprocess
import sys
import time

from conftest import SCRIPTS

HOLD_SECONDS = 1.0

HOLDER = """
import sys, time
sys.path.insert(0, sys.argv[1])
import workspace as W
with open(sys.argv[2], "a+") as handle:
    with W.file_lock(handle):
        print("held", flush=True)
        time.sleep(float(sys.argv[3]))
"""


def test_second_process_waits_for_the_holder_then_gets_the_lock(tmp_path):
    lock_path = tmp_path / ".lock"
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(SCRIPTS), str(lock_path), str(HOLD_SECONDS)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        sys.path.insert(0, str(SCRIPTS))
        import workspace as W

        start = time.monotonic()
        with open(lock_path, "a+") as handle:
            with W.file_lock(handle):
                waited = time.monotonic() - start
        assert waited >= HOLD_SECONDS * 0.5, "the lock was handed over while the holder still held it"
        assert holder.wait(timeout=10) == 0
    finally:
        holder.kill()
        holder.stdout.close()
