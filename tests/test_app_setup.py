"""What the app's guided setup depends on: the settings check, the plan-use key, and the strings the page matches on."""

import inspect
import json
import re
import subprocess
import sys

import pytest

import aa
import aa_lib
import hooks
import runner
import scrape_core
import tracker
import workspace as W
from conftest import REPO, SCRIPTS

APP = (REPO / "app" / "app.js").read_text(encoding="utf-8")


def check(text):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "settings_check.py")], input=text, capture_output=True, text=True, timeout=60
    )


def test_a_valid_settings_text_is_ok_with_or_without_the_template_key_and_the_acknowledgment():
    good = {"search": {"sources": ["linkedin"], "search_query": ["Analyst"]}}
    for extra in ({}, {"_template": "OHMYJOB-TEMPLATE: x"}, {W.ACK_KEY: "2026-12-10"}):
        r = check(json.dumps({**good, **extra}))
        assert (r.returncode, r.stdout.strip()) == (0, "ok"), r.stdout


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ('{"search": {"recency_days": -1}}', "search.recency_days"),
        ('{"search": {"sources": ["nope"]}}', "search.sources"),
        ('{"plan_use_acknowledged": 3}', "plan_use_acknowledged"),
        ('{"surprise": 1}', "surprise"),
        ("not json", "Expecting value"),
    ],
)
def test_a_bad_settings_text_is_one_ohmyjob_line_naming_the_problem(text, named):
    r = check(text)
    assert r.returncode == 3 and r.stdout.startswith("ohmyjob: ") and named in r.stdout and r.stdout.count("\n") == 1


def test_the_acknowledgment_key_is_what_the_page_writes_and_the_docs_list_it():
    assert W.ACK_KEY == "plan_use_acknowledged"
    assert f"{W.ACK_KEY}:" in APP
    assert f"`{W.ACK_KEY}`" in (REPO / "docs" / "SETTINGS.md").read_text(encoding="utf-8")
    assert W.validate_config({W.ACK_KEY: "2026-12-10"})["search"] == W.DEFAULTS["search"]


def test_the_page_matches_the_exact_strings_the_engine_prints():
    boot = (SCRIPTS / "bootstrap.sh").read_text(encoding="utf-8")
    for line in ("uv is not installed", "no working lualatex", "bootstrap: OK"):
        assert line in boot, line
        assert f"'{line}'" in APP, line
    for flag in ("--install-uv", "--install-tinytex"):
        assert flag in boot and f"'{flag}'" in APP


def literal(name):
    """The text of `const name = [...]` or `{...}` in app.js, which ends with `];` or `};` at a line end."""
    return re.search(rf"^const {name} = (.*?[\]}}]);[^\n]*$", APP, re.M | re.S).group(1)


def strings(text):
    return tuple(re.findall(r"'([^']*)'", text))


def keys(name):
    return tuple(re.findall(r"(\w+): '", literal(name)))


def test_the_lists_of_the_search_form_are_the_engines():
    assert set(keys("BOARDS")) == set(W.SOURCES)
    assert set(keys("JOB_TYPES")) == set(W.EMPLOYMENT_TYPES)
    assert strings(literal("COUNTRIES")) == W.COUNTRIES
    assert strings(literal("LANGUAGES")) == W.LANGUAGES
    aliases = re.findall(r"(?:'([^']+)'|(\w+)): '([^']+)'", literal("COUNTRY_ALIASES"))
    assert {quoted or bare: to for quoted, bare, to in aliases} == W.COUNTRY_ALIASES
    defaults = re.sub(r"//[^\n]*", "", literal("SEARCH_DEFAULTS")).replace("'", '"')
    assert json.loads(re.sub(r"(\w+):", r'"\1":', re.sub(r",\s*}", "}", defaults))) == W.DEFAULTS["search"]


def test_every_tracker_status_is_in_exactly_one_jobs_tab():
    grouped = [s for group in re.findall(r"\[([^\]]*)\]", literal("TABS")) for s in strings(group)]
    assert sorted(grouped) == sorted(tracker.STATUSES)


def test_every_blocker_code_has_plain_words():
    texts = literal("BLOCKERS")
    for code in aa_lib.BLOCKER_CODES:
        assert code == aa_lib.CLOSED or re.search(rf"\b{code}: '", texts), code
    assert f"'{W.QUESTIONS_BLOCKER}':" in texts and f"'{aa_lib.ALREADY_SUBMITTED}':" in texts


def test_the_job_panel_reads_headings_the_job_search_writes():
    panel = APP.split("const renderPanel = ")[1].split("\n};")[0]
    heads = re.findall(r"section\(md, /(.+?)/(i?)[,)]", panel)
    assert len(heads) == 3
    job = dict.fromkeys(("title", "company", "url", "source", "found", "description"), "x")
    lines = scrape_core.job_md(job).split("\n")
    for pattern, flag in heads:
        assert any(re.search(pattern, line, re.I if flag else 0) for line in lines), pattern


def test_the_job_options_pass_the_engines_guard():
    args = re.search(r"const args = mode === 'best' \? '([^']*)' : mode === 'pick' \? `([^`]*)`", APP)
    best, picked = args.group(1), args.group(2).replace("${keys.join(',')}", "4211000001,4211000002")
    for options in (best, picked):
        assert W.APPLICATION_MASTER_CMD_RE.match(f"ohmyjob apply start {options}"), options
    limit = re.search(r"keys\.join\(','\)\.length > (\d+)", APP).group(1)
    assert W.SELECTED_TEXT_RE.endswith(f"{{1,{limit}}}")


def test_the_chrome_check_title_format_is_the_helper_extensions():
    background = (REPO / "chrome-extension" / "background.js").read_text(encoding="utf-8")
    assert "tag = `[AA on ${VERSION}] `" in background
    assert r"/\[AA on ([0-9][\w.+-]*)\]/" in APP
    assert re.search(r"\[AA on ([0-9][\w.+-]*)\]", "[AA on 1.17.0] Jobs") is not None


def test_check_chrome_is_a_runner_session_not_a_command():
    assert "check-chrome" not in runner.COMMANDS and runner.CHECKS == {"check-chrome": {"chrome": None}}
    assert "tabs_context_mcp" in runner.prompt_for("check-chrome")
    assert "'check-chrome'" in APP


def test_readme_first_install_prompt_matches_the_apps():
    m = re.search(
        r"const FIRST_INSTALL = \(\) => `\$\{WIN \? '(.*?)' : ''\}If \$\{cli\} does not exist, install Claude Code \(\$\{WIN \? '(.+?)' : '(.+?)'\}\)\. "
        r"Then in \$\{ROOT\} run: \$\{cli\} (.+?) and \$\{cli\} (.+?)`;",
        APP,
    )
    assert m, "FIRST_INSTALL changed shape"
    git, win, mac, add, install = m.groups()
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    cases = [
        ("", mac, "~/JobSearch", "~/.local/bin/claude"),
        (git, win, r"%USERPROFILE%\JobSearch", r"%USERPROFILE%\.local\bin\claude.exe"),
    ]
    for pre, body, root, cli in cases:
        prompt = f"{pre}If {cli} does not exist, install Claude Code ({body}). Then in {root} run: {cli} {add} and {cli} {install}"
        assert prompt in readme
        assert f"In {root}:" not in readme


def test_an_existing_claude_that_fails_the_check_is_not_sent_to_the_first_install():
    """The prompt installs Claude Code only when the file is missing, so a copy that is too old or will not run needs its own remedy."""
    host = APP[APP.index("const checkHost") : APP.index("const checkAuth")]
    assert "/ENOENT/.test(r.out)" in host  # missing: the prompt installs it
    assert (
        "is there but did not run" in host and "Delete it" in host
    )  # unrunnable copy: delete, then the prompt installs it
    assert "old: true" in host and "Run ${cli} update" in host  # too old: update it, no install prompt
    assert "installCard(host.msg || '', host.old)" in APP
    assert "const installCard = (msg, old) =>" in APP


def test_master_resume_is_a_runner_command_gated_on_core_steps():
    assert "master-resume" in runner.COMMANDS and runner.COMMANDS["master-resume"] == {}
    assert "'master-resume'" in APP
    assert 'data-run="master-resume"' in APP
    assert "cmd === 'master-resume'" in APP


def test_files_page_exists():
    assert 'id="pg-files"' in (REPO / "app" / "index.html").read_text(encoding="utf-8")
    assert "'files'" in APP
    assert "renderFileList" in APP


def test_chrome_step_is_never_locked():
    assert "{ ok: S.chromeOk }" in APP
    step6_call = APP.split("stepCard(6")[1].split(");")[0]
    assert "{ locked: true }" not in step6_call


def test_the_git_bash_message_names_where_the_app_looks():
    line = next(x for x in APP.splitlines() if "(Git Bash) was not found" in x)
    for folder in (r"C:\\Program Files\\Git", r"C:\\Program Files (x86)\\Git", r"%LOCALAPPDATA%\\Programs\\Git"):
        assert folder in line


def test_the_run_folder_names_the_app_reads_are_the_engines():
    """The app shows Fill and Continue from the run folder: a name renamed on one side must fail here."""
    reader = APP.split("const readForms = ")[1].split("\n};")[0]
    assert aa_lib.CLOSED == "CLOSED"
    for page, writer, written in (
        ("/CURRENT`", aa.cmd_start, '"CURRENT"'),
        ("state.started", aa.cmd_start, '"started":'),
        ("state.jobs", aa.cmd_start, '"jobs":'),
        ("job.company", aa.select_jobs, '"company":'),
        ("job.title", aa.select_jobs, '"title":'),
        ("/state.json`", aa_lib.save_state, '"state.json"'),
        ("/jobs/", aa_lib.job_dir, '"jobs"'),
        ("/result.json`", hooks.process_report, '"result.json"'),
        ("res.invalid", hooks.process_report, '{"invalid": True'),
        ("res.status", aa_lib.check_result, 'result["status"]'),
        ("'parked'", aa_lib.check_result, '"parked"'),
        ("res.blocker", aa_lib.check_result, '"blocker"'),
        ("startsWith('CLOSED')", aa_lib.check_result, "startswith(CLOSED)"),
        ("job.started_at", aa.cmd_next, '"started_at"'),
        ("job.stopped_by", aa.cmd_next, '"stopped_by"'),
        ("'idle'", aa.cmd_next, '= "idle"'),
        ("'ended'", aa.cmd_next, '= "ended"'),
        ("job.ended_at", hooks.mark_ended, '"ended_at"'),
    ):
        assert page in reader, page
        assert written in inspect.getsource(writer), written
