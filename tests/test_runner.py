"""scripts/runner.py through its JSON-lines protocol only: a real process, with tests/fixtures/fake_sdk shadowing
`claude_agent_sdk` on its import path. The cases that PR #117's server-core tests covered (message to event, run state,
gates, permissions, prompt building) are protocol cases here; the cases of its HTTP layer went with the server."""

import json
import os
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import yaml

import runner
from conftest import REPO, SCRIPTS

FAKE_SDK = Path(__file__).parent / "fixtures" / "fake_sdk"
PLUGIN = {"init": ["ohmyjob"]}
FIND = ["ohmyjob:find-jobs"]
RESULT = {"result": {"total_cost_usd": 0.5}}
ASK = {"permission": {"tool": "AskUserQuestion", "input": {"questions": [{"question": "Proceed?"}]}}}
BASH = {"permission": {"tool": "Bash", "input": {"command": "ls"}}}


class Proc:
    """The runner as the app sees it: lines in, lines out."""

    def __init__(self, tmp_path, scenario, command="find-jobs", args=None):
        self.log_path = tmp_path / "log.jsonl"
        sc = tmp_path / "scenario.json"
        sc.write_text(json.dumps(scenario))
        env = {
            **os.environ,
            "PYTHONPATH": str(FAKE_SDK),
            "FAKE_SDK_SCENARIO": str(sc),
            "FAKE_SDK_LOG": str(self.log_path),
        }
        argv = [sys.executable, str(SCRIPTS / "runner.py"), str(tmp_path), command, "--cli-path", "/x/claude"]
        self.p = subprocess.Popen(
            argv + (args or []),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.p.stdout:
            self.lines.put(json.loads(line))
        self.lines.put(None)

    def event(self):
        e = self.lines.get(timeout=20)
        assert e is not None, f"runner ended: {self.p.stderr.read()}"
        return e

    def until(self, kind):
        seen = []
        while (e := self.event())["type"] != kind:
            seen.append(e)
        return seen, e

    def send(self, **msg):
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()

    def all(self):
        """Every event up to and including the result, then the exit code."""
        events = []
        while (e := self.event())["type"] != "result":
            events.append(e)
        events.append(e)
        return events, self.p.wait(timeout=20)

    def log(self):
        return [json.loads(line) for line in self.log_path.read_text().splitlines()]

    def calls(self):
        return [(e["call"], e.get("tool")) for e in self.log() if "call" in e]

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()


@pytest.fixture
def start(tmp_path):
    procs = []

    def go(steps, commands=FIND, **kw):
        sc = (
            {"commands": commands, "steps": steps} if "by_client" not in kw else {**kw.pop("by_client"), "steps": steps}
        )
        procs.append(Proc(tmp_path, sc, **kw))
        return procs[-1]

    yield go
    for p in procs:
        p.close()


def types(events):
    return [e["type"] for e in events]


def test_a_normal_run_streams_events_and_ends_at_the_result(start):
    hook_out = json.dumps({"systemMessage": "Run cost: $0.10"})
    p = start(
        [
            PLUGIN,
            {"assistant": [{"text": "Hello"}, {"tool": "Bash", "input": {"command": "ls"}}]},
            {"assistant": [{"text": "x" * 500}], "parent": "toolu_1"},
            {"task": "started", "id": "t1", "task_type": "local_agent"},  # not local_bash: ends at the result
            {"task": "completed", "id": "t1", "task_type": "local_agent"},
            {"hook": "Stop", "output": hook_out},
            {"user": ["ok\nFATAL: no profile\nmore"]},
            {"user": ["     1\tFATAL: no profile\n    2→ohmyjob: locked"]},
            {"limit": {"status": "allowed", "rate_limit_type": "five_hour", "utilization": 0.4, "resets_at": 99}},
            {"system": "thinking_tokens"},
            RESULT,
        ]
    )
    events, code = p.all()
    assert events[0] == {"type": "hello", "protocol": 1}
    assert events[1] == {"type": "you", "text": "/ohmyjob:find-jobs"}
    assert events[2:] == [
        {"type": "say", "text": "Hello"},
        {"type": "detail", "text": 'Bash: {"command": "ls"}'},
        {"type": "detail", "text": "x" * 200},
        {"type": "task", "state": "started", "id": "t1", "kind": "w", "label": "d"},
        {"type": "task", "state": "done", "id": "t1"},
        {"type": "report", "text": "Run cost: $0.10"},
        {"type": "error", "text": "FATAL: no profile"},  # the same line read twice is one banner
        {"type": "error", "text": "ohmyjob: locked"},
        {"type": "limits", "window": "five_hour", "utilization": 0.4, "resets_at": 99, "status": "allowed"},
        {"type": "cost", "usd": 0.5},
        {"type": "result", "ok": False, "stopped": False},  # error lines were shown: not a clean run
    ]
    assert code == 1
    assert p.calls() == [("connect", None), ("query", None), ("disconnect", None)]
    assert [e for e in p.log() if e.get("call") == "query"][0]["text"] == "/ohmyjob:find-jobs"


def test_a_clean_run_is_ok_and_exits_zero(start):
    p = start([PLUGIN, {"assistant": [{"text": "done"}]}, RESULT])
    events, code = p.all()
    assert events[-1] == {"type": "result", "ok": True, "stopped": False} and code == 0


def test_a_result_with_a_worker_pending_does_not_end_the_run(start):
    p = start(
        [
            PLUGIN,
            {"task": "started", "id": "w1"},
            {"result": {"total_cost_usd": 0.1}},
            {"task": "completed", "id": "w1"},
            {"assistant": [{"text": "all workers finished"}]},
            {"result": {"total_cost_usd": 0.3}},
        ]
    )
    events, _ = p.all()
    assert types(events) == ["hello", "you", "task", "cost", "task", "say", "cost", "result"]


@pytest.mark.parametrize("status", ("completed", "failed"))
def test_a_worker_that_ends_mid_turn_owes_a_follow_up_turn(start, status):
    p = start(
        [
            PLUGIN,
            {"task": "started", "id": "w1"},
            {"task": status, "id": "w1"},
            {"result": {"total_cost_usd": 0.1}},
            {"assistant": [{"text": "report"}]},
            {"result": {"total_cost_usd": 0.3}},
        ]
    )
    events, _ = p.all()
    assert types(events) == ["hello", "you", "task", "task", "cost", "say", "cost", "result"]


def test_a_stopped_worker_owes_no_follow_up_turn(start):
    p = start(
        [
            PLUGIN,
            {"task": "started", "id": "w1"},
            {"task": "killed", "id": "w1", "via": "updated"},
            {"task": "stopped", "id": "w1"},
            RESULT,
        ]
    )
    events, _ = p.all()
    assert types(events) == ["hello", "you", "task", "task", "task", "cost", "result"]


def test_the_updated_and_notification_pair_owes_one_turn(start):
    p = start(
        [
            PLUGIN,
            {"task": "started", "id": "w1"},
            {"task": "failed", "id": "w1", "via": "updated"},
            {"task": "failed", "id": "w1"},
            {"result": {"total_cost_usd": 0.1}},
            {"assistant": [{"text": "report"}]},
            {"result": {"total_cost_usd": 0.3}},
        ]
    )
    events, _ = p.all()
    assert types(events) == ["hello", "you", "task", "task", "task", "cost", "say", "cost", "result"]


@pytest.mark.parametrize(
    ("ending", "expected"),
    [
        (
            [{"task": "completed", "id": "w1"}, RESULT],  # ended inside the turn
            ["hello", "you", "task", "task", "cost", "result"],
        ),
        (
            [RESULT, {"task": "completed", "id": "w1"}],  # ended after the result
            ["hello", "you", "task", "cost", "task", "result"],
        ),
    ],
)
def test_the_run_ends_by_itself_when_no_follow_up_turn_comes(start, ending, expected):
    p = start([PLUGIN, {"task": "started", "id": "w1"}, *ending])
    events, code = p.all()
    assert types(events) == expected
    assert events[-1] == {"type": "result", "ok": True, "stopped": False} and code == 0


def test_an_open_task_and_a_started_turn_are_waited_for(start):
    p = start(
        [
            PLUGIN,
            {"task": "started", "id": "w1"},
            {"result": {"total_cost_usd": 0.1}},
            {"sleep": 1},  # longer than the wait for a follow-up turn
            {"task": "completed", "id": "w1"},
            PLUGIN,
            {"sleep": 1},
            {"assistant": [{"text": "report"}]},
            {"result": {"total_cost_usd": 0.3}},
        ]
    )
    events, _ = p.all()
    assert types(events) == ["hello", "you", "task", "cost", "task", "say", "cost", "result"]
    assert events[5] == {"type": "say", "text": "report"} and events[-1]["ok"] is True


def test_an_error_result_shows_its_text(start):
    p = start([PLUGIN, {"result": {"is_error": True, "result": "boom"}}])
    events, code = p.all()
    assert {"type": "error", "text": "boom"} in events and events[-1]["ok"] is False and code == 1


def test_a_question_is_answered_by_an_answer_line(start):
    p = start([PLUGIN, ASK, RESULT])
    _, q = p.until("question")
    assert q["questions"] == [{"question": "Proceed?"}]
    p.send(type="answer", id=q["id"], answers={"Proceed?": "Yes"})
    seen, resolved = p.until("resolved")
    assert resolved["id"] == q["id"]
    p.all()
    (done,) = [e for e in p.log() if e.get("call") == "permission"]
    assert done["outcome"] == {
        "updated_input": {"questions": [{"question": "Proceed?"}], "answers": {"Proceed?": "Yes"}},
        "behavior": "allow",
    }


def test_a_question_without_valid_answers_is_refused(start):
    p = start([PLUGIN, ASK, RESULT])
    _, q = p.until("question")
    p.send(type="answer", id=q["id"], answers={"Proceed?": 3})
    p.all()
    (done,) = [e for e in p.log() if e.get("call") == "permission"]
    assert done["outcome"]["behavior"] == "deny"


@pytest.mark.parametrize("allow", [True, False])
def test_an_approval_is_granted_or_denied_by_a_reply_line(start, allow):
    p = start([PLUGIN, BASH, RESULT])
    _, a = p.until("approval")
    assert (a["tool"], a["input"]) == ("Bash", {"command": "ls"})
    p.send(type="reply", id=a["id"], allow=allow)
    p.until("resolved")
    p.all()
    (done,) = [e for e in p.log() if e.get("call") == "permission"]
    assert done["outcome"]["behavior"] == ("allow" if allow else "deny")


def test_a_reply_to_a_question_or_an_unknown_card_does_nothing(start):
    p = start([PLUGIN, ASK, RESULT])
    _, q = p.until("question")
    p.send(type="reply", id=q["id"], allow=True)  # a question takes `answer`
    p.send(type="reply", id="nope", allow=True)
    p.send(type="answer", id=q["id"], answers={"Proceed?": "No"})
    p.all()
    (done,) = [e for e in p.log() if e.get("call") == "permission"]
    assert done["outcome"]["updated_input"]["answers"] == {"Proceed?": "No"}


def test_a_worker_call_is_denied_with_no_line_to_the_app(start):
    worker = {"agent_id": "agent-1"}
    p = start(
        [
            PLUGIN,
            {"permission": {**ASK["permission"], **worker}},
            {"permission": {**BASH["permission"], **worker}},
            RESULT,
        ]
    )
    events, _ = p.all()
    assert types(events) == ["hello", "you", "cost", "result"]
    outcomes = [e["outcome"]["behavior"] for e in p.log() if e.get("call") == "permission"]
    assert outcomes == ["deny", "deny"]


def test_stop_interrupts_then_disconnects(start):
    p = start([PLUGIN, {"hang": True}])
    p.until("you")
    p.send(type="stop")
    events, code = p.all()
    assert events[-1] == {"type": "result", "ok": False, "stopped": True} and code == 1
    assert [c for c, _ in p.calls()][-2:] == ["interrupt", "disconnect"]


def test_stop_with_a_card_open_denies_it(start):
    p = start([PLUGIN, BASH, {"hang": True}])
    p.until("approval")
    p.send(type="stop")
    events, _ = p.all()
    assert "resolved" in types(events)  # the card closed (as a refusal) before the interrupt
    assert [c for c, _ in p.calls()][-2:] == ["interrupt", "disconnect"]


def test_the_app_closing_stdin_is_a_stop(start):
    p = start([PLUGIN, {"hang": True}])
    p.until("you")
    p.p.stdin.close()
    events, _ = p.all()
    assert events[-1]["stopped"] is True


def test_a_folder_without_the_plugin_stops_the_run_before_any_query(start):
    p = start([PLUGIN, RESULT], commands=["init"])
    events, code = p.all()
    assert events[1:] == [
        {"type": "error", "text": runner.NOT_INSTALLED},
        {"type": "result", "ok": False, "stopped": False},
    ]
    assert code == 1
    calls = [c for c, _ in p.calls()]
    assert "query" not in calls and calls.count("disconnect") == 2  # one retry on a fresh client, both closed


def test_the_gate_retries_once_on_a_fresh_client(start):
    p = start([PLUGIN, RESULT], by_client={"commands_by_client": [["init"], FIND]})
    events, code = p.all()
    assert "error" not in types(events) and code == 0
    queries = [e for e in p.log() if e.get("call") == "query"]
    assert [q["client"] for q in queries] == [1]


@pytest.mark.parametrize("plugins", [[], ["ohmyjob", "ohmyjob"]])
def test_an_init_without_exactly_one_ohmyjob_plugin_stops_the_run(start, plugins):
    p = start([{"init": plugins}, {"assistant": [{"text": "should not appear"}]}, RESULT])
    events, _ = p.all()
    assert types(events) == ["hello", "you", "error", "result"]
    assert events[2]["text"] == runner.NOT_INSTALLED


@pytest.mark.parametrize(
    "step",
    [
        {"result": {"is_error": True, "result": "Third-party apps may not use a Claude plan"}},
        {"raise": "Anthropic does not allow third-party use of this plan"},
    ],
)
def test_a_refused_plan_sign_in_is_a_blocked_event(start, step):
    p = start([PLUGIN, step, RESULT])
    events, code = p.all()
    assert "blocked" in types(events) and events[-1]["ok"] is False and code == 1
    assert all(e["type"] != "error" for e in events)


def test_a_generic_auth_error_is_a_plain_error_not_blocked(start):
    p = start([PLUGIN, {"assistant": [{"text": "hi"}], "error": "authentication_failed"}, RESULT])
    events, _ = p.all()
    assert "blocked" not in types(events) and "error" in types(events)


def test_a_missing_sdk_is_an_error_then_a_failed_result(tmp_path):
    (tmp_path / "claude_agent_sdk.py").write_text("raise ImportError('no sdk')\n")
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "runner.py"), str(tmp_path), "find-jobs", "--cli-path", "x"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
    )
    events = [json.loads(line) for line in r.stdout.splitlines()]
    assert types(events) == ["hello", "error", "result"] and events[-1]["ok"] is False and r.returncode == 1


def test_an_sdk_exception_is_an_error_event(start):
    p = start([PLUGIN, {"raise": "pipe closed"}])
    events, _ = p.all()
    assert {"type": "error", "text": "RuntimeError: pipe closed"} in events and events[-1]["ok"] is False


def test_the_session_is_started_the_way_the_spec_says(start, tmp_path):
    p = start([PLUGIN, RESULT], command="apply-jobs", commands=["ohmyjob:apply-jobs"], args=["--args=--top-k-match 3"])
    p.all()
    opts = p.log()[0]["options"]
    assert opts["cli_path"] == "/x/claude" and opts["cwd"] == str(tmp_path)
    assert opts["setting_sources"] == ["project", "local"]
    assert opts["allowed_tools"] == runner.allow_rules()
    assert opts["disallowed_tools"] == ["mcp__claude-in-chrome__javascript_tool"]
    assert "strict_mcp_config" not in opts  # it could hide the Claude in Chrome tools
    assert opts["extra_args"] == {"chrome": None}  # apply-jobs drives Chrome; never --bare
    assert [e for e in p.log() if e.get("call") == "query"][0]["text"] == "/ohmyjob:apply-jobs --top-k-match 3"


def test_check_chrome_is_a_tiny_chrome_session_that_needs_no_ohmyjob_command(start):
    p = start([PLUGIN, {"assistant": [{"text": "[AA on 1.17.0] Jobs"}]}, RESULT], commands=[], command="check-chrome")
    events, code = p.all()
    assert events[1] == {"type": "you", "text": runner.CHROME_CHECK_PROMPT}
    # the probe must send the tab to the marker page, or the helper never tags it (issue #152)
    assert "https://www.linkedin.com/robots.txt#aa-popups-as-tabs" in runner.CHROME_CHECK_PROMPT
    assert {"type": "say", "text": "[AA on 1.17.0] Jobs"} in events and code == 0
    assert p.log()[0]["options"]["extra_args"] == {"chrome": None}


def test_a_command_outside_the_five_or_a_multiline_argument_is_refused(tmp_path):
    for argv in (["setup"], ["find-jobs", "--args=a\n/ohmyjob:setup"]):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "runner.py"), str(tmp_path), *argv, "--cli-path", "x"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        assert r.returncode == 2 and r.stdout == ""


def test_every_event_the_runner_emits_is_a_known_name(start):
    p = start([PLUGIN, ASK, {"limit": {"status": "allowed"}}, RESULT])
    _, q = p.until("question")
    p.send(type="answer", id=q["id"], answers={})
    events, _ = p.all()
    assert {e["type"] for e in events} <= runner.EVENTS


def test_the_contract():
    """The names the app matches on. Changing one means bumping PROTOCOL: the app blocks runs on a mismatch."""
    assert runner.PROTOCOL == 1
    assert runner.EVENTS == {
        "hello", "you", "say", "detail", "task", "report", "error", "cost", "limits",
        "question", "approval", "resolved", "blocked", "result",
    }  # fmt: skip
    assert runner.INPUTS == {"reply", "answer", "stop"}
    assert set(runner.COMMANDS) == {
        "find-jobs",
        "prep-jobs",
        "apply-jobs",
        "continue-applying",
        "reconcile",
        "master-resume",
    }


def frontmatter(path):
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])


def covered(tool, rules):
    """Whether an allow rule list covers a tool name as an agent's `tools:` lists it."""
    if tool.startswith("Agent("):
        return all(f"Agent({a.strip()})" in rules for a in tool[6:-1].split(","))
    if tool == "Bash":  # every Bash call of a v1 command is one plain `ohmyjob ...` command
        return "Bash(ohmyjob *)" in rules
    return tool in rules


def test_the_allow_rules_cover_every_tool_the_v1_masters_and_workers_use():
    rules = runner.allow_rules()
    for name in ("application-master", "application-worker", "prep-master", "resume-worker", "screen-worker"):
        for tool in frontmatter(REPO / "agents" / f"{name}.md")["tools"]:
            assert covered(tool, rules), f"{name}: {tool}"
    for name in runner.COMMANDS:
        body = (REPO / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        skills = [name, *re.findall(r"skill `ohmyjob:([a-z-]+)`", body)]  # the forked *-run skills a command calls
        for called in skills[1:]:
            assert f"Skill(ohmyjob:{called})" in rules, f"{name} calls {called}"
        for skill in skills:
            allowed = frontmatter(REPO / "skills" / skill / "SKILL.md").get("allowed-tools") or ""
            for tool in (t.strip() for t in allowed.replace("Bash(ohmyjob *)", "Bash").split(",") if t.strip()):
                assert covered(tool, rules), f"{skill}: {tool}"
    assert "mcp__claude-in-chrome__javascript_tool" in json.loads(runner.TEMPLATE.read_text())["permissions"]["deny"]


def test_the_app_matches_only_events_the_runner_pins():
    """app/app.js switches on the runner's event types: every `case` is a pinned name, and its protocol is the runner's."""
    js = (REPO / "app" / "app.js").read_text(encoding="utf-8")
    assert set(re.findall(r"case '([a-z]+)':", js)) <= runner.EVENTS
    assert f"const PROTOCOL = {runner.PROTOCOL};" in js
    sent = set(re.findall(r"send\(\w+, \{ type: '([a-z]+)'", js))
    assert sent and sent <= runner.INPUTS
    assert set(re.findall(r"const COMMANDS = \[(.*?)\]", js)[0].replace("'", "").split(", ")) == set(runner.COMMANDS)
