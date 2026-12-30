"""What the machine's owner chose for the hosted engines. Read when asked, never at import.

Everything here is off, or zero, until somebody sets it (deploy/.env, or the shell).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ingest import engine_route

LOGIN, KEY = "login", "key"
CHECKOUT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))


class SettingError(Exception):
    """A setting nobody can work with; the message names it and what it may be."""


def turned_on() -> tuple[str, ...]:
    """HOSTED_ENGINES: the engines this machine's owner turned on, e.g. `claude,codex`."""
    names = [n.strip().lower() for n in os.environ.get("HOSTED_ENGINES", "").split(",")]
    return tuple(name for name in engine_route.HOSTED if name in names)


def auth(engine: str) -> str:
    """HOSTED_AUTH_<ENGINE>: `login` (the tool as its owner signed it in) or `key`."""
    name = f"HOSTED_AUTH_{engine.upper()}"
    value = os.environ.get(name) or LOGIN
    if value not in (LOGIN, KEY):
        raise SettingError(f"{name}={value}: it is `login` or `key`")
    return value


def model(engine: str) -> str:
    """HOSTED_MODEL_<ENGINE>: for tasks that name no model; empty is the tool's own choice."""
    return os.environ.get(f"HOSTED_MODEL_{engine.upper()}", "")


def _number(name: str, default: str, least: str = "0") -> Decimal:
    raw = os.environ.get(name) or default
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = Decimal(-1)
    if not value.is_finite() or value < Decimal(least):
        raise SettingError(f"{name}={raw}: it is a number, {least} or more")
    return value


def budget_usd() -> Decimal:
    """HOSTED_BUDGET_USD: what all runs in `key` mode together may ever cost."""
    return _number("HOSTED_BUDGET_USD", "0")


def task_usd() -> Decimal:
    """HOSTED_TASK_USD: what one task's runs in `key` mode may cost."""
    return _number("HOSTED_TASK_USD", "0")


@dataclass
class Allowance:
    """What one task may still use, over all its runs. A run takes what it used away."""

    turns: int
    seconds: float
    tokens: int

    def less(self, used: Allowance) -> Allowance:
        return Allowance(self.turns - used.turns, self.seconds - used.seconds,
                         self.tokens - used.tokens)  # fmt: skip


def allowance() -> Allowance:
    """0 is no way to say `no limit`, nor to switch an engine off (HOSTED_ENGINES is)."""
    return Allowance(
        turns=int(_number("HOSTED_MAX_TURNS", "200", "1")),
        seconds=float(_number("HOSTED_MAX_MINUTES", "60", "0.01")) * 60,
        tokens=int(_number("HOSTED_MAX_TOKENS", "1500000", "1")),
    )


def sandbox_required() -> bool:
    """HOSTED_SANDBOX=off starts an engine whose sandbox was not proven to hold here."""
    value = os.environ.get("HOSTED_SANDBOX") or "required"
    if value not in ("required", "off"):
        raise SettingError(f"HOSTED_SANDBOX={value}: it is `required` or `off`")
    return value == "required"


def read_paths() -> list[str]:
    """HOSTED_READ_PATHS: directories an engine's commands may read beside the clone and
    the system's own, colon-separated (a toolchain in the home directory)."""
    raw = os.environ.get("HOSTED_READ_PATHS", "").split(":")
    paths = [os.path.realpath(os.path.expanduser(p)) for p in raw if p.strip()]
    for path in paths:
        for closed in (os.path.realpath(os.path.expanduser("~")), CHECKOUT):
            if os.path.commonpath([path, closed]) == path:
                raise SettingError(
                    f"HOSTED_READ_PATHS: {path} holds {closed}, which stays closed to the "
                    "engines; name the directories they need"
                )
    return paths
