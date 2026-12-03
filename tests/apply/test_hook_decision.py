"""One decision value, one place that exits (issue #79).

A hook command answers with a `Decision`; `emit` is the only code that turns one into the hook's exit. The asymmetry
`emit` protects: a wrong denial costs the candidate a glance at a job that needed none, a wrong allow sends an
application. So a command that answers nothing is denied, and "no decision" is not "allow".
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from typing import Optional
from unittest import mock

import hooks

hooks.load_modules()  # hooks.py imports its modules when it runs as a hook; these tests call its functions directly


def emitted(command: str, decision: Optional[hooks.Decision]) -> tuple[Optional[int], str, str]:
    """Run emit and report (exit code, stdout, stderr) instead of ending the process. The exit code is None when
    emit returned, which is the one thing it may never do."""
    code: Optional[int] = None
    out, err = io.StringIO(), io.StringIO()
    # current_run_dir: a crash line of this test may not land in a real run's guard.log
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        with mock.patch.object(hooks.L, "current_run_dir", lambda: None):
            try:
                hooks.emit(command, decision)
            except SystemExit as exc:
                code = exc.code
    return code, out.getvalue(), err.getvalue()


class TestDreamRulesReturnTheirDecision(unittest.TestCase):
    """dream_guard is called from both the pre-call and the post-call hook, and each caller must return its decision:
    a dropped one lets a dream agent's Bash fall into the branch for every other agent and succeed silently."""

    def test_a_dream_agents_bash_is_denied_through_the_returned_decision(self):
        decision = hooks.dream_guard({}, "Bash", {"command": "ls -la"}, hooks.W.DREAM_MASTER, "dream-1")
        self.assertEqual(decision.kind, "deny")
        self.assertIn("ohmyjob dream start|next|finish|end", decision.reason)

    def test_a_dream_agents_allowed_read_returns_allow_not_no_decision(self):
        # an ATS note: the read every dream host worker is allowed, claimed group or not
        ti = {"file_path": str(hooks.W.ATS_DIR / "workday.md")}
        decision = hooks.dream_guard({}, "Read", ti, hooks.W.DREAM_WORKER, "dream-2")
        self.assertEqual(decision.kind, "allow", "a background agent cannot answer a permission prompt")


class TestEmit(unittest.TestCase):
    def test_a_command_that_returns_no_decision_denies_the_call(self):
        code, out, err = emitted("guard", None)
        self.assertEqual(code, 2, f"stdout {out!r} stderr {err!r}")
        self.assertTrue(err.strip(), "a denial must tell the model why the call is blocked")

    def test_a_handback_that_returns_no_decision_refuses_the_report(self):
        # handback is PreToolUse too, so exit 2 still stops the call and sends the worker back for a correction
        code, _out, err = emitted("handback", None)
        self.assertEqual(code, 2, f"stderr {err!r}")
        self.assertIn("handback", err)

    def test_a_post_call_command_that_returns_no_decision_does_not_block(self):
        # a PostToolUse or Stop hook cannot help by blocking: the call already ran
        for command in ("snapshot", "capture", "report"):
            with self.subTest(command=command):
                self.assertEqual(emitted(command, None)[0], 0)

    def test_no_decision_is_not_allow(self):
        code, out, _err = emitted("guard", hooks.NO_DECISION)
        self.assertEqual((code, out), (0, ""), "no decision: the candidate's own permission prompt stays in charge")
        code, out, _err = emitted("guard", hooks.allow())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_a_denial_with_no_run_directory_still_writes_its_reason(self):
        code, _out, err = emitted("guard", hooks.deny(None, "no active run", tool="T"))
        self.assertEqual((code, err), (2, "no active run\n"))


if __name__ == "__main__":
    unittest.main()
