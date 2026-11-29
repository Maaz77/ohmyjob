"""Shared code for the application-assistant scripts and hooks.

Layout (the paths come from workspace.py, in the workspace folder):
  .ohmyjob/run/apply/CURRENT                            id of the active run
  .ohmyjob/run/apply/<run_id>/state.json                queue, jobs, tab registry
  .ohmyjob/run/apply/<run_id>/jobs/<folder>/brief.md    brief for the worker
  .ohmyjob/run/apply/<run_id>/jobs/<folder>/result.json captured worker result
  .ohmyjob/run/apply/<run_id>/snap/...                  last tool outputs per tab
  .ohmyjob/run/apply/<run_id>/guard.log                 every guard decision that denied or bound
  <plugin>/ats/*.md and <workspace>/ats/*.md            ATS notes that a worker may read (the workspace note wins by file name)

A run folder is deleted at the end of a run ('end') and before a new run ('start'); only folders that are ours
(a run id made by 'start') are removed. Set OHMYJOB_WORKSPACE to run the scripts against another workspace (tests).
"""
from __future__ import annotations

import collections
import contextlib
import datetime as _dt
import fcntl
import fnmatch
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import urlsplit

import lexicon as X
import workspace as W
from job_key import LINKEDIN_ID_RE, is_linkedin_url, job_key  # noqa: F401  (job_key is re-exported for pj.py)

ROOT = W.ROOT
RUN_BASE = W.RUN_APPLY
ATS_DIR = W.ATS_DIR
USER_ATS_DIR = W.USER_ATS_DIR
APPLICATIONS = W.APPLICATIONS
PENDING_REVIEW = W.PENDING_REVIEW
NEEDS_ATTENTION = W.NEEDS_ATTENTION
PROFILE = W.PROFILE
TRACKER = W.TRACKER

FOLDER_ID_RE = re.compile(r"^(\d+)_")

WORKER = W.APPLICATION_WORKER  # agent_type of the hook input: ohmyjob:application-worker
MASTER = W.APPLICATION_MASTER

MAX_CAPTURE_BLOCKS = 2  # times the result hooks send a worker back to fix its report

# Worker queue ('next' in aa.py and pj.py): workers running at the same time. L.SLOTS is W.slots():
# below Claude Code's subagent cap by one (the master is a subagent too). It is read when it is used (module
# __getattr__), never at import, so importing this module needs no valid ohmyjob.json.
def __getattr__(name: str) -> Any:
    if name == "SLOTS":
        return W.slots()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


LOST_SECONDS = 60       # a printed worker whose Agent call did not come by then is printed again
NEXT_SECONDS = 90       # 'next' returns by then even with no free slot: under the 120 s default Bash timeout
WORKER_SECONDS = 17 * 60  # prep workers only: a prep worker's time limit, from the master's Agent call
STALE_SECONDS = 20 * 60   # prep workers only: 'next' gives up on a prep worker's report (time limit + 3 min to report)

# Sign-in lease: one Google sign-in at a time per host. Two workers that sign in to the same host at once lose each
# other's session (the site keeps one cookie per host), so the second one waits and then reloads its page.
LEASE_SECONDS = 90          # a pending sign-in that is not finished by then is taken over by the next worker
SIGNIN_WAIT_SECONDS = 15    # how long the waiting worker waits before it loads its page again

# --------------------------------------------------------------------------- the progress watchdog (application workers)
# An application worker has no wall-clock limit. It is stopped by a lack of progress instead: a new page, the first
# fill of a field, the first click on a choice control, an upload and a Google sign-in step are progress. The values
# come from Worker_Limits.json in the workspace; a missing file, key or bad value falls back to these defaults.
LIMITS_PATH = W.ROOT / "Worker_Limits.json"
_LIMITS_DEFAULTS = {
    "stall_nudge_calls": 15,   # calls without progress before a nudge is added to the tool result
    "stall_stop_calls": 25,    # calls without progress before the worker is stopped
    "repeat_deny_stop": 5,     # equal denials in a row (sign-in lease waits excluded) before the worker is stopped
    "call_budget": 150,        # Chrome and Read calls in one worker
    "idle_minutes": 6,         # a worker with no call for this long loses its slot
}
LIMITS_FILE = "Worker_Limits.json"


def _agent_max_turns() -> int:
    """`maxTurns` of agents/application-worker.md, else 120: the call budget must stay under it."""
    try:
        text = (W.PLUGIN_ROOT / "agents" / "application-worker.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return 120
    for line in text.splitlines()[:30]:
        match = re.match(r"maxTurns:\s*(\d+)\s*$", line.strip())
        if match:
            return int(match.group(1))
    return 120


def worker_limits() -> dict:
    """Worker_Limits.json read on every call: every key, with the default for a missing or unusable value.

    `_warnings` names the keys that fell back, so `preflight` can print one WARN line.
    """
    damaged = False
    try:
        raw = read_json(LIMITS_PATH, {})
    except DataError:
        raw, damaged = {}, True  # a damaged file: every key falls back, and preflight says so
    if not isinstance(raw, dict):
        raw, damaged = {}, True
    out: dict[str, Any] = {}
    warnings: list[str] = list(_LIMITS_DEFAULTS) if damaged else []
    for key, default in _LIMITS_DEFAULTS.items():
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            out[key] = value
        else:
            out[key] = default
            if key in raw:
                warnings.append(key)
    if out["stall_nudge_calls"] >= out["stall_stop_calls"]:
        # the nudge must come before the stop; fix the nudge, then the stop if it is still not after it
        if "stall_nudge_calls" not in warnings:
            warnings.append("stall_nudge_calls")
        out["stall_nudge_calls"] = _LIMITS_DEFAULTS["stall_nudge_calls"]
        if out["stall_nudge_calls"] >= out["stall_stop_calls"]:
            if "stall_stop_calls" not in warnings:
                warnings.append("stall_stop_calls")
            out["stall_stop_calls"] = _LIMITS_DEFAULTS["stall_stop_calls"]
    if out["call_budget"] > _agent_max_turns() - 10:
        if "call_budget" not in warnings:
            warnings.append("call_budget")
        out["call_budget"] = min(_LIMITS_DEFAULTS["call_budget"], _agent_max_turns() - 10)
    out["_warnings"] = warnings
    return out


def page_fingerprint(snapshot_text: str, url: str) -> str:
    """sha1 of the host and path, the names of its fields, and the names of its headings: a page the worker has not
    seen yet. Two reads of the same form give the same fingerprint, so a re-read is not progress."""
    parts = urlsplit(url or "")
    host_path = (parts.hostname or "") + (parts.path or "")
    refs = parse_refs(snapshot_text)
    fields = sorted({item["name"] for item in refs.values()
                     if item.get("role") in (TYPE_ROLES | TICK_ROLES) and item.get("name")})
    headings = sorted({item["name"] for item in refs.values() if item.get("role") == "heading" and item.get("name")})
    blob = host_path + "\0" + "\0".join(fields) + "\0" + "\0".join(headings)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def init_watchdog() -> dict:
    return {"stall": 0, "nudged": False, "progress": 0, "max_stall": 0, "calls": 0,
            "fingerprints": [], "fills": [], "choices": [],
            "deny_reason": "", "deny_count": 0, "pending_nudge": False}


def reset_worker_slot(job: dict) -> None:
    """A job that goes to a NEW worker: clear everything the last worker left, so the new one starts clean.

    Without this the second worker of a retried job is counted as ended (and `next` prints `done` too early), keeps
    the old stall count, and inherits the old stop.
    """
    for key in ("ended_at", "stopped_by", "last_call_at", "watchdog"):
        job.pop(key, None)


# --------------------------------------------------------------------------- time


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def today() -> str:
    return _dt.date.today().isoformat()


# --------------------------------------------------------------------------- files


class JobError(Exception):
    """A job that cannot be recorded. The other jobs are recorded; this one is listed."""


class DataError(W.WorkspaceError):
    """A file that the user can edit is damaged. A CLI command prints it as one FATAL line (main catches
    WorkspaceError); a caller that has a fallback (worker_limits) catches it itself."""


def read_json(path: Path, default: Any) -> Any:
    """The parsed file, or `default` when it does not exist. A damaged file raises DataError that names it."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        raise DataError(f"{path} is damaged ({exc}); fix the file or delete it, then run the command again") from exc


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    # errors="replace": a lone surrogate in scraped page text must not make the write (and every later one) fail
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", errors="replace")
    os.replace(tmp, path)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", errors="replace")  # surrogate-safe, see write_json
    os.replace(tmp, path)


# --------------------------------------------------------------------------- run state


def current_run_dir() -> Optional[Path]:
    marker = RUN_BASE / "CURRENT"
    if not marker.exists():
        return None
    run_id = marker.read_text(encoding="utf-8").strip()
    if not run_id:
        return None
    run_dir = RUN_BASE / run_id
    return run_dir if (run_dir / "state.json").exists() else None


@contextlib.contextmanager
def locked(run_dir: Path) -> Iterator[None]:
    run_dir.mkdir(parents=True, exist_ok=True)
    with open(run_dir / ".lock", "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def load_state(run_dir: Path) -> dict:
    return read_json(run_dir / "state.json", {})


def save_state(run_dir: Path, state: dict) -> None:
    write_json(run_dir / "state.json", state)


def log(run_dir: Optional[Path], event: str, **fields: Any) -> None:
    if run_dir is None:
        return
    entry = {"t": now_iso(), "event": event, **fields}
    # errors="replace": a lone surrogate from a tool input must not crash a denial (see write_json)
    with open(run_dir / "guard.log", "a", encoding="utf-8", errors="replace") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def job_dir(run_dir: Path, folder: str) -> Path:
    return run_dir / "jobs" / folder


def snap_dir(run_dir: Path) -> Path:
    return run_dir / "snap"


def tab_key(tab: Any) -> str:
    return str(int(tab))


def job_tab_owner(state: dict, tab: Any) -> Optional[str]:
    """Folder that owns this tab, or None."""
    try:
        entry = state.get("tabs", {}).get(tab_key(tab))
    except (TypeError, ValueError):
        return None
    if entry and entry.get("role") == "job":
        return entry.get("folder")
    return None


# --------------------------------------------------------------------------- refs of every Chrome caller
# A click by a caller that is not an ohmyjob agent is checked against the refs of the page it read. Those reads are
# kept per tab here, outside any run (there may be no run), apart from the worker snapshots of a run.

CHROME_STORE = W.STATE_DIR / "run" / "chrome"


def foreign_refs_path(tab: Any) -> Path:
    return CHROME_STORE / f"tab_{tab_key(tab)}.refs.json"


def save_foreign_refs(tab: Any, refs: dict, partial: bool) -> None:
    """Keep the refs of a read by any caller. A full read replaces the tab's refs; a part read (ref_id, find) adds."""
    path = foreign_refs_path(tab)
    if partial:
        refs = {**read_json(path, {}), **refs}
    write_json(path, refs)


def foreign_state_path(tab: Any) -> Path:
    return CHROME_STORE / f"tab_{tab_key(tab)}.state.json"


def foreign_state(tab: Any) -> dict:
    """What the guard keeps for a tab between the calls of callers that are not ohmyjob agents: "used" (a pressable click
    was made since the last full read of the tab) and "focus" (a text field was clicked and nothing moved the focus)."""
    try:
        state = read_json(foreign_state_path(tab), {})
    except (json.JSONDecodeError, OSError):
        return {}
    return state if isinstance(state, dict) else {}


def set_foreign_state(tab: Any, state: dict) -> None:
    write_json(foreign_state_path(tab), state)


def click_is_pressable(items: list) -> bool:
    """A click that can press a control (button, link, tab, menu item...) rather than only tick a box or focus a field."""
    return any(i.get("role") not in CHOICE_ROLES and i.get("role") not in TYPE_ROLES for i in items)


def clear_foreign_refs(tab: Any) -> None:
    """The page may have changed (a click, a key, a typed text, a navigation): the next click needs a new read."""
    foreign_refs_path(tab).unlink(missing_ok=True)


def known_refs(run_dir: Optional[Path], tab: Any) -> dict:
    """All refs of the tab's snapshots (caller-read and, in a run, the worker's) as one dict: for page-shape checks."""
    merged: dict = {}
    try:
        for path in ([foreign_refs_path(tab)] + ([refs_path(run_dir, tab)] if run_dir is not None else [])):
            refs = read_json(path, {})
            if isinstance(refs, dict):
                merged.update({k: v for k, v in refs.items() if isinstance(v, dict)})
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return merged


def known_items(run_dir: Optional[Path], tab: Any, ref: str) -> list[dict]:
    """Every entry for `ref` in the tab's snapshots: the caller-read refs and, in a run, the worker snapshot."""
    items = []
    try:
        sources = [read_json(foreign_refs_path(tab), {})]
        if run_dir is not None:
            sources.append(read_json(refs_path(run_dir, tab), {}))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    for refs in sources:
        if isinstance(refs, dict) and isinstance(refs.get(ref), dict):
            items.append(refs[ref])
    return items


# --------------------------------------------------------------------------- page reads


# The guard asks read_page for the whole page (FULL_READ); the snapshot hook keeps that full copy for the
# refs, and gives the worker a compact copy: long links shortened, long option lists cut, then a size cap.
# Before this, a plain cap cut LinkedIn's resume step (25 saved resumes with 800-character links) before
# its file input, and long company pages before their lower fields .
# 90,000 characters: the largest page seen had about 75,000. Pages full of links can count 2 characters
# per token, so .claude/settings.json raises Claude Code's limit for one MCP result (MAX_MCP_OUTPUT_TOKENS, 25,000
# by default) to 60,000: the hook gets the page itself, not an error.
FULL_READ = 90000
COMPACT_CAP = {"interactive": 25000, "all": 40000}
MAX_OPTIONS = 12
MAX_HREF = 100
HREF_RE = re.compile(r'href="([^"]*)"')
OPTION_LINE_RE = re.compile(r"^(\s*)option\b")
REF_IN_LINE_RE = re.compile(r"\[(ref_\d+)\]")


def _short_href(match: re.Match) -> str:
    url = match.group(1)
    if len(url) <= MAX_HREF or "/safety/go" in url:  # the "Apply on company website" link: the worker navigates to it
        return match.group(0)
    base, _sep, _query = url.partition("?")
    base = base.split("#")[0]
    if len(base) > MAX_HREF:
        base = base[:MAX_HREF] + "…"
    return f'href="{base}?…"' if _sep else f'href="{base}"'


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def compact_page(text: str, mode: str, cut_options: bool = True) -> str:
    """The worker's copy of a read_page result (see FULL_READ). Refs stay as they are.
    cut_options False: a read of one element (ref_id): full option lists and full links, only the size cap."""
    head, sep, tail = text.partition("\nTab Context:")
    lines = (HREF_RE.sub(_short_href, head) if cut_options else head).split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        match = OPTION_LINE_RE.match(lines[i])
        if not match:
            out.append(lines[i])
            i += 1
            continue
        level = len(match.group(1))
        block_end = i
        options = []
        while block_end < len(lines) and _indent(lines[block_end]) >= level and lines[block_end].strip():
            if _indent(lines[block_end]) == level:
                if not OPTION_LINE_RE.match(lines[block_end]):
                    break
                options.append(lines[block_end])
            block_end += 1
        if not cut_options or len(options) <= MAX_OPTIONS:
            out.extend(lines[i:block_end])
        else:
            kept = options[:MAX_OPTIONS] + [o for o in options[MAX_OPTIONS:] if "(selected)" in o]
            parent = next((REF_IN_LINE_RE.search(l).group(1) for l in reversed(out)
                           if _indent(l) < level and REF_IN_LINE_RE.search(l)), None)
            where = f"read_page with ref_id={parent}" if parent else "read_page with the ref_id of the field"
            out.extend(kept)
            out.append(f"{' ' * level}… {len(options) - len(kept)} more options: fill the field with form_input "
                       f"and the option text, or {where} to list them all")
        i = block_end
    body = "\n".join(out)
    cap = COMPACT_CAP.get(mode, COMPACT_CAP["interactive"])
    if len(body) > cap:
        cut = body.rfind("\n", 0, cap)
        cut = cut if cut > 0 else cap
        below = [l for l in body[cut:].split("\n") if l.strip() and REF_IN_LINE_RE.search(l)]
        top = min((_indent(l) for l in below), default=0)
        outline = [l.strip() for l in below if _indent(l) == top]
        more = f"\n... and {len(outline) - 60} more" if len(outline) > 60 else ""
        body = (body[:cut] + f"\n[AA: the page is cut here, at {cut} of {len(body)} characters. Below the cut are the "
                "elements listed here: use their refs directly, or read one of them with read_page and its ref_id"
                + (":\n" + "\n".join(outline[:60]) + more if outline else ".") + "]")
    return body + sep + tail


def replace_tool_text(tool_response: Any, text: str) -> Any:
    """The same tool response with its text replaced (images and other blocks kept), for the PostToolUse updatedToolOutput."""
    if isinstance(tool_response, str):
        return text
    if isinstance(tool_response, list):
        out, done = [], False
        for item in tool_response:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                if not done:
                    out.append({**item, "text": text})
                    done = True
                continue  # tool_text joined every text block: the new text holds them all
            out.append(item)
        return out if done else [{"type": "text", "text": text}, *out]
    if isinstance(tool_response, dict):
        for key in ("content", "result", "output"):
            if key in tool_response:
                return {**tool_response, key: replace_tool_text(tool_response[key], text)}
        if isinstance(tool_response.get("text"), str):
            return {**tool_response, "text": text}
    return [{"type": "text", "text": text}]


def linkedin_target(url: str) -> str:
    """The company address inside a LinkedIn "Apply on company website" link (linkedin.com/safety/go/?url=...).
    That redirect page itself often failed to load in worker runs; the company pages loaded. Any other address is returned as it is."""
    from urllib.parse import parse_qs, urlsplit

    parts = urlsplit(url)
    if (parts.hostname or "").endswith("linkedin.com") and parts.path.startswith("/safety/go"):
        target = (parse_qs(parts.query).get("url") or [""])[0].strip()
        if re.match(r"^https?://", target, re.I):
            return target
    return url


def greenhouse_form_url(url: str) -> Optional[str]:
    """A careers page that embeds a Greenhouse form shows it in a frame that read_page cannot see into. The form
    itself, with the job description, opens at boards.greenhouse.io/embed/job_app?token=N.

    The posting id is in ?gh_jid=N, or, on a page that carries Greenhouse's own ?gh_src=... marker, it is the last
    part of the path: https://stripe.com/careers/apply/software-engineer-payments-and-risk/6717520?gh_src=73vnei."""
    from urllib.parse import urlsplit

    target = linkedin_target(url)
    parts = urlsplit(target)
    if (parts.hostname or "").endswith("greenhouse.io"):
        return None
    match = re.search(r"[?&]gh_jid=(\d+)", target)
    if not match and re.search(r"[?&]gh_src=", target):
        match = re.search(r"/(\d+)/*$", parts.path)
    if not match:
        return None
    return f"https://boards.greenhouse.io/embed/job_app?token={match.group(1)}"


# --------------------------------------------------------------------------- token usage


USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def agent_usage(transcript: Optional[str], master_id: Optional[str]) -> list[dict]:
    """One record per agent of this run: {agent_id, agent_type, description, transcript, model, usage}.

    Read from the transcripts Claude Code writes (<session>/subagents/agent-<id>.jsonl, with the agent type and the
    parent in agent-<id>.meta.json). One API response is written as several lines: the largest usage of each counts.
    """
    records: list[dict] = []
    if not transcript or not master_id:
        return records
    path = Path(transcript)
    folder = path.parent if path.parent.name == "subagents" else path.with_suffix("") / "subagents"
    for f in sorted(folder.glob("agent-*.jsonl")):
        meta = read_json(f.with_name(f.stem + ".meta.json"), {})
        if f.stem != f"agent-{master_id}" and meta.get("parentAgentId") != master_id:
            continue
        calls: dict = {}
        started = ""  # timestamp of the first line: the agent ids are random, so they say nothing about the order
        for line in f.open(encoding="utf-8"):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            started = started or str(d.get("timestamp") or "")
            m = d.get("message")
            if d.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage"):
                continue
            mid = m.get("id") or d.get("requestId")
            old = calls.get(mid, (None, {}))[1]
            calls[mid] = (m.get("model"), {k: max(old.get(k, 0), m["usage"].get(k) or 0) for k in USAGE_KEYS})
        usage: collections.Counter = collections.Counter()
        model = "?"
        for m_name, u in calls.values():
            model = m_name or model
            usage["calls"] += 1
            usage.update(u)
        records.append({"agent_id": f.stem.replace("agent-", ""), "agent_type": meta.get("agentType") or "?",
                        "description": meta.get("description") or "", "transcript": str(f),
                        "model": model, "usage": usage, "started": started})
    return records


def folder_from_prompt(text: str) -> Optional[str]:
    """The job folder in a worker's first message (`folder=<name> tab=<id> brief=<path>`)."""
    match = re.search(r"(?:^|\s)folder=(\S+)", text or "")
    return match.group(1) if match else None


def worker_prompt_texts(agent_id: Optional[str], transcript_path: str):
    """The text of every user message of a worker: its own transcript first, then the session's."""
    session = Path(transcript_path)
    paths = [session]
    if agent_id:
        paths.insert(0, session.with_suffix("") / "subagents" / f"agent-{agent_id}.jsonl")
    for path in paths:
        try:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict) or event.get("type") not in ("user", "human"):
                        continue
                    message = event.get("message")
                    content = message.get("content") if isinstance(message, dict) else message
                    if isinstance(content, str):
                        yield content
                    else:
                        for part in content or []:
                            if isinstance(part, str):
                                yield part
                            elif isinstance(part, dict):
                                yield part.get("text") or ""
        except (OSError, UnicodeError, TypeError):
            continue


def worker_folder_from_transcript(agent_id: str, transcript_path: str, known_folders: set) -> Optional[str]:
    """The job folder of a worker whose tab is gone from the state (its first message names it)."""
    for text in worker_prompt_texts(agent_id, transcript_path):
        folder = folder_from_prompt(text)
        if folder and folder in known_folders:
            return folder
    return None


# USD per million tokens, same order as USAGE_KEYS: input, cache write (5-minute), cache read, output.
# Source: https://platform.claude.com/docs/en/about-claude/pricing (read 2026-11-14). One row per family, the newest
# version listed there: haiku 5.5, sonnet 5.5, opus 5.5, fable 5.2. Older versions of a family cost more, so they are under-reported.
# ponytail: cache writes are all priced at the 5-minute rate (agent_usage has one total); 1-hour writes (1.6x to 2x) are
# under-priced. Upgrade: read cache_creation.ephemeral_1h_input_tokens in agent_usage and price it separately.
# ponytail: Haiku 5.5 is priced for prompts up to 100,000 tokens; longer prompts cost 5x and are under-priced.
PRICES = {
    "haiku": (0.10, 0.125, 0.01, 0.50),
    "sonnet": (2.00, 2.50, 0.10, 10.00),
    "opus": (4.00, 5.00, 0.20, 20.00),
    "fable": (8.00, 10.00, 0.20, 40.00),
}


def usage_cost(usage: dict, model: str) -> Optional[float]:
    """API-equivalent dollars of one usage row; None for a model that is in no price family."""
    for family, prices in PRICES.items():
        if family in (model or "").lower():
            return sum((usage.get(k) or 0) * p / 1_000_000 for k, p in zip(USAGE_KEYS, prices))
    return None


# agent type -> (line label, unit noun, name of one unit in "per ..."). The Haiku judge counts as application work.
WORK = {"ohmyjob:screen-worker": ("screening", "job", "job"),
        "ohmyjob:resume-worker": ("resumes", "resume", "resume"),
        "ohmyjob:application-worker": ("applications", "job", "application")}


def money(x: float) -> str:
    return f"${x:.3f}" if x < 0.01 else f"${x:.2f}"


def run_costs(transcript: Optional[str], master_id: Optional[str], counts: Optional[dict] = None,
              extra: Optional[dict] = None) -> dict:
    """Cost of one run in API-equivalent dollars, read from the transcripts Claude Code writes
    (<session>/subagents/agent-<id>.jsonl). counts: {agent type: units of work}, else the number of agents of that type.
    extra: {(label, model): Counter} for calls outside the session (the Haiku judge's 'claude -p').
    Returns {by_kind: {agent type or 'overhead': dollars}, units, unknown: [models], total, error, who}; format_report
    prints it and the usage log stores it, so the two cannot differ."""
    rows: dict = {}
    agents: collections.Counter = collections.Counter()
    folder = None
    if transcript and master_id:
        path = Path(transcript)
        folder = path.parent if path.parent.name == "subagents" else path.with_suffix("") / "subagents"
    for rec in agent_usage(transcript, master_id):
        agents[rec["agent_type"]] += 1
        rows.setdefault((rec["agent_type"], rec["model"] or "?"), collections.Counter()).update(rec["usage"])
    for (kind, model), counter in (extra or {}).items():
        kind = "ohmyjob:application-worker" if kind == "Haiku check" else kind
        rows.setdefault((kind, model), collections.Counter()).update(counter)
    if not rows:
        where = f"no transcripts found in {folder}" if folder else "no transcript path was seen by the hook"
        return {"by_kind": {}, "units": {}, "unknown": [], "total": 0.0, "who": "master",
                "error": f"Token usage: unknown ({where})"}

    cost: collections.Counter = collections.Counter()
    unknown: set = set()
    for (kind, model), c in rows.items():
        value = usage_cost(c, model)
        if value is None:
            unknown.add(model)
        cost[kind if kind in WORK else "overhead"] += value or 0
    units = {}
    for kind in WORK:
        n = (counts or {}).get(kind)
        n = agents[kind] if n is None else n
        if n > 0 and (agents[kind] or kind in cost):
            units[kind] = n
    who = "master" if all(k.endswith("-master") for k, _m in rows if k not in WORK) else "master and other agents"
    return {"by_kind": dict(cost), "units": units, "unknown": sorted(unknown), "total": sum(cost.values()),
            "error": None, "who": who}


def kind_lines(costs: dict) -> list[str]:
    """The per-kind lines of the cost report, and the overhead line, from run_costs."""
    cost = costs["by_kind"]
    lines = []
    for kind, n in costs["units"].items():
        if kind not in WORK:  # a line of an older log can name a kind that no longer exists
            continue
        label, noun, per = WORK[kind]
        plural = noun + ("" if n == 1 else "s")
        value = cost.get(kind, 0)
        lines.append(f"{label:13} {n:>3} {plural:10} {money(value):>7}   {money(value / n)} per {per}")
    if "overhead" in cost:
        lines.append(f"{'overhead':13} {costs.get('who', ''):14} {money(cost['overhead']):>7}")
    return lines


def format_report(costs: dict) -> str:
    """The text of the cost report, from run_costs."""
    if costs["error"]:
        return costs["error"]
    head = (f"Run cost ≈ {money(costs['total'])} (API-equivalent, not billed on a subscription; "
            "the master's last turn and the main session not included)")
    return "\n".join([head, *kind_lines(costs)]
                     + ([f"cost unknown for model {', '.join(costs['unknown'])}"] if costs["unknown"] else []))


def run_report(transcript: Optional[str], master_id: Optional[str], counts: Optional[dict] = None,
               extra: Optional[dict] = None) -> str:
    """The cost report of one run as text (see run_costs)."""
    return format_report(run_costs(transcript, master_id, counts, extra))


# The master's text passes through 2 models, and either can drop the report. 'end' saves it here; the Stop hook always
# shows it in the main session (hooks.py report) and then deletes the file.
REPORT_FILE = W.REPORT_FILE


def save_report(table: str) -> None:
    write_text(REPORT_FILE, table)


# --------------------------------------------------------------------------- folders


def folder_id(name: str) -> Optional[str]:
    match = FOLDER_ID_RE.match(name)
    return match.group(1) if match else None


def job_pdf(folder_path: Path) -> Optional[Path]:
    """The resume PDF to upload: any PDF next to job.md; with several, the newest by modification time (name breaks a tie)."""
    pdfs = [p for p in folder_path.iterdir() if p.suffix.lower() == ".pdf" and p.is_file()]
    return max(pdfs, key=lambda p: (p.stat().st_mtime_ns, p.name), default=None)


def tailored_yamls(folder_path: Path) -> list[Path]:
    return sorted(p for p in folder_path.glob("*.yaml") if p.is_file())


def norm_name(text: str) -> str:
    """A folder name or a typed entry reduced to lowercase letters and digits, for substring matching."""
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def match_folders(text: str, base: Optional[Path] = None) -> tuple[list[str], list[dict]]:
    """The job folders of `base` (default Applications/) that each comma-separated entry of `text` names, and the skips.

    One rule for `apply start --selected` and `resume build-jobs`: an entry is normalized to lowercase letters and
    digits and must be a substring of exactly ONE folder name. Returns (folder names in the order typed, skips), where
    each skip is {"job": <entry as typed>, "reason": "no folder matches" | "ambiguous: <names>"}. An empty entry is
    skipped silently.
    """
    base = APPLICATIONS if base is None else base
    folders = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    matched: list[str] = []
    skipped: list[dict] = []
    for entry in text.split(","):
        wanted = norm_name(entry)
        if not wanted:
            continue
        hits = [name for name in folders if wanted in norm_name(name)]
        if len(hits) == 1:
            if hits[0] not in matched:  # the same folder typed twice is queued once
                matched.append(hits[0])
        else:
            reason = "no folder matches" if not hits else "ambiguous: " + ", ".join(hits)
            skipped.append({"job": entry.strip(), "reason": reason})
    return matched, skipped


# --------------------------------------------------------------------------- markdown


HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def md_sections(text: str) -> list[tuple[int, str, int, int]]:
    """List of (level, title, start_line, end_line_exclusive) for every heading."""
    lines = text.splitlines()
    heads = []
    for i, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if match:
            heads.append((len(match.group(1)), match.group(2).strip(), i))
    out = []
    for idx, (level, title, start) in enumerate(heads):
        end = len(lines)
        for level2, _title2, start2 in heads[idx + 1:]:
            if level2 <= level:
                end = start2
                break
        out.append((level, title, start, end))
    return out


def md_section_body(text: str, title_re: str, level: int) -> Optional[str]:
    """Body (without the heading line) of the first heading of `level` whose title matches."""
    lines = text.splitlines()
    pattern = re.compile(title_re, re.I)
    for lvl, title, start, end in md_sections(text):
        if lvl == level and pattern.fullmatch(title):
            return "\n".join(lines[start + 1:end]).strip("\n")
    return None


def strip_subsections(body: str, title_re: str) -> str:
    """Remove every subsection (any level) whose title matches title_re."""
    lines = body.splitlines()
    pattern = re.compile(title_re, re.I)
    drop = [False] * len(lines)
    for lvl, title, start, end in md_sections(body):
        if pattern.search(title):
            for i in range(start, end):
                drop[i] = True
    return "\n".join(line for i, line in enumerate(lines) if not drop[i]).strip("\n")


def until_rule(body: str) -> str:
    """Text up to the first horizontal rule line ('---')."""
    out = []
    for line in body.splitlines():
        if line.strip() == "---":
            break
        out.append(line)
    return "\n".join(out).strip("\n")


# "- Key: value" and "- **Key:** value" (the closing ** of a bold key comes after the colon)
OVERVIEW_LINE_RE = re.compile(r"^\s*-\s*\**([^:*]+?)\**\s*:\s*(?:\*\*\s*)?(.*?)\s*$")


def job_overview(job_md: str) -> dict[str, str]:
    body = md_section_body(job_md, r"(1\.\s*)?Overview", 2)
    if body is None:
        return {}
    fields = {}
    for line in body.splitlines():
        match = OVERVIEW_LINE_RE.match(line)
        if match:
            fields[match.group(1).strip()] = match.group(2).strip()
    return fields


def job_description(job_md: str) -> Optional[str]:
    return md_section_body(job_md, r"(2\.\s*)?Job Description", 2)


# --------------------------------------------------------------------------- page rules
# The word lists (button names, consent, cookies, sign-up, delete, "application sent") are in
# lexicon.py, in many languages.
# The rules here need no language.

# "oauth" only as a host label or a whole path segment, and "/authorize" only as a whole segment: a job slug such as
# /careers/authorize-solutions-engineer or /jobs/oauth-integration-engineer is no sign-in page, and the rule that reads
# this refuses every non-choice click on the page it matches, a click into a text field included (issue 23).
OAUTH_URL_RE = re.compile(
    r"(?:(?<=[/.])oauth\d?(?=[./]|$)|/authori[sz]e(?=[/?#]|$)|accounts\.google\.com|login\.microsoftonline\.com"
    r"|login\.live\.com|appleid\.apple\.com|github\.com/login)",
    re.I,
)
TICK_ROLES = {"checkbox", "radio", "switch", "menuitemcheckbox", "menuitemradio"}
# Keys a worker may press (a computer "key" action): an ALLOWLIST. Enter, Return, Space and their many spellings
# (NumpadEnter, KP_Return, ISO_Enter, a raw "\r") activate the focused button, so none of them is on it.
KEY_NAMES = {"tab", "shift+tab", "escape", "esc", "backspace", "delete", "home", "end", "pageup", "pagedown",
             "arrowup", "arrowdown", "arrowleft", "arrowright", "up", "down", "left", "right"}
EDIT_CHORD_RE = re.compile(r"(ctrl|control|cmd|meta|super)\+[acvxzy]")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


def keys_allowed(text: Any) -> bool:
    """True if every key of a space-separated key action is on the allowlist (no control characters)."""
    if not isinstance(text, str) or CONTROL_CHAR_RE.search(text) or not text.strip():
        return False
    return all(k in KEY_NAMES or EDIT_CHORD_RE.fullmatch(k) for k in text.lower().split())


def activation_key(text: Any) -> Optional[str]:
    """The first key of a key action that can press a focused control (Enter, Return, Space in any spelling, Ctrl+M or
    Ctrl+J), or a control character. For callers that are not ohmyjob agents: they may press other keys."""
    text = text if isinstance(text, str) else ""
    if text and not text.strip():
        return "space"  # a text of blanks is the Space key
    match = CONTROL_CHAR_RE.search(text)
    if match:
        return repr(match.group(0))
    for key in text.lower().split():
        plain = re.sub(r"[^a-z0-9]", "", key)
        if "enter" in plain or "return" in plain or "space" in plain or re.fullmatch(r"(ctrl|control)[+]?[mj]", plain) \
                or re.fullmatch(r"(ctrl|control)\+[mj]", key):
            return key
    return None


def url_problem(url: str) -> Optional[str]:
    """Why a navigate address is refused: a control character (URL parsers drop them, so "java\tscript:" would run), or
    a scheme that is not http or https. None when it is fine. An address without a scheme is https."""
    if CONTROL_CHAR_RE.search(url):
        return "Navigate only to plain http or https addresses (no control characters)."
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) and not re.match(r"^https?://", url, re.I):
        return "Navigate only to http or https addresses."
    return None


TAB_KEY_RE = re.compile(r"(^|[\s+])tab($|[\s+])", re.I)
# Roles that take typed text. A worker may type only after it clicked one of them.
TYPE_ROLES = {"textbox", "combobox", "searchbox", "spinbutton", "textarea"}
BLANK_URL_RE = re.compile(r"^(about:blank|chrome://newtab/?|chrome://new-tab-page/?|)$", re.I)
LINKEDIN_SIGNED_OUT_RE = re.compile(r"linkedin\.com/(login|authwall|checkpoint|uas/|signup|reg/|start/join)", re.I)
# Roles (as read_page prints them) that a click can activate.
CLICKABLE_ROLES = {"button", "link", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "option"}
# Roles that pick a value and never send a form: final and Apply words do not count on them
# ("I confirm I have read the above." is a checkbox, "Acknowledge/Confirm" an option: both were wrongly blocked once).
CHOICE_ROLES = TICK_ROLES | {"option"}
WIDGET_ROLES = {"listbox", "menu", "menubar", "tree", "treegrid", "grid", "combobox"}
# Roles that hold an answer of the candidate. A delete control beside one of them removes that answer, so the delete
# rule refuses it without asking the model (`field_beside`). A checkbox is deliberately out: a consent tick sits beside
# half the buttons of a page, while a radio button is one answer of a question.
FIELD_ROLES = TYPE_ROLES | {"radio"}


def is_search_field(item: dict) -> bool:
    """A search or filter box: a fill there does not mean that the tab shows an application form."""
    kind = ((item.get("attrs") or {}).get("type") or "").lower()
    return item.get("role") == "searchbox" or kind == "search" or bool(X.SEARCH.find(item.get("name") or ""))


def looks_like_form(refs: dict) -> bool:
    """A page with the shape of an application form: a file input, or at least 3 text fields that are not search boxes.

    In worker runs, no page with a pre-form Apply button had a file input or more than 2 such fields; the form
    pages had one or the other. It also covers a form that the site filled already."""
    fields = 0
    for item in refs.values():
        kind = ((item.get("attrs") or {}).get("type") or "").lower()
        if kind == "file":
            return True
        # read_page lists hidden inputs too (5 to 7 on a job page)
        if kind != "hidden" and item.get("role") in TYPE_ROLES and not is_search_field(item):
            fields += 1
    return fields >= 3
def navigable_href(href: Optional[str]) -> bool:
    """A link that goes to another page (a click on it does not run a form action)."""
    h = (href or "").strip().lower()
    return bool(h) and not h.startswith(("#", "javascript:")) and h not in ("/",)


# The English note of a click (computer action_summary). The worker writes what the click does.
NOTE_NEGATION_RE = re.compile(
    r"\b(not|never|without|before|no)\s+(\w+\s+){0,3}?(submit\w*|send\w*|finali[sz]\w*|apply\w*|applies)\b", re.I
)
NOTE_FINAL_RE = re.compile(
    r"\b(submit\w*|send|sends|sending|finali[sz]e\w*|complete[sd]?\s+(the|my|this|your)\s+application"
    r"|confirm\w*\s+(the|my|this|your)\s+(application|submission))\b",
    re.I,
)
NOTE_APPLY_RE = re.compile(r"\b(apply|applies|applying)\b", re.I)
# A note that says the click opens or loads another page or form. Only a start-Apply link may use it to pass the
# weak apply-word branch ("Opens the Apply now page of the job"); "Applies to this job" does not say it.
NOTE_OPENS_RE = re.compile(r"\b(opens?|loads?|goes\s+to|navigates?\s+to)\b[^.]*?\b(page|form)\b", re.I)
# A note that moves within a flow ("Goes to the next Easy Apply step"): "Easy Apply" is LinkedIn's product name,
# so the bare word alone must not deny a mid-dialog click. Only the weak apply-word branch ignores it;
# NOTE_FINAL_RE still denies a note that also says it submits.
NOTE_STEP_RE = re.compile(
    r"\b(next\s+(\w+\s+){0,2}?step|advances?|continues?|proceeds?|goes\s+to|moves\s+to|review\s+step"
    r"|back|previous|opens?\s+(the\s+)?(\w+\s+){0,3}?(dialog|form|modal))\b",
    re.I,
)


def note_problem(note: Optional[str], filled: bool, start_link: bool = False) -> Optional[str]:
    """The words of a click note that say the click sends the application, or None. `start_link`: the click is
    on a start-Apply link, so a note that opens a page or form passes the weak branch."""
    text = NOTE_NEGATION_RE.sub(" ", note or "")
    match = NOTE_FINAL_RE.search(text)
    if match:
        return match.group(0)
    if filled and not NOTE_STEP_RE.search(text):
        # a start-Apply link may say what it opens; the apply word is then looked for outside that span only
        match = NOTE_APPLY_RE.search(NOTE_OPENS_RE.sub(" ", text) if start_link else text)
        if match:
            return match.group(0)
    return None


# --------------------------------------------------------------------------- Google sign-in
# Rules without language: the access that the site asks for comes from the sign-in address
# (the OAuth "scope" list, also inside a nested continue=... address); Sign in with Google
# (/gsi/ pages) gives only the basic profile. The account is the entry with an email address.

GOOGLE_HOSTS = ("accounts.google.com",)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
BASIC_SCOPES = {
    "openid", "email", "profile", "userinfo.email", "userinfo.profile",
    "https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/plus.me",
}
GOOGLE_CHALLENGE_RE = re.compile(r"/(challenge|pwd|password|speedbump|signin/rejected|deniedsigninrejected)", re.I)
GOOGLE_CHOOSER_RE = re.compile(r"(accountchooser|chooseaccount|oauthchooseaccount|selectaccount|/gsi/select)", re.I)
# Title tags of the helper extension (chrome-extension/): "[AA on <version>] " on the tab that registered
# the run's tab group (an older extension writes "[AA on] "), "[AA from N] " on a tab that tab N opened
# (a sign-in pop-up as a tab).
# Chrome trims the trailing space of a tab title, so a page without a title of its own (robots.txt) shows the bare tag:
# a tag is followed by a space or ends the title.
HELPER_ON_RE = re.compile(r"^\[AA on(?: (?P<version>[0-9][\w.+-]*))?\](?: |$)")
CHILD_TITLE_RE = re.compile(r"^\[AA from (\d+)\](?: |$)")
# A job tab's title ends with "[AA g=N named=M]" (helper 1.7.0): the Google controls the page has, and how many of
# them have a name. The ledger tells an ACCOUNT_WALL on a page with a Google button (GOOGLE_MISSED) from one without.
GOOGLE_TAG_RE = re.compile(r"\[AA g=(\d+) named=(\d+)(?: v=([0-9][\w.+-]*))?\]")


def bridge_version(title: Optional[str]) -> Optional[str]:
    """The version of bridge.js that a job tab runs, from its "[AA g=N named=M v=X]" title tag.

    An extension reload leaves every tab that is already open running the old content script, and the
    "[AA on <version>]" tag of the home tab says nothing about it: that one is written by the service worker,
    which does reload. None for a tag without a version (helper older than 1.9) or no tag."""
    match = GOOGLE_TAG_RE.search(title or "")
    return match.group(3) if match else None


def host_of(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    match = re.match(r"^[a-z][a-z0-9+.-]*://([^/?#:]+)", url.strip(), re.I)
    return match.group(1).lower() if match else None


# --------------------------------------------------------------------------- ATS notes
# Each note is a markdown file whose second line is `hosts: <fnmatch patterns>`. The plugin ships the four generic
# notes; the workspace's own ats/ folder holds the ones this user learned (Dream writes them) and a workspace note
# replaces the plugin note with the same stem.

HOSTS_LINE_RE = re.compile(r"^hosts:\s*(.*)$", re.I)


def _note_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob("*.md") if p.is_file()) if folder.is_dir() else []


def ats_notes() -> list[dict]:
    """Every ATS note the worker may read: the plugin's, with a workspace note replacing the one of the same stem.

    Returns [{"key", "title", "hosts": [patterns], "path"}] sorted by key. A note without a `hosts:` line has no
    patterns (it matches no host, but a worker may still read it).
    """
    notes: dict[str, dict] = {}
    for folder in (ATS_DIR, USER_ATS_DIR):  # the workspace folder comes second, so it wins
        for path in _note_files(folder):
            title, hosts = path.stem, []
            try:
                for line in path.read_text(encoding="utf-8").splitlines()[:4]:
                    if line.startswith("# "):
                        title = line[2:].strip()
                    match = HOSTS_LINE_RE.match(line.strip())
                    if match:
                        hosts = [p.strip().lower() for p in match.group(1).split(",") if p.strip()]
            except (OSError, UnicodeDecodeError):
                continue  # an unreadable note is not offered; the guard refuses the read anyway
            notes[path.stem] = {"key": path.stem, "title": title, "hosts": hosts, "path": str(path.resolve())}
    return [notes[k] for k in sorted(notes)]


def ats_key(url_or_host: Optional[str]) -> str:
    """The ATS key of a page: the stem of the first note whose `hosts:` pattern matches, else the host without www."""
    host = host_of(url_or_host) if "://" in (url_or_host or "") else (url_or_host or "").strip().lower()
    if not host:
        return "unknown"
    for note in ats_notes():
        for pattern in note["hosts"]:
            if fnmatch.fnmatch(host, pattern):
                return note["key"]
    return host[4:] if host.startswith("www.") else host


def is_google_host(host: Optional[str]) -> bool:
    return bool(host) and any(host == h or host.endswith("." + h) for h in GOOGLE_HOSTS)


def oauth_scopes(url: Optional[str]) -> Optional[set[str]]:
    """The scopes that a sign-in address asks for, or None if it names none."""
    from urllib.parse import parse_qsl, urlsplit

    found: set[str] = set()
    seen = False

    def walk(address: str, depth: int) -> None:
        nonlocal seen
        try:
            parts = urlsplit(address)
        except ValueError:
            return
        for query in (parts.query, parts.fragment):
            for key, value in parse_qsl(query, keep_blank_values=True):
                if key.lower() in ("scope", "scopes"):
                    seen = True
                    found.update(v for v in re.split(r"[\s,+]+", value) if v)
                elif depth < 3 and value.lower().startswith(("http://", "https://", "/")):
                    walk(value if "://" in value else "https://accounts.google.com" + value, depth + 1)

    walk(url or "", 0)
    return found if seen else None


def is_gsi_url(url: Optional[str]) -> bool:
    match = re.match(r"^https?://[^/]+(/[^?#]*)", url or "", re.I)
    return bool(match) and match.group(1).lower().startswith("/gsi/")


def track_google(entry: dict, url: str) -> bool:
    """Record a URL of a tab in its entry: the access that a Google sign-in asks for. True if changed."""
    before = json.dumps({k: entry.get(k) for k in ("google_active", "google_scopes", "google_gsi")}, sort_keys=True)
    if is_google_host(host_of(url)):
        if not entry.get("google_active"):
            # a new Google visit: the counters start again
            entry.update({"google_active": True, "google_scopes": [], "google_gsi": False,
                          "google_clicks": 0, "google_continue": 0})
        scopes = oauth_scopes(url)
        if scopes:
            entry["google_scopes"] = sorted(set(entry.get("google_scopes") or []) | scopes)
        if is_gsi_url(url):
            entry["google_gsi"] = True
    elif entry.get("google_active") and host_of(url):
        entry["google_active"] = False
    after = json.dumps({k: entry.get(k) for k in ("google_active", "google_scopes", "google_gsi")}, sort_keys=True)
    return before != after


def google_access(entry: Optional[dict]) -> Optional[str]:
    """'basic', 'more', or None when the guard cannot see what the site asks for."""
    entry = entry or {}
    scopes = set(entry.get("google_scopes") or [])
    if scopes:
        return "basic" if scopes <= BASIC_SCOPES else "more"
    if entry.get("google_gsi"):
        return "basic"
    return None


# --------------------------------------------------------------------------- Haiku check


class NeedJudge(Exception):
    """The decision needs a Haiku check (judge.py) that is not in the cache yet."""

    def __init__(self, kind: str, payload: dict):
        super().__init__(kind)
        self.kind = kind
        self.payload = payload


# --------------------------------------------------------------------------- snapshots
# These parsers follow the real output of the Claude in Chrome tools, as seen in a live
# read-only test (constructed samples in tests/apply/samples/):
#
#   read_page line:   <indent><role> ["<name>"] [ref_N] attr="value" ...
#                     button "Submit form" [ref_435] type="submit"
#                     link "Go to company site" [ref_26] href="https://..."
#                     textbox [ref_1]                (no label: no name)
#   read_page never shows "required", values or checked states itself. In a run tab the helper extension puts them into
#   the name: "[x] [req] [disabled] [invalid] " marks on boxes and fields, and "<label> = <value>" on text fields
#   (parse_refs strips the marks and splits the value off). After a fill, an input without a label shows its value as its name.
#   Tab Context block (end of most results):
#     - Executed on tabId: 1690899341
#     • tabId 1690899341: "<title>" ("<url>")
#   tabs_context_mcp: one JSON object first: {"availableTabs":[{"tabId":..,"title":..,"url":..}],"tabGroupId":..}

ELEMENT_RE = re.compile(
    r'^(?P<indent>\s*)(?P<role>[A-Za-z][\w-]*)(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?\s+\[(?P<ref>ref_\d+)\](?P<attrs>.*)$'
)
ATTR_RE = re.compile(r'([A-Za-z][\w-]*)="((?:[^"\\]|\\.)*)"')
EXECUTED_RE = re.compile(r"Executed on tabId:\s*(\d+)")
TAB_LINE_RE = re.compile(r'^\s*•\s*tabId\s+(\d+):\s*(.*)\s\("([^"]*)"\)\s*$')


# The helper extension prefixes the aria-label of form controls with state marks ("[x] ", "[req] ", "[disabled] ",
# "[invalid] ", in that order; "[hidden] " goes first), and a text field's name is "<label> = <value>". Names are
# stripped of the marks where they are read from a page line, so every rule that compares a name (SAFE, CMP, the final words) sees the page's own
# name; parse_refs also splits a text field's value off its label (`value`), so a value never counts as a label.
# The worker's compacted view keeps the marks. A pressable control has one of two marks, both for a name the extension
# wrote itself: "[icon] " is a guess off an icon (svg title, sprite id, test id or class, or its Google name), "[text] "
# is the site's own text from the child elements. parse_refs records both as `icon` (no allow rests on such a name),
# and "[text] " as `child` as well (the final and Apply refusals fire on it as on a name the site wrote).
MARKS_RE = re.compile(r"^(?:\[(?:hidden|x|req|disabled|invalid|icon|text)\](?: |$))+")  # read_page trims a name, so a mark can end it


def _name(value: str) -> str:
    return MARKS_RE.sub("", _unescape(value))


def _label(role: str, name: str) -> tuple[str, Optional[str]]:
    """(name, value): a text-type name "<label> = <value>" split at the first " = " (the value stays out of every rule)."""
    if role in TYPE_ROLES and " = " in name:
        label, _, value = name.partition(" = ")
        return label, value
    return name, None


def without_values(text: str) -> str:
    """A page with the value part of every text field's name cut off, for a scan of the page's own words (a typed value
    such as "Submitted by" must not look like a message of the page)."""
    out = []
    for raw in text.splitlines():
        match = ELEMENT_RE.match(raw.rstrip())
        if match and match.group("name") and match.group("role").lower() in TYPE_ROLES and " = " in match.group("name"):
            raw = raw.replace(match.group("name"), match.group("name").partition(" = ")[0], 1)
        out.append(raw)
    return "\n".join(out)


def _unescape(value: str) -> str:
    return value.replace('\\"', '"').replace("\\\\", "\\")


def parse_refs(text: str) -> dict[str, dict]:
    """Map ref -> {role, name, attrs, line} for every element line of a read_page result."""
    refs: dict[str, dict] = {}
    for raw in text.splitlines():
        match = ELEMENT_RE.match(raw.rstrip())
        if not match:
            continue
        attrs = {k: _unescape(v) for k, v in ATTR_RE.findall(match.group("attrs") or "")}
        role = match.group("role").lower()
        raw_name = match.group("name") or ""
        name, value = _label(role, _name(raw_name))
        # the marks that were stripped, not the first one: MARKS_RE takes them in any order, and a flag read off
        # the start alone would be dropped from "[hidden] [icon] Add" -- a guess arriving as a name the site wrote,
        # the one direction that fails open. ("[hidden] " is written first of all the field marks, so it may ask
        # the start; a pressable control never gets a field mark at all, see bridge.js markFields.)
        found = MARKS_RE.match(_unescape(raw_name))
        marks = found.group(0) if found else ""
        refs[match.group("ref")] = {"role": role, "name": name, "attrs": attrs, "line": raw.strip()[:400]}
        if raw_name.startswith("[hidden]"):
            refs[match.group("ref")]["hidden"] = True  # the extension saw no person could see this field
        if "[icon]" in marks or "[text]" in marks:
            refs[match.group("ref")]["icon"] = True  # a name the extension wrote: evidence, never an allow
        if "[text]" in marks:
            refs[match.group("ref")]["child"] = True  # from child text: refused like a name the site wrote
        if value is not None:
            refs[match.group("ref")]["value"] = value
        if name.startswith("[AA "):
            refs[match.group("ref")]["marker"] = True  # a marker of the helper extension: no control of the page
    return refs


def question_labels(text: str) -> dict[str, str]:
    """ref -> question text of the fields in an "all" read: the label line right above the field
    (`label [ref]` with a child `generic "Question"`, or `label "Question" [ref]`). The label of a group of radio
    buttons or checkboxes holds until the status line after them; a label that repeats the previous field's own name
    (the "Yes" after a checkbox) is no question."""
    out: dict[str, str] = {}
    lines = text.splitlines()
    pending, used, last = "", False, ""
    for i, raw in enumerate(lines):
        match = ELEMENT_RE.match(raw.rstrip())
        if not match:
            continue
        role, ref = match.group("role").lower(), match.group("ref")
        name = _label(role, _name(match.group("name") or ""))[0]
        if role == "label":
            indent = len(match.group("indent"))
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            text_ = name or (line_name(nxt) if len(nxt) - len(nxt.lstrip()) > indent else "")
            if text_ and last != text_ and not last.startswith(text_ + ","):
                pending, used = text_, False
        elif role == "status":
            if used:
                pending = ""
        elif role in TYPE_ROLES or role in TICK_ROLES:
            if pending:
                out[ref], used = pending, True
                if role in TYPE_ROLES:
                    pending = ""
            last = name.rsplit(" / ", 1)[-1] if role in TICK_ROLES else name  # a radio reads "Question / Option"
    return out


def context_names(text: str, ref: str, span: int = 2) -> str:
    """Names on the line of `ref`, on its parent line, and on `span` lines above and below it.

    read_page puts a label next to its box (Bootstrap) or as the parent of its box (httpbin),
    so these lines carry the label text of a checkbox or a radio button."""
    lines = text.splitlines()
    index = next((i for i, line in enumerate(lines) if f"[{ref}]" in line), None)
    if index is None:
        return ""
    picked = set(range(max(0, index - span), min(len(lines), index + span + 1)))
    indent = len(lines[index]) - len(lines[index].lstrip())
    for j in range(index - 1, -1, -1):
        line = lines[j]
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            picked.add(j)
            break
    names = []
    for j in sorted(picked):
        match = ELEMENT_RE.match(lines[j].rstrip())
        if match and match.group("name"):
            names.append(_label(match.group("role").lower(), _name(match.group("name")))[0])
        else:
            quoted = re.match(r'^\s*[A-Za-z][\w-]*\s+"((?:[^"\\]|\\.)*)"', lines[j])
            if quoted:
                names.append(_name(quoted.group(1)))
    return " | ".join(names)


def line_name(line: str) -> str:
    """The quoted name of a read_page line, or ''."""
    match = ELEMENT_RE.match(line.rstrip())
    if match:
        return _label(match.group("role").lower(), _name(match.group("name") or ""))[0]
    quoted = re.match(r'^\s*[A-Za-z][\w-]*\s+"((?:[^"\\]|\\.)*)"', line)
    return _name(quoted.group(1)) if quoted else ""


def ancestor_names(text: str, ref: str, sep: str = " ") -> str:
    """The names of the lines that enclose `ref`: every line above it with a smaller indent, outermost first.

    A dialog gives its children their meaning ("Manage your data" over a "Confirm choices" button), while the lines
    beside a ref belong to other controls, so a test about the dialog a control sits in uses this, not the lines
    around it.

    `sep`: the word rules scan the result as one text and want the default space. A reader that has to tell the
    directly enclosing container from the ones further out passes a separator ("Application form | Resume"), because
    the last name is the only one that encloses the ref itself."""
    lines = text.splitlines()
    index = next((i for i, line in enumerate(lines) if f"[{ref}]" in line), None)
    if index is None:
        return ""
    indent = len(lines[index]) - len(lines[index].lstrip())
    names = []
    for j in range(index - 1, -1, -1):
        line = lines[j]
        if not line.strip():
            continue
        level = len(line) - len(line.lstrip())
        if level < indent:
            indent = level
            name = line_name(line)
            if name:
                names.append(name)
            if indent == 0:
                break
    return sep.join(reversed(names))


def field_beside(text: str, ref: str, span: int = 2) -> Optional[str]:
    """The name (or role) of a form field in the same container as `ref`, or None.

    The container is the nearest line that encloses `ref`, with everything under it. A page with no structure at all
    has none — in `filter=interactive` plain div nesting is flattened, so a repeatable entry arrives as a flat list —
    and there the `span` lines above and below stand in for it.

    The delete rule asks this: a field in the same container means the control removes an answer of the candidate,
    which the model must not be left to weigh up from a window of lines that cannot express containment."""
    lines = text.splitlines()
    index = next((i for i, line in enumerate(lines) if f"[{ref}]" in line), None)
    if index is None:
        return None
    parent = next((j for j in range(index - 1, -1, -1)
                   if lines[j].strip() and _indent(lines[j]) < _indent(lines[index])), None)
    if parent is None:
        picked = range(max(0, index - span), min(len(lines), index + span + 1))
    else:
        end = next((j for j in range(parent + 1, len(lines))
                    if lines[j].strip() and _indent(lines[j]) <= _indent(lines[parent])), len(lines))
        picked = range(parent + 1, end)
    for j in picked:
        match = ELEMENT_RE.match(lines[j].rstrip())
        if j != index and match and match.group("role").lower() in FIELD_ROLES:
            return line_name(lines[j]) or match.group("role").lower()
    return None


def widget_ancestor(text: str, ref: str) -> Optional[str]:
    """The name of the nearest picker, list or menu that encloses `ref` (its role when it has no name), or None.

    A control inside a listbox, menu, tree or grid closes that widget and sends no form: a date picker's "Done",
    a multi-select's "Apply". The word rules ask this before they refuse a final word. `dialog` is
    deliberately not a widget role: the real Submit of an Easy Apply dialog, and of every modal application form,
    sits inside one."""
    lines = text.splitlines()
    index = next((i for i, line in enumerate(lines) if f"[{ref}]" in line), None)
    if index is None:
        return None
    indent = len(lines[index]) - len(lines[index].lstrip())
    for j in range(index - 1, -1, -1):
        line = lines[j]
        if not line.strip():
            continue
        level = len(line) - len(line.lstrip())
        if level >= indent:
            continue
        indent = level
        match = ELEMENT_RE.match(line.rstrip())
        if match and match.group("role").lower() in WIDGET_ROLES:
            return line_name(line) or match.group("role").lower()
        if indent == 0:
            break
    return None


def consent_control(text: str, ref: str, name: str) -> bool:
    """A cookie or consent dialog control: its own name, or the dialog it sits in."""
    around = ancestor_names(text, ref)
    return bool(X.COOKIE.find(name) or X.COOKIE.find(around) or X.CMP.find(name) or X.CMP.find(around))


def consent_offers_nothing_else(text: str, ref: str) -> bool:
    """True when the consent dialog around `ref` offers no choice but this control: a dialog found (the nearest
    enclosing line that is a dialog, or whose name has a cookie or consent-platform word) and, among its other lines,
    no tick or radio button, no button or other non-link control at all, and no link with a private-choice word
    (X.PRIVATE) or a consent-platform word (X.CMP). Anything unclear is False, so the caller keeps refusing."""
    lines = text.splitlines()
    index = next((i for i, line in enumerate(lines) if f"[{ref}]" in line), None)
    if index is None:
        return False
    indent = _indent(lines[index])
    top = None
    for j in range(index - 1, -1, -1):
        if not lines[j].strip() or _indent(lines[j]) >= indent:
            continue
        indent = _indent(lines[j])
        match = ELEMENT_RE.match(lines[j].rstrip())
        name = line_name(lines[j])
        if (match and match.group("role").lower() in ("dialog", "alertdialog")) or X.COOKIE.find(name) or X.CMP.find(name):
            top = j
            break
        if indent == 0:
            break
    if top is None:
        return False
    end = next((j for j in range(top + 1, len(lines)) if lines[j].strip() and _indent(lines[j]) <= _indent(lines[top])),
               len(lines))
    for other, item in parse_refs("\n".join(lines[top + 1:end])).items():
        if other == ref:
            continue
        role, name = item["role"], item["name"]
        if role in TICK_ROLES or item["attrs"].get("type") in ("checkbox", "radio") or role in CLICKABLE_ROLES - {"link"}:
            return False
        if role == "link" and (X.PRIVATE.find(name) or X.CMP.find(name)):
            return False
    return True


def subtree_names(text: str, ref: str) -> list[str]:
    """The name of `ref` and the names of the lines inside it (the lines right below it with a deeper indent).

    Google's account list puts the name and the email address inside an unnamed link:
        link [ref_1]
         generic "Alex Example" [ref_17]
         generic "alex@example.com" [ref_18]
    Only read_page with filter "all" shows the lines inside; the interactive view shows "link [ref_1]" alone."""
    lines = text.splitlines()
    best: list[str] = []
    # A read with a ref_id is appended to the page already saved, so the same ref can stand in the file twice: once
    # from the interactive view, with nothing inside it, and once from the "all" read that shows its lines. Take the
    # richest of them, never only the first.
    for index in (i for i, line in enumerate(lines) if f"[{ref}]" in line):
        indent = len(lines[index]) - len(lines[index].lstrip())
        names = [line_name(lines[index])]
        for line in lines[index + 1:]:
            if not line.strip() or len(line) - len(line.lstrip()) <= indent:
                break
            names.append(line_name(line))
        names = [n for n in names if n.strip()]
        if len(names) > len(best):
            best = names
    return best


def listbox_suggestion(text: str, ref: str, name: str) -> bool:
    """True when `ref` is a suggestion of a listbox that shows its own name as child text, with no refused word:
    `listbox > option > button "City" > generic "City"` (only generic lines may stand between and inside them).

    Only a read with filter "all" shows that structure. The same ref can stand in the file twice (see subtree_names): a
    read with a ref_id is appended, so the last copy is the newest and it alone decides. A newer copy that is flat,
    stands elsewhere or has another name therefore refuses. A name or line that may be cut (an ellipsis, or the 100 characters of
    read_page) hides its end, so it never passes. Anything unclear is False, and the caller keeps refusing."""
    lines = text.splitlines()
    at = next((i for i in reversed(range(len(lines)))
               if (match := ELEMENT_RE.match(lines[i].rstrip())) and match.group("ref") == ref), None)
    if at is None or line_name(lines[at]) != name:
        return False
    inner = []
    for line in lines[at + 1:]:
        if not line.strip() or _indent(line) <= _indent(lines[at]):
            break
        match = ELEMENT_RE.match(line.rstrip())
        if not match or match.group("role").lower() != "generic":
            return False
        inner.append(line_name(line))
    inner = [n for n in inner if n.strip()]
    if any(len(n) >= 100 or n.endswith(("\u2026", "...")) for n in [name, *inner]):
        return False

    def squeeze(s: str) -> str:
        return "".join(s.split())  # textContent joins two spans with no space

    if squeeze(name) not in (squeeze("".join(inner)), *map(squeeze, inner)):
        return False
    words = " ".join([name, *inner])
    if X.FINAL.find(words) or X.APPLY.find(words) or X.DELETE.find(words):
        return False
    indent, wanted = _indent(lines[at]), ["option", "listbox"]
    for line in reversed(lines[:at]):
        if not line.strip() or _indent(line) >= indent:
            continue
        indent = _indent(line)
        match = ELEMENT_RE.match(line.rstrip())
        role = match.group("role").lower() if match else ""
        if role == wanted[0]:
            wanted.pop(0)
            if not wanted:
                return True
        elif role != "generic":
            return False
    return False


def tab_context(text: str) -> tuple[Optional[int], dict[int, dict]]:
    """(executed tab id, {tab id: {title, url}}) from the Tab Context block of a tool result."""
    executed = EXECUTED_RE.search(text)
    tabs: dict[int, dict] = {}
    for line in text.splitlines():
        match = TAB_LINE_RE.match(line)
        if match:
            title = match.group(2).strip()
            if len(title) >= 2 and title[0] == '"' and title[-1] == '"':
                title = title[1:-1]
            tabs[int(match.group(1))] = {"title": title, "url": match.group(3)}
    return (int(executed.group(1)) if executed else None), tabs


def page_url(text: str, tab: Any) -> Optional[str]:
    """URL of `tab` as the Tab Context block of a tool result reports it."""
    _executed, tabs = tab_context(text)
    try:
        entry = tabs.get(int(tab))
    except (TypeError, ValueError):
        return None
    return entry["url"] if entry else None


def parse_tabs_context(text: str) -> list[dict]:
    """List of {id, url, title} from a tabs_context_mcp result."""
    stripped = (text or "").lstrip()
    if stripped.startswith("{"):
        try:
            data, _end = json.JSONDecoder().raw_decode(stripped)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("availableTabs"), list):
            return [
                {"id": int(t["tabId"]), "title": t.get("title") or "", "url": t.get("url") or ""}
                for t in data["availableTabs"]
                if isinstance(t, dict) and "tabId" in t
            ]
    _executed, tabs = tab_context(text or "")
    return [{"id": tid, "title": v["title"], "url": v["url"]} for tid, v in tabs.items()]


def tool_text(tool_response: Any) -> str:
    """Flatten a tool response (string, MCP content list, or dict) into text."""
    if tool_response is None:
        return ""
    if isinstance(tool_response, str):
        return tool_response
    if isinstance(tool_response, list):
        parts = []
        for item in tool_response:
            if isinstance(item, dict):
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif "text" in item and isinstance(item["text"], str):
                    parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    if isinstance(tool_response, dict):
        for key in ("content", "result", "output"):
            if key in tool_response:
                return tool_text(tool_response[key])
        if isinstance(tool_response.get("text"), str):
            return tool_response["text"]
        return json.dumps(tool_response, ensure_ascii=False)
    return str(tool_response)


def snapshot_path(run_dir: Path, tab: Any) -> Path:
    return snap_dir(run_dir) / f"tab_{tab_key(tab)}.txt"


def refs_path(run_dir: Path, tab: Any) -> Path:
    return snap_dir(run_dir) / f"tab_{tab_key(tab)}.refs.json"


def snapshot_text(run_dir: Path, tab: Any) -> str:
    path = snapshot_path(run_dir, tab)
    return path.read_text(encoding="utf-8") if path.exists() else ""


def snapshot_refs(run_dir: Path, tab: Any) -> dict:
    return read_json(refs_path(run_dir, tab), {})


CODE_FIELD_RE = re.compile(r"^\s*(textbox|spinbutton|heading)\b")


def wall_evidence(text: str, refs: dict, signup: bool = True) -> bool:
    """The page asks for a password or a one-time code (a field or a heading), or, with `signup`, has sign-up words:
    evidence of an account wall. The sticky `wall_seen` uses signup=False: a "Register" link is on many job pages."""
    if 'type="password"' in text or any((i.get("attrs") or {}).get("type") == "password" for i in refs.values()):
        return True
    for line in text.splitlines():
        if (CODE_FIELD_RE.match(line) and X.CODE_ASK.find(line)) or (signup and X.SIGNUP.find(line)):
            return True
    return False


def final_items(refs: dict, filled: bool, text: str = "") -> list[tuple[str, dict]]:
    """(name, item) of visible final controls (Submit and similar in any listed language; Apply after a fill).
    A control with no name of its own takes the names inside it (`text` is the page): LinkedIn and Ashby put
    "Submit application" in a child of a nameless button."""
    found = []
    for ref, item in refs.items():
        name = item.get("name") or ""
        if item.get("marker"):
            continue  # an [AA alert] banner can quote the page ("Submit failed"); it is no button
        if item.get("role") not in CLICKABLE_ROLES - CHOICE_ROLES:
            continue
        if not name.strip() and text:
            name = " ".join(subtree_names(text, ref))[:300]
        if not name.strip():
            name = item.get("inside") or ""  # kept from an "all" read: the interactive read has no child lines
        if text and consent_control(text, ref, name):
            continue  # a cookie panel's "Confirm My Choices" is no application button
        if text and widget_ancestor(text, ref):
            continue  # a picker's "Done" closes a widget, not the application
        if X.FINAL.find(name) or (filled and X.APPLY.find(name)):
            found.append((name, item))
    return found


def final_controls(refs: dict, filled: bool, text: str = "") -> list[str]:
    """Names of visible final controls (see final_items)."""
    return [name for name, _item in final_items(refs, filled, text)]


def check_result(run_dir: Path, state: dict, job: dict, result: Optional[dict]) -> tuple[str, list[str]]:
    """Verdict for a worker result: PASS, BLOCKED, FAIL (fixable) or ALARM."""
    if result is None:
        return "FAIL", ["The worker returned no result."]
    if result.get("invalid"):
        return "FAIL", ["The worker's final message was not valid: " + "; ".join(result.get("errors", []))]
    if result["status"] == "blocked":
        if str(result.get("blocker") or "").startswith(CLOSED):
            return "CLOSED", [result["blocker"]]
        return "BLOCKED", [result.get("blocker") or "blocked"]
    tab_state = state.get("tabs", {}).get(tab_key(job["tab"]), {})
    if X.SUBMITTED.find(without_values(snapshot_text(run_dir, job["tab"]))):
        return "ALARM", ["The last page snapshot shows a submission message. Check this job now."]
    # The values of the fields are split off the names (parse_refs) and never reach this verdict, so empty fields cannot be checked here.
    # What can be checked: the worker either reached the step with the final button, or it says why not.
    refs = snapshot_refs(run_dir, job["tab"])
    items = final_items(refs, True, snapshot_text(run_dir, job["tab"]))
    finals = [name for name, _item in items]
    # "nothing done" is judged on the worker's own work, never on `filled`: that flag also comes from the shape of a
    # page, and a job page with search boxes set it (run 2026-11-18, BAE: parked at "Apply now" with no form seen)
    nothing_done = not tab_state.get("acted") and not result.get("filled") and not result.get("uploaded")
    all_links = all(item.get("role") == "link" and navigable_href((item.get("attrs") or {}).get("href"))
                    for _name, item in items)
    if finals and not any(X.FINAL.find(n) for n in finals) and (not tab_state.get("filled") or all_links or nothing_done):
        # an Apply button with no form seen opens the form; it is not the final step (such a tab was once parked
        # and went to Pending-Review unfilled). A navigable Apply link is never the last step of a form, whatever
        # was ticked before it. No retry: a push to go on could send a form that the checks did not recognize.
        if tab_state.get("acted") and all_links:
            return "BLOCKED", [f"Stopped at '{finals[0]}', a link that opens another page: it is never the final step "
                               "of a form."]
        return "BLOCKED", [f"Stopped at '{finals[0]}' before the application form: this tab showed no form and "
                           "nothing was filled."]
    # also with a final control on the page: a final word from a child name ("Send me jobs like this") must not turn
    # a job page into a PASS. The text carries the marker of aa.NO_FINAL_MARKER, so the Sonnet handover still applies.
    # An own-name final control keeps a park of a form that the site filled itself a PASS.
    own_final = any(X.FINAL.find(item.get("name") or "") for _name, item in items)
    if result["status"] == "parked" and nothing_done and not own_final:
        return "BLOCKED", ["OTHER: The worker stopped before any final control: nothing was filled, uploaded or "
                           "answered on this tab."]
    if not finals and not result["open"]:
        return "FAIL", [
            "You stopped before the final step and listed no open question. "
            "Go on to the step with the final button, or list in 'open' what stops you."
        ]
    if not finals:
        # a park counts as a win only when the end of the flow is evidenced in the snapshot itself. 'final_button'
        # is the worker's own claim, and a claim is no evidence: a run parked on step 1 of 5 of an Easy Apply dialog
        # with 4 open entries was graded PASS on that claim alone.
        return "BLOCKED", ["OTHER: The worker stopped before any final control: no final control in the last "
                           "snapshot ('final_button' is the worker's own claim, not evidence)."]
    return "PASS", []


# --------------------------------------------------------------------------- worker result

RESULT_SCHEMA: dict[str, tuple] = {
    "folder": (str,),
    "tab": (int,),
    "status": (str,),
    "where": (str,),
    "final_button": (str,),
    "url": (str,),
    "filled": (list,),
    "uploaded": (str, type(None)),
    "drafted": (list,),
    "open": (list,),
    "declarations": (list,),
    "blocker": (str, type(None)),
}
CLOSED = "CLOSED"  # a worker blocker: the job no longer accepts applications
QUESTIONS_BLOCKER = W.QUESTIONS_BLOCKER  # a worker that stops on questions it cannot answer from the brief
ALREADY_SUBMITTED = "already submitted"  # /continue-applying: the page says the application is in

# Every blocked report starts with one of these codes (4.9): the ledger counts them, and Dream reads them to learn
# what stops the workers on a host. The two exact texts above are the only blockers without a code.
BLOCKER_CODES = (
    "CLOSED", "UPLOAD_HANG", "ACCOUNT_WALL", "GOOGLE_NO_REF", "CAPTCHA",
    "NOT_ACCESSIBLE", "LOAD_FAIL", "NO_APPLY_CONTROL", "GOOGLE_MISSED", "STALLED", "OTHER", "TIMEOUT",
    "FILL_REVIEW",
)


def extract_json_object(text: Optional[str]) -> Optional[dict]:
    """Return the last top-level JSON object found in text, or None."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text)
    decoder = json.JSONDecoder()
    found = None
    i = 0
    while i < len(cleaned):
        if cleaned[i] == "{":
            try:
                obj, end = decoder.raw_decode(cleaned, i)
            except json.JSONDecodeError:
                i += 1
                continue
            if isinstance(obj, dict):
                found = obj
            i = end
        else:
            i += 1
    return found


def validate_result(obj: Optional[dict], folder: str, tab: Any) -> list[str]:
    if obj is None:
        return ["The final message holds no JSON object."]
    errors = []
    for key, types in RESULT_SCHEMA.items():
        if key not in obj:
            errors.append(f"Key '{key}' is missing.")
        elif not isinstance(obj[key], types) or (int in types and isinstance(obj[key], bool)):
            errors.append(f"Key '{key}' has the wrong type.")
    if errors:
        return errors
    if obj["folder"] != folder:
        errors.append(f"'folder' must be '{folder}'.")
    if str(obj["tab"]) != str(tab):
        errors.append(f"'tab' must be {tab}.")
    if obj["status"] not in ("parked", "blocked"):
        errors.append("'status' must be 'parked' or 'blocked'.")
    if obj["status"] == "blocked" and not (obj["blocker"] or "").strip():
        errors.append("A blocked result needs a 'blocker' reason.")
    elif obj["status"] == "blocked":
        blocker = (obj["blocker"] or "").strip()
        plain = re.sub(r"[^a-z ]", "", blocker.casefold()).strip()
        exact = plain in (QUESTIONS_BLOCKER.casefold(), ALREADY_SUBMITTED)
        coded = any(blocker == code or blocker.startswith(code + ":") for code in BLOCKER_CODES)
        if not exact and not coded:
            errors.append(f"'blocker' must start with a code: {', '.join(BLOCKER_CODES)}, "
                          f"or be the exact text \"{QUESTIONS_BLOCKER}\" or \"{ALREADY_SUBMITTED}\".")
    for item in obj["drafted"]:
        if not (isinstance(item, dict) and isinstance(item.get("q"), str) and isinstance(item.get("a"), str)):
            errors.append("Each 'drafted' item must be {\"q\": \"...\", \"a\": \"...\"}.")
            break
    questions = obj.get("questions") or []
    blocker_says = re.sub(r"[^a-z ]", "", str(obj.get("blocker") or "").casefold()).strip() == QUESTIONS_BLOCKER.casefold()
    if not isinstance(questions, list) or not all(isinstance(x, str) and x.strip() for x in questions):
        errors.append("'questions' must be a list of question texts.")
    elif any("\n" in x.strip() or len(x.strip()) > 300 for x in questions):
        errors.append("Each question must be one line of at most 300 characters: the question itself, word for word.")
    elif questions:
        # a worker with questions for the candidate has stopped for them: the job waits in Needs Attention
        obj.update({"questions": questions, "status": "blocked", "blocker": QUESTIONS_BLOCKER})
    elif blocker_says:
        errors.append("List the questions for the candidate in 'questions'.")
    else:
        obj["questions"] = []
    for key in ("filled", "open", "declarations"):
        if not all(isinstance(x, str) for x in obj[key]):
            errors.append(f"Each '{key}' item must be a string.")
    return errors


# --------------------------------------------------------------------------- helper extension


def extension_version() -> Optional[str]:
    """The version of the extension that ships with this plugin (chrome-extension/manifest.json), or None."""
    data = read_json(W.PLUGIN_ROOT / "chrome-extension" / "manifest.json", {})
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) else None


def helper_version(title: Optional[str]) -> Optional[str]:
    """The version in a "[AA on <version>] " tab title; None for "[AA on] " (an older extension) or another title."""
    match = HELPER_ON_RE.match(title or "")
    return match.group("version") if match else None
