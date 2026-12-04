#!/usr/bin/env bash
# One entry for every ohmyjob hook: hook.sh <guard|handback|snapshot|report|capture>, hook JSON on stdin.
# Hooks fire on every Read/Edit/Bash/Chrome call of every session, so a call that no ohmyjob rule covers must end
# here, in bash, without starting Python. The rest goes to the plugin's venv Python:
#   ohmyjob:prep-master|screen-worker|resume-worker -> pj_hooks.py
#   ohmyjob:application-* and ohmyjob:dream-*       -> hooks.py
#   guard of ANY Chrome tool (mcp__claude-in-chrome__*), whoever calls (main session, Explore, any agent) -> hooks.py
#     (decided first; hooks.py hands a PARSED prep agent_type to pj_hooks.py's rules)
#   anything else                                   -> exit 0
# handback (SubagentHandback, auto mode only) and capture (SubagentStop, where a worker's last message is its report
# in Manual and -p mode) are routed like guard for ohmyjob agents, never assuming that handback fires.
#
# The text tests below are a PREFILTER only. A model controls tool_input and can put any text in it, so bash never
# decides a rule from text: it collects EVERY match (not the first) of agent_type, tool_name and cwd, and a false match
# costs one Python start, never a different decision. The rules come from the parsed top-level JSON in Python.
set -u

# Windows (Git Bash, ADR 0005): $OSTYPE is a builtin, so no fork on the calls that end here. Elsewhere none of the
# Windows branches below runs.
win=0; py_rel="venv/bin/python"
case "${OSTYPE:-}" in msys*|cygwin*) win=1; py_rel="venv/Scripts/python.exe" ;; esac

event="${1:-}"
input=$(cat)  # stdin can be read once; the Python script gets it again below

# Every value of a plain `"key": "value"` in the JSON text. A copy inside a string value is escaped (\"key\"), so it
# cannot match; a copy inside a nested object can, which is why all matches are kept.
find_all() {  # find_all <key> -> fills the array `found`
  local text="$input" re="\"$1\"[[:space:]]*:[[:space:]]*\"([^\"]*)\""
  found=()
  while [[ $text =~ $re ]]; do
    found+=("${BASH_REMATCH[1]}")
    text="${text#*"${BASH_REMATCH[0]}"}"
  done
}

# The workspace, by the one discovery rule (workspace.find_workspace): walk up from a start folder; at each folder D it
# is D when D/ohmyjob.json exists, else D/ohmyjob when D/ohmyjob/ohmyjob.json exists. Start folders: CLAUDE_PROJECT_DIR
# (the folder Claude was started in: the project folder, or a folder inside it), else every stdin cwd (Claude may have
# been started elsewhere and then moved in; CLAUDE_PROJECT_DIR is not set for every caller), up to /. None: not an
# ohmyjob workspace, do nothing. No forks for a drive path: this runs on every call. A path that is not absolute is no workspace.
# Windows: a drive start folder (C:\x, C:/x, c:\x) is made /c/x in bash, with no fork; a UNC share (\\server\share)
# goes through `cygpath -u` (one fork); one that starts with / stays. Any other non-empty start folder (foo, ., C:foo,
# \x, ~), and a UNC share that cygpath cannot convert, is unreadable: the guard denies the call (it never fails
# open), every other event finds no workspace. POSIX: a relative start folder is no workspace.
find_workspace() {  # find_workspace <dir> -> sets `root`
  local dir="$1" d rest
  root=""
  if [ "$win" = 1 ] && [ -n "$dir" ]; then
    case "$dir" in
      /*) ;;
      [A-Za-z]:|[A-Za-z]:[\\/]*) d=${dir:0:1} rest=${dir:2}; dir="/${d,,}${rest//\\//}" ;;
      \\\\*) dir=$(cygpath -u "$dir" 2>/dev/null) || dir="" ;;
      *) dir="" ;;
    esac
    case "$dir" in
      /*) ;;
      *)
        if [ "$event" = guard ]; then
          echo "ohmyjob: the start folder is not an absolute path, the call is blocked" >&2
          exit 2
        fi
        return ;;
    esac
  fi
  while [ -n "$dir" ]; do
    case "$dir" in /*) ;; *) return ;; esac
    if [ -f "$dir/ohmyjob.json" ]; then root="$dir"; return; fi
    if [ -f "${dir%/}/ohmyjob/ohmyjob.json" ]; then root="${dir%/}/ohmyjob"; return; fi
    case "$dir" in /) dir="" ;; /*/*) dir="${dir%/*}" ;; *) dir="/" ;; esac
  done
}
find_workspace "${CLAUDE_PROJECT_DIR:-}"
if [ -z "$root" ]; then
  find_all cwd
  for dir in ${found[@]+"${found[@]}"}; do
    [ "$win" = 1 ] && dir=${dir//\\\\/\\}  # a Windows cwd is JSON-escaped: C:\\proj is C:\proj
    find_workspace "$dir"
    [ -z "$root" ] || break
  done
fi
[ -n "$root" ] || exit 0

prep=0 app=0 dream=0 ohmyjob_agent=0 any_agent=0 chrome=0
find_all agent_type
for agent in ${found[@]+"${found[@]}"}; do
  [ -n "$agent" ] && any_agent=1
  case "$agent" in
    ohmyjob:prep-master|ohmyjob:screen-worker|ohmyjob:resume-worker) prep=1 ohmyjob_agent=1 ;;
    ohmyjob:application-*) app=1 ohmyjob_agent=1 ;;
    ohmyjob:dream-*) dream=1 ohmyjob_agent=1 ;;
  esac
done
find_all tool_name
for tool in ${found[@]+"${found[@]}"}; do
  case "$tool" in mcp__claude-in-chrome__*) chrome=1 ;; esac
done
if [ "$event" = "guard" ] && [ ${#found[@]} -eq 0 ]; then
  # Inside a workspace but no readable tool_name (empty stdin, a path with a quote or backslash, other format): the
  # guard cannot tell a Chrome call, so it does not let the call through.
  echo "ohmyjob: the hook input has no readable tool_name, the call is blocked" >&2
  exit 2
fi

script=""
case "$event" in
  guard|handback|capture)
    if [ "$event" = "guard" ] && [ "$chrome" = 1 ]; then script="hooks.py"  # first: no agent_type text can move it
    elif [ "$prep" = 1 ]; then script="pj_hooks.py"
    elif [ "$app" = 1 ] || [ "$dream" = 1 ]; then script="hooks.py"
    fi ;;
  snapshot) [ "$chrome" = 1 ] && script="hooks.py" ;;  # every Chrome caller: the guard needs the refs of all pages
  report) [ -f "$root/.ohmyjob/last_report.txt" ] && script="hooks.py" ;;
esac
[ -n "$script" ] || exit 0

data="${CLAUDE_PLUGIN_DATA:-}"
if [ "$win" = 1 ] && [ -n "$data" ]; then
  case "$data" in /*) ;; *) data=$(cygpath -u "$data" 2>/dev/null) ;; esac
fi
py="${data:+$data/$py_rel}"  # never `uv run`: this runs on every call
if [ -z "$py" ] || [ ! -x "$py" ]; then
  # Keep the main session usable, so that /ohmyjob:setup can run; stop every agent (an agent's Chrome call too).
  message="ohmyjob: environment missing or stale, run /ohmyjob:setup"
  if [ "$event" = "guard" ] || [ "$event" = "handback" ]; then
    if [ "$ohmyjob_agent" = 1 ] || { [ "$event" = "guard" ] && [ "$any_agent" = 1 ]; }; then
      echo "$message" >&2; exit 2
    fi
  fi
  printf '{"systemMessage":"%s"}\n' "$message"
  exit 0
fi

export OHMYJOB_WORKSPACE="$root"  # a candidate: Python re-derives the workspace from the parsed top-level cwd
if [ "$win" = 1 ]; then
  export PYTHONUTF8=1  # the hook JSON is UTF-8; Windows would decode it with the code page
  src=${BASH_SOURCE[0]%[/\\]*}  # dirname takes only / as a separator
  [ "$src" != "${BASH_SOURCE[0]}" ] || src=.
else
  src=$(dirname "${BASH_SOURCE[0]}")
fi
here=$(cd "$src" && pwd)
exec "$py" "$here/$script" "$event" <<<"$input"
