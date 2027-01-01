# ruff: noqa: E501 - the packs are read as they stand
"""Lane B, second round, row B11: what an older pack's prompt asks for, from the file to the
text of its task and what the gate runs (agent/packs/parts.py, verify.py, asked.py)."""

import os
import re
import shlex
import subprocess

import pytest

from agent.packs import asked, check, forms, parts, program, release, verify
from agent.packs.registry import Repository

HERE = os.path.dirname(os.path.abspath(__file__))
WRITTEN = os.path.join(HERE, "fixtures", "packs", "written")
IMAGE = {"pytest", "ruff", "mypy", "python", "python3", "bash", "sh", "git", "jq"}
TICKS = "`" * 3


@pytest.fixture(autouse=True)
def the_agent_image(monkeypatch):
    """The tools of the agent image, whatever this machine has."""
    monkeypatch.setattr(verify.shutil, "which", lambda name: name if name in IMAGE else None)


def repository(files=None):
    files = files or {"README.md": "# Tern\n"}
    return Repository("swarm/tern", files, files.__getitem__)


def written(text, files=None, strict=False):
    packs = check.read_all([("tern.md", text.encode())], strict=strict)
    program.check(packs, repository(files), every=True)
    return packs[0]


def fixture(name, files=None):
    with open(os.path.join(WRITTEN, name), encoding="utf-8") as f:
        text = f.read()
    return text, written(text, files)


def task(pack, number, files=None):
    prompt = next(p for p in pack.prompts if p.number == number)
    repo = repository(files)
    return release.body(pack, prompt, release.rules(prompt, repo, [pack], pack), [], "", repo)


def names(entries):
    return [entry.name for entry in entries]


# --- the acceptance, in the words it is written in ----------------------------------------------

LEADS = ("**Acceptance criteria.** ", "### Acceptance Criteria\n\n", "**Definition of done.**\n")
WORDINGS = [  # the text, its tests, its gates, its commands
    ("- Test `boat_is_moored_once` passes in CI (two ropes, one `cleats` row).\n- CI gates: `lint`, `unit`.",
     ["boat_is_moored_once"], ["lint", "unit"], []),
    ("Tests in `tests/p/test_s.py`: `test_a`, `test_b`. CI gates green: `lint`, `unit`.",
     ["tests/p/test_s.py::test_a", "tests/p/test_s.py::test_b"], ["lint", "unit"], []),
    ("Tests (exact names): `a_b`, `c_d`; CI gates: lint, unit.", ["a_b", "c_d"], ["lint", "unit"], []),
    ("Named tests: `rope_holds`, `rope_ends` — both in `tests/test_rope.py`.",
     ["tests/test_rope.py::rope_holds", "tests/test_rope.py::rope_ends"], [], []),
    ("`rope_holds` and `rope_ends` in `tests/test_rope.py` pass.",
     ["tests/test_rope.py::rope_holds", "tests/test_rope.py::rope_ends"], [], []),
    ("**Tests (exact names):**\n\n- `rope_holds`\n- `rope_ends` — at night\n\n**CI gates:**\n\n- lint\n- unit",
     ["rope_holds", "rope_ends"], ["lint", "unit"], []),
    ("- Tests:\n  - `rope_holds` passes\n  - `rope_ends` passes\n- Gates:\n  - `lint`\n  - `rope-check` (new)",
     ["rope_holds", "rope_ends"], ["lint", "rope-check"], []),
    ("- [ ] Test `rope_holds` is green\n- [ ] Gate `rope-check` is green", ["rope_holds"], ["rope-check"], []),
    ("- New test `tests/test_a.py::test_one` passes.\n- All CI gates stay green: lint, typecheck, unit.",
     ["tests/test_a.py::test_one"], ["lint", "typecheck", "unit"], []),
    ("- Unit tests `test_a` / `test_b`; integration test `twice_is_refused`.\n- CI green: `lint` + `unit`",
     ["test_a", "test_b", "twice_is_refused"], ["lint", "unit"], []),
    ("The `lint` and `unit` gates are green. `rope-check` becomes a required gate.",
     [], ["lint", "unit", "rope-check"], []),
    ("- `boat_is_moored_once` passes\n- `make lint` exits 0", ["boat_is_moored_once"], [], ["make lint"]),
    ("CI gates green: lint, typecheck, unit, license-gate and rope-check.",
     [], ["lint", "typecheck", "unit", "license-gate", "rope-check"], []),
    ("- Test `a boat is moored once` passes in CI.", ['"a boat is moored once"'], [], []),
    ("Exact tests: test_a, test_b, test_c. Gates: lint · unit · typecheck",
     ["test_a", "test_b", "test_c"], ["lint", "unit", "typecheck"], []),
    ("1. Test `a_b_c` passes in CI.\n2. Tests `d_e_f`, `g_h_i` pass in CI.\n3. CI gates: `lint`.",
     ["a_b_c", "d_e_f", "g_h_i"], ["lint"], []),
    ("| Test | Proves |\n|---|---|\n| `rope_holds` | the knot |\n| `rope_ends` | the cut |",
     ["rope_holds", "rope_ends"], [], []),
    ("CI gates: all green.", [], ["LINTX", "UNITX"], []),  # those of the header
    ("Go tests `TestRopeHolds`, `TestRopeEnds` pass; gates: `go vet`",
     ["TestRopeHolds", "TestRopeEnds"], ["go vet"], []),
    ("`tests/test_rope.py` passes; `pytest -q` is green", ["tests/test_rope.py"], [], ["pytest -q"]),
    ("CI gates: `lint`, `unit`, and `make test`.", [], ["lint", "unit"], ["make test"]),
    ("Tests `rope_holds` (dry), `rope_ends` (wet) and\n`rope_moves` (both) pass in CI.\nCI gates: `lint`,\n`unit`.",
     ["rope_holds", "rope_ends", "rope_moves"], ["lint", "unit"], []),
    ("All of the following tests pass: `rope_holds`, `rope_ends`.", ["rope_holds", "rope_ends"], [], []),
    ("Checks that `lint` and `unit` stay green.", [], ["lint", "unit"], []),
    # no test and no gate, though the words are there
    ("The gate holds on a clean database. No test is skipped.", [], [], []),
    ("Tests cover the empty berth and the full one.", [], [], []),
    ("- A test proves that `ropes` has one row.\n- The table `rope_items` exists.", [], [], []),
    ("- Test: a boat cannot moor twice\n- Test: a lost rope is not lent", [], [], []),
    ("The test database `rope_test` is dropped. Tests run against `postgres`.", [], [], []),
]  # fmt: skip


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("lead", LEADS)
@pytest.mark.parametrize(("text", "tests", "gates", "commands"), WORDINGS)
def test_an_acceptance_in_every_wording(text, tests, gates, commands, lead, strict):
    if lead.endswith("** ") and text[0] in "-1|*":
        lead = lead.strip() + "\n\n"
    head = f"{TICKS}yaml\npack: 04\ngate-stack-at-close: [LINTX, UNITX]\n{TICKS}\n\n" * (
        "LINTX" in gates
    )
    pack = forms.read("a.md", f"# Tern — Prompt Pack\n\n{head}## Prompt 1 — Ropes\n\n**Context.** A rope.\n\n"
                              f"**Your task.** Write `a.py`.\n\n{lead}{text}\n", strict)  # fmt: skip
    prompt = pack.prompts[0]
    assert (names(prompt.tests), names(prompt.gates), names(prompt.commands)) == (
        tests,
        gates,
        commands,
    )
    assert not (strict and pack.problems)


def test_the_acceptance_of_a_chained_pack_reaches_the_task_and_the_gate():
    """Two wordings that the owner's largest family of packs has."""
    text, pack = fixture("08-tide-table.md")
    assert not pack.problems
    assert [names(p.tests) for p in pack.prompts] == [
        ["test_tide_is_never_guessed", "test_tide_file_round_trip"],
        ["tests/pack08/test_tides.py::test_next_tide_is_the_first_after_now",
         "tests/pack08/test_tides.py::test_no_row_is_an_error"],
        ["test_gap_is_found", "test_whole_year_is_green"]]  # fmt: skip
    assert [names(p.gates) for p in pack.prompts] == [
        ["lint", "unit"], ["lint", "typecheck", "unit"], ["lint", "unit", "tide-check"]]  # fmt: skip
    said = task(pack, "P08-B")
    assert "- `tests/pack08/test_tides.py::test_no_row_is_an_error`" in said
    said = task(pack, "P08-A")
    assert "- Test `tide_is_never_guessed` passes in CI" in said  # the pack's words, unchanged
    assert "- `test_tide_is_never_guessed`" in said  # the name that pytest can run


def test_a_name_without_test_is_looked_for_as_pytest_finds_it():
    text = "## Prompt 1 — Ropes\n\n**Your task.** Write it.\n\n**Acceptance:** Tests `rope_holds`, `test_b` pass.\n"
    text = "# Tern — Prompt Pack\n\n" + text
    pack = written(text)
    assert names(pack.prompts[0].tests) == ["test_rope_holds", "test_b"]
    assert ["`rope_holds`: pytest runs no test of such a name, so it is looked for with `test_` before it"] == [
        n.message for n in pack.notes if "pytest" in n.message]  # fmt: skip
    other = {"pyproject.toml": '[tool.pytest.ini_options]\npython_functions = ["rope_*"]\n'}
    assert names(written(text, other).prompts[0].tests) == ["rope_holds", "test_b"]
    vitest = {".swarm/checks.toml": '[tests]\nrun = ["npx", "vitest", "run"]\n'}
    assert names(written(text, vitest).prompts[0].tests) == ["rope_holds", "test_b"]


def test_the_repository_under_the_heading_and_a_closing_gate():
    text, pack = fixture("gate-at-the-end.md")
    assert not pack.problems
    assert {p.repository for p in pack.prompts} == {"tern-buoys"}
    last = pack.prompts[1]
    assert names(last.tests) == ["test_whole_harbour"] and names(last.commands) == ["make lint"]
    said = task(pack, "2")
    assert "**Build / verify (no new features — this is the gate):**" in said
    assert "- `test_whole_harbour`" in said
    assert "- `make lint`: there is no `make` in the image the agents work in" in said


SECTIONS = [("Context", "A rope."), ("Objective", "One rope."), ("Constraints (by ID)", "- TRN-001"),
            ("Implementation Steps", "1. Write `a.py`."), ("Out of scope", "Nothing."),
            ("Acceptance Criteria", "- Test `rope_holds` passes in CI.\n- CI gates: `lint`."),
            ("Idempotency Note", "Twice is once.")]  # fmt: skip


def like_ours(without="", more="", acceptance=None):
    """A pack with its header at the very top, as this program's own chained form has it."""
    parts = "\n\n".join(f"### {h}\n\n{acceptance if acceptance and h[0] == 'A' else t}"
                        for h, t in SECTIONS if h != without)  # fmt: skip
    return (f"---\npack: tern-04\ntitle: Ropes\n{more}---\n\n# Pack 4 — Ropes\n\n"
            f"## Prompt 1 — One\n\n{parts}\n\n## Prompt 2 — Two\n\n{parts}\n")  # fmt: skip


@pytest.mark.parametrize("without", ["", *(h for h, _ in SECTIONS[:5])])
@pytest.mark.parametrize("more", ["", "program: tern\nnumber: 4\n"])
def test_an_older_pack_may_look_like_this_programs_own_form(without, more):
    """Its header stands at the very top. What it lacks is no problem, and is one with STRICT=1."""
    text = like_ours(without, more)
    pack = forms.read("a.md", text, strict=False)
    assert pack.form == "written" and not pack.problems
    assert [names(p.tests) for p in pack.prompts] == [["rope_holds"]] * 2
    strict = forms.read("a.md", text)
    assert strict.form == "chained" and strict.problems


def test_what_is_wrong_in_this_programs_own_form_stays_refused():
    text = like_ours(acceptance="Tests:\n- `tests/test_a.py::test_*`\n\nCI gates: `lint`")
    pack = forms.read("a.md", text, strict=False)
    assert pack.form == "chained"
    assert "`tests/test_a.py::test_*` is not an exact test name" in [
        p.message for p in pack.problems
    ]
    # and a header that only a pack of before has is no header of ours
    older = forms.read("a.md", like_ours(more="invariants-in-scope: [TRN-001]\n"), strict=False)
    assert older.form == "written" and not older.problems


# --- each layout, from the file to the task ---------------------------------------------------


@pytest.mark.parametrize("name", sorted(os.listdir(WRITTEN)))
def test_a_task_holds_the_whole_text_and_what_is_shared(name):
    text, pack = fixture(name)
    assert not pack.problems, [str(p) for p in pack.problems]
    for prompt in pack.prompts:
        body = task(pack, prompt.number)
        assert prompt.text.strip() and prompt.text in body
        # as it is written: every line of the file between two prompts, in its order
        lines = text.splitlines()[prompt.span.start : prompt.span.stop]
        assert [x for x in prompt.text.splitlines() if x.strip()] == [x for x in lines if x.strip()]
        assert pack.context in body and prompt.shared in body
        assert body.count(asked.OURS) == 1
        for other in pack.prompts:
            assert other is prompt or other.text not in body
        for test in prompt.tests:
            assert f"- `{test.name}`" in body


def test_layout_2_prompts_under_phases():
    _, pack = fixture("phases.md")
    body = task(pack, "T01")
    assert names(pack.prompts[0].tests) == ["tests/test_boats.py::test_a_boat_has_a_name"]
    assert "## For the prompts of “" in body and pack.prompts[0].shared in body
    assert "Gap audit" not in body and "Running this pack" not in body
    last = task(pack, "T03")
    assert pack.prompts[0].shared != pack.prompts[2].shared and pack.prompts[0].shared not in last


def test_layout_3_the_prompt_is_one_fenced_block():
    _, pack = fixture("fenced-capitals.md")
    first = pack.prompts[0]
    assert names(first.files) == ["machine/slot.py", "tests/test_slot.py"]
    assert names(first.tests) == ["tests/test_slot.py::test_the_slot_counts", "tests/test_slot.py"]
    assert names(first.commands) == ["pytest tests/test_slot.py"] and first.repository == "tern"
    body = task(pack, "1")
    assert "Touch only these files:\n- `machine/slot.py`\n- `tests/test_slot.py`" in body
    _, pack = fixture("fenced-prose.md")
    assert names(pack.prompts[0].files) == ["harbour/berths.py", "tests/test_berths.py"]
    assert names(pack.prompts[0].commands) == ["pytest tests/test_berths.py", "ruff check harbour"]


def test_layout_4_bold_leads():
    _, pack = fixture("leads-context.md")
    first = pack.prompts[0]
    assert names(first.stops) == ["The harbour already has a class for boats."]
    assert names(first.tests) == ["tests/test_boats.py"] and names(first.commands) == ["make lint"]
    body = task(pack, "P1.1")
    assert "## When to stop" in body and "SWARM_BLOCKED.md" in body
    assert "- The harbour already has a class for boats." in body
    assert "- `make lint`: there is no `make` in the image the agents work in" in body
    assert verify.script(verify.of(first, repository())) == ""
    assert [n.message for n in pack.notes if "make" in n.message] == [
        "there is no `make` in the image the agents work in: nobody runs `make lint` (prompt P1.1). "
        "The task says so, and a reviewer has to look"]  # fmt: skip

    _, pack = fixture("leads-objective.md")
    second = pack.prompts[1]
    assert names(second.files) == ["fares/discount.py"]
    body = task(pack, "9.2")
    assert "Touch only these files and the files of the tests above:\n- `fares/discount.py`" in body
    assert "- `pytest tests/test_discount.py`" in body
    argv = shlex.split(verify.script(verify.of(pack.prompts[0], repository())))
    assert argv == ["bash", "-exo", "pipefail", "-c", "pytest tests/test_fares.py\nruff check fares"]  # fmt: skip

    _, pack = fixture("leads-standing.md")
    assert "governs every prompt" not in pack.context or "Write tests first" in pack.context
    assert all("Write tests first" in task(pack, p.number) for p in pack.prompts)


def test_layout_5_compact():
    _, pack = fixture("compact.md")
    assert [names(p.tests) for p in pack.prompts] == [
        ["tests/test_found.py"], ["tests/test_search.py"], ["tests/test_letter.py"]]  # fmt: skip
    assert all(p.done for p in pack.prompts)
    assert "**Done when:**" in task(pack, "P17.1")


def test_a_house_pack_keeps_its_task():
    with open(os.path.join(HERE, "fixtures", "packs", "chained-1.md"), encoding="utf-8") as f:
        pack = forms.read("chained-1.md", f.read())
    body = release.body(pack, pack.prompts[0], [], [])
    assert asked.OURS not in body and "When to stop" not in body and not pack.prompts[0].commands


# --- a prompt that names no test --------------------------------------------------------------

LONE = """# Tern — prompt pack

## Prompt 1 — The door

**Task.** Paint the door.

{end}

## Prompt 2 — The window

**Task.** Clean the window.
"""


def report(pack, files=None):
    return "\n".join(check.report(pack, repository(files)))


def test_the_check_says_who_judges_a_prompt_without_a_test():
    said = report(written(LONE.format(end="**Definition of done.** The door is blue.")))
    assert ("tests  none named: judged by the repository's own checks and a reviewer, against its "
            "definition of done (line 7)") in said  # fmt: skip
    assert ("tests  none named: judged by the repository's own checks and a reviewer: it says "
            "nowhere when it is done") in said  # fmt: skip
    said = report(written(LONE.format(end="**Verification.** `ruff check doors`")))
    assert "checks, its commands and a reviewer" in said
    assert "verify ruff check doors — the gate runs it" in said


def test_no_section_is_missed():
    pack = written(LONE.format(end=""))
    assert not pack.problems and not pack.notes
    assert written(LONE.format(end=""), strict=True).problems == []


# --- the commands ------------------------------------------------------------------------------

PROFILE = """
[[fast]]
run = ["ruff", "check", "--force-exclude"]
files = ["**/*.py"]
[[types]]
run = ["mypy", "app"]
[[full]]
run = ["npm", "run", "lint"]
[[full]]
run = ["node", "node_modules/vitest/vitest.mjs", "run"]
[toolchain]
node = "22"
apt = ["make", "shellcheck"]
opa = "1"
[[toolchain.tools]]
name = "squawk"
version = "2.0.0"
license = "MIT"
url = "https://example.org/v{version}/squawk"
sha256 = { amd64 = "AA", arm64 = "BB" }
""".replace("AA", "a" * 64).replace("BB", "b" * 64)
WITH = {"README.md": "x", ".swarm/checks.toml": PROFILE}


def judged(command, files=None):
    text = LONE.format(end=f"**Verification.**\n\n{TICKS}bash\n{command}\n{TICKS}")
    prompt = written(text, files).prompts[0]
    return verify.of(prompt, repository(files))


@pytest.mark.parametrize(
    "command, runs",
    [
        ("pytest tests/test_a.py -q", "pytest tests/test_a.py -q"),
        ("$ pytest tests/test_a.py", "pytest tests/test_a.py"),
        ("python -m pytest tests/test_a.py", "python -m pytest tests/test_a.py"),
        ("DB=x pytest tests/test_a.py  # all green", "DB=x pytest tests/test_a.py"),
        ("uv run pytest tests/test_a.py", "pytest tests/test_a.py"),
        ("poetry run mypy app", "mypy app"),
        ("cd api && uv run pytest tests", "cd api && pytest tests"),
        ("cd api\npytest tests", "cd api && pytest tests"),
        ("source .venv/bin/activate\npytest tests", "pytest tests"),
        ("pytest tests \\\n  --maxfail=1", "pytest tests --maxfail=1"),
        ("./scripts/check.sh all", "./scripts/check.sh all"),
        ("bash scripts/check.sh", "bash scripts/check.sh"),
        ("! grep -rn print app", "! grep -rn print app"),
        ("test -f app/door.py", "test -f app/door.py"),
        ("git diff --exit-code docs", "git diff --exit-code docs"),
        ("python - <<'EOF'\nimport app\nEOF", "python - <<'EOF'\nimport app\nEOF"),
        ("for f in a b; do\n  test -f $f\ndone", "for f in a b; do\n  test -f $f\ndone"),
    ],
)
def test_a_command_the_image_can_run_is_run(command, runs):
    (one,) = judged(command)
    assert (one.runs, one.why, one.by) == (runs, "", "")


@pytest.mark.parametrize(
    "command, why",
    [
        ("make lint", "there is no `make`"),
        ("npm test -- --run", "there is no `npm`"),
        ("docker compose up -d", "there is no `docker`"),
        ("kubectl get pods", "there is no `kubectl`"),
        ("curl -f localhost:8080/health", "there is no `curl`"),
        ("cd web && pnpm lint", "there is no `pnpm`"),
        ("uv run alembic upgrade head", "it needs a database"),
        ("pip install -e .", "it fetches from the network"),
        ("npm ci", "it fetches from the network"),
        ("python manage.py runserver", "it does not end by itself"),
        ("uvicorn app:app", "it does not end by itself"),
        ("npm run dev", "it does not end by itself"),
        ("python app.py &", "it goes on in the background"),
        ("pytest tests/<your test>.py", "it is no exact command"),
        ("pytest ...", "it is no exact command"),
        ("grep -rn TODO app", "it only shows something"),
        ("git log --oneline", "it only shows something"),
        ("pytest tests && git push", "that is the swarm's own work"),
    ],
)
def test_a_command_nobody_runs_says_why(command, why):
    (one,) = judged(command)
    assert not one.runs and one.why.startswith(why), one
    pack = written(LONE.format(end=f"**Verification.**\n\n{TICKS}bash\n{command}\n{TICKS}"))
    assert any(n.message.startswith(why) and n.line == 10 for n in pack.notes)
    assert f": {one.why}" in task(pack, "1") and "not run: " + one.why in report(pack)


@pytest.mark.parametrize("command", ["git add -A && git commit -m x", "git push", "gh pr create"])
def test_what_the_swarm_does_itself_is_no_verification(command):
    assert judged(command) == []


@pytest.mark.parametrize(
    "command, by",
    [
        ("make lint", "npm run lint"),
        ("npm run lint", "npm run lint"),
        ("pnpm lint", "npm run lint"),
        ("npx vitest run", "node node_modules/vitest/vitest.mjs run"),
        ("mypy app", "mypy app"),
    ],
)
def test_a_command_that_is_a_check_of_the_repository(command, by):
    (one,) = judged(command, WITH)
    assert (one.by, one.why, one.runs) == (by, "", "")


@pytest.mark.parametrize("command", ["make test", "node --test", "opa test policy", "squawk a.sql",
                                     "shellcheck a.sh"])  # fmt: skip
def test_the_tools_of_the_repositorys_own_image_count(command):
    assert [one.runs for one in judged(command, WITH)] == [command]
    assert [one.why[:8] for one in judged(command)] == ["there is"]


def test_one_note_for_one_reason():
    text = LONE.format(end="**Verification.** `make lint` and `make test` are green.")
    text = text.replace("Clean the window.", "Clean it.\n\n**Verification.** `make lint` is green.")
    (note,) = written(text).notes
    assert "nobody runs `make lint` (prompts 1, 2), `make test` (prompt 1)." in note.message


def test_the_script_of_the_gate_stops_at_the_first_red(tmp_path):
    lines = ["cd sub && test -f here", "test -f sub/here", "test -f nowhere", "touch reached"]
    shown = verify.script([verify.Judged(check.program.Named(x, 1), runs=x) for x in lines])
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "here").touch()
    argv = shlex.split(shown)
    done = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 1 and "+ test -f nowhere" in done.stderr
    assert not (tmp_path / "reached").exists()


# --- gates ------------------------------------------------------------------------------------

GATED = LONE.format(end="**Acceptance.** Done.\n\nCI gates: `full`, `lending-check`")


def test_a_gate_the_repository_does_not_have_is_a_note():
    pack = written(GATED)
    (note,) = pack.notes
    assert note.line == 9 and "`lending-check` is no check of swarm/tern" in note.message
    body = task(pack, "1")
    assert "These checks are green: `full`" in body
    assert "The repository has no check of the name: `lending-check`" in body
    (problem,) = written(GATED, strict=True).problems
    assert "lending-check" in problem.message
    assert not written(GATED.replace("lending-check", "types"), WITH).notes


# --- how the parts of a prompt are found --------------------------------------------------------


@pytest.mark.parametrize(
    "head, kinds",
    [
        ("files you may create or modify", "files"),
        ("files to touch", "files"),
        ("scope lock", "files"),
        ("allowed paths", "files"),
        ("files you must not touch", ""),
        ("read first", ""),
        ("stop conditions", "stops"),
        ("stop and ask if", "stops"),
        ("ask me before", ""),
        ("escalate if", "stops"),
        ("when to stop", "stops"),
        ("definition of done", "accepts"),
        ("done when", "accepts"),
        ("acceptance", "accepts"),
        ("acceptance criteria", "accepts"),
        ("exit gate", "accepts"),
        ("verification before declaring complete", "accepts verifies"),
        ("verify", "accepts verifies"),
        ("context", ""),
        ("your task", ""),
        ("commit", ""),
    ],
)
def test_what_a_part_holds(head, kinds):
    assert parts.kinds_of(head) == frozenset(kinds.split())


STYLES = {
    "heading": "### {0}\n{1}",
    "lead": "**{0}.** {1}",
    "lead alone": "**{0}**\n\n{1}",
    "label": "{0}:\n{1}",
    "item": "- **{0}:** {1}",
}


@pytest.mark.parametrize("style", STYLES)
def test_the_parts_in_every_way_to_write_them(style):
    def part(name, said):
        return STYLES[style].format(name, said)

    text = "# Tern — prompt pack\n\n## Prompt 1 — The door\n\n" + "\n\n".join([
        part("Task", "Paint the door in `doors/blue.py`."),
        part("Files you may create or modify", "\n- `doors/paint.py` (new)\n- `doors/*.toml`"),
        part("Files you must not touch", "\n- `windows/glass.py`"),
        part("Stop conditions", "\n- The door is gone.\n- The paint is\n  red."),
        part("Definition of done", "`tests/test_door.py::test_blue` passes."),
        part("Verification", f"\n{TICKS}bash\npytest tests/test_door.py\n{TICKS}"),
    ])  # fmt: skip
    pack = written(text)
    assert not pack.problems and not pack.notes, [str(n) for n in pack.notes]
    (one,) = pack.prompts
    assert names(one.files) == ["doors/paint.py", "doors/*.toml"]
    assert names(one.stops) == ["The door is gone.", "The paint is red."]
    assert names(one.tests)[0] == "tests/test_door.py::test_blue"
    assert names(one.commands) == ["pytest tests/test_door.py"]


CAPITALS = """# Tern — prompt pack

## Prompt 1 — The door

For the person: paste this.

{0}text
TASK: Paint the door
REPO: tern
BRANCH: feat/door
DEPENDS ON: nothing

CONTEXT
The door is grey.

SCOPE LOCK
- doors/paint.py
- tests/test_door.py

PRE-FLIGHT
- git status is clean

IMPLEMENT
1. Paint.

GUARDRAILS
- Never touch windows/glass.py.

ACCEPTANCE
- tests/test_door.py::test_blue passes

VERIFY
pytest tests/test_door.py
make lint

STOP IF
- the door is gone

FINISH
git commit and open a pull request
{0}

After it, look at the door.
"""


def test_parts_in_capitals_in_a_block():
    (one,) = written(CAPITALS.format(TICKS)).prompts
    assert names(one.files) == ["doors/paint.py", "tests/test_door.py"]
    assert names(one.tests) == ["tests/test_door.py::test_blue", "tests/test_door.py"]
    assert names(one.commands) == ["pytest tests/test_door.py", "make lint"]
    assert names(one.stops) == ["the door is gone"] and one.repository == "tern"
    assert re.search(r"(?m)^FINISH$", one.text) and "look at the door" in one.text


def test_the_pack_says_where_it_works():
    text = "# Tern — Pack 04: Doors\n\n" + TICKS + 'yaml\npack:\n  number: "04"\n' \
        '  repo-paths-touched:\n    - "doors/"\n' + TICKS + "\n\n## Prompt 04-A — One\n\n" \
        "**Task.** Paint.\n"  # fmt: skip
    pack = written(text)
    assert "The whole pack works only in these places:\n- `doors/`" in task(pack, "04-A")
