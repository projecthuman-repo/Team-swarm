"""What a model costs where its tool counts tokens and not money (Codex).

Claude Code reports what a run cost; Codex reports tokens. In `key` mode the lane has to
know the cost while the run goes on, so it multiplies — with prices.toml, which says
where its numbers are from. A model without a price is refused in `key` mode.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from decimal import Decimal

from agent.hosted.errors import Refused

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prices.toml")
MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    """US dollars for a million tokens."""

    input: Decimal
    cached: Decimal
    cache_write: Decimal
    output: Decimal
    long_over: int  # an answer to more input than this costs more, all of it:
    long_input: Decimal  # times this for input, cached or not
    long_output: Decimal

    def cost(self, usage: dict) -> Decimal:
        """One answer of the model, from the counts Codex gives it."""
        total = int(usage["input_tokens"])
        cached = int(usage.get("cached_input_tokens") or 0)
        written = int(usage.get("cache_write_input_tokens") or 0)
        into = (total - cached - written) * self.input + cached * self.cached
        into += written * self.cache_write
        out = int(usage["output_tokens"]) * self.output
        if total > self.long_over:
            into, out = into * self.long_input, out * self.long_output
        return (into + out) / MILLION


def table() -> dict:
    with open(FILE, "rb") as f:
        return tomllib.load(f, parse_float=Decimal)


def of(model: str) -> Price:
    data = table()
    known, long = data["model"], data["long"]
    if model not in known:
        raise Refused(
            f"by API key Codex runs only a model whose price is known, so that a budget can "
            f"hold it, and {f'`{model}`' if model else 'none'} is set: put one of "
            f"{', '.join(sorted(known))} into HOSTED_MODEL_CODEX (or the task), or add the "
            "price to agent/hosted/prices.toml"
        )
    entry = {k: Decimal(v) for k, v in known[model].items()}
    return Price(entry["input"], entry["cached"], entry.get("cache_write", entry["input"]),
                 entry["output"], int(long["over"]), Decimal(long["input"]),
                 Decimal(long["output"]))  # fmt: skip
