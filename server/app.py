"""Local web server for ohmyjob: runs the slash commands through the Claude Agent SDK and serves the one-page UI.

  uv run --group server python server/app.py <job-search-folder> [--port 8765]

The logic lives in core.py (no SDK, tested); this file is the wiring. One run at a time. Each run lives in one asyncio
task, so connect() and disconnect() happen in the same task (the SDK's task group needs that).
"""

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import secrets
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]

import tracker  # noqa: E402
import uvicorn  # noqa: E402
import workspace  # noqa: E402
from claude_agent_sdk import (  # noqa: E402
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from core import (  # noqa: E402
    COMMANDS,
    RunState,
    answers_input,
    check_request,
    decide_permission,
    init_ok,
    plugin_gate,
    prompt_for,
    reply_error,
    to_events,
)
from starlette.applications import Starlette  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402

COOKIE = "ohmyjob_token"
MODEL = "claude-haiku-5-5"  # the model the CLI line in docs/SETUP.md uses
WORKER_DENIED = "ohmyjob server: a worker cannot ask; this call is outside the allowlist."
USER_REFUSED = "The user refused this call in the ohmyjob UI."

TOKEN = secrets.token_urlsafe(32)  # a new one per launch
PORT = 8765
FOLDER = None  # the job-search folder: the SDK's cwd
WORKSPACE = None  # its ohmyjob/ workspace folder

events = []  # every event of the current run, replayed to a page that connects late
# ponytail: unbounded per run; cap it if long runs grow memory
subs = set()  # one queue per open event stream
status = "idle"
run = None


class Run:
    def __init__(self, command):
        self.command = command
        self.state = RunState()
        self.cards = {}  # card id -> (kind, future)
        self.client = None
        self.task = None  # asyncio holds tasks weakly: keep the run alive
        self.stop = asyncio.Event()
        self.finished = asyncio.Event()

    def resolve_cards_as_deny(self):
        for kind, fut in list(self.cards.values()):
            if not fut.done():
                fut.set_result(None)


def emit(event):
    if event.get("type") == "error" and event in events:  # the same line read twice is one banner
        return
    events.append(event)
    for q in subs:
        q.put_nowait(event)


def set_status(new):
    global status
    if new != status:
        status = new
        for q in subs:
            q.put_nowait({"type": "status", "status": new})


def refresh_status():
    if run is not None and not run.finished.is_set():
        set_status(run.state.status(time.monotonic(), bool(run.cards)))


def _block(b):
    """A content block, shallow: only the fields the server shows."""
    out = {"type": type(b).__name__}
    if isinstance(b, TextBlock):
        out["text"] = b.text
    elif isinstance(b, ToolUseBlock):
        out.update(name=b.name, input=b.input)
    return out


def _tool_result_texts(content):
    if isinstance(content, str):
        return []
    texts = []
    for b in content:
        if not isinstance(b, ToolResultBlock):
            continue
        if isinstance(b.content, str):
            texts.append(b.content)
        elif isinstance(b.content, list):
            texts += [c["text"] for c in b.content if isinstance(c, dict) and isinstance(c.get("text"), str)]
    return texts


def plain(m):
    """An SDK message as a plain dict, or None for kinds the server ignores."""
    if isinstance(m, AssistantMessage):
        blocks = [_block(b) for b in m.content]
        return {"class": "AssistantMessage", "parent_tool_use_id": m.parent_tool_use_id, "content": blocks}
    if isinstance(m, ResultMessage):
        keys = ("subtype", "is_error", "result", "errors", "total_cost_usd", "num_turns")
        return {"class": "ResultMessage", **{k: getattr(m, k) for k in keys}}
    if isinstance(m, SystemMessage):
        return {"class": type(m).__name__, "subtype": m.subtype, "data": m.data}
    if isinstance(m, UserMessage):
        out = {"class": "UserMessage", "parent_tool_use_id": m.parent_tool_use_id}
        if m.parent_tool_use_id is None:  # only the main session's tool result text is read (for error lines)
            out["tool_results"] = _tool_result_texts(m.content)
        return out
    return None


def new_client():
    return ClaudeSDKClient(options())


def options():
    return ClaudeAgentOptions(
        cwd=str(FOLDER),
        setting_sources=["project", "local"],
        strict_mcp_config=True,
        model=MODEL,
        include_hook_events=True,
        can_use_tool=can_use_tool,
    )


async def can_use_tool(tool_name, tool_input, context):
    decision = decide_permission(tool_name, context.agent_id)
    if decision == "deny":
        emit({"type": "detail", "text": f"denied for a worker: {tool_name}"})
        return PermissionResultDeny(message=WORKER_DENIED)
    cid = uuid.uuid4().hex
    fut = asyncio.get_running_loop().create_future()
    run.cards[cid] = (decision, fut)
    if decision == "ask":
        emit({"type": "ask", "id": cid, "questions": tool_input["questions"]})
    else:
        emit({"type": "approve", "id": cid, "tool": tool_name, "input": tool_input})
    refresh_status()
    try:
        result = await fut
    finally:
        del run.cards[cid]
        emit({"type": "card_resolved", "id": cid})
        refresh_status()
    if result is None or result is False:
        return PermissionResultDeny(message=USER_REFUSED)
    if decision == "ask":
        return PermissionResultAllow(updated_input=answers_input(tool_input, result))
    return PermissionResultAllow()


async def read(client):
    async for m in client.receive_messages():
        d = plain(m)
        if d is None:
            continue
        if d["class"] == "SystemMessage" and d["subtype"] == "init":
            err = init_ok(d["data"])
            if err:
                emit({"type": "error", "text": err})
                return
        run.state.feed(d, time.monotonic())
        for ev in to_events(d):
            emit(ev)
    emit({"type": "error", "text": "The session ended."})


async def ticker():
    while True:
        await asyncio.sleep(1)
        refresh_status()


async def session(command, args):
    client = None
    tasks = [asyncio.create_task(ticker())]
    try:
        for attempt in (1, 2):
            # ponytail: a first start once listed no ohmyjob commands, then passed on the same server; the root cause
            # is unknown (a plugin load race in the CLI?), so one fresh client retries before the run is refused
            client = new_client()
            await client.connect()
            err = plugin_gate(await client.get_server_info(), command)
            if err is None or run.stop.is_set():
                break
            if attempt == 1:
                await client.disconnect()
        if run.stop.is_set():  # Stop or shutdown during connect or the gate: end without a query
            return
        if err:
            emit({"type": "error", "text": err})
            return
        run.client = client
        prompt = prompt_for(command, args)
        emit({"type": "you", "text": prompt})
        reader = asyncio.create_task(read(client))
        stopped = asyncio.create_task(run.stop.wait())
        tasks += [reader, stopped]
        run.state.query_sent(time.monotonic())
        await client.query(prompt)
        await asyncio.wait({reader, stopped}, return_when=asyncio.FIRST_COMPLETED)
        if reader.done() and not reader.cancelled() and reader.exception():
            raise reader.exception()
    except Exception as exc:  # noqa: BLE001  a failed run must reach the page, not die in the task
        emit({"type": "error", "text": f"{type(exc).__name__}: {exc}"})
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        run.resolve_cards_as_deny()
        if client is not None:
            try:
                await client.disconnect()  # interrupt alone leaves background workers running
            except Exception as exc:  # noqa: BLE001
                emit({"type": "detail", "text": f"disconnect: {exc}"})
        run.finished.set()
        set_status("done")


async def close_run():
    run.resolve_cards_as_deny()
    run.stop.set()
    await run.finished.wait()


def active():
    return run is not None and not run.finished.is_set()


async def body(request):
    try:
        data = await request.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def bad(code, text):
    return JSONResponse({"error": text}, status_code=code)


def begin_run(command):
    """A new run starts a fresh event list, so a replay holds only the current run (or the last finished one)."""
    global events, run
    events = []
    for q in subs:
        q.put_nowait({"type": "reset"})
    run = Run(command)
    set_status("running")


async def start_run(request):
    data = await body(request)
    if data is None or not isinstance(data.get("args", ""), str):
        return bad(400, "expected a JSON object with command and args")
    try:
        prompt_for(data.get("command"), data.get("args", ""))
    except ValueError as exc:
        return bad(400, str(exc))
    if active():
        return bad(409, "a run is active")
    begin_run(data["command"])
    run.task = asyncio.create_task(session(data["command"], data.get("args", "")))
    return JSONResponse({"ok": True}, status_code=202)


async def reply(request):
    data = await body(request)
    text = (data or {}).get("text")
    err = reply_error(text)
    if err:
        return bad(400, err)
    refresh_status()
    if not active() or status != "waiting":
        return bad(409, "the model is not waiting for you")
    before = (run.state.results, run.state.last)
    run.state.query_sent(time.monotonic())  # before the await: a second reply must see "running"
    refresh_status()
    try:
        await run.client.query(text)
    except Exception as exc:  # noqa: BLE001
        run.state.results, run.state.last = before
        emit({"type": "error", "text": f"{type(exc).__name__}: {exc}"})
        refresh_status()
        return bad(409, "the reply could not be sent")
    emit({"type": "you", "text": text})
    return JSONResponse({"ok": True})


async def answer(request):
    data = await body(request)
    card = run.cards.get((data or {}).get("id")) if active() else None
    if card is None:
        return bad(404, "no such open card")
    kind, fut = card
    if fut.done():
        return bad(409, "the card was already answered")
    if kind == "ask":
        answers = data.get("answers")
        if answers is not None and not (
            isinstance(answers, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in answers.items())
        ):
            return bad(400, "answers must map question text to a string")
        fut.set_result(answers)  # None (no answers) means refuse
    else:
        fut.set_result(data.get("allow") is True)
    return JSONResponse({"ok": True})


async def stop(request):
    if not active():
        return bad(409, "no run")
    await close_run()
    return JSONResponse({"ok": True})


async def finish(request):
    refresh_status()
    if not active() or status != "waiting":
        return bad(409, "the model is not waiting for you")
    await close_run()
    return JSONResponse({"ok": True})


def subscribe():
    """A queue holding the replay (the current run's events and the status), then every live event."""
    q = asyncio.Queue()
    for e in events:
        q.put_nowait(e)
    q.put_nowait({"type": "status", "status": status})
    subs.add(q)
    return q


async def sse(request):
    q = subscribe()

    async def stream():
        try:
            while True:
                try:
                    e = await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(e)}\n\n"
        finally:
            subs.discard(q)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


async def state(request):
    cost = run.state.cost if run else None
    return JSONResponse(
        {
            "workspace": str(WORKSPACE),
            "status": status,
            "active": active(),
            "command": run and run.command,
            "cost": cost,
        }
    )


async def commands(request):
    return JSONResponse([{"name": n, "args": a, "description": d} for n, (a, d) in COMMANDS.items()])


def read_tracker():
    t = tracker.Tracker(WORKSPACE / "Job_Tracker.xlsx")  # read only: never saved, never locked
    return [
        {h: r[h] if isinstance(r[h], (int, float, type(None))) else str(r[h]) for h in tracker.HEADERS}
        for r in t.rows()
    ]


async def jobs(request):
    try:
        return JSONResponse({"headers": tracker.HEADERS, "rows": await asyncio.to_thread(read_tracker)})
    except tracker.TrackerError as exc:
        return JSONResponse({"headers": tracker.HEADERS, "rows": [], "error": str(exc)})


def static(name):
    async def handler(request):
        return FileResponse(HERE / name, headers={"Cache-Control": "no-cache"})  # never stale JS against a new server

    return handler


class Guard(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        query_token = request.query_params.get("token")
        denied = check_request(
            request.method,
            request.url.path,
            request.headers.get("host"),
            PORT,
            request.headers.get("content-type"),
            request.cookies.get(COOKIE),
            query_token,
            TOKEN,
        )
        if denied:
            resp = Response(denied[1], status_code=denied[0])
        elif request.method == "GET" and request.url.path == "/" and query_token is not None:
            resp = RedirectResponse("/", status_code=303)
            resp.set_cookie(COOKIE, TOKEN, httponly=True, samesite="strict", path="/")
        else:
            resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = "default-src 'self'"
        return resp


@asynccontextmanager
async def lifespan(_app):
    yield
    if active():  # stopping the server must not leave a CLI with background workers
        try:
            await asyncio.wait_for(close_run(), 15)
        except asyncio.TimeoutError:
            pass


app = Starlette(
    lifespan=lifespan,
    routes=[
        Route("/", static("index.html")),
        Route("/app.js", static("app.js")),
        Route("/style.css", static("style.css")),
        Route("/api/runs", start_run, methods=["POST"]),
        Route("/api/reply", reply, methods=["POST"]),
        Route("/api/answer", answer, methods=["POST"]),
        Route("/api/stop", stop, methods=["POST"]),
        Route("/api/finish", finish, methods=["POST"]),
        Route("/api/events", sse),
        Route("/api/state", state),
        Route("/api/commands", commands),
        Route("/api/jobs", jobs),
    ],
    middleware=[Middleware(Guard)],
)


def main():
    global FOLDER, WORKSPACE, PORT
    ap = argparse.ArgumentParser(description="ohmyjob web UI server")
    ap.add_argument("folder", help="the job-search folder (holds ohmyjob/ohmyjob.json)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default="127.0.0.1", help="the address to listen on (the Docker image uses 0.0.0.0)")
    args = ap.parse_args()
    FOLDER = Path(args.folder).expanduser().resolve()
    WORKSPACE = workspace.find_workspace(FOLDER)
    if WORKSPACE is None or FOLDER not in (WORKSPACE, WORKSPACE.parent):
        sys.exit(
            f"{FOLDER} is not a job-search folder (no ohmyjob/ohmyjob.json). Run /ohmyjob:setup there in Claude Code."
        )
    PORT = args.port
    print(f"ohmyjob UI: http://127.0.0.1:{PORT}/?token={TOKEN}", flush=True)
    uvicorn.run(app, host=args.host, port=PORT, access_log=False, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
