"""Lane B, row B1: packs are read exactly (agent/packs, conventions/packs.md).

The fixtures are packs of each form, written for these tests; a malformed one of each
fails with its line. The command runs through scripts/pack.sh with a stand-in runtime
that runs the image's Python here.
"""

import io
import os
import re
import subprocess
import sys
import tarfile
import tomllib

import pytest

from agent.packs import check, forms, migrations, program
from agent.packs.acceptance import is_test
from agent.packs.header import KEYS
from agent.packs.model import id_key
from agent.packs.registry import Repository, unpacked
from ingest import engine_route

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "packs")


def text(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return f.read()


def read(name, *changes):
    """The fixture with `changes` (old, new) made in it."""
    body = text(name)
    for old, new in changes:
        assert body.count(old) >= 1, old
        body = body.replace(old, new, 1)
    return forms.read(name, body)


def names(items):
    return [n.name for n in items]


def said(pack):
    return [(p.line, p.message) for p in sorted(pack.problems, key=lambda p: p.line)]


def repository(**files):
    base = {
        "docs/adr/0001-money-in-cents.md": "# 1. Money is counted in cents\n\nDecided.\n",
        "docs/INVARIANTS.md": "# Invariants\n\n- **INV-001** — No amount is a float.\n"
        "  Not even in a test.\n- INV-002: Accounts are never deleted.\n",
        "db/migrations/0001_accounts.sql": "",
        "db/migrations/0003_index.sql": "",
        "README.md": "INV-099 is mentioned here, not defined.\n",
    }
    base.update({k.replace("__", "/"): v for k, v in files.items()})
    return Repository("swarm/app", base, base.__getitem__)


# --- the four forms ---------------------------------------------------------------


def test_a_chained_pack():
    pack = read("chained-1.md")
    assert said(pack) == []
    assert (pack.form, pack.name, pack.program, pack.number) == ("chained", "ledger-1", "ledger", 1)
    assert (pack.title, pack.engine, pack.model) == ("The ledger", "claude", "claude-opus-5")
    assert pack.repository == "swarm/sandbox-repo"
    assert pack.adrs == {"ADR-0002": ("One ledger table per tenant", 10)}
    assert names(pack.gates) == ["lint", "unit", "contract"]
    assert pack.allow_missing_gates == ["contract"]
    one, two, three = pack.prompts
    assert [(p.number, p.title, p.line) for p in pack.prompts] == [
        ("1", "The ledger table", 21), ("2", "Balances", 51), ("3", "The statement", 78),
    ]  # fmt: skip
    assert names(one.tests) == [
        "tests/test_ledger.py::test_post_writes_one_entry",
        "tests/test_ledger.py::test_post_refuses_an_unbalanced_entry",
    ]
    assert names(one.constraints) == ["INV-001", "ADR-0002", "ADR-1"]
    assert names(one.gates) == ["lint", "unit"]
    # labels in bold, a list on one line, an engine of its own
    assert (two.engine, pack.model_of(two)) == ("codex", "gpt-5.2-codex")
    assert names(two.tests) == [
        "test_balance_adds_up",
        "test_balance_of_an_empty_account_is_zero",
    ]
    assert names(two.constraints) == ["INV-001", "INV-010"]
    assert "# Prompt 9" in two.text  # a line of a script is no heading
    # a prompt in one fenced block, ready to be copied
    assert names(three.tests) == ["tests/test_statement.py::TestStatement::test_rows[one two]"]
    assert names(three.gates) == ["lint", "unit", "contract"]
    assert len(pack.checklist) == 4 and pack.checklist[-1].name.endswith("and signed it")
    assert pack.stop.line == 110 and "Pack 2 starts only" in pack.stop.name


def test_a_chained_pack_that_continues_the_count():
    pack = read("chained-2.md")
    assert said(pack) == []
    assert [p.number for p in pack.prompts] == ["4", "5"]
    assert pack.adrs == {"ADR-0003": ("Statements are files", 12)}
    assert names(pack.prompts[0].tests) == ["tests/test_files.py"]
    assert names(pack.prompts[1].tests) == [] and names(pack.prompts[1].gates) == ["lint"]


def test_a_six_part_task_and_two_of_them():
    pack = read("six-part.md")
    assert (said(pack), pack.form, len(pack.prompts)) == ([], "six-part", 1)
    assert names(pack.prompts[0].tests) == ["tests/test_health.py::test_health_names_the_version"]
    assert names(pack.prompts[0].gates) == ["full"]
    pack = read("six-part-two.md")
    assert said(pack) == []
    assert [(p.number, p.title, p.line) for p in pack.prompts] == [
        ("1", "A slug", 3), ("2", "A counter", 11)]  # fmt: skip
    assert names(pack.prompts[1].tests) == ["test_count_words_counts"]
    assert "count_words" not in pack.prompts[0].text


def test_a_charter():
    pack = read("charter.md")
    assert (said(pack), pack.form) == ([], "charter")
    assert [(p.number, p.title) for p in pack.prompts] == [
        ("R1", "The report"), ("R2", "Its command"), ("R3", "Close")]  # fmt: skip
    assert names(pack.prompts[1].tests) == ["test_cli_prints_the_report"]
    assert names(pack.prompts[1].gates) == ["full"]
    assert "- with a title" in pack.prompts[1].text
    assert "Never weaken a check" in pack.context
    assert "Nothing." not in pack.prompts[2].text
    assert [n.line for n in pack.notes] == [16]  # no *Accept:*


@pytest.mark.parametrize("name, rows", [
    ("docs/loop/lane-b/CHARTER.md", [f"B{n}" for n in range(8)]),
    ("docs/loop/PRODUCT.md", [f"P{n}" for n in range(9)]),
    ("docs/loop/FINISH.md", [f"F{n}" for n in range(11)]),
])  # fmt: skip
def test_the_charters_this_repository_was_built_by(name, rows):
    with open(os.path.join(ROOT, name)) as f:
        pack = forms.read(name, f.read())
    assert (pack.form, said(pack)) == ("charter", [])
    assert [p.number for p in pack.prompts] == rows


def test_plain_markdown():
    pack = read("plain.md")
    assert (said(pack), pack.form) == ([], "plain")
    assert [(p.number, p.title) for p in pack.prompts] == [
        ("1", "Trim the input"), ("2", "Lower the case")]  # fmt: skip
    assert names(pack.prompts[0].tests) == ["test_clean_strips"]
    assert "They all belong to" in pack.context and "## not a prompt" in pack.prompts[1].text


@pytest.mark.parametrize("name, line, tool", [
    ("lovable.md", 1, "Lovable"), ("figma.md", 3, "Figma"),
    ("claude-design.md", 3, "Claude Design"),
])  # fmt: skip
def test_a_pack_for_a_design_tool_is_refused(name, line, tool):
    pack = read(name)
    [(at, why)] = said(pack)
    assert at == line and tool in why and "no code work" in why
    assert pack.prompts == []


def test_a_mention_of_a_design_tool_refuses_nothing():
    changed = ("They all belong to `app/text.py`.", "The page was drawn in Figma.")
    assert said(read("plain.md", changed)) == []
    changed = ("# A few things", "# Replace the Lovable client")
    assert said(read("plain.md", changed)) == []


# --- what cannot be read, and where -------------------------------------------------


def test_the_malformed_pack_of_each_form():
    assert said(read("malformed-chained.md")) == [
        (8, "prompt 1 has no section “Out-of-scope”"),
        (17, "a constraint is named by its ID only: Never use floats for money."),
        (23, "`tests/test_a*.py` is not an exact test name"),
        (29, "prompt 3 follows 1: one is missing"),
        (34, "prompt 3: “Objective” is empty"),
        (42, "prompt 3 names no test (`Tests: none` where there is none)"),
        (42, "prompt 3 lists no CI gate (`CI gates: none` where there is none)"),
        (49, "no completion checklist (`## Pack Completion Checklist`)"),
        (49, "no STOP gate (`## STOP gate`) at the end"),
    ]
    assert said(read("malformed-charter.md")) == [
        (3, "row R1: *Accept:* is empty"),
        (5, "looks like a row, but is not written **R2 · title.**"),
        (7, "prompt R1 is here a second time, first in line 3"),
    ]
    assert said(read("malformed-six-part.md")) == [
        (1, "prompt 1 has no section “Expected”"),
        (6, "prompt 1: “You will need” is empty"),
    ]
    assert said(read("malformed-plain.md")) == [
        (6, "prompt 2 “Lower the case” has no text"),
        (12, "`test_…` is not an exact test name"),
    ]


@pytest.mark.parametrize("old, new, line, why", [
    ("pack: ledger-1\n", "", 1, "does not name the pack"),
    ("number: 1\n", "number: first\n", 4, "its place in the program"),
    ("number: 1\n", "nummber: 1\n", 4, "did you mean `number`"),
    ("title: The ledger", "pack: again", 5, "says a second time"),
    ("repository: swarm/sandbox-repo", "repository: a/b/c", 6, "no repository"),
    ("engine: claude", "engine: gemini", 7, "no engine `gemini`"),
    ("model: claude-opus-5", "model: gpt-5", 8, "engine claude does not run `gpt-5`"),
    ("  ADR-0002: One", "  ADR: One", 10, "is no ID"),
    ("gates: [lint, unit, contract]", "gates: [lint, unit, contract", 14, "not valid YAML"),
    ("allow_missing_gates: [contract]\n---", "allow_missing_gates: [contract]", 1, "never closed"),
    ("### Context", "### Kontext", 21, "no section “Context”"),
    ("### Steps\n1. Write `docs", "### Objective\n1. Write `docs", 33,
     "a second section “Objective”"),
    ("## Prompt 2 — Balances", "## Prompt 1 — Balances", 51, "here a second time"),
    ("## Prompt 2 — Balances", "## Balances", 51, "is no prompt, no checklist and no STOP gate"),
    ("Engine: codex", "Engine: copilot", 53, "no engine `copilot`"),
    ("Model: gpt-5.2-codex", "Model: opus", 51, "engine codex does not run `opus`"),
    ("- INV-001\n", "- INV-001\n- money in cents\n", 31, "named by its ID only"),
    ("CI gates: `lint`, `unit`", "CI gates: everything that the pipeline runs today", 43,
     "not a gate's name"),
    ("- [ ] gate `unit` is green\n", "", 0, ""),
    ("## STOP gate\n\nPack 2 starts", "Pack 2 starts", 110, "no STOP gate"),
    ("## STOP gate", "## STOP gate\n\n## Prompt 4 — More", 112, "comes after the STOP gate"),
])  # fmt: skip
def test_a_chained_pack_fails_where_it_should(old, new, line, why):
    problems = said(read("chained-1.md", (old, new)))
    if not why:
        assert problems == []
        return
    assert [p for p in problems if p[0] == line and why in p[1]], problems


@pytest.mark.parametrize("name, changes, line, why", [
    ("plain.md", [("## Trim", "### Trim"), ("## Lower", "### Lower")], 0, "no prompt found"),
    ("plain.md", [("# A few", "---\nform: sonnet\n---\n# A few")], 2, "no form `sonnet`"),
    ("plain.md", [("# A few", "---\nprompts: 3\n---\n# A few")], 2, "3 prompts, 2 are here"),
    ("plain.md", [("# A few", "---\nrole: poet\n---\n# A few")], 2, "no role `poet`"),
    ("charter.md", [("**R3 · Close.**", "**R0 · Close.**")], 16, "comes after R2"),
])  # fmt: skip
def test_the_other_forms_fail_where_they_should(name, changes, line, why):
    problems = said(read(name, *changes))
    assert [p for p in problems if p[0] == line and why in p[1]], problems


def test_an_empty_file_and_one_that_is_no_text():
    assert said(forms.read("a.md", " \n")) == [(0, "the file is empty")]
    [pack] = check.read_all([("a.md", b"\xff\xfe\x00")])
    assert "not a text file" in str(pack.problems[0])


def test_a_prompt_with_another_engine_does_not_take_the_packs_model():
    pack = read("chained-1.md", ("Model: gpt-5.2-codex\n", ""))
    assert said(pack) == [] and pack.model_of(pack.prompts[1]) == ""
    assert pack.model_of(pack.prompts[0]) == "claude-opus-5"


def test_the_digest_changes_with_what_the_task_is_made_of():
    def same(a, b):
        pairs = zip(a.prompts, b.prompts, strict=True)
        return [x.digest() == y.digest() for x, y in pairs]

    first = read("chained-1.md")
    again = read("chained-1.md", ("Pack 2 starts only", "Pack 2 begins only"))
    assert same(first, again) == [True, True, True]
    other = read("chained-1.md", ("Caching.", "Caches."))
    assert same(first, other) == [True, False, True]
    # the engine, the model and the pack's context are the pack's, not a prompt's text
    model = read("chained-1.md", ("claude-opus-5", "claude-sonnet-5"))
    assert same(first, model) == [True, True, True]


@pytest.mark.parametrize("name, exact", [
    ("tests/test_a.py::test_b", True), ("tests/test_a.py::TestA::test_b[one two]", True),
    ("tests/test_a.py", True), ("src/a.test.ts", True), ("src/a.test.ts::adds up", True),
    ("src/a.test.ts > adds up", True), ("test_b", True), ("TestA::test_b", True),
    ("testAddsUp", True), ('"adds up"', True), ("tests/test_a.py::test_b[a*b]", True),
    ("tests/test_*.py", False), ("test_<name>", False), ("test_...", False),
    ("app/ledger.py", False), ("make test", False), ("pytest -q", False), ("latest", False),
])  # fmt: skip
def test_what_an_exact_test_name_is(name, exact):
    assert is_test(name) is exact


# --- IDs and the repository's registries ----------------------------------------------


def test_ids_resolve_to_their_text():
    repo = repository(**{
        "docs__rules.md": "| INV-020 | Rows are immutable. | db |\n",
        "architecture__decisions.md": "## D-7 — One queue\n\nWhy.\n\n### More\nx\n\n"
        "## D-8 — Two\ny\n",
        "policy__security.yaml": "rules:\n  - id: SEC-3\n    text: No secret in a log.\n"
        "  - id: SEC-4\n",
        ".swarm__packs.toml": 'registries = ["policy/**"]\n',
    })  # fmt: skip
    rule = repo.rule("INV-001")
    assert (rule.path, rule.line) == ("docs/INVARIANTS.md", 3)
    assert rule.text.endswith("Not even in a test.") and "INV-002" not in rule.text
    assert repo.rule("ADR-0001").text.startswith("# 1. Money") and repo.rule("ADR-1")
    assert repo.rule("ADR-1").title == "Money is counted in cents"
    assert repo.rule("D-7").text == "## D-7 — One queue\n\nWhy.\n\n### More\nx"
    assert repo.rule("INV-20").text == "| INV-020 | Rows are immutable. | db |"
    assert (
        "No secret in a log" in repo.rule("SEC-3").text and "SEC-4" not in repo.rule("SEC-3").text
    )
    assert repo.rule("INV-099") is None  # a mention defines nothing


def test_the_registries_of_this_repository():
    repo = Repository.at(ROOT)
    assert repo.rule("D-104").text.startswith("## D-104 — P0: what the product check asks")
    assert max(migrations.in_tree(repo.paths)["db/migrations/"]) >= (15,)


def test_an_id_that_resolves_to_nothing_is_a_problem_with_its_line():
    pack = read("chained-1.md", ("- INV-001\n", "- INV-404\n"))
    program.check([pack], repository())
    assert said(pack) == [
        (30, "constraint INV-404 resolves to nothing: neither swarm/app defines it nor a pack "
             "up to this one")]  # fmt: skip
    pack = read("plain.md", ("They all belong to", "As ADR-0777 says, they belong to"))
    program.check([pack], repository())
    assert said(pack)[0][0] == 3 and "ADR-0777 resolves to nothing" in said(pack)[0][1]


def test_without_a_repository_a_constraint_is_a_problem():
    pack = read("chained-1.md")
    program.check([pack], None)
    assert {m for _, m in said(pack)} >= {"INV-001: no repository to look it up in"}
    assert not any("INV-010" in m or "ADR-0002" in m for _, m in said(pack))  # its own


# --- the packs of one program --------------------------------------------------------


def two(first=(), second=(), **files):
    packs = program.in_order([read("chained-2.md", *second), read("chained-1.md", *first)])
    program.check(packs, repository(**files))
    assert [p.path for p in packs] == ["chained-1.md", "chained-2.md"]
    return [str(p) for pack in packs for p in pack.problems]


def test_two_packs_of_one_program():
    assert two() == []


@pytest.mark.parametrize("first, second, files, why", [
    ([], [("ADR-0003\n", "ADR-0002\n"), ("as ADR-0003 says", "as ADR-0002 says")], {},
     "chained-2.md:12: ADR-0002 is already assigned by chained-1.md:10"),
    ([], [("as ADR-0003 says", "as decided")], {},
     "chained-2.md:12: ADR-0003 is assigned and no prompt uses it"),
    ([], [("- INV-010", "- INV-011")], {},
     "chained-2.md:24: constraint INV-011 resolves to nothing"),
    ([("- INV-001 · INV-010", "- INV-001 · ADR-0003")], [], {},
     "chained-1.md:61: constraint ADR-0003 resolves to nothing"),  # a later pack's
    ([], [("  - contract\n  - types", "  - types")], {},
     "chained-2.md:7: the gate list only grows, and this pack leaves out contract (chained-1.md)"),
    ([], [("0005_statement", "0002_statement")], {},
     "chained-2.md:27: migration 0002_statement_files.sql comes after number 4: migrations rise"),
    ([], [("0005_statement", "0004_statement")], {},
     "chained-2.md:27: migration number 4 is taken by 0004_ledger.sql (chained-1.md:35)"),
    ([("0004_ledger", "0003_ledger"), ("0004_ledger", "0003_ledger")], [], {},
     "chained-1.md:35: migration number 3 is taken by db/migrations/0003_index.sql in swarm/app"),
    ([], [], {"docs__adr__0002-other.md": "# ADR-0002: Something else\n"},
     "chained-1.md:10: ADR-0002 is taken in swarm/app: docs/adr/0002-other.md:1 “Something else”"),
    ([], [("number: 2", "number: 1")], {}, "its number 1 is also that of chained-1.md"),
    ([], [("pack: ledger-2", "pack: ledger-1")], {}, "pack `ledger-1` is also chained-1.md"),
    ([], [("program: ledger", "program: other")], {}, "packs of different programs"),
])  # fmt: skip
def test_what_the_packs_of_a_program_share(first, second, files, why):
    if ("number: 2", "number: 1") in second:
        packs = [read("chained-1.md"), read("chained-2.md", *second)]
        program.check(packs, repository())
        found = [str(p) for pack in packs for p in pack.problems]
    else:
        found = two(first, second, **files)
    assert [p for p in found if why in p], found


def test_a_pack_that_has_run_is_still_in_order():
    """Its migration and its ADR are in the repository by now."""
    done = {
        "db__migrations__0004_ledger.sql": "",
        "docs__adr__0002-one-ledger-table.md": "# ADR-0002 — One ledger table per tenant\n",
    }
    assert two(**done) == []


# --- the command ----------------------------------------------------------------------


@pytest.fixture
def pack_check(tmp_path):
    """scripts/pack.sh check with a runtime that runs the image's Python here."""
    calls = tmp_path / "calls"
    runtime = tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
echo "$*" >> {calls}
case "$1" in
  run) while [ "$1" != python ]; do shift; done; shift; cd {ROOT} && exec {sys.executable} "$@" ;;
esac
""")
    runtime.chmod(0o755)

    def run(**env):
        done = subprocess.run(
            ["make", "--no-print-directory", f"RUNTIME={runtime}", "pack-check",
             *[f"{k}={v}" for k, v in env.items()]],
            cwd=ROOT, capture_output=True, text=True, timeout=60)  # fmt: skip
        return done.returncode, done.stdout, done.stderr, calls.read_text()

    return run


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "my app"
    repo = repository()
    for path in repo.paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(repo.read(path))
    (root / ".gitattributes").write_text("docs export-ignore\n")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": "/dev/null"}
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["add", "-A"], [*me, "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=root, env=env, check=True)
    return root


def test_make_pack_check_prints_what_it_found(pack_check, checkout, tmp_path):
    folder = tmp_path / "the packs"
    folder.mkdir()
    for name in ("chained-1.md", "chained-2.md"):
        (folder / name).write_text(text(name))
    (folder / "notes.txt").write_text("no pack")
    rc, out, err, calls = pack_check(FILE=folder, REPO=checkout)
    assert rc == 0, out + err
    assert "--network none" in calls and "@repo" not in calls
    lines = out.splitlines()
    assert lines[-1] == "pack-check: 2 packs, 5 prompts, no problem"
    assert lines[0] == (f"{folder}/chained-1.md  chained pack `ledger-1`, program ledger, "
                        "number 1: 3 prompts")  # fmt: skip
    first = out.index("The ledger table  (line 21)")
    shown = [out.index(x, first) for x in (
        "tests/test_ledger.py::test_post_writes_one_entry", "gates  lint, unit",
        "INV-001 (docs/INVARIANTS.md:3)", "runs   engine claude, model claude-opus-5, "
        "repository swarm/sandbox-repo", "Balances  (line 51)", "engine codex, model gpt-5.2-codex",
        "Statement files  (line 18)", "engine local")]  # fmt: skip
    assert shown == sorted(shown)


def test_make_pack_check_fails_with_the_lines(pack_check, tmp_path):
    path = f"{FIXTURES}/malformed-chained.md"
    rc, out, err, _ = pack_check(FILE=path)
    assert rc != 0
    assert f"{path}:17: a constraint is named by its ID only: Never use floats for money." in out
    assert f"{path}:37: INV-001: no repository to look it up in" in out
    assert "the swarm is not running and there is no REPO=" in err
    assert re.search(r"^pack-check: 1 pack, 2 prompts, \d+ problems$", out, re.M)
    rc, out, _, _ = pack_check(FILE=f"{FIXTURES}/lovable.md")
    assert rc != 0 and "written for a design tool (Lovable)" in out


def test_make_pack_check_leaves_no_pack_out(pack_check, tmp_path):
    """Several names, line breaks between them, links; and a problem in any one counts."""
    good, bad = f"{FIXTURES}/plain.md", f"{FIXTURES}/malformed-plain.md"
    for names in (f"{bad} {good}", f"{bad}\n{good}\n"):
        rc, out, err, _ = pack_check(FILE=names)
        assert rc != 0 and re.search(
            r"^pack-check: 2 packs, \d+ prompts, \d+ problems$", out, re.M
        ), err
    folder = tmp_path / "linked"
    folder.mkdir()
    (folder / "a.markdown").symlink_to(good)
    (folder / ".hidden.md").write_text("no pack")
    (folder / "sub").mkdir()
    (folder / "sub" / "b.md").write_text("no pack")
    rc, out, _, _ = pack_check(FILE=folder)
    assert "pack-check: 1 pack, 2 prompts" in out and f"{folder}/a.markdown  plain pack" in out
    (folder / "gone.md").symlink_to("/nowhere.md")
    rc, _, err, _ = pack_check(FILE=folder)
    assert rc != 0 and "gone.md cannot be read" in err


def test_make_pack_check_shows_the_notes(pack_check, tmp_path):
    (tmp_path / "p.md").write_text("---\npack: x\nowner: me\n---\n# T\n\n## One\nx\n")
    rc, out, _, _ = pack_check(FILE=tmp_path / "p.md")
    assert rc == 0 and "header key `owner` is not used here" in out


def test_make_pack_check_asks_the_running_swarm(tmp_path):
    """Without REPO= the active repository is looked at, inside the swarm's network."""
    calls, runtime = tmp_path / "calls", tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
echo "$*" >> {calls}
case "$1" in
  ps) printf 'openbao\nforgejo\n' ;;
  inspect) echo running ;;
  run) cat > /dev/null; echo "ran" ;;
esac
""")
    runtime.chmod(0o755)
    done = subprocess.run(["make", f"RUNTIME={runtime}", "pack-check", f"FILE={FIXTURES}/plain.md"],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)  # fmt: skip
    said = calls.read_text()
    assert done.returncode == 0, done.stderr
    assert "agent.packs check --active" in said and "--network none" not in said


def test_a_filter_of_the_repository_does_not_run(pack_check, checkout, tmp_path):
    """Git LFS files that are not here, or any other filter, are no reason to refuse."""
    (checkout / ".gitattributes").write_text("* filter=broken\n*.md working-tree-encoding=UTF-16\n")
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["add", ".gitattributes"], [*me, "commit", "-qm", "y"]):
        subprocess.run(["git", *args], cwd=checkout, check=True)
    broken = tmp_path / "gitconfig"
    broken.write_text('[filter "broken"]\n  smudge = false\n  required = true\n')
    os.environ["GIT_CONFIG_GLOBAL"] = str(broken)
    try:
        rc, out, err, _ = pack_check(FILE=f"{FIXTURES}/chained-1.md", REPO=checkout)
    finally:
        del os.environ["GIT_CONFIG_GLOBAL"]
    assert rc == 0, out + err
    assert "INV-001 (docs/INVARIANTS.md:3)" in out


def test_a_checkout_without_a_commit_or_all_its_files(pack_check, checkout, tmp_path):
    empty = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", empty], check=True)
    rc, _, err, _ = pack_check(FILE=f"{FIXTURES}/plain.md", REPO=empty)
    assert rc != 0 and "has no commit" in err
    subprocess.run(["git", "-C", checkout, "config", "uploadpack.allowFilter", "true"], check=True)
    part = tmp_path / "part"
    subprocess.run(["git", "clone", "-q", "--no-checkout", "--filter=blob:none", f"file://{checkout}",
                    part], check=True)  # fmt: skip
    rc, _, err, _ = pack_check(FILE=f"{FIXTURES}/plain.md", REPO=part)
    assert rc != 0 and f"git -C '{part}' fetch --refetch --no-filter" in err
    subprocess.run(["git", "-C", part, "fetch", "-q", "--refetch", "--no-filter"], check=True)
    assert pack_check(FILE=f"{FIXTURES}/plain.md", REPO=part)[0] == 0


def test_make_of_a_mac_reads_the_lanes_targets():
    """GNU Make 3.81 stops at `target: override export X := …`, in every target."""
    folder = os.path.join(ROOT, "mk")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name)) as f:
            assert not re.search(r"^[^#\n]*:\s*override\s+export|^[^#\n]*:\s*export\s+override",
                                 f.read(), re.M), name  # fmt: skip


@pytest.mark.parametrize("env, why", [
    ({}, "usage: make pack-check FILE="),
    ({"FILE": "$(x)$$.md"}, "FILE=$(x)$$.md: no such file"),
    ({"FILE": f"{FIXTURES}/plain.md", "REPO": "/nowhere"}, "REPO=/nowhere is no checkout"),
])  # fmt: skip
def test_make_pack_check_says_what_it_needs(pack_check, tmp_path, env, why):
    (tmp_path / "calls").write_text("")
    rc, out, err, calls = pack_check(**env)
    assert rc != 0 and why in err and "run " not in calls


def test_the_archive_is_read_and_never_extracted():
    archives = b""
    for name, body in {"./1": b"one", "@repo/docs/a.md": b"INV-1: x", "@repo/a.png": b"P"}.items():
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as tar:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        archives += data.getvalue()
    found = unpacked(io.BytesIO(archives), "@repo/")
    assert found == ([b"one"], [("docs/a.md", b"INV-1: x"), ("a.png", b"")])


# --- what others can add to --------------------------------------------------------------


def test_every_form_is_registered_and_in_the_conventions():
    with open(os.path.join(ROOT, "conventions/extensions.d/lane-b.toml"), "rb") as f:
        rows = [e["name"] for e in tomllib.load(f)["extension"] if e["kind"] == "pack-form"]
    assert sorted(rows) == sorted(f.name for f in forms.FORMS)
    with open(os.path.join(ROOT, "conventions/packs.md")) as f:
        doc = f.read()
    for form in forms.FORMS:
        assert f"### `{form.name}`" in doc
    shown = doc[doc.index("```markdown\n---") : doc.index("\n---\n\n## Prompt 1")]
    keys = re.findall(r"^([a-z_]+):", shown, re.M)
    assert len(keys) >= 10 and all(k in KEYS for k in keys)


def test_the_engines_and_the_models_they_run():
    assert engine_route.engine_named(" Claude  Code") == "claude"
    assert engine_route.engine_named("copilot") is None
    assert engine_route.model_fits("codex", "gpt-5") and not engine_route.model_fits(
        "codex", "opus"
    )
    assert engine_route.model_fits("claude", "") and engine_route.model_fits("local", "anything")
    assert id_key("ADR-0041") == id_key("ADR-41")
