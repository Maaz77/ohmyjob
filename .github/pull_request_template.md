## What and why

<!-- What this changes and why. Link the issue: Closes #123 -->

## How it was tested

<!-- Tests added or run, and anything checked by hand. -->

## Checklist

- [ ] Base branch is `develop` (or `main` for `release/*` / `hotfix/*`)
- [ ] `uv run --frozen pytest -q tests` passes
- [ ] `uv run --frozen python scripts/static_analysis.py` passes
- [ ] No personal data added (names, emails, resumes, screenshots)
- [ ] Docs updated if behaviour or commands changed
- [ ] If the guard or hooks changed: the refusals are still covered by tests, and this PR says so
