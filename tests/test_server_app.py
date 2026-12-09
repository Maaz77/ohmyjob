"""server/app.py wiring, with real SDK classes and a fake client. Skipped when the server group is not installed."""

import asyncio
import time

import pytest

pytest.importorskip("claude_agent_sdk")
pytest.importorskip("starlette")

import app  # noqa: E402
import core  # noqa: E402
from claude_agent_sdk import (  # noqa: E402
    AssistantMessage,
    HookEventMessage,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    TaskStartedMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolPermissionContext,
    ToolUseBlock,
    UserMessage,
)

QUESTIONS = [{"question": "Proceed?", "options": [{"label": "Yes"}, {"label": "No"}]}]


@pytest.fixture(autouse=True)
def fresh_server_state(monkeypatch):
    monkeypatch.setattr(app, "events", [])
    monkeypatch.setattr(app, "subs", set())
    monkeypatch.setattr(app, "status", "idle")
    monkeypatch.setattr(app, "run", None)


def test_plain_on_real_sdk_classes():
    assistant = AssistantMessage(
        content=[
            TextBlock(text="hello"),
            ThinkingBlock(thinking="hmm", signature="s"),
            ToolUseBlock(id="t1", name="Bash", input={"command": "ls"}),
        ],
        model="m",
    )
    d = app.plain(assistant)
    assert d["class"] == "AssistantMessage" and d["parent_tool_use_id"] is None
    assert core.to_events(d) == [
        {"type": "say", "text": "hello"},
        {"type": "detail", "text": 'Bash: {"command": "ls"}'},
    ]

    user = app.plain(UserMessage(content=[{"type": "tool_result", "content": "x" * 100}], parent_tool_use_id="t9"))
    assert user == {"class": "UserMessage", "parent_tool_use_id": "t9"}

    data = {"task_id": "k1", "description": "Screen", "subagent_type": "screener"}
    started = TaskStartedMessage(
        subtype="task_started", data=data, task_id="k1", description="Screen", uuid="u", session_id="s"
    )
    assert core.to_events(app.plain(started))[0]["kind"] == "screener"

    out = '{"systemMessage": "Run cost: $0.10"}'
    hook = HookEventMessage(subtype="hook_response", data={"hook_event": "Stop", "output": out}, hook_event_name="Stop")
    assert core.to_events(app.plain(hook)) == [{"type": "report", "text": "Run cost: $0.10"}]

    res = ResultMessage(
        subtype="success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=False,
        num_turns=1,
        session_id="s",
        total_cost_usd=0.5,
    )
    assert core.to_events(app.plain(res)) == [{"type": "cost", "usd": 0.5}]


def ctx(agent_id=None):
    return ToolPermissionContext(tool_use_id="x", agent_id=agent_id)


def test_can_use_tool_denies_workers():
    async def go():
        app.run = app.Run("usage")
        return await app.can_use_tool("AskUserQuestion", {"questions": QUESTIONS}, ctx("agent-1"))

    assert isinstance(asyncio.run(go()), PermissionResultDeny)


def test_can_use_tool_question_card_round_trip():
    async def go():
        app.run = app.Run("undo-find-jobs")
        task = asyncio.create_task(app.can_use_tool("AskUserQuestion", {"questions": QUESTIONS}, ctx()))
        await asyncio.sleep(0)
        (cid,) = app.run.cards
        assert app.events[0]["type"] == "ask" and app.events[0]["id"] == cid
        app.run.cards[cid][1].set_result({"Proceed?": "Yes"})
        result = await task
        assert {"type": "card_resolved", "id": cid} in app.events
        return result

    result = asyncio.run(go())
    assert isinstance(result, PermissionResultAllow)
    assert result.updated_input == {"questions": QUESTIONS, "answers": {"Proceed?": "Yes"}}


def test_stop_with_a_card_open_denies_it():
    async def go():
        app.run = app.Run("usage")
        task = asyncio.create_task(app.can_use_tool("Bash", {"command": "ls"}, ctx()))
        await asyncio.sleep(0)
        app.run.resolve_cards_as_deny()
        return await task

    assert isinstance(asyncio.run(go()), PermissionResultDeny)


class FakeClient:
    def __init__(self, commands):
        self.commands = commands
        self.queries = []
        self.disconnects = 0

    async def connect(self):
        pass

    async def get_server_info(self):
        return {"commands": [{"name": c} for c in self.commands]}

    async def query(self, text):
        self.queries.append(text)

    async def receive_messages(self):
        await asyncio.Event().wait()  # no messages, like a model that is still thinking
        yield  # pragma: no cover

    async def disconnect(self):
        self.disconnects += 1


def run_session(monkeypatch, clients, stop_after_query):
    pool = list(clients)
    monkeypatch.setattr(app, "new_client", lambda: pool.pop(0))

    async def go():
        app.begin_run("usage")
        task = asyncio.create_task(app.session("usage", ""))
        if stop_after_query:
            while not clients[-1].queries:
                await asyncio.sleep(0.01)
            app.run.stop.set()
        await asyncio.wait_for(task, 5)

    asyncio.run(go())


def test_gate_refusal_sends_no_query(monkeypatch):
    a, b = FakeClient([]), FakeClient([])
    run_session(monkeypatch, [a, b], stop_after_query=False)
    assert a.queries == [] and b.queries == []
    assert a.disconnects == 1 and b.disconnects == 1
    errors = [e for e in app.events if e["type"] == "error"]
    assert errors == [{"type": "error", "text": core.NOT_INSTALLED}]
    assert app.status == "done"


def test_gate_retry_passes_on_the_second_client(monkeypatch):
    a, b = FakeClient(["init"]), FakeClient(["ohmyjob:usage"])
    run_session(monkeypatch, [a, b], stop_after_query=True)
    assert a.queries == [] and a.disconnects == 1
    assert b.queries == ["/ohmyjob:usage"] and b.disconnects == 1
    assert not [e for e in app.events if e["type"] == "error"]


def test_a_replay_holds_only_the_current_run():
    async def go():
        app.begin_run("usage")
        old_page = app.subscribe()
        app.emit({"type": "say", "text": "old run"})
        app.emit({"type": "error", "text": "old error"})
        app.begin_run("find-jobs")
        app.emit({"type": "say", "text": "new run"})
        replay = app.subscribe()
        items = []
        while not replay.empty():
            items.append(replay.get_nowait())
        return old_page, items

    old_page, items = asyncio.run(go())
    assert [e["type"] for e in items] == ["say", "status"] and items[0]["text"] == "new run"
    assert {"type": "reset"} in list(old_page._queue)  # a page that was already open is told to start over


def test_plain_keeps_main_session_tool_result_text_only():
    main = UserMessage(content=[ToolResultBlock(tool_use_id="t", content="FATAL: x\nrest")])
    assert core.to_events(app.plain(main)) == [{"type": "error", "text": "FATAL: x"}]
    listed = UserMessage(content=[ToolResultBlock(tool_use_id="t", content=[{"type": "text", "text": "ohmyjob: y"}])])
    assert core.to_events(app.plain(listed)) == [{"type": "error", "text": "ohmyjob: y"}]
    worker = UserMessage(content=[ToolResultBlock(tool_use_id="t", content="FATAL: x")], parent_tool_use_id="w")
    assert "tool_results" not in app.plain(worker)


class FakeRequest:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


def waiting_result():
    return {"class": "ResultMessage", "total_cost_usd": 0.1}


def test_two_racing_replies_send_one_query():
    class Slow(FakeClient):
        async def query(self, text):
            await asyncio.sleep(0.05)
            await super().query(text)

    async def go():
        app.begin_run("usage")
        app.run.client = Slow(["ohmyjob:usage"])
        app.run.state.feed(waiting_result(), time.monotonic() - 100)  # a result, long quiet: waiting
        responses = await asyncio.gather(*[app.reply(FakeRequest({"text": "yes"})) for _ in range(2)])
        return sorted(r.status_code for r in responses), app.run.client.queries

    codes, queries = asyncio.run(go())
    assert codes == [200, 409] and queries == ["yes"]


def test_a_failed_reply_query_goes_back_to_waiting():
    class Broken(FakeClient):
        async def query(self, text):
            raise RuntimeError("pipe closed")

    async def go():
        app.begin_run("usage")
        app.run.client = Broken([])
        app.run.state.feed(waiting_result(), time.monotonic() - 100)
        response = await app.reply(FakeRequest({"text": "yes"}))
        return response.status_code, app.status

    code, status = asyncio.run(go())
    assert code == 409 and status == "waiting"
    assert [e["type"] for e in app.events] == ["error"]


def test_stop_during_the_gate_ends_without_a_query(monkeypatch):
    class StopsInGate(FakeClient):
        async def get_server_info(self):
            app.run.stop.set()  # the user pressed Stop while the CLI was starting
            return await super().get_server_info()

    a = StopsInGate([])  # a failing gate, but no second attempt after the stop
    b = FakeClient(["ohmyjob:usage"])
    run_session(monkeypatch, [a, b], stop_after_query=False)
    assert a.queries == [] and b.queries == [] and a.disconnects == 1
    assert not [e for e in app.events if e["type"] == "error"]
    assert app.status == "done"

    c = StopsInGate(["ohmyjob:usage"])  # a passing gate, but the stop came first
    run_session(monkeypatch, [c], stop_after_query=False)
    assert c.queries == [] and c.disconnects == 1


def test_the_same_fatal_line_in_two_tool_results_is_one_error():
    class Reads(FakeClient):
        async def receive_messages(self):
            for _ in range(2):
                yield UserMessage(content=[ToolResultBlock(tool_use_id="t", content="FATAL: same line")])

    async def go():
        app.begin_run("usage")
        await app.read(Reads([]))

    asyncio.run(go())
    fatal = {"type": "error", "text": "FATAL: same line"}
    assert app.events.count(fatal) == 1
