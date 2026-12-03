"""The ledger and the traces (spec 4.10) and the blocker codes (4.9).

`ohmyjob apply end` writes one line per job to .ohmyjob/traces/ledger.jsonl, plus a trace for the jobs worth
learning from. Nothing in a trace may hold a filled value, a drafted answer, an email address or a value of the
`# Resume` header of Profile.md.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path


import aa_lib as L
import snapshot as S
import ledger
import shutil
import tempfile
from conftest import Base, C, FIXTURE, M, REPO, W


class TestBlockerCodes(unittest.TestCase):
    """A blocked report must start with a code, or be one of the two exact texts."""

    def report(self, blocker):
        return {
            "folder": "f",
            "tab": 1,
            "status": "blocked",
            "where": "step 1",
            "final_button": "",
            "url": "u",
            "filled": [],
            "uploaded": None,
            "drafted": [],
            "open": [],
            "questions": [],
            "declarations": [],
            "blocker": blocker,
        }

    def test_a_coded_blocker_passes(self):
        for blocker in (
            "CLOSED: the posting is closed",
            "STALLED",
            "UPLOAD_HANG: the upload never finished",
            "already submitted",
        ):
            self.assertEqual(L.validate_result(self.report(blocker), "f", 1), [], blocker)
        # the questions blocker needs the questions themselves (unchanged rule)
        report = {**self.report(L.QUESTIONS_BLOCKER), "questions": ["How many years of Python?"]}
        self.assertEqual(L.validate_result(report, "f", 1), [])

    def test_free_text_is_refused(self):
        errors = L.validate_result(self.report("the site wanted an account"), "f", 1)
        self.assertTrue(errors and "must start with a code" in errors[0], errors)

    def test_the_worker_file_lists_every_code_a_worker_can_report(self):
        # GOOGLE_MISSED is a relabel the ledger makes, and TIMEOUT is only kept for the lines of older runs
        text = (REPO / "agents" / "application-worker.md").read_text(encoding="utf-8")
        for code in L.BLOCKER_CODES:
            if code in ("GOOGLE_MISSED", "TIMEOUT", "FILL_REVIEW"):  # FILL_REVIEW: the fills gate of 'finish'
                continue
            if False:
                continue
            self.assertIn(code, text, code)


class TestClassifyBlocker(unittest.TestCase):
    def test_fill_review(self):
        self.assertEqual(
            ledger.classify_blocker("FILL_REVIEW: 1 value(s) not supported by Profile.md: Salary"), "FILL_REVIEW"
        )
        self.assertEqual(ledger.classify_outcome("BLOCKED", "FILL_REVIEW", "FILL_REVIEW: x", True), "handoff")

    def test_the_prefix_wins(self):
        self.assertEqual(ledger.classify_blocker("STALLED: no progress"), "STALLED")
        self.assertEqual(ledger.classify_blocker("TIMEOUT: ran out of time"), "TIMEOUT")
        self.assertEqual(ledger.classify_blocker("GOOGLE_MISSED: a Google button was there"), "GOOGLE_MISSED")

    def test_the_two_exact_texts(self):
        self.assertEqual(ledger.classify_blocker(L.QUESTIONS_BLOCKER), "QUESTIONS")
        self.assertEqual(ledger.classify_blocker("already submitted."), "ALREADY_SUBMITTED")

    def test_free_text_falls_back_to_its_words(self):
        self.assertEqual(ledger.classify_blocker("the job is closed"), "CLOSED")
        self.assertEqual(ledger.classify_blocker("it wanted a password"), "ACCOUNT_WALL")
        self.assertEqual(ledger.classify_blocker("a captcha"), "CAPTCHA")
        self.assertEqual(ledger.classify_blocker("the form is in an iframe"), "NOT_ACCESSIBLE")
        self.assertEqual(ledger.classify_blocker("the page would not load"), "LOAD_FAIL")
        self.assertEqual(ledger.classify_blocker("something else entirely"), "OTHER")


class TestClassifyOutcome(unittest.TestCase):
    def test_the_watchdog_stops_are_walls(self):
        for stopped_by in ("stall", "repeat_deny", "budget"):
            self.assertEqual(ledger.classify_outcome("BLOCKED", "STALLED", "STALLED: x", True, stopped_by), "wall")

    def test_a_worker_that_vanished_is_a_harness_failure(self):
        for stopped_by in ("idle", "ended"):
            self.assertEqual(ledger.classify_outcome("FAIL", "", "", False, stopped_by), "harness")
        self.assertEqual(ledger.classify_outcome("FAIL", "", "", False, None), "harness")
        self.assertEqual(ledger.classify_outcome("BLOCKED", "OTHER", "the hook refused my brief", True), "harness")
        self.assertEqual(ledger.classify_outcome("BLOCKED", "OTHER", "", True, judge_failure=True), "harness")

    def test_a_parked_job_is_parked_and_a_handoff_is_a_handoff(self):
        self.assertEqual(ledger.classify_outcome("PASS", "", "", True), "parked")
        for code in ("QUESTIONS", "CLOSED", "ALREADY_SUBMITTED"):
            self.assertEqual(ledger.classify_outcome("BLOCKED", code, "x", True), "handoff")

    def test_an_account_wall_that_the_page_does_not_show(self):
        self.assertEqual(
            ledger.classify_outcome("BLOCKED", "ACCOUNT_WALL", "x", True, account_wall_verified=True), "handoff"
        )
        self.assertEqual(
            ledger.classify_outcome("BLOCKED", "ACCOUNT_WALL", "x", True, account_wall_verified=False),
            "unverified_handoff",
        )


class TestClassifyBin(unittest.TestCase):
    def test_walls_and_harness_failures_get_a_trace(self):
        self.assertEqual(ledger.classify_bin("wall", "workday", 10, 0.1, []), "wall")
        self.assertEqual(ledger.classify_bin("unverified_handoff", "workday", 10, 0.1, []), "wall")
        self.assertEqual(ledger.classify_bin("harness", "workday", 10, 0.1, []), "harness")
        self.assertEqual(ledger.classify_bin("handoff", "workday", 10, 0.1, []), "skip")

    def test_a_win_on_a_known_ats_is_skipped(self):
        self.assertEqual(ledger.classify_bin("parked", "workday", 10, 0.1, []), "skip")

    def test_the_first_win_on_an_unknown_ats_is_kept(self):
        self.assertEqual(ledger.classify_bin("parked", "jobs.example.com", 10, 0.1, []), "first_win")

    def test_a_costly_win_is_kept(self):
        self.assertEqual(ledger.classify_bin("parked", "workday", 200, 0.1, []), "costly_win")

    def test_the_median_is_a_cost(self):
        lines = [{"ats": "workday", "outcome": "parked", "turns": 10, "cost_usd": 0.10}] * 5
        self.assertEqual(ledger.classify_bin("parked", "workday", 10, 0.15, lines), "skip")
        self.assertEqual(ledger.classify_bin("parked", "workday", 10, 0.25, lines), "costly_win")
        self.assertEqual(ledger.classify_bin("parked", "workday", 40, 0.10, lines), "costly_win")  # the turns rule
        self.assertEqual(
            ledger.classify_bin("parked", "workday", 10, None, lines), "skip"
        )  # no cost: only turns decide

    def test_many_cheap_cache_reads_are_not_costly(self):
        typical = {"input": 100_000, "cache_creation": 0, "cache_read": 0, "output": 0}  # $0.20
        lines = [{"ats": "workday", "outcome": "parked", "turns": 10, "tokens": typical}] * 5
        cost = ledger.line_cost(
            {"tokens": {"input": 10_000, "cache_creation": 0, "cache_read": 1_000_000, "output": 0}}
        )
        self.assertGreater(1_010_000, 2 * 100_000)  # the raw token sum would call it costly; it costs $0.12
        self.assertEqual(ledger.classify_bin("parked", "workday", 10, cost, lines), "skip")

    def test_the_cost_of_a_line(self):
        tokens = {"input": 1_000_000, "cache_creation": 0, "cache_read": 0, "output": 1_000_000}
        self.assertAlmostEqual(
            ledger.line_cost({"tokens": tokens}), 12.0
        )  # no cost_usd, no model: OLD_LINE_MODEL (sonnet), 2 + 10
        self.assertAlmostEqual(
            ledger.line_cost({"tokens": tokens, "model": "claude-haiku-5-5"}), 0.60
        )  # its own model: haiku, 0.10 + 0.50
        self.assertAlmostEqual(
            ledger.line_cost({"tokens": tokens, "model": "gpt-x"}), 12.0
        )  # no known family: the fallback
        self.assertEqual(ledger.line_cost({"tokens": tokens, "cost_usd": 0.5}), 0.5)
        self.assertIsNone(ledger.line_cost({"tokens": tokens, "cost_usd": None}))  # unknown stays unknown
        self.assertIsNone(ledger.line_cost({"tokens": None}))
        lines = [{"ats": "workday", "outcome": "parked", "turns": 10, "cost_usd": None}] * 5
        self.assertEqual(
            ledger.classify_bin("parked", "workday", 10, 5.0, lines), "skip"
        )  # none left for the median: fallback rule


class TestRedaction(unittest.TestCase):
    def test_a_report_keeps_the_field_names_and_drops_the_values(self):
        out = ledger.redact_result(
            {
                "filled": ["First name = Alex", "Email = a@b.c"],
                "drafted": [{"q": "Why?", "a": "Because"}],
                "open": ["Salary"],
                "url": "https://x/y",
                "secret": "nope",
            }
        )
        self.assertEqual(out["filled"], ["First name", "Email"])
        self.assertEqual(out["drafted"], [{"q": "Why?"}])
        self.assertNotIn("secret", out)

    def test_an_email_address_never_reaches_a_trace(self):
        self.assertEqual(ledger.redact_text("write to alex@example.com now"), "write to <email> now")

    def test_a_field_value_in_a_page_name_never_reaches_a_trace(self):
        out = ledger.redact_text('textbox "[req] Phone = 555 0100" [ref_3]\nradio "Q / Yes" [ref_4]')
        self.assertEqual(out, 'textbox "[req] Phone = <value>" [ref_3]\nradio "Q / Yes" [ref_4]')

    def test_a_profile_header_value_never_reaches_a_trace(self):
        profile = FIXTURE / "Profile.md"
        name = next(
            (
                line.split(":", 1)[1].strip()
                for line in profile.read_text(encoding="utf-8").splitlines()
                if line.strip().lower().startswith("- name:")
            ),
            None,
        )
        self.assertTrue(name, "the fixture Profile.md has a '- Name:' line")
        original, L.PROFILE = L.PROFILE, profile
        try:
            self.assertNotIn(name, ledger.redact_text(f"Signed in as {name}"))
        finally:
            L.PROFILE = original

    def test_the_page_tail_keeps_only_the_lines_that_explain_the_stop(self):
        page = "\n".join(
            [
                "heading 'Jobs'",
                "link 'Home'",
                "button 'Continue with Google'",
                "text 'or'",
                "textbox 'Password'",
                "link 'Imprint'",
            ]
            + [f"filler {i}" for i in range(40)]
        )
        tail = ledger.page_tail(page)
        self.assertIn("Continue with Google", tail)
        self.assertIn("Password", tail)
        self.assertNotIn("filler 30", tail)

    def test_a_google_app_is_no_google_option_in_the_ledger(self):
        # issue 46: a Drive upload button must not look like a missed sign-in
        self.assertEqual(ledger.page_tail("button 'Upload from Google Drive'"), "")


class TestLedgerInTheRun(Base):
    """A whole run: 'end' writes the ledger before the run folder goes, and a trace for the blocked job."""

    def test_end_writes_the_ledger_and_a_trace(self):
        self.aa_json("start")
        self.master_setup()
        (folder, tab1, _b1), (folder2, tab2, _b2) = self.assign(101, 102)
        for tab, agent in ((tab1, "A1"), (tab2, "A2")):
            self.assertAllowed(
                self.guard(C + "navigate", {"tabId": tab, "url": "https://careers.example.com/a"}, W, agent)
            )
            self.post(
                "read_page",
                {"tabId": tab, "filter": "interactive"},
                f'textbox "First name" [ref_1]\nbutton "Submit application" [ref_9]\n\nTab Context:\n- tab {tab}',
                W,
                agent,
            )
        base = {
            "where": "step 1",
            "final_button": "",
            "url": "https://careers.example.com/a",
            "filled": ["First name = Alex"],
            "uploaded": None,
            "drafted": [{"q": "Why us?", "a": "Because"}],
            "open": [],
            "questions": [],
            "declarations": [],
        }
        self.assertAllowed(
            self.handback(
                json.dumps(
                    {
                        **base,
                        "folder": folder,
                        "tab": tab1,
                        "status": "blocked",
                        "blocker": "ACCOUNT_WALL: it wants an account",
                    }
                ),
                agent_id="A1",
            )
        )
        self.assertAllowed(
            self.handback(
                json.dumps(
                    {
                        **base,
                        "folder": folder2,
                        "tab": tab2,
                        "status": "parked",
                        "final_button": "Submit application",
                        "blocker": None,
                    }
                ),
                agent_id="A2",
            )
        )
        self.aa("finish")
        out = self.aa("end")
        self.assertIn("Ledger: 2 lines", out)
        lines = [
            json.loads(line)
            for line in (self.root / ".ohmyjob" / "traces" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        by_folder = {line["folder"]: line for line in lines}
        self.assertEqual(by_folder[folder]["code"], "ACCOUNT_WALL")
        self.assertEqual(by_folder[folder]["host"], "careers.example.com")
        self.assertEqual(by_folder[folder2]["outcome"], "parked")
        # the blocked job gets a trace; nothing of the candidate is in it
        trace_name = by_folder[folder]["trace"]
        self.assertTrue(trace_name, by_folder[folder])
        trace = json.loads((self.root / ".ohmyjob" / "traces" / trace_name).read_text(encoding="utf-8"))
        self.assertEqual(trace["report"]["filled"], ["First name"])
        self.assertEqual(trace["report"]["drafted"], [{"q": "Why us?"}])
        self.assertNotIn("Because", json.dumps(trace))
        # the traces survive the run folder's removal
        self.assertTrue((self.root / ".ohmyjob" / "traces" / "ledger.jsonl").exists())
        self.assertFalse((self.root / ".ohmyjob" / "run" / "apply" / "CURRENT").exists())

    def test_a_damaged_judge_usage_line_does_not_stop_end(self):
        self.aa_json("start")
        run_dir = self.run_dir()
        (run_dir / "judge_usage.jsonl").write_text('{not json\n{"model": "haiku"}\n', encoding="utf-8")
        out = self.aa("end")
        self.assertIn("RUN FOLDER DELETED", out)


class TestAccountWallRelabel(Base):
    """4.9: an ACCOUNT_WALL on a page that had a Google button and no sign-in step becomes GOOGLE_MISSED."""

    def test_the_relabel(self):
        self.aa_json("start")
        self.master_setup()
        (folder, tab, _brief), *_rest = self.assign(101, 102)
        self.assertAllowed(self.guard(C + "navigate", {"tabId": tab, "url": "https://careers.example.com/a"}, W, "A1"))
        self.post(
            "read_page",
            {"tabId": tab, "filter": "interactive"},
            f'button "Continue with Google" [ref_3]\n\nTab Context:\n- tab {tab}',
            W,
            "A1",
        )
        self.assertAllowed(
            self.handback(
                json.dumps(
                    {
                        "folder": folder,
                        "tab": tab,
                        "status": "blocked",
                        "where": "sign-in",
                        "final_button": "",
                        "url": "https://careers.example.com/a",
                        "filled": [],
                        "uploaded": None,
                        "drafted": [],
                        "open": [],
                        "questions": [],
                        "declarations": [],
                        "blocker": "ACCOUNT_WALL: it wants an account",
                    }
                ),
                agent_id="A1",
            )
        )
        self.aa("finish")
        self.aa("end")
        lines = [
            json.loads(line)
            for line in (self.root / ".ohmyjob" / "traces" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual([line["code"] for line in lines if line["folder"] == folder], ["GOOGLE_MISSED"])


class TestUsageHelpers(unittest.TestCase):
    """agent_usage and the transcript helpers that the ledger needs."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="usage_"))
        session = self.dir / "sess.jsonl"
        session.write_text("", encoding="utf-8")
        subagents = self.dir / "sess" / "subagents"
        subagents.mkdir(parents=True)
        (subagents / "agent-m1.meta.json").write_text(json.dumps({"agentType": M}), encoding="utf-8")
        (subagents / "agent-m1.jsonl").write_text(
            json.dumps({"type": "assistant", "message": {"id": "a", "model": "sonnet", "usage": {"input_tokens": 2}}})
            + "\n",
            encoding="utf-8",
        )
        (subagents / "agent-w1.meta.json").write_text(
            json.dumps({"agentType": W, "parentAgentId": "m1", "description": "Apply: Acme"}), encoding="utf-8"
        )
        (subagents / "agent-w1.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {"type": "user", "message": {"content": "folder=42_Acme_Role tab=101 brief=/x/brief.md"}}
                    ),
                    json.dumps(
                        {"type": "assistant", "message": {"id": "b", "model": "haiku", "usage": {"output_tokens": 5}}}
                    ),
                    json.dumps(
                        {"type": "assistant", "message": {"id": "b", "model": "haiku", "usage": {"output_tokens": 7}}}
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        self.session = str(session)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_one_record_per_agent_with_the_largest_usage_of_each_call(self):
        records = {rec["agent_type"]: rec for rec in L.agent_usage(self.session, "m1")}
        self.assertEqual(sorted(records), sorted([M, W]))
        self.assertEqual(records[W]["usage"]["output_tokens"], 7)  # one call, written twice
        self.assertEqual(records[W]["usage"]["calls"], 1)

    def test_the_report_is_built_on_the_same_records(self):
        report = L.format_report(L.run_costs(self.session, "m1", {W: 3}))
        self.assertRegex(report, r"Run cost ≈ \$0\.00")
        self.assertRegex(report, r"applications\s+3 jobs\s+\$0\.000\s+\$0\.000 per application")
        self.assertIn("overhead", report)

    def test_a_job_cost_prices_each_worker_with_its_own_model(self):
        state = {"jobs": {"42_Acme_Role": {"tab": 101}}, "tabs": {"101": {}}}
        usage = ledger._folder_usage(L.agent_usage(self.session, "m1"), "42_Acme_Role", state)
        self.assertEqual(usage["cost"], round(7 * 0.5 / 1_000_000, 4))  # one haiku worker: 7 output tokens
        self.assertIsNone(
            ledger._folder_usage(
                [
                    {
                        "agent_type": W,
                        "model": "gpt-x",
                        "usage": {"calls": 1},
                        "transcript": "x",
                        "agent_id": "z",
                        "description": "",
                    }
                ],
                "f",
                {"tabs": {"1": {"role": "job", "agent_id": "z", "folder": "f"}}},
            )["cost"]
        )

    def test_the_folder_comes_from_the_worker_prompt(self):
        self.assertEqual(L.folder_from_prompt("folder=42_Acme_Role tab=101"), "42_Acme_Role")
        self.assertIsNone(L.folder_from_prompt("nothing here"))
        self.assertEqual(L.worker_folder_from_transcript("w1", self.session, {"42_Acme_Role"}), "42_Acme_Role")
        self.assertIsNone(L.worker_folder_from_transcript("w1", self.session, {"other"}))


class TestSigninInfo(unittest.TestCase):
    """What the ledger says about a job's Google sign-in, read from guard.log (spec 4.8)."""

    def setUp(self):
        self.run_dir = Path(tempfile.mkdtemp(prefix="signin_"))

    def tearDown(self):
        shutil.rmtree(self.run_dir, ignore_errors=True)

    def log(self, *events: dict) -> None:
        with open(self.run_dir / "guard.log", "a", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps(event) + "\n")

    def test_without_a_log_there_is_nothing(self):
        self.assertIsNone(ledger.signin_info(self.run_dir, 100, {"tabs": {}}))

    def test_the_google_option_alone(self):
        self.log({"event": "google-option", "tab": 100, "host": "careers.example.com"})
        info = ledger.signin_info(self.run_dir, 100, {"tabs": {"100": {"role": "job"}}})
        self.assertEqual((info["step"], info["type"], info["host"]), ("option", "own", "careers.example.com"))

    def test_the_whole_flow_of_its_own_sign_in(self):
        self.log(
            {"event": "google-option", "tab": 100, "host": "careers.example.com"},
            {"event": "google-account", "tab": 150, "host": "accounts.google.com"},
            {"event": "google-consent", "tab": 150, "host": "accounts.google.com"},
            {"event": "signin-done", "tab": 100, "host": "careers.example.com"},
        )
        state = {"tabs": {"100": {"role": "job"}, "150": {"role": "signin", "opener": 100}}}
        info = ledger.signin_info(self.run_dir, 100, state)
        self.assertEqual((info["step"], info["type"]), ("done", "own"))

    def test_a_worker_that_waited_for_another_tab(self):
        self.log(
            {"event": "lease-wait", "tab": 200, "host": "careers.example.com"},
            {"event": "google-option", "tab": 200, "host": "careers.example.com"},
        )
        info = ledger.signin_info(self.run_dir, 200, {"tabs": {"200": {"role": "job"}}})
        self.assertEqual((info["step"], info["type"]), ("option", "waited"))

    def test_a_worker_that_used_another_tab_s_session(self):
        self.log(
            {"event": "lease-wait", "tab": 200, "host": "careers.example.com"},
            {"event": "lease-shared", "tab": 200, "host": "careers.example.com"},
            {"event": "signin-done", "tab": 200, "host": "careers.example.com"},
        )
        info = ledger.signin_info(self.run_dir, 200, {"tabs": {"200": {"role": "job"}}})
        self.assertEqual((info["step"], info["type"]), ("done", "shared"))

    def test_only_lease_events_are_not_a_sign_in(self):
        self.log({"event": "lease-wait", "tab": 200, "host": "careers.example.com"})
        self.assertIsNone(ledger.signin_info(self.run_dir, 200, {"tabs": {"200": {"role": "job"}}}))


class TestDreamHint(unittest.TestCase):
    """'end' suggests a dream once enough new traces are waiting."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="hint_"))
        self.orig = (ledger.LEDGER_PATH, ledger.DREAM_STATE)
        ledger.LEDGER_PATH = self.dir / "ledger.jsonl"
        ledger.DREAM_STATE = self.dir / "state.json"

    def tearDown(self):
        ledger.LEDGER_PATH, ledger.DREAM_STATE = self.orig
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, count: int) -> None:
        ledger.LEDGER_PATH.write_text(
            "".join(json.dumps({"bin": "wall"}) + "\n" for _ in range(count)), encoding="utf-8"
        )

    def test_no_hint_below_the_limit(self):
        self.write(ledger.DREAM_HINT_TRACES - 1)
        self.assertIsNone(ledger.dream_hint())

    def test_the_hint_names_the_command(self):
        self.write(ledger.DREAM_HINT_TRACES)
        self.assertIn("/ohmyjob:dream", ledger.dream_hint())

    def test_the_watermark_of_the_last_dream_counts(self):
        self.write(ledger.DREAM_HINT_TRACES)
        L.write_json(ledger.DREAM_STATE, {"watermark": 5})
        self.assertIsNone(ledger.dream_hint())

    def test_a_damaged_ledger_line_is_skipped(self):
        ledger.LEDGER_PATH.write_text('{"bin": "wall"}\n{not json\n', encoding="utf-8")
        self.assertEqual(len(ledger.read_ledger()), 1)


class TestWallSeenAndJobModel(unittest.TestCase):
    """F3a: `wall_seen` keeps a wall verified after a reload. F3b: the model of a handover job is sonnet."""

    BLOCKED = {"status": "blocked", "open": [], "blocker": "ACCOUNT_WALL: asks for an emailed code"}

    def run_with_last_page(self, tab_state):
        import aa

        run_dir = Path(tempfile.mkdtemp(prefix="wall_"))
        page = 'textbox "Email" [ref_1] type="text"\nbutton "Continue" [ref_2]\n'  # the step after the code page
        L.write_text(S.snapshot_path(run_dir, 7), page)
        L.write_json(L.refs_path(run_dir, 7), S.parse_refs(page))
        state = {"tabs": {"7": tab_state}}
        job = {"tab": 7, "model": "haiku"}
        return ledger.account_wall_verified(run_dir, state, 7), aa.handover_reason(run_dir, state, job, self.BLOCKED)

    def test_a_code_page_seen_earlier_verifies_the_wall_and_no_handover_runs(self):
        self.assertEqual(self.run_with_last_page({"wall_seen": True}), (True, None))

    def test_without_wall_seen_the_last_page_decides(self):
        verified, reason = self.run_with_last_page({})
        self.assertFalse(verified)
        self.assertEqual(reason, "account wall the page does not confirm")

    def test_the_job_model_wins_and_else_the_worker_that_started_last(self):
        # agent ids sort the other way round than the start times
        agents = [
            {"agent_type": W, "agent_id": "a1", "model": "claude-sonnet-5-5", "started": "2026-11-18T10:05:00Z"},
            {"agent_type": W, "agent_id": "z9", "model": "claude-haiku-5-5", "started": "2026-11-18T10:00:00Z"},
        ]
        state = {
            "tabs": {
                "7": {"role": "job", "agent_id": "a1", "folder": "f"},
                "8": {"role": "job", "agent_id": "z9", "folder": "f"},
            }
        }
        self.assertEqual(ledger._job_model(agents, state, "f", {"model": "haiku"}), "claude-sonnet-5-5")
        self.assertEqual(ledger._job_model([], state, "f", {"model": "sonnet"}), "sonnet")
        # parsed times: as strings "...59.9Z" sorts before "...59Z" although it is later
        late = {"agent_type": W, "agent_id": "a", "model": "claude-sonnet-5-5", "started": "2026-11-18T09:59:59.9Z"}
        early = {"agent_type": W, "agent_id": "b", "model": "claude-haiku-5-5", "started": "2026-11-18T09:59:59Z"}
        state = {
            "tabs": {
                "7": {"role": "job", "agent_id": "a", "folder": "f"},
                "8": {"role": "job", "agent_id": "b", "folder": "f"},
            }
        }
        self.assertEqual(ledger._job_model([early, late], state, "f", {}), "claude-sonnet-5-5")


if __name__ == "__main__":
    unittest.main()


class TestModelAndFillsInTheLedger(Base):
    def test_model_handover_and_fills_check_without_values(self):
        self.aa_json("start")
        self.master_setup()
        (folder, tab, _brief), *_rest = self.assign(101, 102)
        self.assertAllowed(self.guard(C + "navigate", {"tabId": tab, "url": "https://careers.example.com/a"}, W, "A1"))
        self.page(tab, "constructed_form_page.txt")
        self.assertExplicitAllow(
            self.guard(C + "form_input", {"tabId": tab, "ref": "ref_41", "value": "ZZSECRETVALUE"}, W, "A1")
        )
        self.assertAllowed(
            self.handback(
                json.dumps(
                    {
                        "folder": folder,
                        "tab": tab,
                        "status": "blocked",
                        "where": "step 1",
                        "final_button": "",
                        "url": "https://careers.example.com/a",
                        "filled": ["First name"],
                        "uploaded": None,
                        "drafted": [],
                        "open": [],
                        "questions": [],
                        "declarations": [],
                        "blocker": "NOT_ACCESSIBLE: iframe",
                    }
                ),
                agent_id="A1",
            )
        )
        self.aa("finish")
        self.aa("end")
        traces = self.root / ".ohmyjob" / "traces"
        line = next(
            json.loads(x)
            for x in (traces / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
            if json.loads(x)["folder"] == folder
        )
        self.assertEqual((line["model"], line["handover"]), ("haiku", False))
        self.assertEqual(line["fills_check"], {"verdict": "ok", "unsupported": 0, "labels": [], "unlabelled": 1})
        for path in traces.rglob("*"):
            if path.is_file():
                self.assertNotIn("ZZSECRETVALUE", path.read_text(encoding="utf-8", errors="ignore"))
