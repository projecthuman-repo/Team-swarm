#!/usr/bin/env python3
"""`make model-qualify` inside the agents' image (scripts/models.sh; PHC-fit round, A1).

    model_qualify.py run <label> <n>       the first n tasks of the smoke pack on AIDER_MODEL,
                                           once; the summary as JSON on standard output
    model_qualify.py report <now> <other>  two summaries side by side. No verdict: a single
                                           run of ten tasks is none (conventions/evaluation.md)

The runs are scripts/shadow_eval.py's: the same tasks, engine and gate as every smoke run.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import shadow_eval  # noqa: E402


def outcome(result: dict) -> str:
    if result.get("timed_out"):
        return "cut off by the time limit"
    if result.get("error"):
        return "failed"
    return "green" if result["green"] else "green after repair"


def report(now: dict, other: dict) -> str:
    sides = (now, other)
    lines = [f"| task | {now['label']} | {other['label']} |", "|---|---|---|"]
    for a in now["results"]:
        row = [a["name"].removesuffix(".json")]
        for side in sides:
            r = next((x for x in side["results"] if x["name"] == a["name"]), None)
            row.append(f"{outcome(r)}, {r['latency_s'] / 60:.1f} min" if r else "not run")
        lines.append(f"| {' | '.join(row)} |")
    for title, key, form in (
        ("green at the first try", "green_rate", "{:.0%}"),
        ("tokens a task", "avg_tokens", "{:.0f}"),
        ("seconds a task", "avg_latency_s", "{:.0f}"),
    ):
        lines.append(f"| **{title}** | {' | '.join(form.format(s[key]) for s in sides)} |")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "report":
        with open(argv[1]) as a, open(argv[2]) as b:
            print(report(json.load(a), json.load(b)))
        return 0
    if len(argv) != 3 or argv[0] != "run":
        print(__doc__, file=sys.stderr)
        return 2
    logging.basicConfig(level="INFO")  # standard error
    pack = shadow_eval.load_golden_pack()[: int(argv[2])]
    if not pack:
        raise SystemExit(f"no golden tasks in {shadow_eval.GOLDEN_DIR}")
    with contextlib.redirect_stdout(sys.stderr):
        summary = asyncio.run(shadow_eval.run_config(argv[1], {}, pack))
    json.dump(summary, sys.stdout, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
