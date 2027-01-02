"""What a named gate means here: a stage of the checks profile, or checks in it (lane B,
row B3).

The names are looked up in the profile at the base commit, which no change can write; in
a repository without one, in the gate's own commands (QUALITY_FAST_CHECK,
QUALITY_CHECKS). Case does not matter. In this order:
  1. a stage that has a check: `fast`, `types`, `full`
  2. a check, by its command as it is written there
  3. the checks that run this program, whatever starts it: `pytest` is `uv run pytest -q`
     too, `lint` is `npm run lint` and `make lint`, `ruff format` is `ruff format --check .`,
     `coverage` and `pytest` are both `coverage run -m pytest`
What a shell is told to run (`sh -c "…"`) is not looked into: its green is not theirs.
"""

from __future__ import annotations

import shlex

from agent.checks_profile import STAGES, Check, Profile, matches
from agent.commands import program, readings

Found = list[tuple[str, Check]]  # (its stage, the check)


def own_gate(fast: str, checks: str) -> Profile:
    """The gate of a repository without a profile, in the form of one."""
    runs = [shlex.split(c) for c in checks.split(";") if c.strip()]
    # as sandbox.check_workspace(): 5 is pytest without a test, nothing to fail
    full = [Check(run=run, ok=(0, 5) if run[0] == "pytest" else (0,)) for run in runs]
    first = shlex.split(fast)
    return Profile(fast=[Check(run=first, files=["**/*.py"])] if first else [], full=full)


def beside(more: Profile, here: Profile) -> Profile:
    """The checks of `more` that `here` does not run at the same stage."""

    def left(theirs: list[Check], ours: list[Check]) -> list[Check]:
        runs = [check.run for check in ours]
        return [check for check in theirs if check.run not in runs]

    return Profile(fast=left(more.fast, here.fast), types=left(more.types, here.types),
                   full=left(more.full, here.full))  # fmt: skip


def together(here: Profile, more: Profile) -> Profile:
    return Profile(fast=here.fast + more.fast, types=here.types + more.types,
                   full=here.full + more.full)  # fmt: skip


def shown(check: Check) -> str:
    return shlex.join(check.run)


def resolve(name: str, profile: Profile) -> Found:
    """The checks `name` means; none: it does not exist here."""
    wanted = " ".join(name.split()).lower()
    checks = [(stage, check) for stage in STAGES for check in getattr(profile, stage)]
    if wanted in STAGES:
        return [(stage, check) for stage, check in checks if stage == wanted]
    written = [found for found in checks
               if wanted in (" ".join(found[1].run).lower(), shown(found[1]).lower())]  # fmt: skip
    if written:
        return written
    try:
        words = shlex.split(name)
    except ValueError:  # a quotation mark without its other half
        return []
    if not words:
        return []
    # a word that only starts programs is a check's name where it starts none: `uv sync`
    asked = _lower((readings(words) or [[program(words[0]), *words[1:]]])[0])
    return [found for found in checks
            if any(_lower(r)[: len(asked)] == asked for r in readings(found[1].run))]  # fmt: skip


def _lower(words: list[str]) -> list[str]:
    return [word.lower() for word in words]


def results(names: list[str], allowed: list[str], profile: Profile,
            changed: list[str]) -> list[dict]:  # fmt: skip
    """What a green gate says of each name: types and full ran in it, a fast check when
    the change has a file for it."""
    may_miss = {" ".join(name.split()).lower() for name in allowed}
    found = []
    for name in names:
        checks = resolve(name, profile)
        if checks:
            ok, said = True, _said(checks, changed)
        elif " ".join(name.split()).lower() in may_miss:
            ok, said = True, "does not exist here; the pack allows that"
        else:
            ok, said = False, f"does not exist here (there are {_there(profile)})"
        found.append({"kind": "gate", "name": name, "ok": ok, "said": said})
    return found


def _said(checks: Found, changed: list[str]) -> str:
    ran = [f"`{shown(c)}`" for stage, c in checks
           if stage != "fast" or any(matches(path, c.files) for path in changed)]  # fmt: skip
    if not ran:
        return "no changed file it applies to"
    more = f" and {len(ran) - 4} more" if len(ran) > 4 else ""
    return f"green: {', '.join(ran[:4])}{more}"


def _there(profile: Profile) -> str:
    """What a name could have meant: every word here means a check."""
    stages = [stage for stage in STAGES if getattr(profile, stage)]
    checks = [check for stage in stages for check in getattr(profile, stage)]
    programs = [reading[0] for check in checks
                for reading in readings(check.run) or [[shown(check)]]]  # fmt: skip
    return ", ".join(list(dict.fromkeys([*stages, *programs]))[:20]) or "no checks at all"
