# Contributing to ohmyjob

Thanks for helping. This page covers setting up, the branch workflow, and what a pull request needs.

## Before you start

- Look for an existing [issue](https://github.com/Maaz77/ohmyjob/issues). If there is none, open one first for anything
  larger than a typo, so the approach can be agreed before you write code.
- Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/SAFETY.md](docs/SAFETY.md).
- Coding agents: [AGENTS.md](AGENTS.md) has the same rules in short form.

## Set up

You need macOS or Linux, [uv](https://docs.astral.sh/uv/), [ripgrep](https://github.com/BurntSushi/ripgrep), Node 22
(for eslint) and git. Claude Code is needed for `claude plugin validate` and for trying the plugin by hand.

```bash
git clone git@github.com:Maaz77/ohmyjob.git
cd ohmyjob
git switch develop
uv run --frozen pytest -q tests
```

To keep the ruff reformat commit out of `git blame`:

```bash
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

## Branches (gitflow)

| Branch | Purpose | Branches from | Merges into |
|---|---|---|---|
| `main` | Released code. What users install. | — | — |
| `develop` | Integration of finished work. | `main` | `main` (through a release) |
| `feat/…`, `fix/…`, `refactor/…`, `docs/…`, `test/…`, `chore/…`, `ci/…` | One change each. | `develop` | `develop` |
| `release/x.y.z` | Version bump and final fixes. | `develop` | `main`, then back into `develop` |
| `hotfix/…` | Urgent fix to a release. | `main` | `main`, then back into `develop` |

Nobody pushes to `main` or `develop` directly. Everything lands through a pull request.

## Make a change

```bash
git switch develop && git pull
git switch -c fix/short-description
# edit, then:
uv run --frozen pytest -q tests
uv run --frozen python scripts/static_analysis.py
claude plugin validate --strict .
git push -u origin fix/short-description
gh pr create --base develop
```

### Commits

Use [Conventional Commits](https://www.conventionalcommits.org): `type(scope): summary`.

- Types: `feat`, `fix`, `refactor`, `test`, `docs`, `style`, `chore`, `ci`, `revert`.
- Scope is the area: `guard`, `hooks`, `scrape`, `prep`, `apply`, `tracker`, `setup`, `resume`, `extension`, `ci`, …
- Summary in the imperative, lower case, no full stop: `fix(tracker): keep the row order when a job is dropped`.

### Pull requests

- Base branch: `develop` (or `main` for `release/*` and `hotfix/*`).
- Fill in the PR template and link the issue (`Closes #123`).
- One concern per PR. Keep refactors out of bug fixes.
- CI must pass: plugin validation, static analysis, tests, PII gate, the TinyTeX resume build and the extension tests.
- New logic comes with a test. A bug fix comes with a test that fails without the fix.

## Rules that are not negotiable

- **The never-submit guard is never weakened.** A change to `scripts/hooks.py`, `scripts/hook.sh` or
  `hooks/hooks.json` needs tests proving the refusals still hold, and must be called out in the PR description.
- **No personal data.** Sample data uses the made-up "Alex Example". CI runs a PII gate against a private term list.
  Never commit a real resume, name, email or address, including in test fixtures and screenshots.
- **Resumes use only the user's own facts.** Tailoring may not invent numbers, dates, employers, degrees or titles.

## Releases

1. `git switch -c release/x.y.z develop`.
2. Bump `version` in `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and `pyproject.toml`.
3. PR `release/x.y.z` into `main`. After it merges, tag `vx.y.z` on `main` and open a PR from `main` into `develop`.

## Issues and labels

| Label | Meaning |
|---|---|
| `bug`, `enhancement`, `documentation`, `chore` | What kind of work it is. |
| `epic`, `spec` | A tracking issue with child tickets, or the written spec for one. |
| `area:*` | The part of the code it touches (`area:guard`, `area:cli`, `area:setup`, `area:workspace`, `area:ci`, …). |
| `platform:*` | Only affects one OS (`platform:windows`). |
| `priority:high`, `priority:medium`, `priority:low` | How soon it should be done. |
| `needs-triage`, `needs-info` | Waiting for a maintainer, or for the reporter. |
| `ready-for-agent`, `ready-for-human` | Fully specified and ready to pick up. |
| `good first issue`, `help wanted` | Good places for new contributors to start. |

## Security

If you find a way around the never-submit guard, or a way the plugin could leak a user's data, do not open a public
issue. Use GitHub's [private vulnerability reporting](https://github.com/Maaz77/ohmyjob/security/advisories/new) instead.

## License

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
