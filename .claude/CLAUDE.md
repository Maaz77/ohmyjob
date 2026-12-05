@../AGENTS.md

## Claude Code notes

- This repo *is* the plugin. To try a change, install it from a local path in a scratch workspace folder:
  `claude plugin marketplace add /path/to/ohmyjob --scope project`, then `claude plugin install ohmyjob@ohmyjob --scope project`.
- Unless the plugin is enabled for this folder, its hooks do not run while you work here, so nothing stops a bad guard
  change except the tests. Run them.
