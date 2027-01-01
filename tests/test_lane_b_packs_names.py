"""Lane B, second round, row B11: the names people give to the parts of a prompt.

Each name once as a bold lead and once as a heading above the same few lines: what stands below it
has to be read as what the name says."""

import pytest
from test_lane_b_packs_asked_cases import seen, the_agent_image  # noqa: F401

VERIFIES = (
    "Verify|Verification|How to test|How to verify|Verification steps|Verification commands|"
    "Local verification|Validation|Run before committing|Before declaring complete, run|"
    "Before you open the PR, run|Before committing|Test commands|Commands to verify|"
    "Verify locally|Checks to run|Self-verification|Sanity checks|Smoke test|"
    "Testing instructions|Test instructions|Quality gates|Run these checks|Final checks|"
    "Pre-PR checklist|Proof|Evidence|Gate|Acceptance test|Acceptance tests|Test it|Prove it|"
    "How we know it works|Verification (must pass)|Verification checklist|Post-conditions|"
    "Required checks before finishing|Definition of done & verification|"
    "Acceptance / verification"
).split("|")  # fmt: skip

DONE = (
    "Definition of done|Definition of Done (DoD)|DoD|Done when|Done means|Exit criteria|"
    "Exit conditions|Success criteria|Acceptance|Acceptance criteria|"
    "Acceptance criteria (all must hold)|Success looks like|You are done when|"
    "This prompt is done when|The task is complete when|Completion criteria|Complete when|"
    "Finished when|Deliverables and acceptance|Expected outcome|Expected result|"
    "Success metrics|Acceptance checklist|Ready when|Exit gate|Must be true at the end|"
    "Definition of finished|What done looks like|Acceptance Criteria (Given/When/Then)|"
    "Criteria for success|Conditions of satisfaction|Requirements for merge|Merge criteria|"
    "Ship criteria"
).split("|")  # fmt: skip

STOPS = (
    "Stop if|STOP if|Stop conditions|STOP conditions|Halt when|Halt conditions|Stop and ask if|"
    "Stop and ask|Stop and report if|Abort if|Abort conditions|Escalate if|Escalate when|"
    "When to stop|When blocked|If blocked|If you get stuck|Do not proceed if|Don't continue if|"
    "Kill criteria|Stop-the-line|Bail out if|Ask first if|Stop rules|Red flags — stop|"
    "Tripwires|Hard stops|Stop immediately if|Pause and ask if|STOP AND ASK|Conditions to stop|"
    "Stopping conditions|Do not guess; stop if|Ask a human if"
).split("|")  # fmt: skip

FILES = (
    "Files|Files to touch|Files you may touch|Files you may create or modify|Allowed files|"
    "Allowed paths|Scope lock|In scope|Files in scope|May touch|You may edit|Write access|"
    "Touch only|Only touch|Files to create|Files to modify|Files changed|New files|"
    "Expected files|File scope|Writable paths|Paths you own|Edit only|You may only change|"
    "Target files|Affected files|Files to create/modify|Files (create or modify only these)|"
    "Permitted files|Change only|File allowlist|Where to work|Owned files|"
    "Files touched by this prompt"
).split("|")  # fmt: skip

FORBIDDEN = (
    "Do not touch|Out of bounds|Out of scope|Off limits|Forbidden files|Forbidden paths|"
    "Read only|Read first|Files to read|Never modify|Must not change|Hands off|"
    "Files you must not touch|No-go|Frozen files|Protected files|Leave alone|Reference files|"
    "Existing files to follow|Non-goals|Not in scope|Do NOT edit these files|Denylist|"
    "Files to avoid|Untouchable|Context files|Relevant files (read)"
).split("|")  # fmt: skip

BELOW = {
    "verifies": "```bash\npytest tests/lock -q\n```",
    "done": "- The gate opens once.\n- `pytest tests/lock -q` passes.",
    "stops": "- the table `boats` is missing",
    "files": "- `lock/gate.py`\n- `tests/test_gate.py`",
    "forbidden": "- `lock/gate.py`\n- `harbour/`",
}  # fmt: skip
NAMES = {"verifies": VERIFIES, "done": DONE, "stops": STOPS, "files": FILES, "forbidden": FORBIDDEN}


@pytest.mark.parametrize("style", ["**{}:**", "### {}"], ids=["lead", "heading"])
@pytest.mark.parametrize(("what", "name"), [(w, n) for w in NAMES for n in NAMES[w]])
def test_a_part_is_known_by_its_name(what, name, style):
    text = ("# Harbour — prompt pack\n\n## Prompt 1 — The lock\n\n**Your task.** Build it.\n\n"
            f"{style.format(name)}\n\n{BELOW[what]}\n\n## Prompt 2 — The crane\n\nGo.\n")  # fmt: skip
    came = seen(text)[2]
    if what in ("verifies", "done"):
        assert came["runs"] == ["pytest tests/lock -q"]
        assert came["done"] or what == "verifies"
    elif what == "stops":
        assert came["stops"] == ["the table `boats` is missing"]
    else:
        assert came["files"] == (["lock/gate.py", "tests/test_gate.py"] if what == "files" else [])
