#!/usr/bin/env bash
# bootstrap.sh --data <dir> [--workspace <dir>] [--install-uv] [--install-tinytex]
#
# Sets up everything /ohmyjob:setup needs. The skill asks the user first; the flags carry the answers:
#   --install-uv       may download and run the official uv installer when uv is missing
#   --install-tinytex  may download and run the TinyTeX installer when the system lualatex cannot build the sample resume
# Without a flag, a missing piece is an error line ("ohmyjob: ...", exit 3) that names the flag.
#
# --workspace is the PROJECT folder (default: the current folder); the workspace is <project>/ohmyjob.
# Steps: Claude Code version gate, uv, venv (uv sync --frozen --no-dev into <data>/venv), LaTeX warm-up build,
# Chrome extension copy, .ohmyjob/env.sh, project .claude/settings.json (merged), scaffold (tracker, folders,
# ohmyjob.json, .gitignore, project .claude/CLAUDE.md). Idempotent: a second run also rebuilds the warm-up PDFs,
# re-syncs the venv when uv.lock changed, re-copies the extension when it differs and re-merges settings. It never overwrites a user file.
set -euo pipefail

PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$PLUGIN_ROOT/scripts"
TEMPLATES="$PLUGIN_ROOT/templates"
MIN_CLAUDE="2.1.306"
# What the Awesome-CV class needs on top of a bare TinyTeX-1: one package per line (the CI job installs the same list)
TEX_PACKAGES_FILE="$SCRIPTS/tex-packages.txt"
TINYTEX_WIN="v2026.12" # the TinyTeX-1 Windows release the setup was tested with

fatal() { echo "ohmyjob: $*"; exit 3; }
say() { echo "bootstrap: $*"; }

DATA=""
PROJECT="$PWD"
INSTALL_UV=0
INSTALL_TINYTEX=0
while [ $# -gt 0 ]; do
  case "$1" in
    --data) [ $# -ge 2 ] || fatal "--data needs a folder"; DATA="$2"; shift 2 ;;
    --workspace) [ $# -ge 2 ] || fatal "--workspace needs a folder"; PROJECT="$2"; shift 2 ;;
    --install-uv) INSTALL_UV=1; shift ;;
    --install-tinytex) INSTALL_TINYTEX=1; shift ;;
    -h|--help) sed -n 2,9p "$0"; exit 0 ;;
    *) fatal "unknown option $1 (usage: bootstrap.sh --data <dir> [--workspace <dir>] [--install-uv] [--install-tinytex])" ;;
  esac
done
[ -n "$DATA" ] || fatal "--data <dir> is required (setup passes \${CLAUDE_PLUGIN_DATA})"
# Windows (Git Bash): the skill passes C:/... paths; every path below is the POSIX form (/c/...). Python writes UTF-8.
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) WINDOWS=1; export PYTHONUTF8=1; DATA="$(cygpath -u "$DATA")"; PROJECT="$(cygpath -u "$PROJECT")" ;;
  *) WINDOWS=0 ;;
esac
case "$DATA" in /*) ;; *) fatal "--data must be an absolute path" ;; esac
mkdir -p "$DATA" "$PROJECT"
DATA="$(cd "$DATA" && pwd)"
PROJECT="$(cd "$PROJECT" && pwd)"
[ "$PROJECT" != "$PLUGIN_ROOT" ] || fatal "the project folder cannot be the plugin folder; start Claude in your job-search folder"
# the workspace is <project>/ohmyjob; never nest one inside another. Same rule as W.find_workspace, walking up from the
# folder: a folder D is a workspace when D/ohmyjob.json exists; D holds one when D/ohmyjob/ohmyjob.json exists. A folder
# named ohmyjob counts as a workspace even without its json.
dir="$PROJECT"
while :; do
  if [ -f "$dir/ohmyjob.json" ] || { [ "${dir##*/}" = "ohmyjob" ] && [ "$dir" != "/" ]; }; then
    fatal "$dir is an ohmyjob workspace (or inside one); start Claude in its parent folder, the project folder, and run /ohmyjob:setup there"
  fi
  if [ "$dir" != "$PROJECT" ] && [ -f "$dir/ohmyjob/ohmyjob.json" ]; then
    fatal "$PROJECT is inside the project $dir, which already has the workspace $dir/ohmyjob; start Claude in $dir (the project folder) and run /ohmyjob:setup there"
  fi
  [ "$dir" = "/" ] && break
  dir="$(dirname "$dir")"
done
WORKSPACE="$PROJECT/ohmyjob"
case "$DATA$PROJECT" in *\'*) fatal "a folder name with a single quote is not supported" ;; esac

sha256_of() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

# --- 9. Claude Code version -------------------------------------------------------------------------------------------
version_gate() {
  local out ver
  if ! out="$(claude --version 2>/dev/null)"; then
    say "warning: could not run 'claude --version'; make sure Claude Code is $MIN_CLAUDE or newer"
    return 0
  fi
  ver="$(printf '%s' "$out" | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -n1 || true)"
  [ -n "$ver" ] || { say "warning: unreadable Claude Code version '$out'"; return 0; }
  if [ "$(printf '%s\n%s\n' "$MIN_CLAUDE" "$ver" | sort -V | head -n1)" != "$MIN_CLAUDE" ]; then
    fatal "Claude Code $ver is too old, ohmyjob needs $MIN_CLAUDE or newer (run: claude update)"
  fi
  say "Claude Code $ver"
}
version_gate

# --- 2. uv ------------------------------------------------------------------------------------------------------------
UV=""
for cand in "$(command -v uv 2>/dev/null || true)" "$DATA/bin/uv" "$HOME/.local/bin/uv"; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then UV="$cand"; break; fi
done
if [ -z "$UV" ]; then
  [ "$INSTALL_UV" = 1 ] || fatal "uv is not installed. Ask the user, then run bootstrap again with --install-uv"
  say "installing uv into $DATA/bin"
  mkdir -p "$DATA/bin"
  if [ "$WINDOWS" = 1 ]; then
    UV_UNMANAGED_INSTALL="$(cygpath -w "$DATA/bin")" powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex" >&2 \
      || fatal "the uv installer failed"
  else
    curl -LsSf https://astral.sh/uv/install.sh | UV_UNMANAGED_INSTALL="$DATA/bin" sh >&2 \
      || fatal "the uv installer failed"
  fi
  UV="$DATA/bin/uv"
  [ -x "$UV" ] || fatal "the uv installer did not create $UV"
fi
# env.sh keeps the basename uv: resolve to an absolute path but never through a symlink name
case "$UV" in /*) ;; *) UV="$(command -v "$UV")" ;; esac
say "uv: $UV"

# --- 3. venv ----------------------------------------------------------------------------------------------------------
VENV="$DATA/venv"
PY="$VENV/bin/python"
if [ "$WINDOWS" = 1 ]; then
  PY="$VENV/Scripts/python.exe"
  export UV_PYTHON=">=3.12" # the project allows >=3.11; Windows ARM64 has wheels from 3.12 on
fi
want="$(sha256_of "$PLUGIN_ROOT/uv.lock")"
if [ -x "$PY" ] && [ "$(cat "$VENV/uv.lock.sha256" 2>/dev/null || true)" = "$want" ]; then
  say "venv is current"
else
  say "uv sync into $VENV"
  sync_rc=0
  case "$UV" in
    "$DATA/bin/uv") UV_PROJECT_ENVIRONMENT="$VENV" UV_PYTHON_INSTALL_DIR="$DATA/python" UV_CACHE_DIR="$DATA/uv-cache" "$DATA/bin/uv" sync --frozen --no-dev --quiet --project "$PLUGIN_ROOT" >&2 || sync_rc=$? ;;
    "$HOME/.local/bin/uv") UV_PROJECT_ENVIRONMENT="$VENV" UV_PYTHON_INSTALL_DIR="$DATA/python" UV_CACHE_DIR="$DATA/uv-cache" "$HOME/.local/bin/uv" sync --frozen --no-dev --quiet --project "$PLUGIN_ROOT" >&2 || sync_rc=$? ;;
    *) UV_PROJECT_ENVIRONMENT="$VENV" UV_PYTHON_INSTALL_DIR="$DATA/python" UV_CACHE_DIR="$DATA/uv-cache" uv sync --frozen --no-dev --quiet --project "$PLUGIN_ROOT" >&2 || sync_rc=$? ;;
  esac
  [ "$sync_rc" = 0 ] || fatal "uv sync failed"
  [ -x "$PY" ] || fatal "uv sync did not create $PY"
  echo "$want" > "$VENV/uv.lock.sha256"
fi

# --- workspace marker first: the warm-up build and the tracker need a workspace --------------------------------------
mkdir -p "$WORKSPACE/.ohmyjob" "$WORKSPACE/Default_Resume_Files"
if [ ! -e "$WORKSPACE/ohmyjob.json" ]; then
  cp "$TEMPLATES/ohmyjob.json" "$WORKSPACE/ohmyjob.json"
  say "created ohmyjob.json"
fi
# The application worker's progress limits. A missing file is fine (the defaults apply); this only gives the user the
# values to edit.
if [ ! -e "$WORKSPACE/Worker_Limits.json" ]; then
  cp "$TEMPLATES/Worker_Limits.json" "$WORKSPACE/Worker_Limits.json"
  say "created Worker_Limits.json"
fi

# --- 4. LaTeX ---------------------------------------------------------------------------------------------------------
# warmup <lualatex path or empty>: builds the plugin's templates/Template.yaml and Template-CV.yaml in a throwaway
# workspace. The builds also fill the luaotfload font cache (under $DATA/texmf-var), so parallel builds start warm. On
# success the PDFs are kept as .ohmyjob/Template.warm.pdf and .ohmyjob/Template-CV.warm.pdf; each becomes
# Default_Resume_Files/Template.pdf / Template-CV.pdf when that is missing.
WARM_PDF="$WORKSPACE/.ohmyjob/Template.warm.pdf"
WARM_CV_PDF="$WORKSPACE/.ohmyjob/Template-CV.warm.pdf"
warmup() {
  local lua="$1" tmp out name
  tmp="$(mktemp -d "$WORKSPACE/.ohmyjob/w.XXXXXX")" || return 1
  mkdir -p "$tmp/Default_Resume_Files"
  cp "$TEMPLATES/ohmyjob.json" "$tmp/ohmyjob.json"
  for name in Template Template-CV; do
    cp "$TEMPLATES/$name.yaml" "$tmp/Default_Resume_Files/$name.yaml"
    out="$(OHMYJOB_WORKSPACE="$tmp" OHMYJOB_DATA="$DATA" OHMYJOB_LUALATEX="$lua" "$PY" "$SCRIPTS/resume_build.py" build \
           "$tmp/Default_Resume_Files/$name.yaml" --out "$tmp/$name.pdf" 2>&1)" || true
    case "$out" in
      "OK "*) ;;
      *) rm -rf "$tmp"; say "warm-up build of $name with ${lua:-lualatex}: $(printf '%s' "$out" | tail -n 3 | tr '\n' ' ')"
         return 1 ;;
    esac
  done
  mv "$tmp/Template.pdf" "$WARM_PDF"; mv "$tmp/Template-CV.pdf" "$WARM_CV_PDF"; rm -rf "$tmp"
  return 0
}

# the lualatex inside <data>/tinytex (macOS and Windows: TinyTeX/, Linux: .TinyTeX/), if installed
tinytex_bin() {
  local d f
  for d in "$DATA/tinytex/.TinyTeX/bin" "$DATA/tinytex/TinyTeX/bin"; do
    for f in "$d"/*/lualatex "$d"/*/lualatex.exe; do
      if [ -x "$f" ]; then dirname "$f"; return 0; fi
    done
  done
  return 1
}

LUA_EXE=lualatex
[ "$WINDOWS" = 1 ] && LUA_EXE=lualatex.exe
LUALATEX=""
system_lua="$(command -v lualatex 2>/dev/null || true)"
if [ -n "$system_lua" ] && warmup ""; then
  LUALATEX="$system_lua"
  say "LaTeX: system lualatex works ($LUALATEX)"
else
  bin=""
  bin="$(tinytex_bin || true)"
  if [ -n "$bin" ] && warmup "$bin/$LUA_EXE"; then
    LUALATEX="$bin/$LUA_EXE"
    say "LaTeX: TinyTeX in $DATA/tinytex works"
  else
    [ "$INSTALL_TINYTEX" = 1 ] || fatal "no working lualatex for the resume. Ask the user, then run bootstrap again with --install-tinytex (installs TinyTeX into $DATA/tinytex, no admin rights)"
    if [ -z "$bin" ]; then
      if [ "$WINDOWS" = 1 ]; then
        mkdir -p "$DATA/tinytex"
        # the release is a 7-Zip self-extractor: unpack it, never run its installer (no PATH or registry edits)
        say "unpacking TinyTeX into $DATA/tinytex"
        sfx="$DATA/tinytex-sfx.exe"
        if ! { curl -fsSL -o "$sfx" "https://github.com/rstudio/tinytex-releases/releases/download/$TINYTEX_WIN/TinyTeX-1-windows-$TINYTEX_WIN.exe" \
          && "$sfx" -y -o"$(cygpath -w "$DATA/tinytex")" >&2; }; then fatal "unpacking TinyTeX failed"; fi
        rm -f "$sfx"
      else
        # the installer uses $TINYTEX_DIR unquoted (rm -rf $TEXDIR)
        case "$DATA" in *[[:space:]\'\"\\\$\`]*) fatal "the TinyTeX installer cannot use a data folder whose path has a space or quote ($DATA); install TeX Live with lualatex yourself, or use a plugin data folder without spaces" ;; esac
        say "installing TinyTeX into $DATA/tinytex"
        mkdir -p "$DATA/tinytex"
        curl -fsSL https://yihui.org/tinytex/install-bin-unix.sh \
          | TINYTEX_DIR="$DATA/tinytex" sh -s - "" --no-path >&2 || fatal "the TinyTeX installer failed"
      fi
      bin="$(tinytex_bin || true)"
      [ -n "$bin" ] || fatal "TinyTeX was installed but no lualatex was found under $DATA/tinytex"
    fi
    # tlmgr of OUR TinyTeX only (never a system tree)
    case "$bin" in "$DATA"/tinytex/*) ;; *) fatal "refusing to run tlmgr outside $DATA/tinytex" ;; esac
    # tlmgr is a .bat on Windows: run it through cmd by its full path (bash does not start a .bat by bare name)
    TLMGR=("$bin/tlmgr")
    [ "$WINDOWS" = 1 ] && TLMGR=(cmd //c "$(cygpath -w "$bin/tlmgr.bat")")
    if [ "$WINDOWS" = 1 ]; then
      [ -f "$bin/tlmgr.bat" ] || fatal "no tlmgr in $bin"
    else
      [ -x "$bin/tlmgr" ] || fatal "no tlmgr in $bin"
    fi
    # a fresh TinyTeX's tlmgr can be older than its repository, and install then stops with exit 255
    say "tlmgr update --self"
    PATH="$bin:$PATH" "${TLMGR[@]}" update --self >&2 || fatal "tlmgr update --self failed"
    pkgs="$(grep -v '^[[:space:]]*\(#\|$\)' "$TEX_PACKAGES_FILE" | tr -d '\r' | tr '\n' ' ')"
    [ -n "$pkgs" ] || fatal "$TEX_PACKAGES_FILE is empty"
    say "tlmgr install $pkgs"
    # shellcheck disable=SC2086
    PATH="$bin:$PATH" "${TLMGR[@]}" install $pkgs >&2 || fatal "tlmgr install failed"
    warmup "$bin/$LUA_EXE" || fatal "the sample resume does not build with TinyTeX either; see the warm-up line above"
    LUALATEX="$bin/$LUA_EXE"
    say "LaTeX: TinyTeX ready ($LUALATEX)"
  fi
fi

# --- 5. Chrome extension ----------------------------------------------------------------------------------------------
EXT="$DATA/chrome-extension"
if [ -d "$EXT" ] && diff -rq "$PLUGIN_ROOT/chrome-extension" "$EXT" >/dev/null 2>&1; then
  say "extension is current"
else
  rm -rf "$EXT.new"
  cp -R "$PLUGIN_ROOT/chrome-extension" "$EXT.new"
  rm -rf "$EXT"
  mv "$EXT.new" "$EXT"
  say "copied the Chrome extension"
fi

# --- 6. env.sh (rewritten on every run) -------------------------------------------------------------------------------
ENV_FILE="$WORKSPACE/.ohmyjob/env.sh"
for value in "$PY" "$UV" "$DATA" "$LUALATEX"; do
  case "$value" in
    *\'*|*$'\n'*|*$'\r'*) fatal "a path with a quote or a line break cannot go into env.sh: $value" ;;
  esac
done
{
  echo "# Written by /ohmyjob:setup on every run. Parsed by bin/ohmyjob, never sourced. Do not edit."
  echo "OHMYJOB_PY='$PY'"
  echo "OHMYJOB_UV='$UV'"
  echo "OHMYJOB_DATA='$DATA'"
  echo "OHMYJOB_LUALATEX='$LUALATEX'"
} > "$ENV_FILE.tmp"
mv "$ENV_FILE.tmp" "$ENV_FILE"
say "wrote $ENV_FILE"

# --- 7. workspace .claude/settings.json (merge) -----------------------------------------------------------------------
mkdir -p "$PROJECT/.claude"
if ! "$PY" -I "$SCRIPTS/merge_settings.py" "$TEMPLATES/workspace-settings.json" "$PROJECT/.claude/settings.json"
then
  fatal "could not merge .claude/settings.json (the file is left as it was)"
fi

# --- 8. scaffold (never overwrite) ------------------------------------------------------------------------------------
for d in Default_Resume_Files Applications Pending-Review Needs-Attention Submitted ats; do
  mkdir -p "$WORKSPACE/$d"
done
if [ ! -e "$WORKSPACE/Job_Tracker.xlsx" ]; then
  OHMYJOB_WORKSPACE="$WORKSPACE" "$PY" -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import tracker
tracker.create(sys.argv[2])' "$SCRIPTS" "$WORKSPACE/Job_Tracker.xlsx" || fatal "could not create Job_Tracker.xlsx"
  say "created Job_Tracker.xlsx"
fi
if [ ! -e "$PROJECT/.claude/CLAUDE.md" ]; then # in .claude/ so Claude Code loads it at startup
  cp "$TEMPLATES/CLAUDE.md" "$PROJECT/.claude/CLAUDE.md"
  say "created .claude/CLAUDE.md"
fi
if [ ! -e "$WORKSPACE/Profile.md" ]; then
  cp "$TEMPLATES/Profile.md" "$WORKSPACE/Profile.md"
  say "created Profile.md (mock data)"
fi
for name in Template Template-CV; do
  if [ ! -e "$WORKSPACE/Default_Resume_Files/$name.yaml" ]; then
    cp "$TEMPLATES/$name.yaml" "$WORKSPACE/Default_Resume_Files/$name.yaml"
    say "created Default_Resume_Files/$name.yaml (mock data)"
  fi
done
if [ ! -e "$WORKSPACE/Default_Resume_Files/Template.pdf" ]; then
  cp "$WARM_PDF" "$WORKSPACE/Default_Resume_Files/Template.pdf"
  say "built Default_Resume_Files/Template.pdf"
fi
if [ ! -e "$WORKSPACE/Default_Resume_Files/Template-CV.pdf" ]; then
  cp "$WARM_CV_PDF" "$WORKSPACE/Default_Resume_Files/Template-CV.pdf"
  say "built Default_Resume_Files/Template-CV.pdf"
fi
rm -f "$WARM_PDF" "$WARM_CV_PDF"
if [ ! -e "$WORKSPACE/.gitignore" ]; then
  cp "$TEMPLATES/gitignore" "$WORKSPACE/.gitignore"
  say "created .gitignore"
fi

echo "workspace: $WORKSPACE"
echo "extension: $EXT"
echo "lualatex: $LUALATEX"
echo "bootstrap: OK"
