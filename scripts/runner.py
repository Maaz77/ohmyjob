"""The runner: drives the host (the candidate's own `claude`) through the Claude Agent SDK for one command run.

  <plugin venv python> scripts/runner.py <job-search-folder> <command> --cli-path <claude> [--args "..."] [--model m]

The ohmyjob app spawns one runner per run and talks to it one JSON object per line over stdin and stdout.
  app -> runner:  {"type": "reply", "id": <approval id>, "allow": true|false}
                  {"type": "answer", "id": <question id>, "answers": {<question text>: <answer>}}   (no answers: refuse)
                  {"type": "stop"}                                                                (stdin closing is a stop)
  runner -> app:  EVENTS below. The first is `hello`, the last is `result`; then the runner exits.

The SDK is imported inside session(), so the pure logic is importable without the `app` dependency group.
Allow rules come from templates/workspace-settings.json and go to the SDK's allowed_tools: the CLI ignores a project's
permissions.allow in a folder that was never trusted (probe #141), and a forked master's denied call cannot ask.
"""

import argparse
import asyncio
import json
import re
import sys
import threading
import uuid
from pathlib import Path

PROTOCOL = 1
EVENTS = frozenset(
    "hello you say detail task report error cost limits question approval resolved blocked result".split()
)
INPUTS = frozenset({"reply", "answer", "stop"})

TERMINAL_TASK_STATUSES = frozenset({"completed", "failed", "stopped", "killed"})  # the SDK's own set
FOLLOW_UP_S = 5  # the wait for a follow-up turn while nothing is open; measured, its init comes within 15 ms
DETAIL_CHARS = 200
_READ_PREFIX = re.compile(r"^ *\d+(?:\t|→)")  # "     1<tab>text" or "1<arrow>text"
# Anthropic refusing plan sign-in under the SDK. The refusal's wording is not known yet: widen this when the real
# refusal is seen. Generic auth or billing errors stay plain `error` events.
BLOCKED_TEXT = re.compile(r"third[- ]party|not (?:allowed|permitted)[^.]*(?:plan|subscription)", re.I)

# The commands the app starts -> the extra CLI flags each needs. apply-jobs and continue-applying drive
# the candidate's Chrome through Claude in Chrome.
COMMANDS = {
    "find-jobs": {},
    "prep-jobs": {},
    "apply-jobs": {"chrome": None},
    "continue-applying": {"chrome": None},
    "reconcile": {},
    "master-resume": {},
}
# The app's Check Chrome run: not a command, a tiny session that lists the tabs (the helper extension tags its tab
# "[AA on <version>]"). It needs Chrome, and no ohmyjob command, so the command gate does not apply to it.
CHECKS = {"check-chrome": {"chrome": None}}
# The helper extension tags a tab "[AA on <version>]" only once a tab in its group loads a marker page; a blank
# createIfEmpty tab stays untagged (issue #152). So send the tab to the public robots.txt marker before listing again.
# The exact #aa-popups-as-tabs hash is required: the helper's isMarker (chrome-extension/background.js) matches on it.
# navigate acts on the active tab, so this assumes createIfEmpty leaves the created tab focused (verified by hand in #152).
CHROME_CHECK_PROMPT = (
    "Call the tool tabs_context_mcp with createIfEmpty set to true. Then call navigate to send that tab to "
    "https://www.linkedin.com/robots.txt#aa-popups-as-tabs . Then call tabs_context_mcp a second time with no "
    'arguments. Reply with only the tab titles that contain "[AA", one per line, or the single word NONE.'
)
NOT_INSTALLED = "The ohmyjob plugin is not installed in this folder. Run /ohmyjob:setup there in Claude Code first."
WORKER_DENIED = "ohmyjob runner: a worker cannot ask; this call is outside the allow rules."
USER_REFUSED = "The user refused this call in the ohmyjob app."
TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "workspace-settings.json"


def permission_rules(kind):
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))["permissions"][kind]


def allow_rules():
    return permission_rules("allow")


def prompt_for(command, args=""):
    if command in CHECKS:
        return CHROME_CHECK_PROMPT
    if command not in COMMANDS:
        raise ValueError(f"unknown command: {command!r}")
    args = args or ""
    if "\n" in args or "\r" in args:
        raise ValueError("arguments must be one line")
    return f"/ohmyjob:{command} {args.strip()}".strip()


def plugin_gate(server_info, command):
    """Error text unless get_server_info()["commands"] (dicts with "name", or plain names) holds ohmyjob:<command>."""
    names = set()
    for c in (server_info or {}).get("commands") or []:
        names.add((c.get("name") if isinstance(c, dict) else str(c)).lstrip("/"))
    return None if f"ohmyjob:{command}" in names else NOT_INSTALLED


def init_ok(init_data):
    """Error text unless the init message lists exactly one plugin named ohmyjob (not two copies, not none)."""
    found = [p for p in init_data.get("plugins") or [] if p.get("name") == "ohmyjob"]
    return None if len(found) == 1 else NOT_INSTALLED


def decide_permission(tool_name, agent_id):
    if agent_id:
        return "deny"  # a worker cannot ask: a pending callback would hang it
    return "ask" if tool_name == "AskUserQuestion" else "approve"


def answers_input(input_data, answers):
    return {"questions": input_data["questions"], "answers": answers}


def _detail(text):
    return {"type": "detail", "text": text[:DETAIL_CHARS]}


def _assistant_events(msg):
    main = msg.get("parent_tool_use_id") is None
    out = []
    for b in msg.get("content") or []:
        kind = b.get("type")
        if kind == "TextBlock" and b.get("text", "").strip():
            out.append({"type": "say", "text": b["text"]} if main else _detail(b["text"]))
        elif kind == "ToolUseBlock":
            out.append(_detail(f"{b.get('name')}: {json.dumps(b.get('input'), default=str)}"))
    return out


def _report(data):
    try:
        text = json.loads(data.get("output") or data.get("stdout") or "")["systemMessage"]
    except (ValueError, KeyError, TypeError):
        return []
    return [{"type": "report", "text": text}] if isinstance(text, str) and text.strip() else []


def _error_lines(texts):
    """The skills treat a script output line starting with FATAL or "ohmyjob: " as an error: show each."""
    out = []
    for text in texts:
        for line in text.splitlines():
            line = _READ_PREFIX.sub("", line).strip()[:300]  # a Read result numbers its lines; a posting can be long
            if line.startswith(("FATAL", "ohmyjob: ")):
                out.append({"type": "error", "text": line})
    return out


def to_events(msg):
    cls, data = msg.get("class"), msg.get("data") or {}
    if cls == "AssistantMessage":
        return _assistant_events(msg)
    if cls == "UserMessage":
        return _error_lines(msg.get("tool_results") or [])
    if cls == "RateLimitEvent":
        info = msg["info"]
        return [{"type": "limits", **info}]
    if cls == "TaskStartedMessage":
        return [
            {
                "type": "task",
                "state": "started",
                "id": data.get("task_id"),
                "kind": data.get("subagent_type") or data.get("task_type"),
                "label": data.get("description"),
            }
        ]
    status = None
    if cls == "TaskNotificationMessage":
        status = data.get("status")
    elif cls == "TaskUpdatedMessage":
        status = (data.get("patch") or {}).get("status")
    if status in TERMINAL_TASK_STATUSES:
        return [{"type": "task", "state": "done" if status == "completed" else "failed", "id": data.get("task_id")}]
    if cls == "ResultMessage":
        out = [{"type": "cost", "usd": msg.get("total_cost_usd")}]
        if msg.get("is_error"):
            text = msg.get("result") or "; ".join(msg.get("errors") or []) or msg.get("subtype") or "error"
            out.append({"type": "error", "text": text})
        return out
    # the "informational" SystemMessage repeats this report; this hook response is the one source
    if cls == "HookEventMessage" and msg.get("subtype") == "hook_response" and data.get("hook_event") == "Stop":
        return _report(data)
    return []


class RunState:
    """A result ends the run when no background task is pending and no finished task still owes its follow-up turn.

    A background command that completes or fails usually makes the CLI start one more turn to report it. If it
    finished inside the turn that this result closes, the result belongs to that turn and the run goes on. If it
    finished while the session was idle, the next result already is the owed turn's. A task ended with TaskStop
    (killed/stopped) starts no follow-up turn, so it owes nothing.

    `owed` is a guess. No turn comes for a slow foreground command (the CLI reports it as a task too), or for a
    command whose notice the model already received inside the running turn. The stream does not say so, therefore
    `read` waits for the turn only FOLLOW_UP_S while the session is quiet."""

    def __init__(self):
        self.pending = {}  # task id -> task_type
        self.in_turn = True
        self.owed = False

    def feed(self, msg):
        """True when this message ends the run."""
        cls, data = msg.get("class"), msg.get("data") or {}
        if cls == "TaskStartedMessage":
            self.pending[data.get("task_id")] = data.get("task_type")
        elif cls == "SystemMessage" and msg.get("subtype") == "init":  # every turn starts with one
            self.in_turn = True
        elif cls == "AssistantMessage" and msg.get("parent_tool_use_id") is None:
            self.in_turn = True
        elif cls in ("TaskNotificationMessage", "TaskUpdatedMessage"):
            status = data.get("status") if cls == "TaskNotificationMessage" else (data.get("patch") or {}).get("status")
            if status in TERMINAL_TASK_STATUSES and data.get("task_id") in self.pending:  # pops once for the pair
                # a helper's notice can start a turn too, but its work is already in the answer, so only a command counts
                kind = self.pending.pop(data["task_id"])
                if kind == "local_bash" and status in ("completed", "failed") and self.in_turn:
                    # ponytail: one flag, not a count. find-jobs runs one background command at a time; with several
                    # queued notices the CLI can send empty results first, and the run ends at the first of them
                    self.owed = True
        elif cls == "ResultMessage":
            ends = not self.pending and not self.owed
            self.owed = self.in_turn = False
            return ends
        return False

    def quiet(self):
        """No turn runs and no task is open, so only a follow-up turn can still come."""
        return not self.in_turn and not self.pending


def emit(event):
    assert event["type"] in EVENTS, event
    sys.stdout.write(json.dumps(event, default=str) + "\n")
    sys.stdout.flush()


def stdin_lines(loop, queue):
    """Lines from stdin onto the loop's queue; None at EOF. A daemon thread: a blocked readline must not hold exit."""

    def pump():
        for line in sys.stdin:
            loop.call_soon_threadsafe(queue.put_nowait, line)
        loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=pump, daemon=True).start()


def plain(sdk, m):
    """An SDK message as a plain dict for to_events, or None for kinds the runner ignores."""
    if isinstance(m, sdk.AssistantMessage):
        blocks = []
        for b in m.content:
            out = {"type": type(b).__name__}
            if isinstance(b, sdk.TextBlock):
                out["text"] = b.text
            elif isinstance(b, sdk.ToolUseBlock):
                out.update(name=b.name, input=b.input)
            blocks.append(out)
        return {
            "class": "AssistantMessage",
            "parent_tool_use_id": m.parent_tool_use_id,
            "content": blocks,
            "error": getattr(m, "error", None),
        }
    if isinstance(m, sdk.ResultMessage):
        keys = ("subtype", "is_error", "result", "errors", "total_cost_usd", "num_turns")
        return {"class": "ResultMessage", **{k: getattr(m, k) for k in keys}}
    if isinstance(m, sdk.RateLimitEvent):
        i = m.rate_limit_info
        info = {"window": i.rate_limit_type, "utilization": i.utilization, "resets_at": i.resets_at, "status": i.status}
        return {"class": "RateLimitEvent", "info": info}
    if isinstance(m, sdk.SystemMessage):
        return {"class": type(m).__name__, "subtype": m.subtype, "data": m.data}
    if isinstance(m, sdk.UserMessage):
        out = {"class": "UserMessage", "parent_tool_use_id": m.parent_tool_use_id}
        if m.parent_tool_use_id is None and not isinstance(m.content, str):  # main session only: for error lines
            texts = []
            for b in m.content:
                if isinstance(b, sdk.ToolResultBlock):
                    if isinstance(b.content, str):
                        texts.append(b.content)
                    elif isinstance(b.content, list):
                        texts += [
                            c["text"] for c in b.content if isinstance(c, dict) and isinstance(c.get("text"), str)
                        ]
            out["tool_results"] = texts
        return out
    return None


class Run:
    def __init__(self, sdk, args, prompt):
        self.sdk, self.args, self.prompt = sdk, args, prompt
        self.state = RunState()
        self.cards = {}  # card id -> (kind, future)
        self.stop = asyncio.Event()
        self.failed = False
        self.client = None  # the live client: the one finally disconnects
        self.seen_errors = set()

    def say_error(self, text):
        self.failed = True
        if text in self.seen_errors:  # the same line read twice is one banner
            return
        self.seen_errors.add(text)
        if BLOCKED_TEXT.search(text):
            emit({"type": "blocked"})
        else:
            emit({"type": "error", "text": text})

    def deny_cards(self):
        for _, fut in list(self.cards.values()):
            if not fut.done():
                fut.set_result(None)

    def options(self):
        a = self.args
        return self.sdk.ClaudeAgentOptions(
            cwd=str(Path(a.folder)),
            cli_path=a.cli_path,
            setting_sources=["project", "local"],
            include_hook_events=True,
            allowed_tools=allow_rules(),
            disallowed_tools=permission_rules("deny"),
            can_use_tool=self.can_use_tool,
            extra_args=dict({**COMMANDS, **CHECKS}[a.command]),
            **({"model": a.model} if a.model else {}),
        )

    async def can_use_tool(self, tool_name, tool_input, context):
        sdk = self.sdk
        decision = decide_permission(tool_name, context.agent_id)
        if decision == "deny":
            return sdk.PermissionResultDeny(message=WORKER_DENIED)  # no event: the app never sees a worker's call
        cid = uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        self.cards[cid] = (decision, fut)
        if decision == "ask":
            emit({"type": "question", "id": cid, "questions": tool_input["questions"]})
        else:
            emit({"type": "approval", "id": cid, "tool": tool_name, "input": tool_input})
        try:
            result = await fut
        finally:
            del self.cards[cid]
            emit({"type": "resolved", "id": cid})
        if result is None or result is False:
            return sdk.PermissionResultDeny(message=USER_REFUSED)
        if decision == "ask":
            return sdk.PermissionResultAllow(updated_input=answers_input(tool_input, result))
        return sdk.PermissionResultAllow()

    def handle_line(self, line):
        try:
            msg = json.loads(line)
            kind, cid = msg["type"], msg.get("id")
        except (ValueError, KeyError, TypeError):
            return
        if kind == "stop":
            self.stop.set()
            return
        card = self.cards.get(cid)
        if card is None or card[1].done():
            return
        if kind == "reply" and card[0] == "approve":
            card[1].set_result(msg.get("allow") is True)
        elif kind == "answer" and card[0] == "ask":
            answers = msg.get("answers")
            ok = isinstance(answers, dict) and all(
                isinstance(k, str) and isinstance(v, str) for k, v in answers.items()
            )
            card[1].set_result(answers if ok else None)  # no valid answers means refuse

    async def read(self, client):
        sdk, loop = self.sdk, asyncio.get_running_loop()
        try:
            async with asyncio.timeout(None) as wait:
                async for m in client.receive_messages():
                    d = plain(sdk, m)
                    if d is None:
                        continue
                    if d["class"] == "SystemMessage" and d["subtype"] == "init":
                        err = init_ok(d["data"])
                        if err:
                            self.say_error(err)
                            return
                    if d["class"] == "AssistantMessage" and d.get("error"):
                        self.say_error(f"Claude reported: {d['error']}")
                    ended = self.state.feed(d)
                    for ev in to_events(d):
                        if ev["type"] == "error":
                            self.say_error(ev["text"])
                        else:
                            emit(ev)
                    if ended:
                        return
                    # the first deadline stays, so messages that open nothing cannot prolong the wait
                    wait.reschedule((wait.when() or loop.time() + FOLLOW_UP_S) if self.state.quiet() else None)
        except TimeoutError:
            if not wait.expired():  # a timeout of the SDK itself is a failed run
                raise
            return  # the follow-up turn did not come: the run is over
        self.say_error("The session ended.")

    async def session(self):
        for attempt in (1, 2):
            # a first start once listed no ohmyjob commands, then passed on a fresh client: retry once before refusing
            # ponytail: a Stop during connect() is only seen once connect returns; no race code until it bites
            self.client = client = self.sdk.ClaudeSDKClient(self.options())
            await client.connect()
            err = (
                None if self.args.command in CHECKS else plugin_gate(await client.get_server_info(), self.args.command)
            )
            if err is None or self.stop.is_set() or attempt == 2:
                break
            await client.disconnect()
        if self.stop.is_set():
            return
        if err:
            self.say_error(err)
            return
        emit({"type": "you", "text": self.prompt})
        tasks = [
            asyncio.create_task(self.read(client)),
            asyncio.create_task(self.stop.wait()),
        ]
        try:
            await client.query(self.prompt)
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if self.stop.is_set():
                self.deny_cards()
                await client.interrupt()
            elif tasks[0].done() and tasks[0].exception():
                raise tasks[0].exception()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def main(args):
    emit({"type": "hello", "protocol": PROTOCOL})
    try:
        import claude_agent_sdk as sdk
    except ImportError as exc:
        emit({"type": "error", "text": f"claude-agent-sdk is not installed (the app dependency group): {exc}"})
        emit({"type": "result", "ok": False, "stopped": False})
        return 1
    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()
    stdin_lines(loop, lines)
    run = Run(sdk, args, prompt_for(args.command, args.args))

    async def listen():
        while (line := await lines.get()) is not None:
            run.handle_line(line)
        run.stop.set()  # the app is gone

    listener = asyncio.create_task(listen())
    try:
        await run.session()
    except Exception as exc:  # noqa: BLE001  a failed run must reach the app, not die in a traceback
        run.say_error(f"{type(exc).__name__}: {exc}")
    finally:
        listener.cancel()
        run.deny_cards()
        if run.client is not None:
            try:
                await run.client.disconnect()  # interrupt alone leaves background workers running
            except Exception as exc:  # noqa: BLE001
                emit({"type": "detail", "text": f"disconnect: {exc}"})
    ok = not run.failed and not run.stop.is_set()
    emit({"type": "result", "ok": ok, "stopped": run.stop.is_set()})
    return 0 if ok else 1


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("folder")
    p.add_argument("command", choices=sorted({**COMMANDS, **CHECKS}))
    p.add_argument("--cli-path", required=True)
    p.add_argument("--args", default="")
    p.add_argument("--model")
    args = p.parse_args(argv)
    try:
        prompt_for(args.command, args.args)
    except ValueError as exc:
        p.error(str(exc))
    return args


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")  # Windows defaults to the ANSI code page
    sys.exit(asyncio.run(main(parse(sys.argv[1:]))))
