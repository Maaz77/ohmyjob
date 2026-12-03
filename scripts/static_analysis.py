"""The one way to run static analysis: `uv run --frozen python scripts/static_analysis.py [changed paths...]`.

No arguments: run every analyzer over the whole repo. With changed paths (CI): run only the analyzers whose language
changed, still over all files of that language. A config, lockfile, workflow or this script changing runs everything.
Files come from `git ls-files`, so worktree copies and ignored files are never linted.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# a change to any of these can alter every analyzer's result
EVERYTHING = {
    "pyproject.toml",
    "uv.lock",
    "package.json",
    "package-lock.json",
    "eslint.config.mjs",
    ".github/workflows/ci.yml",
    "scripts/static_analysis.py",
}


LANGUAGES = {"python", "js", "shell"}


def language(path):
    if path.endswith((".py", ".pyi")):
        return "python"
    if path.endswith(".js"):
        return "js"
    if path.endswith(".sh") or path == "bin/ohmyjob":
        return "shell"
    return None


def select(changed):
    """Languages to analyze; changed=None (no arguments) means all."""
    if not changed or any(p in EVERYTHING for p in changed):
        return set(LANGUAGES)
    return {language(p) for p in changed} - {None}


def tracked(lang):
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if language(p) == lang and (ROOT / p).exists()]


def run(cmd):
    print("+", " ".join(cmd[:4]), "...", flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


def main(argv):
    langs = select(argv)
    if not langs:
        print("no analyzed language changed")
        return 0
    codes = []
    if "python" in langs:
        files = tracked("python")
        codes.append(run(["uv", "run", "--frozen", "ruff", "check", *files]))
        codes.append(run(["uv", "run", "--frozen", "ruff", "format", "--check", *files]))
    if "js" in langs:
        # CI runs `npm ci` before this; a stale local node_modules is the caller's responsibility
        if not (ROOT / "node_modules" / ".bin" / "eslint").exists():
            codes.append(run(["npm", "ci", "--no-audit", "--no-fund"]))
        codes.append(run(["node_modules/.bin/eslint", *tracked("js")]))
    if "shell" in langs:
        codes.append(run(["uv", "run", "--frozen", "shellcheck", *tracked("shell")]))
    return 1 if any(codes) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
