# The web UI server with the ohmyjob plugin inside (stage 3 needs a browser and is not available).
# Build: docker build -t ohmyjob .   Run: see docs/SETUP.md, "Run the web UI in Docker (preview)".
FROM python:3.12-slim-bookworm

# curl, xz-utils: the TinyTeX installer. perl: tlmgr. git: the plugin marketplace add. tini: reaps the CLI's child processes.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git perl tini xz-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.24 /uv /usr/local/bin/uv
# both venvs use the image's Python
ENV UV_PYTHON_DOWNLOADS=never

RUN useradd --uid 1000 --create-home --shell /bin/bash ohmyjob
COPY . /opt/ohmyjob
# the plugin install copies the folder as ohmyjob: a root-only file in the build context would fail it
RUN chmod -R a+rX /opt/ohmyjob

# The server's venv is outside the plugin folder: the plugin install copies it, and bin/ohmyjob's `uv sync --no-dev`
# would strip the server group from a shared venv.
RUN UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --project /opt/ohmyjob --frozen --no-dev --group server \
    && ln -s "$(/opt/venv/bin/python -c 'import claude_agent_sdk, pathlib; print(pathlib.Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude")')" /usr/local/bin/claude \
    && claude --version

RUN mkdir /job-search && chown ohmyjob /job-search
USER ohmyjob
WORKDIR /home/ohmyjob
# Installed the CLI way, so CLAUDE_PLUGIN_DATA is set (an inline plugin gets none and hook.sh then blocks every agent).
# Project scope keyed on the fixed mount path, as in a native install. The bake puts the venv and TinyTeX into the plugin data
# folder; nothing under ~/.claude may get a volume, or it would hide them.
RUN claude plugin marketplace add /opt/ohmyjob
WORKDIR /job-search
RUN claude plugin install ohmyjob@ohmyjob --scope project \
    && root="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.claude/plugins/installed_plugins.json")))["plugins"]["ohmyjob@ohmyjob"][0]["installPath"])')" \
    && bash "$root/scripts/bootstrap.sh" --data /home/ohmyjob/.claude/plugins/data/ohmyjob-ohmyjob --workspace /tmp/seed --install-tinytex \
    && rm -rf /tmp/seed \
    && python3 -c 'import json,os; p=os.path.expanduser("~/.claude.json"); d=json.load(open(p)); d.setdefault("projects",{}).setdefault("/job-search",{})["hasTrustDialogAccepted"]=True; json.dump(d,open(p,"w"))'

EXPOSE 8765
ENTRYPOINT ["/usr/bin/tini", "--", "/opt/ohmyjob/server/entrypoint.sh"]
