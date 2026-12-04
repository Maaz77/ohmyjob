"""The one home of what tests share: fixtures, base classes and constants. Test modules import them from here.
`workspace` is a private copy of tests/fixtures/workspace (the fictional "Alex Example").

Scripts read their paths when they are imported, so code that needs a workspace runs in a subprocess that inherits
OHMYJOB_WORKSPACE from this fixture (the functions that take `root` can be called in the test process).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
# Git's bash. A bare "bash" in a no-shell spawn finds System32's WSL launcher first on Windows; PATH order does not.
BASH = shutil.which("bash") or "bash"


def pytest_configure(config):
    """The early liveness check asks real sites: off in every test (a test that wants it unsets this and stubs the fetch)."""
    os.environ["OHMYJOB_NO_LIVENESS"] = "1"


FIXTURE_WORKSPACE = Path(__file__).parent / "fixtures" / "workspace"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    shutil.copytree(FIXTURE_WORKSPACE, root)
    for name in ("Pending-Review", "Needs-Attention", "Submitted"):
        (root / name).mkdir()
    monkeypatch.setenv("OHMYJOB_WORKSPACE", str(root))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return root


# --------------------------------------------------------------------------- shared by tests/test_*.py

FAKE_COMPILE = """import os, sys
from pathlib import Path
pdf, yaml_file = sys.argv[1], sys.argv[2]
pages = int(os.environ.get("FAKE_PAGES", "1"))
Path(pdf).write_bytes(b"%PDF-1.4 fake")
print(f"Done: {pdf}, the document is {pages} pages")
"""

# Stands in for WS-A's resume_build: the same names, no LaTeX.
FAKE_RESUME_BUILD = """import json, os, re
from pathlib import Path
BULLET_BUDGET = 125
SKILLS_BUDGET = 120
def rendered_len(text):
    return len(" ".join(re.sub(r"\\*\\*", "", str(text)).replace("\\\\", "").split()))
def build(role_yaml, out_pdf, *, max_pages=None, paper=None):
    Path(os.environ["FAKE_BUILD_LOG"]).write_text(json.dumps([str(role_yaml), str(out_pdf), max_pages, paper]))
    if os.environ.get("FAKE_BUILD_RAISE"):
        import subprocess
        raise subprocess.TimeoutExpired("lualatex", 180)
    pages = int(os.environ.get("FAKE_PAGES", "1"))
    if max_pages and pages > max_pages:
        return "OVERFLOW", pages, ""
    Path(out_pdf).write_bytes(b"%PDF fake")
    return "OK", pages, ""
"""

OPS, COORD = "Operations-Analyst.pdf", "Project-Coordinator.pdf"
QUILLON_KEY = "969845171025937"


def job_md(
    url: str,
    company: str,
    title: str,
    location: str = "Berlin, Germany",
    score: str = "",
    resume: str = "",
    bold: bool = False,
) -> str:
    def line(k: str, v: str) -> str:
        return f"- **{k}:** {v}" if bold else f"- {k}: {v}"

    return "\n".join(
        [
            "# Job Discovery & Scoring",
            "",
            "## 1. Overview",
            line("Job Title", title),
            line("Company", company),
            line("Job URL", url),
            line("Source", "linkedin"),
            line("Date Found", "2026-10-20 09:00"),
            line("Location", location),
            line("Match Score", score),
            line("Matched Resume", resume),
            "",
            "## 2. Job Description",
            "",
            "We need someone who builds weekly reports in SQL and Power BI.",
            "",
            "## 3. Match Reasoning and Discussions",
            "",
            "### Why Matched?",
            "",
            "### Gaps?",
            "",
        ]
    )


def make_pdf(text: str, pages: int = 1) -> bytes:
    """A PDF of `pages` pages whose text pypdf can read back (no LaTeX)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    kids = " ".join(f"{5 + i} 0 R" for i in range(pages))
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    objs += [
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 3 0 R /Resources << /Font << /F1 4 0 R >> >> >>"
    ] * pages
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)


class Env:
    def __init__(self, root: Path, tmp: Path):
        self.root, self.tmp = root, tmp
        for name in (OPS, COORD):
            (root / "Default_Resume_Files" / name).write_bytes(make_pdf("Resume"))
        shutil.rmtree(root / "Applications")
        (root / "Applications").mkdir()
        from tracker import Tracker

        Tracker.create(root / "Job_Tracker.xlsx")
        fake = tmp / "fake_compile.py"
        fake.write_text(FAKE_COMPILE, encoding="utf-8")
        self.fakedir = tmp / "fakebuild"
        self.fakedir.mkdir()
        (self.fakedir / "resume_build.py").write_text(FAKE_RESUME_BUILD, encoding="utf-8")
        self.env = {
            **os.environ,
            "OHMYJOB_WORKSPACE": str(root),
            "PYTHONPATH": f"{self.fakedir}{os.pathsep}{SCRIPTS}",
            "PJ_COMPILE_CMD": f"{sys.executable} {fake}",
            "FAKE_BUILD_LOG": str(tmp / "build.log"),
        }
        self.env.pop("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", None)
        self.env.pop("CLAUDE_PROJECT_DIR", None)

    def folder(self, job_id: str, company: str, title: str, url: str | None = None, **kw) -> Path:
        url = url or f"https://www.linkedin.com/jobs/view/{job_id}"
        path = self.root / "Applications" / f"{job_id}_{company.replace(' ', '-')}_{title.replace(' ', '-')}"
        path.mkdir()
        (path / "job.md").write_text(job_md(url, company, title, **kw), encoding="utf-8")
        return path

    def row(self, job_id: str, company: str, title: str, status: str, url: str | None = None) -> None:
        import tracker as T

        t = T.Tracker(self.root / "Job_Tracker.xlsx")
        t.add_row(
            {
                "Job URL": url or f"https://www.linkedin.com/jobs/view/{job_id}",
                "Company": company,
                "Job Title": title,
                "Status": status,
            }
        )
        t.save()

    def rows(self) -> dict:
        import tracker as T

        return {r["_key"]: r for r in T.Tracker(self.root / "Job_Tracker.xlsx").rows()}

    def run(self, code: str, *args: str, env: dict | None = None, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-c", code, *args],
            input=stdin,
            capture_output=True,
            text=True,
            env=env or self.env,
            cwd=self.root,
        )

    def pj(self, *args: str, env: dict | None = None) -> str:
        proc = self.run("import sys, pj; pj.main(sys.argv[1:])", *args, env=env)
        assert proc.stderr == "", proc.stderr
        return proc.stdout.strip()

    def hook(self, command: str, payload: dict, env: dict | None = None) -> subprocess.CompletedProcess:
        payload = {"session_id": "s1", "cwd": str(self.root), **payload}
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "pj_hooks.py"), command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env or self.env,
            cwd=self.root,
        )

    def guard(self, agent: str, agent_id: str, tool: str, ti: dict) -> subprocess.CompletedProcess:
        return self.hook("guard", {"agent_type": agent, "agent_id": agent_id, "tool_name": tool, "tool_input": ti})

    def bind(self, agent: str, agent_id: str, brief: str) -> None:
        proc = self.guard(agent, agent_id, "Read", {"file_path": brief})
        assert proc.returncode == 0, proc.stderr

    def report(self, agent: str, agent_id: str, obj: dict, how: str = "handback") -> subprocess.CompletedProcess:
        if how == "handback":
            return self.hook(
                "handback",
                {
                    "agent_type": agent,
                    "agent_id": agent_id,
                    "tool_name": "SubagentHandback",
                    "tool_input": {"message": json.dumps(obj)},
                },
            )
        text = "Here is my report:\n" + json.dumps(obj) if obj else None
        return self.hook(
            "capture",
            {
                "agent_type": agent,
                "agent_id": agent_id,
                "hook_event_name": "SubagentStop",
                "last_assistant_message": text,
            },
        )

    def workers(self, out: str) -> list[tuple[str, str]]:
        return [re.match(r"^job=(\d+) brief=(.+)$", w["prompt"]).groups() for w in json.loads(out)["workers"]]

    def run_dir(self) -> Path:
        base = self.root / ".ohmyjob" / "run" / "prep"
        return base / (base / "CURRENT").read_text().strip()

    def edit_state(self, fn) -> None:
        path = self.run_dir() / "state.json"
        state = json.loads(path.read_text())
        fn(state)
        path.write_text(json.dumps(state))


@pytest.fixture
def pe(workspace, tmp_path):
    return Env(workspace, tmp_path)


SCREEN = "ohmyjob:screen-worker"
MASTER = "ohmyjob:prep-master"
MATCH = {
    "junk": False,
    "agency": False,
    "dealbreaker": None,
    "matched_resume": OPS,
    "why": ["SQL and Power BI reporting"],
    "gaps": ["- Fewer years than asked"],
    "note": "",
}


# --------------------------------------------------------------------------- shared by tests/apply

FIXTURE = REPO / "tests" / "fixtures" / "workspace"
SAMPLES = Path(__file__).resolve().parent / "apply" / "samples"
FAKE_JUDGE = Path(__file__).resolve().parent / "apply" / "fake_judge.py"
AA = SCRIPTS / "aa.py"
HOOKS = SCRIPTS / "hooks.py"
ATS = REPO / "ats"
C = "mcp__claude-in-chrome__"
W = "ohmyjob:application-worker"
M = "ohmyjob:application-master"
PROMPT_RE = re.compile(r"^folder=(\S+) tab=(\d+) brief=(.+)$")
MARKER_FEED = "https://www.linkedin.com/feed/#aa-popups-as-tabs"
MARKER_ROBOTS = "https://www.linkedin.com/robots.txt#aa-popups-as-tabs"
VERSION = json.loads((REPO / "chrome-extension" / "manifest.json").read_text())["version"]
ON = f"[AA on {VERSION}]"
LINKEDIN_JOB = "4399000001_Lumenfield-Logistics_Operations-Analyst"
INDEED_JOB = "969845171025937_Quillon-Systems_Project-Coordinator"
BLOCKER = "questions for the candidate"


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def make_project(jobs: tuple = (LINKEDIN_JOB, INDEED_JOB)) -> Path:
    """A workspace from the fixture: the given jobs at "Resume Built" with a tailored yaml and pdf each, and a tracker."""
    from tracker import Tracker

    root = Path(tempfile.mkdtemp(prefix="aa_test_")).resolve() / "workspace"  # resolved: Windows temp is an 8.3 name
    shutil.copytree(FIXTURE, root)
    for name in ("Pending-Review", "Needs-Attention", "Submitted"):
        (root / name).mkdir()
    tracker = Tracker.create(root / "Job_Tracker.xlsx")
    for folder in sorted(p.name for p in (root / "Applications").iterdir()):
        if folder not in jobs:
            shutil.rmtree(root / "Applications" / folder)
            continue
        job_dir = root / "Applications" / folder
        _id, company, role = folder.split("_")
        stem = f"Alex_{company}_{role}"  # long on purpose: a worker's UPLOAD_HANG makes it short (retry-plan)
        shutil.copy2(root / "Default_Resume_Files" / "Operations-Analyst.yaml", job_dir / f"{stem}.yaml")
        (job_dir / f"{stem}.pdf").write_bytes(b"%PDF-1.4\n% test resume\n")
        md = (job_dir / "job.md").read_text(encoding="utf-8")
        url = re.search(r"Job URL:\**\s*(\S+)", md).group(1)
        tracker.add_row(
            {
                "Job URL": url,
                "Status": "Resume Built",
                "Company": company.replace("-", " "),
                "Job Title": folder.split("_")[2].replace("-", " "),
                "Location": "Berlin, Germany",
            }
        )
    tracker.save()
    return root


class Base(unittest.TestCase):
    root: Path
    jobs: tuple = (LINKEDIN_JOB, INDEED_JOB)

    @classmethod
    def setUpClass(cls):
        cls.root = make_project(cls.jobs)
        cls.judge_log = cls.root.parent / "fake_judge.log"
        cls.env = {
            **os.environ,
            "OHMYJOB_WORKSPACE": str(cls.root),
            "AA_STAGGER": "0",
            "AA_JUDGE_CMD": shlex.join([sys.executable, str(FAKE_JUDGE)]),
            "AA_FAKE_JUDGE": str(cls.judge_log),
        }
        cls.env.pop("CLAUDE_PROJECT_DIR", None)
        cls.env.pop("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root.parent, ignore_errors=True)

    def run_aa(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(AA), *args], capture_output=True, text=True, env=self.env, cwd=self.root
        )

    def aa(self, *args: str) -> str:
        proc = self.run_aa(*args)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout.strip()

    def aa_json(self, *args: str) -> dict:
        return json.loads(self.aa(*args))

    def judge_calls(self) -> list[dict]:
        if not self.judge_log.exists():
            return []
        return [json.loads(line) for line in self.judge_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def assign(self, *tabs: int) -> list[tuple[str, int, str]]:
        """Run assign and next; return (folder, tab, brief path) for each worker."""
        self.assertEqual(self.aa_json("assign", "--tabs", ",".join(str(t) for t in tabs))["queued"], len(tabs))
        workers = self.aa_json("next")["workers"]
        out = []
        for w in workers:
            self.assertTrue(w["description"].startswith("Apply: "), w)
            match = PROMPT_RE.match(w["prompt"])
            self.assertIsNotNone(match, w["prompt"])
            out.append((match.group(1), int(match.group(2)), match.group(3)))
        return out

    def hook(self, command: str, payload: dict, env: dict | None = None) -> subprocess.CompletedProcess:
        payload = {"session_id": "s1", "cwd": str(self.root), **payload}
        return subprocess.run(
            [sys.executable, str(HOOKS), command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env or self.env,
            cwd=self.root,
        )

    def guard(self, tool: str, tool_input: dict, agent_type: str | None = None, agent_id: str | None = None):
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}
        if agent_type:
            payload["agent_type"] = agent_type
        if agent_id:
            payload["agent_id"] = agent_id
        return self.hook("guard", payload)

    def click(self, tab: int, ref: str, agent: str, note: str = "Clicks the control"):
        return self.guard(
            C + "computer", {"tabId": tab, "action": "left_click", "ref": ref, "action_summary": note}, W, agent
        )

    def assertDenied(self, proc, text: str = ""):
        self.assertEqual(proc.returncode, 2, f"expected deny, got {proc.returncode}: {proc.stdout} {proc.stderr}")
        if text:
            self.assertIn(text.lower(), proc.stderr.lower())

    def assertAllowed(self, proc):
        self.assertEqual(proc.returncode, 0, f"expected allow, got {proc.returncode}: {proc.stderr}")

    def assertExplicitAllow(self, proc):
        """The decision of a validated call of an ohmyjob application agent: permissionDecision allow."""
        self.assertAllowed(proc)
        self.assertEqual(json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"], "allow", proc.stdout)

    def assertNoDecision(self, proc):
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, ""), proc.stdout + proc.stderr)

    def run_dir(self) -> Path:
        base = self.root / ".ohmyjob" / "run" / "apply"
        return base / (base / "CURRENT").read_text().strip()

    def state(self) -> dict:
        return json.loads((self.run_dir() / "state.json").read_text())

    def post(self, tool: str, tool_input: dict, text: str, agent_type: str, agent_id: str):
        proc = self.hook(
            "snapshot",
            {
                "hook_event_name": "PostToolUse",
                "tool_name": C + tool,
                "tool_input": tool_input,
                "tool_response": [{"type": "text", "text": text}],
                "agent_type": agent_type,
                "agent_id": agent_id,
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def page(self, tab: int, name: str, agent_id: str = "A1"):
        self.post("read_page", {"tabId": tab, "filter": "interactive"}, sample(name), W, agent_id)

    def handback(self, message: str, agent_id: str = "A1") -> subprocess.CompletedProcess:
        return self.hook(
            "handback",
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "SubagentHandback",
                "tool_input": {"message": message},
                "agent_type": W,
                "agent_id": agent_id,
            },
        )

    def clear_watchdog(self) -> None:
        """Drop the progress watchdog counters of every job (a test that repeats one denied call on purpose)."""
        path = self.run_dir() / "state.json"
        state = json.loads(path.read_text())
        for job in state["jobs"].values():
            job.pop("watchdog", None)
            job.pop("stopped_by", None)
        path.write_text(json.dumps(state))

    def set_job(self, folder: str, **fields) -> None:
        """Change a job entry in state.json (test set-up only)."""
        path = self.run_dir() / "state.json"
        state = json.loads(path.read_text())
        state["jobs"][folder].update(fields)
        path.write_text(json.dumps(state))

    def master_setup(self, marker: str = MARKER_FEED) -> str:
        """Master steps: tab group, blank first tab 49, the marker page of 'start', preflight."""
        self.assertExplicitAllow(self.guard(C + "tabs_context_mcp", {"createIfEmpty": True}, M, "M1"))
        self.post(
            "tabs_context_mcp",
            {"createIfEmpty": True},
            '{"availableTabs":[{"tabId":49,"title":"New Tab","url":"chrome://newtab/"}],"tabGroupId":7}\n',
            M,
            "M1",
        )
        self.assertExplicitAllow(self.guard(C + "navigate", {"tabId": 49, "url": marker}, M, "M1"))
        self.post(
            "tabs_context_mcp",
            {},
            '{"availableTabs":[{"tabId":49,"title":"' + ON + ' Feed | LinkedIn","url":"' + marker + '"}],'
            '"tabGroupId":7}\n',
            M,
            "M1",
        )
        line = self.aa("preflight", "--tab", "49")
        self.assertTrue(line.startswith("OK"), line)
        return line


# --------------------------------------------------------------------------- shared by tests/scraper


def frame(*posts, errors=None):
    """A DataFrame like scrape_jobs returns: JobPost.model_dump() rows, columns in JobPost field order."""
    import pandas as pd
    from jobspy.model import JobPost

    df = pd.DataFrame([JobPost(**p).model_dump() for p in posts], columns=list(JobPost.model_fields))
    df.attrs = {"errors": errors or {}, "warnings": {}}
    return df


def post(title="Operations Analyst", company="Acme GmbH", url="https://www.linkedin.com/jobs/view/111", **more):
    base = dict(
        title=title,
        company=company,
        job_url=url,
        description="Do the work.\nBring SQL.",
        location={"city": "Berlin", "country": "germany"},
        job_type=["fulltime"],
        date_posted="2026-11-02",
    )
    base.update(more)
    return base


@pytest.fixture
def setup(workspace, monkeypatch):
    import jobspy
    import workspace as workspace_module  # `W` here is the application worker
    from tracker import Tracker

    Tracker.create(workspace / "Job_Tracker.xlsx")
    calls = []
    boards = {}

    def fake(**kwargs):
        calls.append(kwargs)
        out = boards.get(kwargs["site_name"][0], frame())
        return out(kwargs) if callable(out) else out

    monkeypatch.setattr(jobspy, "scrape_jobs", fake)

    def configure(**search):
        raw = json.loads((workspace / "ohmyjob.json").read_text(encoding="utf-8"))
        raw["search"].update(
            dict(
                exclude_companies=[],
                exclude_seniority_level=[],
                filter_title_terms=[],
                search_query=["Operations Analyst"],
            )
        )
        raw["search"].update(search)
        (workspace / "ohmyjob.json").write_text(json.dumps(raw), encoding="utf-8")
        return workspace_module.load_config(workspace)["search"]

    return workspace, boards, calls, configure


def make_venv(data: Path) -> Path:
    """<data>/venv with a python that runs the test interpreter: an sh wrapper on POSIX (bin/python); on Windows a real
    venv (Scripts/python.exe) that sees this interpreter's packages. Returns the venv's python."""
    if os.name != "nt":
        python = data / "venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(python.stat().st_mode | 0o100)
        return python
    import sysconfig
    import venv

    venv.create(data / "venv", with_pip=False)
    (data / "venv" / "Lib" / "site-packages" / "tests.pth").write_text(sysconfig.get_path("purelib") + "\n")
    return data / "venv" / "Scripts" / "python.exe"
