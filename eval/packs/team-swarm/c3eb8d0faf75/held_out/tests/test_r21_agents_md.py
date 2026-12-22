"""Review R21 — AGENTS.md rule 7 says what happens to a failed task."""

import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def rule(number: int) -> str:
    with open(os.path.join(ROOT, "AGENTS.md")) as f:
        text = f.read()
    match = re.search(rf"^{number}\. (.*?)(?=^\d+\. |^## |\Z)", text, re.M | re.S)
    assert match, f"AGENTS.md has no rule {number}"
    return " ".join(match.group(1).split())


def test_rule_7_names_morning_triage_and_the_needs_human_issue():
    seven = rule(7)
    assert seven == (
        "If a task is impossible or underspecified, fail it with a clear reason — "
        "that routes it to morning triage as a `needs-human` issue. Do not thrash."
    )
    assert "morning triage" in seven and "`needs-human` issue" in seven
    assert "DLQ" not in seven
