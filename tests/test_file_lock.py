"""The one cross-platform file lock (workspace.file_lock): a second process waits for the holder, then gets it."""

from __future__ import annotations

import os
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


def _fake_windows(monkeypatch, outcomes):
    """workspace.os as "nt" and a fake msvcrt whose locking() raises or returns the given outcomes in turn."""
    import types

    import workspace as W

    class FakeOS:
        name = "nt"

        def __getattr__(self, attr):
            return getattr(os, attr)

    calls = []

    def locking(fd, mode, nbytes):
        calls.append(mode)
        outcome = outcomes[len(calls) - 1]
        if outcome is not None:
            raise outcome

    msvcrt = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=locking)
    handle = types.SimpleNamespace(seek=lambda pos: None, fileno=lambda: 0)
    monkeypatch.setitem(sys.modules, "msvcrt", msvcrt)
    monkeypatch.setattr(W, "os", FakeOS())
    monkeypatch.setattr(W.time, "sleep", lambda s: None)
    return W, handle, calls


def test_windows_lock_retries_only_while_another_process_holds_it(monkeypatch):
    import errno

    sys.path.insert(0, str(SCRIPTS))
    held = OSError(errno.EACCES, "locked")
    W, handle, calls = _fake_windows(monkeypatch, [held, held, None, None])
    with W.file_lock(handle):
        pass
    assert calls == [2, 2, 2, 0]  # two refusals, the lock, the unlock


def test_windows_lock_raises_any_other_error(monkeypatch):
    import errno

    import pytest

    sys.path.insert(0, str(SCRIPTS))
    W, handle, calls = _fake_windows(monkeypatch, [OSError(errno.EBADF, "bad handle")])
    with pytest.raises(OSError):
        with W.file_lock(handle):
            pass
    assert calls == [2]
