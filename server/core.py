"""The pure logic of the ohmyjob web server: no SDK, no web framework, so the default test run covers it.

app.py turns each SDK message into a plain dict (`{"class": <message class>, ...}`, content blocks
`{"type": <block class>, ...}`) and feeds it here. Fields kept per class:
  AssistantMessage: parent_tool_use_id, content (blocks TextBlock.text, ThinkingBlock, ToolUseBlock.name/input)
  ResultMessage: is_error, subtype, result, errors, total_cost_usd, num_turns
  every SystemMessage subclass (init, task_*, hook events): subtype, data (the SDK's raw dict)
"""

import hmac
import json
import re

QUIET_SECONDS = 8  # no message for this long, with no task pending and a result in: the model waits for the user
TERMINAL_TASK_STATUSES = frozenset({"completed", "failed", "stopped", "killed"})  # the SDK's own set
DETAIL_CHARS = 200
_READ_PREFIX = re.compile(r"^ *\d+(?:\t|\u2192)")  # "     1<tab>text" or "1<arrow>text"

# name -> (arguments hint or None, one line). Stage 3 (apply-jobs, continue-applying) waits for a later phase and
# setup stays in Claude Code; the *-run skills are internal.
COMMANDS = {
    "find-jobs": (
        "[verbose] [--dry-run] [--git-snapshot]",
        "Stage 1. Search the boards and add new jobs to the tracker.",
    ),
    "add-job": ("<address> [<address> ...]", "Stage 1, by hand. Add postings you found yourself."),
    "undo-find-jobs": (
        "[YYYY-MM-DD | 'YYYY-MM-DD HH:MM']",
        "Stage 1, undo. Remove the rows the latest find-jobs run added.",
    ),
    "prep-jobs": ("[job-id ...]", "Stage 2. Screen every new job, then tailor a resume for every match."),
    "reconcile": (None, "Stage 4. Bring the tracker in line with your folders and close the round."),
    "build-resumes": ("[file.yaml]", "Build a PDF next to every resume yaml in Default_Resume_Files/."),
    "build-job-resumes": ("<name, name, ...>", "Build the tailored resume of the named job folders again."),
    "master-resume": (None, "Draft the Resume section of Profile.md from your resume files."),
    "edit-template": ("<your request in words>", "Restyle the resume or CV template, or add a section."),
    "dream": (None, "Turn the traces of your runs into ATS notes."),
    "retro": (None, "Review the jobs stage 2 skipped and tune your Fit Preferences."),
    "usage": (None, "Show what each prep, apply and continue run cost."),
    "help": (None, "Print the commands, the settings table and the job status life cycle."),
}

NOT_INSTALLED = "The ohmyjob plugin is not installed in this folder. Run /ohmyjob:setup there in Claude Code first."


def prompt_for(command, args=""):
    if command not in COMMANDS:
        raise ValueError(f"unknown command: {command!r}")
    args = args or ""
    if "\n" in args or "\r" in args:
        raise ValueError("arguments must be one line")
    return f"/ohmyjob:{command} {args.strip()}".strip()


def reply_error(text):
    """Error text unless a reply may go to the model. A reply starting with "/" would run a slash command past
    COMMANDS and the plugin gate. Several lines are fine: apply-jobs asks numbered questions, one answer per line."""
    if not isinstance(text, str) or not text.strip():
        return "expected text"
    if text.lstrip().startswith("/"):
        return "a reply cannot start with /: start commands from the command list"
    return None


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
    """The skills treat a script output line starting with FATAL or "ohmyjob: " as an error: show each once."""
    seen, out = set(), []
    for text in texts:
        for line in text.splitlines():
            line = _READ_PREFIX.sub("", line).strip()[:300]  # a Read result numbers its lines; a posting can be long
            if line.startswith(("FATAL", "ohmyjob: ")) and line not in seen:
                seen.add(line)
                out.append({"type": "error", "text": line})
    return out


def to_events(msg):
    cls, data = msg.get("class"), msg.get("data") or {}
    if cls == "AssistantMessage":
        return _assistant_events(msg)
    if cls == "UserMessage":
        return _error_lines(msg.get("tool_results") or [])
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
    def __init__(self):
        self.pending = set()
        self.last = None
        self.results = 0  # ResultMessages since the last query
        self.cost = None

    def feed(self, msg, now):
        self.last = now
        cls, data = msg.get("class"), msg.get("data") or {}
        # a new turn (init) or the model speaking in the main session means it is working again: the result seen
        # before no longer says "done"
        if (cls == "SystemMessage" and msg.get("subtype") == "init") or (
            cls == "AssistantMessage" and msg.get("parent_tool_use_id") is None
        ):
            self.results = 0
        if cls == "TaskStartedMessage":
            self.pending.add(data.get("task_id"))
        elif cls == "TaskNotificationMessage" and data.get("status") in TERMINAL_TASK_STATUSES:
            self.pending.discard(data.get("task_id"))
        elif cls == "TaskUpdatedMessage" and (data.get("patch") or {}).get("status") in TERMINAL_TASK_STATUSES:
            self.pending.discard(data.get("task_id"))
        elif cls == "ResultMessage":
            self.results += 1
            if msg.get("total_cost_usd") is not None:
                self.cost = msg["total_cost_usd"]  # cumulative per session: the latest, never a sum

    def query_sent(self, now):
        self.results = 0
        self.last = now

    def status(self, now, cards_open=False):
        if cards_open:
            return "asking"
        if self.results and not self.pending and self.last is not None and now - self.last >= QUIET_SECONDS:
            return "waiting"
        return "running"


def decide_permission(tool_name, agent_id):
    if agent_id:
        return "deny"  # a worker cannot ask: a pending callback would hang it
    return "ask" if tool_name == "AskUserQuestion" else "approve"


def answers_input(input_data, answers):
    return {"questions": input_data["questions"], "answers": answers}


def check_request(method, path, host, port, content_type, cookie_token, query_token, token):
    """None when the request may proceed, else (status code, reason). `GET /?token=<t>` passes here; the caller
    then sets the cookie and redirects."""
    if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
        return 400, "bad Host header"
    bootstrap = method == "GET" and path == "/" and query_token is not None
    supplied = query_token if bootstrap else cookie_token
    if not supplied or not hmac.compare_digest(supplied.encode(), token.encode()):
        return 401, "missing or wrong token"
    if method == "POST" and (content_type or "").split(";")[0].strip().lower() != "application/json":
        return 415, "POST needs Content-Type: application/json"
    return None
