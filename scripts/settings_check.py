"""`settings_check.py < ohmyjob.json`: validate settings text with the engine's own rules, for the ohmyjob app's form.

Prints `ok` (exit 0), or one `ohmyjob: ` line naming the bad key (exit 3). Writes nothing.
"""

from __future__ import annotations

import json
import sys

import workspace as W


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")  # Windows defaults a pipe to the ANSI code page
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        W.validate_config(json.loads(sys.stdin.read()))
    except (W.ConfigError, ValueError) as exc:
        print(f"ohmyjob: {exc}")
        return 3
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
