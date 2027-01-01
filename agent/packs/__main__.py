"""python -m agent.packs <command> …: what scripts/pack.sh runs in the agent image."""

from __future__ import annotations

import importlib
import sys

# command -> module here : function(argv) -> exit code
COMMANDS = {
    "check": "check:main", "start": "start:main", "continue": "start:continue_main",
    "status": "status:main", "run": "runner:main", "write": "write:main",
    "import": "from_pdf:main",
}  # fmt: skip


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(f"usage: python -m agent.packs {'|'.join(COMMANDS)} …", file=sys.stderr)
        return 2
    module, _, function = COMMANDS[argv[0]].partition(":")
    try:
        return getattr(importlib.import_module(f"agent.packs.{module}"), function)(argv[1:])
    except (OSError, ValueError) as err:
        print(f"pack: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
