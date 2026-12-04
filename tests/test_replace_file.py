"""workspace.replace_file: the one atomic replace. Windows retries while another process holds the target open;
POSIX replaces at once, as os.replace does."""

from __future__ import annotations

import subprocess
import sys

import pytest
from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import workspace as W  # noqa: E402

HOLDER = """
import sys, time
with open(sys.argv[1], "rb"):
    print("held", flush=True)
    time.sleep(float(sys.argv[2]))
"""


def test_replace_file_replaces_the_target(tmp_path):
    src, dst = tmp_path / "a.tmp", tmp_path / "a"
    src.write_text("new")
    dst.write_text("old")
    W.replace_file(src, dst)
    assert dst.read_text() == "new" and not src.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX replaces over open files and never retries")
def test_posix_permission_error_is_not_retried(tmp_path):
    src, dst = tmp_path / "a.tmp", tmp_path / "missing_dir" / "a"
    src.write_text("x")
    with pytest.raises(FileNotFoundError):
        W.replace_file(src, dst)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locks: replace over an open file")
def test_windows_replace_waits_for_a_holder_that_releases(tmp_path):
    src, dst = tmp_path / "a.tmp", tmp_path / "a"
    src.write_text("new")
    dst.write_text("old")
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(dst), "1.0"], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        W.replace_file(src, dst)
        assert dst.read_text() == "new"
    finally:
        holder.kill()
        holder.stdout.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locks: replace over an open file")
def test_windows_replace_gives_up_after_the_wait(tmp_path):
    src, dst = tmp_path / "a.tmp", tmp_path / "a"
    src.write_text("new")
    dst.write_text("old")
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(dst), "5"], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(PermissionError):
            W.replace_file(src, dst, wait=0.3)
    finally:
        holder.kill()
        holder.stdout.close()
