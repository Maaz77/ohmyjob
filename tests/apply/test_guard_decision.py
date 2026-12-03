"""The guard answers with a decision (issue #80), read in this process instead of from an exit code.

`hooks.guard` is called directly here, with a real run directory, a real state file, a real run lock and a real
saved page. Only two things stand in: `L.current_run_dir` (which test has no CURRENT marker) and `J.ask`, the Haiku
check, which shells out to the claude binary. A click rule's test costs sixteen lines this way, against a subprocess
per click.

Two of these tests are pins on the judge round rather than on a rule: they drive a call that asks the Haiku check,
whose answer is fetched with the run lock free, and assert what the finished call kept. Both pass against the round
loop that replays the rule chain (issue #80 replaces it with one that resumes the chain instead), and each is built
to fail against one way of resuming it:

- the lease pin fails a resume that keeps the state it loaded before the lock was released, which saves it back over
  another worker's write;
- the recorded-fill pin fails a resume that loads the state fresh but drops the writes the chain itself made before
  it paused.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import hooks
import snapshot as S
from conftest import C, W

hooks.load_modules()  # hooks.py imports its modules when it runs as a hook; these tests call its functions directly

TAB = 101
FOLDER = "4399000001_Lumenfield-Logistics_Operations-Analyst"
HOST = "careers.example.com"
URL = f"https://{HOST}/apply"
# A page with the three controls these tests click: a final button the word rules refuse, a name no word list knows
# (so the Haiku check decides), and one text field.
PAGE = """form "Application" [ref_1]
 textbox "First name" [ref_2] type="text"
 button "Submit application" [ref_7] type="submit"
 button "Open the help panel" [ref_8] type="button"
"""


class GuardSeam(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="guard_decision_"))
        self.run_dir = self.tmp / "run"
        (self.run_dir / "snap").mkdir(parents=True)
        S.snapshot_path(self.run_dir, TAB).write_text(PAGE, encoding="utf-8")
        hooks.L.write_json(hooks.L.refs_path(self.run_dir, TAB), S.parse_refs(PAGE))
        hooks.L.save_state(
            self.run_dir,
            {
                "status": "running",
                "jobs": {FOLDER: {"folder": FOLDER, "status": "applying", "brief_agent": "A1"}},
                "tabs": {str(TAB): {"role": "job", "agent_id": "A1", "folder": FOLDER}},
                "tab_urls": {str(TAB): URL},
            },
        )
        patch = mock.patch.object(hooks.L, "current_run_dir", lambda: self.run_dir)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def state(self) -> dict:
        return json.loads((self.run_dir / "state.json").read_text(encoding="utf-8"))

    def log_events(self, event: str) -> list[dict]:
        path = self.run_dir / "guard.log"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [e for e in (json.loads(line) for line in lines if line.strip()) if e["event"] == event]

    def guard(self, tool: str, ti: dict, agent_type: str = W, agent_id: str = "A1"):
        return hooks.guard({"tool_name": tool, "tool_input": ti, "agent_type": agent_type, "agent_id": agent_id})

    def click(self, ref: str, note: str = "Clicks the control"):
        return self.guard(C + "computer", {"tabId": TAB, "action": "left_click", "ref": ref, "action_summary": note})

    def judge(self, during=None, verdict: str = "allow"):
        """Stand in for the Haiku check: judge.py runs the claude binary, the one true external here. It stores its
        answer as judge.ask does, and `during` writes to the run state while the answer is being fetched -- what
        another worker on this host does in that window, with the run lock free."""

        def ask(run_dir, kind, payload, key=None, model=None):
            if during is not None:
                with hooks.L.locked(run_dir):
                    state = hooks.L.load_state(run_dir)
                    during(state)
                    hooks.L.save_state(run_dir, state)
            result = {"verdict": verdict, "reason": "it does not send the application", "context_dependent": True}
            hooks.J.store(run_dir, hooks.J.key_for(kind, payload), {"result": result, "payload": payload})
            return result, ""

        return mock.patch.object(hooks.J, "ask", ask)


class TestTheDecisionIsReturned(GuardSeam):
    def test_a_click_rule_denial_is_a_returned_decision(self):
        decision = self.click("ref_7")
        self.assertEqual(decision.kind, "deny")
        self.assertIn("is a final control", decision.reason)
        self.assertEqual(decision.run_dir, self.run_dir)

    def test_guard_returns_a_decision_for_a_non_chrome_tool(self):
        decision = self.guard("Edit", {"file_path": "/tmp/x.txt"})
        self.assertEqual((decision.kind, decision.reason), ("deny", "This agent edits no files."))

    def test_an_allowed_click_returns_an_allow(self):
        with self.judge():
            decision = self.click("ref_8")
        self.assertEqual(decision.kind, "allow", decision.reason)
        self.assertEqual(len(self.log_events("judge")), 1, "the name is new, so the Haiku check decides it once")


class TestTheJudgeRound(GuardSeam):
    """What the round must keep when the run lock is free while the Haiku check runs."""

    def test_a_judge_round_does_not_clobber_another_workers_lease(self):
        # the sign-in lease (4.8) stands in for every write of another worker: a call that resumes with the state it
        # loaded before the lock was released saves it back over that write, and two workers sign in to one host
        def take_the_lease(state: dict) -> None:
            state.setdefault("signin_hosts", {})[HOST] = {
                "holder": "200",
                "since": 1.0,
                "status": "pending",
                "hinted": [],
            }

        with self.judge(during=take_the_lease):
            decision = self.click("ref_8")
        self.assertEqual(decision.kind, "allow", decision.reason)
        self.assertEqual(self.state().get("signin_hosts", {}).get(HOST, {}).get("holder"), "200")

    def test_a_judge_round_keeps_what_the_call_already_recorded(self):
        # the fill of item 1 is what the final and Apply refusals read on the next call: a round that comes back from
        # the Haiku check without it leaves the tab looking untouched
        batch = {
            "actions": [
                {"name": "form_input", "input": {"tabId": TAB, "ref": "ref_2", "value": "Alex"}},
                {
                    "name": "computer",
                    "input": {"tabId": TAB, "action": "left_click", "ref": "ref_8", "action_summary": "Opens help"},
                },
            ]
        }
        with self.judge():
            decision = self.guard(C + "browser_batch", batch)
        self.assertEqual(decision.kind, "allow", decision.reason)
        # without this the test says nothing: a batch whose click never asked the check keeps the fill anyway
        self.assertEqual(len(self.log_events("judge")), 1, "item 2 must reach the Haiku check")
        self.assertIs(self.state()["tabs"][str(TAB)].get("filled"), True)


if __name__ == "__main__":
    unittest.main()
