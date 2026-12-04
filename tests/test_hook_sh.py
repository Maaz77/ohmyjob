"""scripts/hook.sh: the one entry of every hook. It must end calls that no ohmyjob rule covers without starting
Python, route the rest by agent_type, and keep the main session usable when the venv is missing."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import BASH, make_venv

REPO = Path(__file__).resolve().parents[1]
CHROME = "mcp__claude-in-chrome__computer"
NOT_SET_UP = "ohmyjob: environment missing or stale, run /ohmyjob:setup"

# Stands in for pj_hooks.py and hooks.py: reports how it was called.
STUB_SCRIPT = (
    "import json, os, sys\n"
    "print(json.dumps({'script': os.path.basename(__file__), 'argv': sys.argv[1:], 'stdin': sys.stdin.read(),\n"
    "                  'workspace': os.environ.get('OHMYJOB_WORKSPACE')}))\n"
    "sys.exit(int(os.environ.get('STUB_EXIT', '0')))\n"
)


WIN = sys.platform == "win32"
posix_only = pytest.mark.skipif(WIN, reason="needs chmod")


def same_path(found, expected):
    """Windows hands Python C:\\x, C:/x, /c/x or a \\\\localhost\\C$ share; compare the folder, not the spelling."""
    import workspace

    return Path(workspace.native_path(found)).samefile(expected)


@pytest.fixture
def plugin(tmp_path):
    """A copy of hook.sh with stub scripts next to it, like <plugin>/scripts/."""
    scripts = tmp_path / "plugin" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy2(REPO / "scripts" / "hook.sh", scripts / "hook.sh")
    for name in ("pj_hooks.py", "hooks.py"):
        (scripts / name).write_text(STUB_SCRIPT)
    return scripts / "hook.sh"


@pytest.fixture
def data(tmp_path):
    """A CLAUDE_PLUGIN_DATA whose venv python is the test interpreter."""
    make_venv(tmp_path / "data")
    return tmp_path / "data"


def base_env():
    """POSIX: nothing but PATH. Windows: the whole environment (bash and python need SYSTEMROOT and friends)."""
    if not WIN:
        return {"PATH": "/usr/bin:/bin"}
    return {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "OHMYJOB_"))}


def call(hook, event, payload, project, data=None, **env_extra):
    env = {**base_env(), **env_extra}
    if project is not None:
        env["CLAUDE_PROJECT_DIR"] = str(project)
    if data is not None:
        env["CLAUDE_PLUGIN_DATA"] = str(data)
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([BASH, str(hook), event], input=stdin, capture_output=True, text=True, env=env, timeout=60)


def hook_input(agent=None, tool="Bash", **tool_input):
    payload = {
        "session_id": "s1",
        "cwd": "/w",
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input or {"command": "ls"},
    }
    if agent is not None:
        payload = {"agent_id": "a1", "agent_type": agent, **payload}
    return payload


def routed(proc):
    """The stub's report, or None when hook.sh did not start Python."""
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else None


# --------------------------------------------------------------------------- no-ops


@pytest.mark.parametrize("event", ["guard", "handback", "snapshot", "report", "capture"])
def test_without_the_marker_it_does_nothing(plugin, data, tmp_path, event):
    (tmp_path / "plain").mkdir()
    for project in (tmp_path / "plain", tmp_path / "does-not-exist", None):
        proc = call(plugin, event, hook_input("ohmyjob:prep-master"), project, data)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


OTHER_AGENTS = ["general-purpose", "Explore", "other-plugin:worker", "ohmyjob", "ohmyjob:setup-helper"]


@pytest.mark.parametrize("agent", OTHER_AGENTS)
def test_a_chrome_snapshot_of_any_agent_reaches_hooks_py(plugin, workspace, data, agent):
    # The never-submit check needs every caller's page refs, not only the workers'.
    report = routed(call(plugin, "snapshot", hook_input(agent, tool=CHROME), workspace, data))
    assert report["script"] == "hooks.py"


@pytest.mark.parametrize("agent", OTHER_AGENTS)
@pytest.mark.parametrize("event", ["handback", "capture"])
def test_an_agent_that_is_not_an_ohmyjob_agent_is_left_alone_for_the_other_events(
    plugin, workspace, tmp_path, agent, event
):
    for data_dir in (None, tmp_path / "no-venv"):  # with or without a venv: no message either way
        proc = call(plugin, event, hook_input(agent, tool=CHROME), workspace, data_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("agent", OTHER_AGENTS)
@pytest.mark.parametrize("tool", ["Read", "Edit", "Write", "Bash", "Agent", "Skill"])
def test_an_agent_that_is_not_an_ohmyjob_agent_is_left_alone_except_for_chrome_tools(
    plugin, workspace, tmp_path, agent, tool
):
    for data_dir in (None, tmp_path / "no-venv"):
        proc = call(plugin, "guard", hook_input(agent, tool=tool), workspace, data_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("agent", OTHER_AGENTS + [None, "ohmyjob:prep-master", "ohmyjob:screen-worker"])
@pytest.mark.parametrize(
    "tool", [CHROME, "mcp__claude-in-chrome__javascript_tool", "mcp__claude-in-chrome__browser_batch"]
)
def test_every_chrome_guard_call_goes_to_hooks_py_whoever_calls(plugin, workspace, data, agent, tool):
    """Explore and every other agent have Chrome too, so the never-submit rule cannot depend on agent_type. A prep
    agent's Chrome call goes to hooks.py as well; hooks.py hands the parsed prep agent to pj_hooks.py's rules."""
    report = routed(call(plugin, "guard", hook_input(agent, tool=tool), workspace, data))
    assert report["script"] == "hooks.py"


@pytest.mark.parametrize("tool", ["Read", "Edit", "Write", "Bash", "Agent", "Skill"])
def test_the_main_session_is_left_alone_except_for_chrome_tools(plugin, workspace, data, tool):
    assert routed(call(plugin, "guard", hook_input(None, tool=tool), workspace, data)) is None
    proc = call(plugin, "guard", hook_input(None, tool=tool), workspace, None)  # no venv: still silent
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


# --------------------------------------------------------------------------- routing


@pytest.mark.parametrize(
    "event, agent, tool, script",
    [
        ("guard", "ohmyjob:prep-master", "Bash", "pj_hooks.py"),
        ("guard", "ohmyjob:screen-worker", "Read", "pj_hooks.py"),
        ("guard", "ohmyjob:resume-worker", "Edit", "pj_hooks.py"),
        ("guard", "ohmyjob:application-master", "Bash", "hooks.py"),
        ("guard", "ohmyjob:application-worker", CHROME, "hooks.py"),
        ("guard", "ohmyjob:dream-master", "Bash", "hooks.py"),
        ("guard", "ohmyjob:dream-host-worker", "Read", "hooks.py"),
        ("handback", "ohmyjob:dream-host-worker", "SubagentHandback", "hooks.py"),
        ("capture", "ohmyjob:dream-host-worker", "", "hooks.py"),
        ("guard", None, CHROME, "hooks.py"),
        ("guard", None, "mcp__claude-in-chrome__javascript_tool", "hooks.py"),
        ("handback", "ohmyjob:screen-worker", "SubagentHandback", "pj_hooks.py"),
        ("handback", "ohmyjob:resume-worker", "SubagentHandback", "pj_hooks.py"),
        ("handback", "ohmyjob:application-worker", "SubagentHandback", "hooks.py"),
        ("capture", "ohmyjob:resume-worker", "", "pj_hooks.py"),
        ("capture", "ohmyjob:application-worker", "", "hooks.py"),
        ("snapshot", "ohmyjob:application-worker", CHROME, "hooks.py"),
        ("snapshot", "ohmyjob:application-master", CHROME, "hooks.py"),  # preflight reads the master's own tabs
        ("snapshot", None, CHROME, "hooks.py"),  # the main session: its refs feed the never-submit check
        ("snapshot", "ohmyjob:screen-worker", CHROME, "hooks.py"),
    ],
)
def test_a_call_is_routed_by_agent_type(plugin, workspace, data, event, agent, tool, script):
    payload = hook_input(agent, tool=tool)
    report = routed(call(plugin, event, payload, workspace, data))
    assert report["script"] == script
    assert report["argv"] == [event]
    assert json.loads(report["stdin"]) == payload  # Python gets the JSON that bash read


@pytest.mark.parametrize(
    "event, agent, tool",
    [
        ("handback", None, "SubagentHandback"),
        ("capture", None, ""),
        ("bogus", "ohmyjob:application-worker", CHROME),
        ("", "ohmyjob:application-worker", CHROME),
    ],
)
def test_other_calls_do_not_start_python(plugin, workspace, data, event, agent, tool):
    assert routed(call(plugin, event, hook_input(agent, tool=tool), workspace, data)) is None


ALL_AGENTS = [
    None,
    "ohmyjob:prep-master",
    "ohmyjob:screen-worker",
    "ohmyjob:resume-worker",
    "ohmyjob:application-master",
    "ohmyjob:application-worker",
    "Explore",
    "other:thing",
]


@pytest.mark.parametrize("agent", ALL_AGENTS)
def test_capture_is_routed_exactly_like_handback(plugin, workspace, data, agent):
    """Workers report through SubagentHandback only in auto mode; in Manual and -p mode the report is the last message
    that SubagentStop carries. Both reach the same script."""
    handback = routed(call(plugin, "handback", hook_input(agent, tool="SubagentHandback"), workspace, data))
    capture = routed(call(plugin, "capture", hook_input(agent, tool=""), workspace, data))
    assert (handback and handback["script"]) == (capture and capture["script"])
    assert (capture is None) == (agent not in ALL_AGENTS[1:6])


@pytest.mark.parametrize(
    "project",
    ["/", "//", "/nonexistent/deep/folder/"] + ([] if WIN else ["relative", ".", "a/b"]),
)
def test_a_project_dir_outside_any_workspace_ends_quietly(plugin, data, project):
    proc = call(plugin, "guard", hook_input("ohmyjob:prep-master"), project, data)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("start", ["relative", ".", "a/b"])
def test_a_relative_start_folder_is_denied_by_the_guard_on_windows_and_no_workspace_elsewhere(plugin, data, start):
    """Windows: a start folder that cannot be searched denies the call (the guard never fails open). macOS and Linux:
    it is no workspace."""
    payload = hook_input("ohmyjob:prep-master")
    for project, cwd in ((start, "/w"), (None, start)):
        payload["cwd"] = cwd
        proc = call(plugin, "guard", payload, project, data)
        if WIN:
            assert (proc.returncode, proc.stdout) == (2, ""), (project, cwd)
            assert "start folder" in proc.stderr
        else:
            assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", ""), (project, cwd)


@pytest.mark.parametrize("event", ["report", "capture", "snapshot", "handback"])
@pytest.mark.parametrize("start", ["relative", ".", "a/b"])
def test_a_relative_start_folder_is_no_workspace_for_every_other_event(plugin, data, start, event):
    """Only the guard blocks: exit 2 on Stop-type events would mean "keep going"."""
    payload = hook_input("ohmyjob:prep-master")
    for project, cwd in ((start, "/w"), (None, start)):
        payload["cwd"] = cwd
        proc = call(plugin, event, payload, project, data)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", ""), (project, cwd)


@pytest.mark.skipif(not WIN, reason="UNC start folders only exist on Windows")
def test_a_unc_start_folder_that_cygpath_cannot_convert_is_denied_by_the_guard(plugin, data, tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "cygpath").write_text("#!/bin/sh\nexit 1\n")
    payload = hook_input("ohmyjob:prep-master")
    proc = call(plugin, "guard", payload, "\\\\server\\share", data, PATH=f"{fake}{os.pathsep}{os.environ['PATH']}")
    assert (proc.returncode, proc.stdout) == (2, "")
    assert "start folder" in proc.stderr
    assert (
        call(
            plugin, "report", payload, "\\\\server\\share", data, PATH=f"{fake}{os.pathsep}{os.environ['PATH']}"
        ).returncode
        == 0
    )


def drive_forms(folder):
    """The same folder as Claude Code on Windows may write it: C:\\x, C:/x, /c/x, lower-case drive, UNC share."""
    text = str(folder)
    drive, rest = text[0], text[2:].replace("\\", "/")
    return [
        text,
        f"{drive}:{rest}",
        f"/{drive.lower()}{rest}",
        f"{drive.lower()}:{rest.replace('/', chr(92))}",
        f"{chr(92) * 2}localhost{chr(92)}{drive}${rest.replace('/', chr(92))}",
    ]


@pytest.mark.skipif(not WIN, reason="drive-letter and UNC start folders only exist on Windows")
def test_every_windows_path_form_finds_the_workspace_and_routes_a_chrome_call(plugin, workspace, data):
    inner = workspace / "Applications"
    inner.mkdir(exist_ok=True)
    for form in drive_forms(inner):
        # as CLAUDE_PROJECT_DIR (raw) and as the stdin cwd (json.dumps escapes every backslash)
        for project, cwd in ((form, "/w"), (None, form)):
            payload = hook_input("ohmyjob:application-worker", tool=CHROME)
            payload["cwd"] = cwd
            report = routed(call(plugin, "guard", payload, project, data))
            assert report["script"] == "hooks.py" and same_path(report["workspace"], workspace), (project, cwd)


@pytest.mark.parametrize("agent", [None, "Explore", "ohmyjob:application-worker"])
def test_a_powershell_call_that_no_rule_covers_does_not_start_python(plugin, workspace, data, agent):
    """bash sends PowerShell exactly as Bash: only Chrome tools and the ohmyjob agents reach Python."""
    report = routed(call(plugin, "guard", hook_input(agent, tool="PowerShell", command="dir"), workspace, data))
    assert (report is None) == (agent != "ohmyjob:application-worker")


def test_report_starts_python_only_when_a_report_is_waiting(plugin, workspace, data):
    assert routed(call(plugin, "report", {"hook_event_name": "Stop"}, workspace, data)) is None
    (workspace / ".ohmyjob").mkdir()
    (workspace / ".ohmyjob" / "last_report.txt").write_text("table")
    report = routed(call(plugin, "report", {"hook_event_name": "Stop"}, workspace, data))
    assert (report["script"], report["argv"]) == ("hooks.py", ["report"])


def test_claude_started_in_a_subfolder_of_the_workspace_still_finds_it(plugin, workspace, data):
    inner = workspace / "Applications" / "4399000001_Lumenfield-Logistics_Operations-Analyst"
    report = routed(call(plugin, "guard", hook_input("ohmyjob:application-worker", tool=CHROME), inner, data))
    assert report["script"] == "hooks.py" and same_path(report["workspace"], str(workspace))
    (workspace / ".ohmyjob").mkdir()
    (workspace / ".ohmyjob" / "last_report.txt").write_text("table")
    assert routed(call(plugin, "report", {"hook_event_name": "Stop"}, inner, data))["script"] == "hooks.py"
    proc = call(plugin, "guard", hook_input("ohmyjob:prep-master"), inner, None)  # and it is denied without a venv
    assert proc.returncode == 2


def test_the_workspace_found_by_bash_is_the_one_python_gets(plugin, workspace, data):
    report = routed(
        call(plugin, "guard", hook_input("ohmyjob:prep-master"), workspace, data, OHMYJOB_WORKSPACE="/stale")
    )
    assert same_path(report["workspace"], workspace)


def test_the_exit_code_of_python_is_the_exit_code_of_the_hook(plugin, workspace, data):
    proc = call(plugin, "guard", hook_input("ohmyjob:prep-master"), workspace, data, STUB_EXIT="2")
    assert proc.returncode == 2


def test_formatting_of_the_json_does_not_matter(plugin, workspace, data):
    pretty = json.dumps(hook_input("ohmyjob:resume-worker"), indent=4).replace('"agent_type":', '"agent_type"  :\n  ')
    assert routed(call(plugin, "guard", pretty, workspace, data))["script"] == "pj_hooks.py"
    pretty = json.dumps(hook_input("ohmyjob:resume-worker", tool=CHROME), indent=4).replace(
        '"tool_name":', '"tool_name"\t:\n '
    )
    assert routed(call(plugin, "guard", pretty, workspace, data))["script"] == "hooks.py"


@pytest.mark.parametrize("stdin", ["", "not json", "{}", '{"cwd": "/w"}'])
def test_a_guard_call_with_no_readable_tool_name_inside_a_workspace_is_denied(plugin, workspace, data, stdin):
    proc = call(plugin, "guard", stdin, workspace, data)
    assert proc.returncode == 2 and "tool_name" in proc.stderr and proc.stdout == ""
    assert routed(call(plugin, "report", stdin, workspace, data)) is None  # other events are not guards
    outside = call(plugin, "guard", stdin, None, data)
    assert (outside.returncode, outside.stderr) == (0, "")


def test_agent_type_or_tool_name_inside_a_string_value_cannot_steer_the_routing(plugin, workspace, data):
    """The real keys come LAST here, so a pattern that took the first match would be fooled."""
    for tool_input in (
        {"file_path": "x", "note": '"agent_type":"ohmyjob:prep-master"'},
        {"command": f'echo "tool_name":"{CHROME}"'},
    ):
        forged = {
            "session_id": "s1",
            "cwd": "/w",
            "tool_input": tool_input,
            "tool_name": "Bash",
            "hook_event_name": "PreToolUse",
        }
        assert routed(call(plugin, "guard", forged, workspace, data)) is None
    # a Chrome call with the real keys last and a nested spoof first: the first match would be "Read"
    forged = (
        '{"tool_input":{"tool_name":"Read","agent_type":"ohmyjob:resume-worker"},'
        f'"cwd":"/w","tool_name":"{CHROME}"}}'
    )
    assert routed(call(plugin, "guard", forged, workspace, data))["script"] == "hooks.py"


def test_a_spoofed_key_in_a_nested_object_never_switches_a_guard_off(plugin, workspace, data):
    """browser_batch-like tools take extra keys, so an object in tool_input can hold a real-looking agent_type or
    tool_name. Spoofing is checked for both directions and both key orders."""

    def raw(top, nested, nested_first):
        pieces = [f'"tool_input":{json.dumps(nested)}', ",".join(f'"{k}":"{v}"' for k, v in top.items())]
        return "{" + ",".join(pieces if nested_first else pieces[::-1]) + "}"

    for nested_first in (True, False):
        # main session Chrome call, spoofed "other agent": still guarded
        top = {"tool_name": "mcp__claude-in-chrome__browser_batch", "cwd": "/w"}
        for agent in ("x", "Explore", "ohmyjob:resume-worker"):
            report = routed(call(plugin, "guard", raw(top, {"agent_type": agent}, nested_first), workspace, data))
            assert report["script"] == "hooks.py"
        # an ohmyjob worker's call, spoofed "main session" or another worker: the real agent still gets its script
        top = {"agent_type": "ohmyjob:prep-master", "tool_name": "Bash", "cwd": "/w"}
        nested = {"agent_type": "", "tool_name": "Read"}
        assert routed(call(plugin, "guard", raw(top, nested, nested_first), workspace, data))["script"] == "pj_hooks.py"
        top = {"agent_type": "ohmyjob:application-worker", "tool_name": "Bash", "cwd": "/w"}
        nested = {"agent_type": "x"}
        assert routed(call(plugin, "guard", raw(top, nested, nested_first), workspace, data))["script"] == "hooks.py"
        # a spoofed Chrome tool name costs one Python start and nothing else
        top = {"tool_name": "Read", "cwd": "/w"}
        nested = {"tool_name": CHROME}
        assert routed(call(plugin, "guard", raw(top, nested, nested_first), workspace, data))["script"] == "hooks.py"


def test_claude_started_outside_the_workspace_is_found_by_the_stdin_cwd(plugin, workspace, data, tmp_path):
    """CLAUDE_PROJECT_DIR is the folder Claude started in; the pipeline may run after a cd into the workspace."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    inner = workspace / "Applications"
    payload = hook_input("ohmyjob:application-worker", tool=CHROME)
    for project in (elsewhere, None):
        payload["cwd"] = str(inner)
        report = routed(call(plugin, "guard", payload, project, data))
        assert report["script"] == "hooks.py" and same_path(report["workspace"], str(workspace))
    payload["cwd"] = str(elsewhere)  # and a cwd outside any workspace still ends quietly
    proc = call(plugin, "guard", payload, elsewhere, data)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.fixture
def project(tmp_path, workspace):
    """A project folder as setup leaves it: the workspace is its subfolder ohmyjob/."""
    folder = tmp_path / "project"
    folder.mkdir()
    workspace.rename(folder / "ohmyjob")
    (folder / "notes").mkdir()
    return folder


INNER = ["ohmyjob", "ohmyjob/Applications", "ohmyjob/Applications/4399000001_Lumenfield-Logistics_Operations-Analyst"]


@pytest.mark.parametrize("start", [".", "notes"] + INNER)
def test_the_workspace_is_the_ohmyjob_folder_of_the_project(plugin, project, data, start):
    """Claude starts in the project folder (or a folder in it); the stdin cwd can be inside ohmyjob/ too."""
    payload = hook_input("ohmyjob:application-worker", tool=CHROME)
    payload["cwd"] = str(project / start)
    for project_dir in (project / start, None, project.parent):  # from CLAUDE_PROJECT_DIR, else from the stdin cwd
        report = routed(call(plugin, "guard", payload, project_dir, data))
        assert report["script"] == "hooks.py" and same_path(report["workspace"], str(project / "ohmyjob")), project_dir


def test_a_report_waiting_in_the_ohmyjob_folder_is_shown_from_the_project_folder(plugin, project, data):
    (project / "ohmyjob" / ".ohmyjob").mkdir()
    (project / "ohmyjob" / ".ohmyjob" / "last_report.txt").write_text("table")
    report = routed(call(plugin, "report", {"hook_event_name": "Stop", "cwd": str(project)}, project, data))
    assert report["script"] == "hooks.py" and same_path(report["workspace"], str(project / "ohmyjob"))


def test_a_project_folder_without_the_workspace_marker_is_no_workspace(plugin, data, tmp_path):
    project = tmp_path / "project"
    (project / "ohmyjob" / "Applications").mkdir(parents=True)  # an ohmyjob/ folder without ohmyjob.json
    other = tmp_path / "other"
    other.mkdir()
    (other / "ohmyjob").write_text("a file, not the folder")
    for start in (project, project / "ohmyjob", project / "ohmyjob" / "Applications", other):
        payload = hook_input("ohmyjob:prep-master")
        payload["cwd"] = str(start)
        for project_dir in (start, None):
            proc = call(plugin, "guard", payload, project_dir, data)
            assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", ""), (start, project_dir)


def test_a_folder_with_its_own_marker_wins_over_its_ohmyjob_subfolder(plugin, data, tmp_path):
    outer = tmp_path / "outer"
    (outer / "ohmyjob").mkdir(parents=True)
    (outer / "ohmyjob.json").write_text("{}")
    (outer / "ohmyjob" / "ohmyjob.json").write_text("{}")
    for start, expected in ((outer, outer), (outer / "ohmyjob", outer / "ohmyjob")):
        report = routed(call(plugin, "guard", hook_input("ohmyjob:prep-master"), start, data))
        assert same_path(report["workspace"], expected)


def test_the_python_hooks_find_the_workspace_by_the_same_rule(project, tmp_path, monkeypatch):
    """hooks.py and pj_hooks.py re-derive the workspace from the PARSED top-level cwd (else CLAUDE_PROJECT_DIR) with
    workspace.find_workspace; the workspace hook.sh exports is only a candidate."""
    import hooks
    import pj_hooks

    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    expected = (project / "ohmyjob").resolve()
    plain = tmp_path / "plain"
    plain.mkdir()
    for find in (hooks.find_workspace, pj_hooks.workspace_for):
        for start in [".", "notes"] + INNER:
            assert find({"cwd": str(project / start)}) == expected, (find, start)
        assert find({"cwd": str(plain)}) is None
        assert find({"cwd": str(plain), "tool_input": {"cwd": str(project)}}) is None  # a nested cwd is no start
        assert find({"cwd": "relative/path"}) is None
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project / "notes"))
        assert find({"cwd": str(plain)}) == expected
        monkeypatch.delenv("CLAUDE_PROJECT_DIR")


def test_hooks_py_loads_its_modules_for_the_workspace_it_found(project, tmp_path):
    """find_workspace() imports workspace while OHMYJOB_WORKSPACE still names hook.sh's candidate; load_modules() must
    reload it, so the paths of every module point into the workspace of the parsed cwd."""
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "ohmyjob.json").write_text("{}")
    code = (
        "import json, os, sys\n"
        "import hooks\n"
        "root = hooks.find_workspace({'cwd': sys.argv[1]})\n"
        "os.environ['OHMYJOB_WORKSPACE'] = str(root)\n"
        "hooks.load_modules()\n"
        "print(json.dumps([str(root), str(hooks.W.ROOT), str(hooks.L.PROFILE)]))\n"
    )
    env = {**base_env(), "PYTHONPATH": str(REPO / "scripts"), "OHMYJOB_WORKSPACE": str(candidate)}
    proc = subprocess.run(
        [sys.executable, "-c", code, str(project / "notes")], capture_output=True, text=True, env=env, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    root = str((project / "ohmyjob").resolve())
    assert json.loads(proc.stdout) == [root, root, str(Path(root) / "Profile.md")]


def test_a_big_page_snapshot_arrives_whole(plugin, workspace, data):
    payload = hook_input("ohmyjob:application-worker", tool=CHROME)
    payload["tool_response"] = "line of page text\n" * 30000  # about 500 KB
    report = routed(call(plugin, "snapshot", payload, workspace, data))
    assert json.loads(report["stdin"]) == payload


# --------------------------------------------------------------------------- no venv


@pytest.mark.parametrize(
    "agent",
    [
        "ohmyjob:prep-master",
        "ohmyjob:screen-worker",
        "ohmyjob:resume-worker",
        "ohmyjob:application-master",
        "ohmyjob:application-worker",
    ],
)
@pytest.mark.parametrize("data_dir", ["unset", "empty"])
def test_without_a_venv_an_ohmyjob_agent_is_denied(plugin, workspace, tmp_path, agent, data_dir):
    data = None if data_dir == "unset" else tmp_path / "empty-data"
    for event in ("guard", "handback"):
        proc = call(plugin, event, hook_input(agent), workspace, data)
        assert proc.returncode == 2
        assert proc.stderr.strip() == NOT_SET_UP
        assert proc.stdout == ""


@pytest.mark.parametrize("agent", ["Explore", "general-purpose"])
def test_without_a_venv_any_agent_is_denied_its_chrome_calls_but_not_its_other_calls(plugin, workspace, agent):
    proc = call(plugin, "guard", hook_input(agent, tool=CHROME), workspace, None)
    assert (proc.returncode, proc.stderr.strip(), proc.stdout) == (2, NOT_SET_UP, "")
    assert call(plugin, "guard", hook_input(agent, tool="Bash"), workspace, None).returncode == 0


def test_an_unset_or_empty_plugin_data_is_no_venv(plugin, workspace):
    """An unset CLAUDE_PLUGIN_DATA must not turn the venv into /venv/bin/python."""
    for kwargs in ({}, {"CLAUDE_PLUGIN_DATA": ""}):
        env = {**base_env(), "CLAUDE_PROJECT_DIR": str(workspace), **kwargs}
        proc = subprocess.run(
            [BASH, str(plugin), "guard"],
            input=json.dumps(hook_input("ohmyjob:prep-master")),
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert (proc.returncode, proc.stderr.strip()) == (2, NOT_SET_UP)


def test_without_a_venv_the_main_session_gets_a_message_for_chrome_calls_and_is_not_blocked(plugin, workspace):
    proc = call(plugin, "guard", hook_input(None, tool=CHROME), workspace, None)
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == {"systemMessage": NOT_SET_UP}


@pytest.mark.parametrize(
    "event, agent", [("snapshot", "ohmyjob:application-worker"), ("capture", "ohmyjob:resume-worker")]
)
def test_without_a_venv_the_other_events_only_warn(plugin, workspace, event, agent):
    proc = call(plugin, event, hook_input(agent, tool=CHROME), workspace, None)
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == {"systemMessage": NOT_SET_UP}


@posix_only
def test_a_venv_python_that_is_not_executable_counts_as_missing(plugin, workspace, data):
    (data / "venv" / "bin" / "python").chmod(0o644)
    assert call(plugin, "guard", hook_input("ohmyjob:prep-master"), workspace, data).returncode == 2


# --------------------------------------------------------------------------- the shipped files


@posix_only
@pytest.mark.parametrize("path", ["bin/ohmyjob", "scripts/hook.sh", "scripts/pii_gate.sh"])
def test_entry_points_are_executable(path):
    assert os.access(REPO / path, os.X_OK)


def test_hooks_json_runs_hook_sh_for_each_event():
    hooks = json.loads((REPO / "hooks" / "hooks.json").read_text())["hooks"]
    assert set(hooks) == {"PreToolUse", "PostToolUse", "Stop", "SubagentStop"}
    events = []
    for groups in hooks.values():
        for group in groups:
            for hook in group["hooks"]:
                # shell form (ADR 0005): no args; on Windows Claude Code runs it in Git Bash, where a bare `bash` could
                # be the WSL launcher
                assert "args" not in hook
                match = re.fullmatch(
                    r'"\$\{BASH:-bash\}" "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/hook\.sh" (\w+)', hook["command"]
                )
                assert match, hook["command"]
                events.append(match[1])
    assert sorted(events) == ["capture", "guard", "handback", "report", "snapshot"]
    guard = hooks["PreToolUse"][0]
    assert re.search(guard["matcher"], "PowerShell")
    assert guard["hooks"][0]["onFailure"] == "block"
    for tool in (CHROME, "Read", "Edit", "Write", "Bash", "Agent"):
        assert re.search(guard["matcher"], tool), tool
    for tool in ("Grep", "Skill", "ToolSearch", "SubagentHandback"):
        assert not re.search(guard["matcher"], tool), tool
    stop = hooks["SubagentStop"][0]["matcher"]
    for agent in ("ohmyjob:application-worker", "ohmyjob:screen-worker", "ohmyjob:resume-worker"):
        assert re.search(stop, agent)
    for agent in ("ohmyjob:application-master", "ohmyjob:prep-master", "application-worker", "x-ohmyjob:resume-worker"):
        assert not re.search(stop, agent)


@posix_only
def test_each_hooks_json_command_run_by_sh_behaves_like_bash_hook_sh(plugin, workspace, data, tmp_path):
    """Claude Code may run a shell-form hook through `/bin/sh -c`; on macOS `$BASH` is then /bin/sh, so hook.sh runs as
    bash in POSIX mode. It must decide exactly as the plain `bash hook.sh <event>` of the old exec form."""
    hooks = json.loads((REPO / "hooks" / "hooks.json").read_text())["hooks"]
    commands = [h["command"] for groups in hooks.values() for g in groups for h in g["hooks"]]
    outside = tmp_path / "outside"
    outside.mkdir()
    payload = json.dumps(hook_input("ohmyjob:application-worker", tool=CHROME))
    for command in commands:
        event = command.split()[-1]
        for project in (workspace, outside):
            env = {**base_env(), "CLAUDE_PROJECT_DIR": str(project), "CLAUDE_PLUGIN_DATA": str(data)}
            env["CLAUDE_PLUGIN_ROOT"] = str(plugin.parent.parent)
            via_sh = subprocess.run(
                ["/bin/sh", "-c", command], input=payload, capture_output=True, text=True, env=env, timeout=60
            )
            direct = call(plugin, event, payload, project, data)
            assert (via_sh.returncode, via_sh.stdout, via_sh.stderr) == (
                direct.returncode,
                direct.stdout,
                direct.stderr,
            ), (command, project)
            if project == workspace and event in ("guard", "snapshot"):
                assert json.loads(via_sh.stdout)["script"] == "hooks.py"  # it really ran Python, not just exited
