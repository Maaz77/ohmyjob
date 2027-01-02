"""A stand-in for `claude_agent_sdk`, put ahead of the real one on the runner process's import path (PYTHONPATH).

It plays the scenario in the JSON file named by $FAKE_SDK_SCENARIO and appends what the runner did to the JSON-lines
file named by $FAKE_SDK_LOG: the client options, queries, can_use_tool outcomes, interrupt and disconnect.

Scenario: {"commands": [...] | "commands_by_client": [[...], ...], "steps": [...]}. Steps:
  {"init": [plugin names]}  {"assistant": [blocks], "parent": id, "error": ..}  {"user": [texts], "parent": id}
  {"result": {...}}  {"task": "started"|"completed"|.., "id": .., "via": "updated", "task_type": ..}  {"hook": event, "output": ..}  {"limit": {...}}
  {"system": subtype}  {"permission": {"tool": .., "input": .., "agent_id": ..}}  {"raise": text}  {"hang": true}
  {"sleep": seconds}
A block is {"text": ..} or {"tool": name, "input": ..}.
"""

import asyncio
import json
import os
import sys
from dataclasses import dataclass, field

sys.modules["__main__"].FOLLOW_UP_S = 0.5  # the runner is __main__: a shorter wait for a follow-up turn in tests


@dataclass
class TextBlock:
    text: str


@dataclass
class ToolUseBlock:
    name: str
    input: dict
    id: str = "t"


@dataclass
class ToolResultBlock:
    content: object
    tool_use_id: str = "t"


@dataclass
class AssistantMessage:
    content: list
    parent_tool_use_id: str | None = None
    error: str | None = None


@dataclass
class UserMessage:
    content: list
    parent_tool_use_id: str | None = None


@dataclass
class ResultMessage:
    subtype: str = "success"
    is_error: bool = False
    result: str | None = None
    errors: list | None = None
    total_cost_usd: float | None = None
    num_turns: int = 1


@dataclass
class SystemMessage:
    subtype: str
    data: dict = field(default_factory=dict)


class TaskStartedMessage(SystemMessage):
    pass


class TaskNotificationMessage(SystemMessage):
    pass


class TaskUpdatedMessage(SystemMessage):
    pass


class HookEventMessage(SystemMessage):
    pass


@dataclass
class RateLimitInfo:
    status: str
    resets_at: int | None = None
    rate_limit_type: str | None = None
    utilization: float | None = None


@dataclass
class RateLimitEvent:
    rate_limit_info: RateLimitInfo


@dataclass
class ToolPermissionContext:
    agent_id: str | None = None


@dataclass
class PermissionResultAllow:
    updated_input: dict | None = None
    behavior: str = "allow"


@dataclass
class PermissionResultDeny:
    message: str = ""
    behavior: str = "deny"


class ClaudeAgentOptions:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def log(**entry):
    with open(os.environ["FAKE_SDK_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def scenario():
    with open(os.environ["FAKE_SDK_SCENARIO"], encoding="utf-8") as f:
        return json.load(f)


CLIENTS = []  # every client the runner made, in order
STEP_KEYS = ("parent", "id", "output", "error", "via", "task_type")  # a step's own kind is its one other key


class ClaudeSDKClient:
    def __init__(self, options):
        self.options = options
        self.index = len(CLIENTS)
        CLIENTS.append(self)
        opts = {k: v for k, v in options.__dict__.items() if k != "can_use_tool"}
        log(client=self.index, options=opts)

    async def connect(self):
        log(client=self.index, call="connect")

    async def get_server_info(self):
        sc = scenario()
        names = sc["commands_by_client"][self.index] if "commands_by_client" in sc else sc.get("commands", [])
        return {"commands": [{"name": n} for n in names]}

    async def query(self, text):
        log(client=self.index, call="query", text=text)

    async def interrupt(self):
        log(client=self.index, call="interrupt")

    async def disconnect(self):
        log(client=self.index, call="disconnect")

    async def receive_messages(self):
        for step in scenario()["steps"]:
            ((kind, v),) = [(k, v) for k, v in step.items() if k not in STEP_KEYS]
            parent = step.get("parent")
            if kind == "init":
                yield SystemMessage("init", {"plugins": [{"name": n} for n in v]})
            elif kind == "assistant":
                blocks = [TextBlock(b["text"]) if "text" in b else ToolUseBlock(b["tool"], b["input"]) for b in v]
                yield AssistantMessage(blocks, parent, step.get("error"))
            elif kind == "user":
                yield UserMessage([ToolResultBlock(t) for t in v], parent)
            elif kind == "result":
                yield ResultMessage(**v)
            elif kind == "task":
                data = {"task_id": step["id"], "description": "d", "subagent_type": "w", "status": v}
                data["task_type"] = step.get("task_type", "local_bash")
                if v == "started":
                    yield TaskStartedMessage("task_started", data)
                elif step.get("via") == "updated":
                    yield TaskUpdatedMessage("task_updated", {"task_id": step["id"], "patch": {"status": v}})
                else:
                    yield TaskNotificationMessage("task_notification", data)
            elif kind == "hook":
                yield HookEventMessage("hook_response", {"hook_event": v, "output": step["output"]})
            elif kind == "limit":
                yield RateLimitEvent(RateLimitInfo(**v))
            elif kind == "system":
                yield SystemMessage(v)
            elif kind == "permission":
                ctx = ToolPermissionContext(agent_id=v.get("agent_id"))
                out = await self.options.can_use_tool(v["tool"], v["input"], ctx)
                log(client=self.index, call="permission", tool=v["tool"], outcome=out.__dict__)
            elif kind == "raise":
                raise RuntimeError(v)
            elif kind == "sleep":
                await asyncio.sleep(v)
            elif kind == "hang":
                await asyncio.Event().wait()
        await asyncio.Event().wait()  # like the real stream: it never ends by itself
