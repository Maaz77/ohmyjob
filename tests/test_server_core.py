"""server/core.py: the pure logic of the web UI server. Messages are synthetic plain dicts, as app.py builds them."""

import json

import pytest

import core
from core import QUIET_SECONDS, RunState, to_events


def text_msg(text, parent=None):
    return {"class": "AssistantMessage", "parent_tool_use_id": parent, "content": [{"type": "TextBlock", "text": text}]}


def task_started(tid, subagent="screener"):
    data = {"task_id": tid, "description": "Screen job", "subagent_type": subagent, "task_type": "local_agent"}
    return {"class": "TaskStartedMessage", "subtype": "task_started", "data": data}


def task_note(tid, status):
    return {
        "class": "TaskNotificationMessage",
        "subtype": "task_notification",
        "data": {"task_id": tid, "status": status},
    }


def task_updated(tid, status):
    return {
        "class": "TaskUpdatedMessage",
        "subtype": "task_updated",
        "data": {"task_id": tid, "patch": {"status": status}},
    }


def result(cost, turns=1, is_error=False, text="done"):
    return {"class": "ResultMessage", "subtype": "success", "is_error": is_error, "result": text, "errors": None,
            "total_cost_usd": cost, "num_turns": turns}  # fmt: skip


INIT = {"class": "SystemMessage", "subtype": "init", "data": {"plugins": [{"name": "ohmyjob"}]}}


class TestPromptFor:
    def test_valid(self):
        assert core.prompt_for("prep-jobs", " a b ") == "/ohmyjob:prep-jobs a b"
        assert core.prompt_for("usage", "") == "/ohmyjob:usage"

    @pytest.mark.parametrize("name", ["nope", "setup", "apply-jobs", "continue-applying", "apply-jobs-run", ""])
    def test_refuses_commands_outside_the_ui(self, name):
        with pytest.raises(ValueError):
            core.prompt_for(name, "")

    def test_refuses_newline(self):
        with pytest.raises(ValueError):
            core.prompt_for("add-job", "https://a.example\n/ohmyjob:setup")

    def test_every_command_has_a_skill(self):
        from pathlib import Path

        skills = {p.name for p in (Path(__file__).resolve().parents[1] / "skills").iterdir()}
        assert set(core.COMMANDS) <= skills


class TestReplyError:
    @pytest.mark.parametrize("text", ["yes", "1. yes\n2. no", "see /tmp/x", "a\n/setup"])
    def test_allowed(self, text):
        assert core.reply_error(text) is None

    @pytest.mark.parametrize("text", ["/ohmyjob:setup", "  /help", "\n\t/ohmyjob:apply-jobs", "", "  ", None])
    def test_refused(self, text):
        assert core.reply_error(text)


class TestGates:
    def test_plugin_gate(self):
        info = {"commands": [{"name": "ohmyjob:usage"}, {"name": "init"}]}
        assert core.plugin_gate(info, "usage") is None
        assert "not installed" in core.plugin_gate(info, "prep-jobs")
        assert core.plugin_gate({"commands": ["/ohmyjob:usage"]}, "usage") is None
        assert core.plugin_gate({}, "usage") and core.plugin_gate(None, "usage")

    def test_init_ok(self):
        one = {"plugins": [{"name": "ohmyjob"}, {"name": "other"}]}
        assert core.init_ok(one) is None
        assert core.init_ok({"plugins": []})
        assert core.init_ok({"plugins": [{"name": "ohmyjob"}, {"name": "ohmyjob"}]})
        assert core.init_ok({})


class TestToEvents:
    def test_main_text_and_tool(self):
        msg = text_msg("Hello")
        msg["content"].append({"type": "ToolUseBlock", "name": "Bash", "input": {"command": "ls"}})
        msg["content"].append({"type": "ThinkingBlock", "thinking": "hmm", "signature": "x"})
        assert to_events(msg) == [
            {"type": "say", "text": "Hello"},
            {"type": "detail", "text": 'Bash: {"command": "ls"}'},
        ]

    def test_blank_text_is_skipped(self):
        assert to_events(text_msg("  \n")) == []

    @pytest.mark.parametrize("parent", ["toolu_1", "forked-command-ohmyjob:prep-jobs"])
    def test_worker_and_forked_replay_are_details(self, parent):
        events = to_events(text_msg("x" * 500, parent))
        assert [e["type"] for e in events] == ["detail"]
        assert len(events[0]["text"]) == 200

    def test_task_lifecycle(self):
        started = to_events(task_started("t1"))
        assert started == [{"type": "task", "state": "started", "id": "t1", "kind": "screener", "label": "Screen job"}]
        assert to_events(task_started("t2", None))[0]["kind"] == "local_agent"
        assert to_events(task_note("t1", "completed")) == [{"type": "task", "state": "done", "id": "t1"}]
        assert to_events(task_note("t1", "failed")) == [{"type": "task", "state": "failed", "id": "t1"}]
        assert to_events(task_updated("t1", "killed")) == [{"type": "task", "state": "failed", "id": "t1"}]
        assert to_events(task_updated("t1", "running")) == []

    def test_result_is_cost_without_repeating_text(self):
        assert to_events(result(0.5)) == [{"type": "cost", "usd": 0.5}]
        errors = to_events(result(0.5, is_error=True, text="boom"))
        assert errors == [{"type": "cost", "usd": 0.5}, {"type": "error", "text": "boom"}]

    def test_stop_report_comes_from_the_hook_response_only(self):
        output = json.dumps({"systemMessage": "Run cost: $0.10"})
        hook = {
            "class": "HookEventMessage",
            "subtype": "hook_response",
            "data": {"hook_event": "Stop", "output": output},
        }
        assert to_events(hook) == [{"type": "report", "text": "Run cost: $0.10"}]
        info = {"class": "SystemMessage", "subtype": "informational", "data": {"content": "Run cost: $0.10"}}
        assert to_events(info) == []
        started = {"class": "HookEventMessage", "subtype": "hook_started", "data": {"hook_event": "Stop"}}
        assert to_events(started) == []
        other = {
            "class": "HookEventMessage",
            "subtype": "hook_response",
            "data": {"hook_event": "PreToolUse", "output": output},
        }
        assert to_events(other) == []
        assert to_events({**hook, "data": {"hook_event": "Stop", "output": "not json"}}) == []

    def test_everything_else_is_nothing(self):
        assert to_events(INIT) == []
        assert to_events({"class": "SystemMessage", "subtype": "thinking_tokens", "data": {}}) == []


class TestRunState:
    def test_result_with_pending_task_waits_for_the_task_then_the_quiet_window(self):
        s = RunState()
        s.query_sent(0)
        s.feed(task_started("t1"), 1)
        s.feed(result(0.1), 2)
        assert s.status(2 + QUIET_SECONDS * 10) == "running"
        s.feed(task_note("t1", "completed"), 100)
        assert s.status(100) == "running"
        assert s.status(100 + QUIET_SECONDS - 1) == "running"
        assert s.status(100 + QUIET_SECONDS) == "waiting"

    def test_find_jobs_sequence(self):
        s = RunState()
        s.query_sent(0)
        s.feed(INIT, 1)
        s.feed(task_started("bash1", None), 2)
        s.feed(result(0.1), 3)
        s.feed(task_updated("bash1", "failed"), 50)
        assert s.status(50 + 100) == "waiting"  # one result, no task, quiet: the model is done with this turn
        s.feed(INIT, 200)  # a new turn starts on its own: it is busy again
        assert s.status(200) == "running"
        s.feed(text_msg("retrying"), 205)
        assert s.status(205 + QUIET_SECONDS - 1) == "running"
        s.feed(result(0.3), 210)
        assert s.status(210) == "running"
        assert s.status(210 + QUIET_SECONDS) == "waiting"

    def test_a_working_turn_after_a_result_is_not_waiting(self):
        s = RunState()
        s.query_sent(0)
        s.feed(result(0.1), 1)
        s.feed(INIT, 2)
        tool = {"class": "AssistantMessage", "parent_tool_use_id": None, "content": [{"type": "ToolUseBlock"}]}
        s.feed(tool, 3)
        assert s.status(3 + 20) == "running"  # silent for 20 s, but no result for this turn yet
        s.feed({"class": "UserMessage", "parent_tool_use_id": None}, 30)
        s.feed(result(0.2), 31)
        assert s.status(31) == "running"
        assert s.status(31 + QUIET_SECONDS) == "waiting"

    def test_a_worker_message_does_not_clear_the_result(self):
        s = RunState()
        s.feed(result(0.1), 1)
        s.feed(text_msg("w", parent="toolu_1"), 2)
        assert s.status(2 + QUIET_SECONDS) == "waiting"

    def test_waiting_needs_a_result_since_the_last_query(self):
        s = RunState()
        s.query_sent(0)
        assert s.status(1000) == "running"
        s.feed(result(0.1), 1)
        assert s.status(1000) == "waiting"
        s.query_sent(1001)
        assert s.status(5000) == "running"

    def test_empty_result_with_pending_task_stays_running(self):
        s = RunState()
        s.query_sent(0)
        s.feed(task_started("t1"), 1)
        s.feed(result(None, turns=0, text=None), 2)
        assert s.status(1000) == "running"
        assert s.cost is None

    def test_cost_is_the_latest_not_the_sum(self):
        s = RunState()
        s.feed(result(0.1), 1)
        s.feed(result(0.25), 2)
        s.feed(result(None), 3)
        assert s.cost == 0.25

    def test_open_card_means_asking(self):
        s = RunState()
        s.feed(result(0.1), 1)
        assert s.status(1000, cards_open=True) == "asking"
        assert s.status(1000) == "waiting"

    def test_notification_and_update_both_clear_a_task(self):
        s = RunState()
        s.feed(task_started("a"), 1)
        s.feed(task_started("b"), 1)
        s.feed(task_note("a", "stopped"), 2)
        s.feed(task_updated("b", "killed"), 2)
        assert not s.pending


class TestPermissions:
    def test_decide_permission(self):
        assert core.decide_permission("AskUserQuestion", "agent-1") == "deny"
        assert core.decide_permission("Bash", "agent-1") == "deny"
        assert core.decide_permission("AskUserQuestion", None) == "ask"
        assert core.decide_permission("Bash", None) == "approve"

    def test_answers_input(self):
        qs = [{"question": "Proceed?", "options": [{"label": "Yes"}]}]
        assert core.answers_input({"questions": qs, "x": 1}, {"Proceed?": "Yes"}) == {
            "questions": qs,
            "answers": {"Proceed?": "Yes"},
        }


class TestCheckRequest:
    TOKEN = "s3cret-token"

    def check(self, method="GET", path="/api/state", host="127.0.0.1:8765", ctype=None, cookie=None, query=None):
        return core.check_request(method, path, host, 8765, ctype, cookie, query, self.TOKEN)

    def test_host_must_be_exact(self):
        assert self.check(cookie=self.TOKEN) is None
        assert self.check(host="localhost:8765", cookie=self.TOKEN) is None
        for host in ("evil.example", "127.0.0.1", "127.0.0.1:9999", "127.0.0.1:8765.evil.example", None):
            assert self.check(host=host, cookie=self.TOKEN)[0] == 400

    def test_cookie_required(self):
        assert self.check()[0] == 401
        assert self.check(cookie="wrong")[0] == 401

    def test_token_in_the_url_only_opens_the_root(self):
        assert self.check(path="/", query=self.TOKEN) is None
        assert self.check(path="/", query="wrong")[0] == 401
        assert self.check(path="/api/state", query=self.TOKEN)[0] == 401
        assert self.check(method="POST", path="/", query=self.TOKEN, ctype="application/json")[0] == 401

    def test_post_needs_json(self):
        assert self.check("POST", cookie=self.TOKEN, ctype="application/json") is None
        assert self.check("POST", cookie=self.TOKEN, ctype="application/json; charset=utf-8") is None
        for ctype in (None, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
            assert self.check("POST", cookie=self.TOKEN, ctype=ctype)[0] == 415


class TestToolErrorLines:
    def user(self, *texts):
        return {"class": "UserMessage", "parent_tool_use_id": None, "tool_results": list(texts)}

    def test_fatal_and_ohmyjob_lines_become_errors_once(self):
        msg = self.user("ok\nFATAL: no profile\nmore", "ohmyjob: tracker locked\nFATAL: no profile")
        assert to_events(msg) == [
            {"type": "error", "text": "FATAL: no profile"},
            {"type": "error", "text": "ohmyjob: tracker locked"},
        ]

    def test_other_text_is_not_an_error(self):
        assert to_events(self.user("all fine\nthe ohmyjob: inline is not a line start", "")) == []
        assert to_events({"class": "UserMessage", "parent_tool_use_id": "t1"}) == []

    def test_read_output_line_numbers_are_ignored(self):
        msg = self.user("     1\tFATAL: ohmyjob.json: bad\n     2\tok\n    3\u2192ohmyjob: locked")
        assert to_events(msg) == [
            {"type": "error", "text": "FATAL: ohmyjob.json: bad"},
            {"type": "error", "text": "ohmyjob: locked"},
        ]

    def test_a_long_line_is_capped(self):
        (event,) = to_events(self.user("FATAL: " + "x" * 1000))
        assert len(event["text"]) == 300
