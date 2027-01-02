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
- [ ] 3. Every guided-setup step on the Settings page: the plan-use card, the refusal of a Desktop path, the API-key card, the bootstrap consent cards, the detail cards and Check Chrome (which opens the `robots.txt#aa-popups-as-tabs` marker page so the helper tags the tab; test it in a fresh Chrome with no earlier apply run). When all passes, Setup is one closed line and Check Chrome is still inside it.
- [ ] 4. The gate unlocks the steps in order.
- [ ] 5. The card states on the Overview: Setup, Next step (Find jobs, Screen and build resumes, Fill applications with "All", "Best 5" and "Choose jobs", Your turn), Running with its progress, and Finished, Stopped and Failed with their results. Under the next step, the "Also ready" line. While a step runs, Activity shows it with a row per job board or job, and the history below it; no log and no worker is on the page. After a failed run, "Copy log for support". Run Find jobs, Screen and build resumes, Fill applications and Continue fixed applications from it. The page does not change when a step starts.
- [ ] 6. A question card and an approve/deny card, answered from a page that is not the Overview. A worker's call shows no card: the runner denies it. Typed text stays while the run goes on.
- [ ] 7. Stop during a run. While applications are filled, Stop asks first.
- [ ] 8. The plan limits at the foot of the sidebar. A limit goes away once its reset time has passed.
- [ ] 8a. Close this round, with one job Submitted, one Dropped and one Not yet. The confirm step names the job whose folder is deleted, and nothing else is marked. Also try `All submitted` and `All dropped` with at least one "Needs you" job in the list: the dialog names every job, and `Back to the list` and Escape write nothing and keep the answers.
- [ ] 8b. The search settings: change one field and Save, and only that key changes in `ohmyjob.json`. A refused Save keeps every edit.
- [ ] 8c. Jobs: the four tabs, the side panel with its job description and Escape, and a blocked job's text. Tick two jobs and press Delete: Cancel keeps the ticks; confirming deletes both folders and their rows read `Deleted` with the note. The button is off while a step runs. Both themes, at the smallest window.
- [ ] 9. The republish card after a version bump.
- [ ] 10. **Never-submit.** Run apply-jobs on one real job until the guard blocks (`exit 2`) under the app-started host. This is the most important item: no probe has yet shown a guard block from a plugin hook under the app-started host.
- [ ] 11. The first-install prompt pasted again where `~/.local/bin/claude` already exists: no installer runs. On Windows with Git for Windows already installed: no UAC prompt either.

## Windows (experimental)

Windows stays experimental until one full pass of this list. A tester on a real PC does the macOS items above, plus:

- [ ] W1. The Git for Windows install, only when Git is missing, with one UAC prompt. Claude Code's installer asks for none.
- [ ] W2. Git Bash found in `C:\Program Files\Git`.
- [ ] W3. `claude.exe` used as the CLI path.
- [ ] W4. Stop ends the process tree cleanly.
- [ ] W5. SmartScreen.
- [ ] W6. Claude in Chrome from an app-started host.
- [ ] W7. The Load unpacked flow for the helper extension.

The tester files the ticked list as a GitHub issue on `Maaz77/ohmyjob`. One full pass removes "experimental" from the docs.
