#!/usr/bin/env bash
# Container entrypoint: set up the mounted job-search folder, then start the web UI server.
set -euo pipefail

# Without a mount, bootstrap would scaffold a workspace in the container's own throwaway folder.
grep -qs ' /job-search ' /proc/mounts || { echo "ohmyjob: nothing is mounted at /job-search; run with -v /path/to/job-search:/job-search"; exit 1; }
[ -n "${ANTHROPIC_API_KEY:-}" ] || echo "ohmyjob: warning: no ANTHROPIC_API_KEY passed; without a credential every command fails to authenticate (run with -e ANTHROPIC_API_KEY)"

# The plugin copy that the project-scope install made, and the data folder the image baked.
root="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.claude/plugins/installed_plugins.json")))["plugins"]["ohmyjob@ohmyjob"][0]["installPath"])')"
# Rewrites .ohmyjob/env.sh with the container's paths (a folder made on the host has host paths there).
bash "$root/scripts/bootstrap.sh" --data "$HOME/.claude/plugins/data/ohmyjob-ohmyjob" --workspace /job-search

exec /opt/venv/bin/python /opt/ohmyjob/server/app.py /job-search --host 0.0.0.0 "$@"
