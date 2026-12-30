"""python -m agent.packs <command> …: what scripts/pack.sh runs in the agent image."""

from __future__ import annotations

import importlib
import sys

# command -> its module here, which has main(argv) -> exit code
COMMANDS = {"check": "check"}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(f"usage: python -m agent.packs {'|'.join(COMMANDS)} …", file=sys.stderr)
        return 2
    module = importlib.import_module(f"agent.packs.{COMMANDS[argv[0]]}")
    try:
        return module.main(argv[1:])
    except (OSError, ValueError) as err:
        print(f"pack: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
