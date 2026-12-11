# App release checklist

What CI cannot check: the Claude desktop app, run by hand. [Back to the README](../README.md)

## When to run it

Before each plugin version bump that touches the app (`app/`), the runner (`scripts/runner.py`), `bootstrap.sh`, a v1 command's skill (find-jobs, prep-jobs, apply-jobs, continue-applying, reconcile) or `/ohmyjob:publish-app`. The maintainer runs the macOS list.

## Setup

1. Move the real `~/JobSearch` aside.
2. Run the list below in a new `~/JobSearch`.
3. Move the real `~/JobSearch` back.

The CLI install, the sign-in and the plugin data stay warm on purpose.

## macOS

- [ ] 1. The first-install prompt from the [README](../README.md), pasted into a Code-tab session.
- [ ] 2. `/ohmyjob:publish-app` in a new session, then Install and Allow.
- [ ] 3. Every guided-setup step: the plan-use card, the refusal of a Desktop path, the API-key card, the bootstrap consent cards, the four detail cards and Check Chrome (which opens the `robots.txt#aa-popups-as-tabs` marker page so the helper tags the tab; test it in a fresh Chrome with no earlier apply run).
- [ ] 4. The gate unlocks the commands in order.
- [ ] 5. The five v1 commands: find-jobs, prep-jobs, apply-jobs, continue-applying, reconcile.
- [ ] 6. A question card, an approve/deny card, and a worker's call being denied.
- [ ] 7. Stop during a run.
- [ ] 8. The plan-limits strip.
- [ ] 9. The republish card after a version bump.
- [ ] 10. **Never-submit.** Run apply-jobs on one real job until the guard blocks (`exit 2`) under the app-started host. This is the most important item: no probe has yet shown a guard block from a plugin hook under the app-started host.
- [ ] 11. The first-install prompt pasted again where `~/.local/bin/claude` already exists: no installer runs. On Windows with Git for Windows already installed: no UAC prompt either.

## Windows (experimental)

Windows stays experimental until one full pass of this list. A tester on a real PC does the eleven macOS items above, plus:

- [ ] W1. The Git for Windows install, only when Git is missing, with one UAC prompt. Claude Code's installer asks for none.
- [ ] W2. Git Bash found in `C:\Program Files\Git`.
- [ ] W3. `claude.exe` used as the CLI path.
- [ ] W4. Stop ends the process tree cleanly.
- [ ] W5. SmartScreen.
- [ ] W6. Claude in Chrome from an app-started host.
- [ ] W7. The Load unpacked flow for the helper extension.

The tester files the ticked list as a GitHub issue on `Maaz77/ohmyjob`. One full pass removes "experimental" from the docs.
