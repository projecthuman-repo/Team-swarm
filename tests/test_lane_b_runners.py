"""Lane B, row B3: what the reporters of agent/test_runners read, from the real tools.

pytest and unittest run always; `node --test` and `go test` where node and go are; vitest
and jest where JS_RUNNERS names directories (separated by `:`) in which `npm install
vitest` or `npm install jest` was run — each installed version is judged. Nothing is
fetched here."""

import asyncio
import os
import re
import shutil
import subprocess
import sys

import pytest

from agent import acceptance, test_runners
from agent.commands import readings, unwrapped
from agent.test_runners import swarm_names
from tests.test_q5_checks_profile import profile_toml, repo_at_base

PY = sys.executable
ENV = {**os.environ, "PATH": os.path.dirname(PY) + os.pathsep + os.environ["PATH"]}
JS = [d for d in os.environ.get("JS_RUNNERS", "").split(":") if d]
IN = ["env", "-C"]  # starts a command in another directory, as `uv run --directory` does
moves = pytest.mark.skipif(subprocess.run([*IN, "/", "true"], capture_output=True).returncode != 0,
                           reason="this `env` has no -C")  # fmt: skip


def verdicts(tmp_path, files, run, names, env=ENV, modules=None, full=None):
    """{name: (ok, said)} of the names in a repository with these files, whose
    [tests].run is `run`, or whose full stage has the commands `full`; and the red text."""
    profile = profile_toml(full=[{"run": one} for one in full]) if full else profile_toml(
        extra=f"[tests]\nrun = {str(run).replace(chr(39), chr(34))}\n")  # fmt: skip
    repo, base = repo_at_base(tmp_path, {**files, ".swarm/checks.toml": profile})
    if modules:
        (repo / "node_modules").symlink_to(os.path.join(modules, "node_modules"))
    work = tmp_path / "work"
    work.mkdir()

    async def go():
        wanted = {"tests": list(names), "gates": [], "allow_missing_gates": []}
        held = await acceptance.prepare(str(repo), env, base, wanted)
        return await acceptance.judge(held, str(repo), env, str(work))

    results, red = asyncio.run(go())
    assert os.listdir(work) == []  # nothing stays
    assert [r["name"] for r in results] == list(names)
    return {r["name"]: (r["ok"], r["said"]) for r in results}, red


def green_of(found):
    return {name for name, (ok, _) in found.items() if ok}


# --- which program a command runs ----------------------------------------------------------


@pytest.mark.parametrize("command,program", [
    ("uv run --no-sync python -m pytest -q", "pytest -q"),
    ("uv run --group dev ruff check .", "ruff check ."),
    ("uv sync", "uv sync"),
    ("npx --yes prettier --check .", "prettier --check ."),
    ("npm --prefix web run lint", "lint"),
    ("npm test", "test"),
    ("pnpm exec vitest run", "vitest run"),
    ("make -C sub lint", "lint"),
    ("python -P -m agent.x --y", "agent.x --y"),
    ("python scripts/check_docs.py", "check_docs"),
    ("python -c pass", "python -c pass"),
    ("node node_modules/eslint/bin/eslint.js .", "eslint ."),
    ("node --test", "node --test"),
    ("env A=1 timeout -k 5 300 pytest", "pytest"),
    ("python -m coverage run --source x -m unittest discover", "unittest discover"),
    ("coverage report", "coverage report"),
    ("sh -c true", "sh -c true"),
    ("go test ./...", "go test ./..."),
    ("uvx ruff check .", "ruff check ."),
    ("uvx --from ruff==0.15 ruff@latest check .", "ruff check ."),
    ("uv tool run --python 3.12 ruff check .", "ruff check ."),
    ("pipx run --spec black==26.1 black .", "black ."),
    ("pipx run black==26.1 .", "black ."),
    ("uv --directory backend run pytest -q", "pytest -q"),
    ("poetry -C backend run pytest -q", "pytest -q"),
    ("env -C backend -u CI pytest -q", "pytest -q"),
    ("nice -n 5 pytest", "pytest"),
    ("yarn workspace web lint", "lint"), ("yarn workspace web run lint", "lint"),
    ("corepack pnpm lint", "lint"),
    ("make -j lint", "lint"), ("make -j 4 lint", "lint"),
    ("cargo clippy --all", "clippy --all"),
    ("bash -e scripts/check.sh", "check"),
    ("bash -ec pytest", "bash -ec pytest"),
    ("python -Im pytest", "pytest"),
    ("node -c src/a.js", "node -c src/a.js"),
    ("uv", ""), ("make", ""), ("python", ""),
])  # fmt: skip
def test_what_only_starts_a_program_is_taken_off(command, program):
    assert " ".join(unwrapped(command.split())) == program


def test_a_program_that_starts_another_can_be_a_check_itself():
    assert readings("uv run coverage run -m pytest -q".split()) == [
        ["coverage", "run", "-m", "pytest", "-q"], ["pytest", "-q"]
    ]  # fmt: skip
    assert readings(["cargo", "clippy"]) == [["cargo", "clippy"], ["clippy"]]
    assert readings("uv run pytest".split()) == [["pytest"]] and readings(["uv", "run"]) == []


@pytest.mark.parametrize("command,runner", [
    ("pytest -q", "pytest"), ("uv run pytest", "pytest"), ("python -m pytest -q", "pytest"),
    ("python -m unittest discover", "unittest"), ("npx vitest run", "vitest"),
    ("node node_modules/jest/bin/jest.js", "jest"), ("node --test", "node --test"),
    ("go test ./...", "go test"), ("go -C sub test ./...", "go test"),
    ("go test -C sub ./...", "go test"), ("go vet ./...", None),
    ("coverage run -m pytest", "pytest"), ("uvx pytest -q", "pytest"),
    ("env -C backend pytest", "pytest"), ("bash -c pytest", None),
    ("cargo test", None), ("npm test", None), ("make test", None),
    ("eslint --plugin jest", None), ("node server.js", None),
])  # fmt: skip
def test_a_runner_is_recognised_by_the_program_not_by_a_word(command, runner):
    found = test_runners.of(command.split())
    assert (found.name if found else None) == runner


# --- names ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,file,rest",
    [
        ("tests/test_a.py::test_one", "tests/test_a.py", "test_one"),
        ("./tests/test_a.py", "tests/test_a.py", ""),
        ("tests/test_a.py::TestA::test_b[a::b.py]", "tests/test_a.py", "TestA::test_b[a::b.py]"),
        ("src/a.test.ts > math > adds up", "src/a.test.ts", "math > adds up"),
        ("src/a b.test.ts › adds up", "src/a b.test.ts", "adds up"),
        ("test_b", "", "test_b"),
        ("TestA::test_b", "", "TestA::test_b"),
        ("tests.test_a.TestA.test_b", "", "tests.test_a.TestA.test_b"),
        ("'reads a.ts'", "", "'reads a.ts'"),
    ],
)
def test_a_name_is_split_into_its_file_and_the_rest(name, file, rest):
    assert swarm_names.split(name) == (file, rest)


@pytest.mark.parametrize("rest,path,yes", [
    ("test_b", ["TestA", "test_b"], True),
    ("test_b", ["TestA", "test_bb"], False),
    ("TestA", ["TestA", "test_b"], True),
    ("TestA.test_b", ["TestA", "test_b"], True),
    ("TestB::test_b", ["TestA", "test_b"], False),
    ("test_b", ["test_b[1-2]"], True),
    ("test_b[1-2]", ["test_b[1-2]"], True),
    ("test_b[1]", ["test_b[1-2]"], False),
    ("tests.test_a.TestA.test_b", ["TestA", "test_b"], True),
    ("other.test_a.TestA.test_b", ["TestA", "test_b"], False),
    ("tests.test_a", ["TestA", "test_b"], True),  # as `python -m unittest` names a file
    ("tests", ["TestA", "test_b"], False),
    ('"adds up"', ["math", "adds up"], True),
    ('"math adds up"', ["math", "adds up"], True),
    ('"math > adds up"', ["math", "adds up"], True),
    ('"adds"', ["math", "adds up"], False),
    ("math > adds up", ["math", "adds up"], True),
    ("TestAdd/one and two", ["TestAdd", "one_and_two"], True),
])  # fmt: skip
def test_what_a_name_means(rest, path, yes):
    assert swarm_names.means(rest, path, "tests/test_a.py") is yes


@pytest.mark.parametrize("rest,yes", [
    ("back.tests.test_a.TestA.test_b", True), ("tests.test_a.TestA.test_b", True),
    ("tests.test_a", True), ("back.tests", False), ("back.test_a", False),
])  # fmt: skip
def test_a_dotted_name_may_begin_where_the_runner_works(rest, yes):
    assert swarm_names.means(rest, ["TestA", "test_b"], "back/tests/test_a.py") is yes


# --- pytest --------------------------------------------------------------------------------

PYTEST = {
    "tests/test_a.py": """import unittest
import pytest

def test_one(): pass
def test_fails(): assert 1 == 2
@pytest.mark.skip(reason="not `now` @all")
def test_skipped(): pass
@pytest.mark.xfail(reason="a bug")
def test_x(): assert False
@pytest.mark.xfail(reason="a bug")
def test_xp(): pass
@pytest.mark.parametrize("v", ["a::b", "one two"])
def test_p(v): pass
@pytest.mark.parametrize("v", [1, pytest.param(2, marks=pytest.mark.skip)])
def test_half(v): pass
@pytest.fixture
def broken():
    yield
    raise RuntimeError("on the way out")
def test_teardown(broken): pass
class TestA:
    def test_b(self): pass
class TestU(unittest.TestCase):
    def test_u(self): pass
@pytest.mark.slow
def test_slow(): pass
""",
    "tests/test_ok.py": "import pytest\ndef test_b(): pass\n@pytest.mark.skip\ndef test_c(): 0\n",
    "tests/test_all_skipped.py": "import pytest\n@pytest.mark.skip\ndef test_c(): pass\n",
    "tests/test_module.py": "import pytest\npytest.skip('no server', allow_module_level=True)\n",
    "tests/test_broken.py": "import nothing_of_this_name\n",
    "tests/test_empty.py": "x = 1\n",
    "pytest.ini": "[pytest]\naddopts = -m 'not slow'\nmarkers = slow\n",
}  # fmt: skip

SAID = {
    "tests/test_a.py::test_one": (True, "passed"),
    "tests/test_a.py::test_fails": (False, "fails"),
    "tests/test_a.py::test_skipped": (False, "is skipped: `not 'now' @all`"),
    "tests/test_a.py::test_x": (False, "is marked as an expected failure"),
    "tests/test_a.py::test_xp": (False, "is marked as an expected failure"),
    "tests/test_a.py::test_p": (True, "passed (2 tests)"),
    "tests/test_a.py::test_p[a::b]": (True, "passed"),
    "tests/test_a.py::test_half": (False, "1 of its 2 tests do not pass: `test_half[2]` is "
                                          "skipped: `unconditional skip`"),
    "tests/test_a.py::test_teardown": (False, "fails"),
    "tests/test_a.py::TestA::test_b": (True, "passed"),
    "tests/test_a.py::test_b": (False, "the test runner finds no test of this name, only "
                                       "`tests/test_a.py::TestA::test_b`"),
    "tests/test_a.py::TestU": (True, "passed"),
    "tests/test_a.py::test_slow": (False, "is deselected by the runner's settings"),
    "tests/test_a.py::test_gone": (False, "the test runner finds no test of this name"),
    "tests/test_ok.py": (True, "passed (1 tests, 1 skipped)"),
    "tests/test_all_skipped.py": (False, "is skipped: `unconditional skip`"),
    "tests/test_module.py": (False, "is skipped: `no server`"),
    "tests/test_module.py::test_x": (False, "its file is skipped: `no server`"),
    "tests/test_empty.py": (False, "it holds no test"),
    "tests/test_nowhere.py::test_x": (False, "there is no such file"),
}  # fmt: skip


def test_what_pytest_says_of_each_name(tmp_path):
    found, red = verdicts(tmp_path, PYTEST, ["pytest", "-q"], SAID)
    assert found == SAID
    assert "assert 1 == 2" in red and "tests/test_a.py::test_fails`: fails" in red
    assert "tests/test_a.py::test_one`" not in red  # only what is missing
    assert acceptance.RULE in red and len(red) < 4000


def test_a_file_that_cannot_be_imported(tmp_path):
    found, red = verdicts(tmp_path, PYTEST, ["pytest", "-q"], ["tests/test_broken.py::test_x"])
    assert found["tests/test_broken.py::test_x"] == (False, "its file cannot be run")
    assert "nothing_of_this_name" in red


def test_a_bare_name_means_every_test_that_has_it(tmp_path):
    files = {k: v for k, v in PYTEST.items() if "broken" not in k}
    names = ["test_b", "TestA::test_b", "tests.test_ok.test_b", "test_one", "test_skipped", "TestA"]
    found, _ = verdicts(tmp_path, files, ["pytest", "-q"], names)
    assert found["test_b"] == (True, "passed (2 tests)")
    assert found["TestA::test_b"] == found["tests.test_ok.test_b"] == (True, "passed")
    assert found["test_one"][0] and found["TestA"][0] and not found["test_skipped"][0]
    files["tests/test_ok.py"] = "def test_b(): assert False, 'the second one'\n"
    (tmp_path / "again").mkdir()
    found, red = verdicts(tmp_path / "again", files, ["pytest", "-q"], ["test_b"])
    assert found["test_b"][1] == "1 of its 2 tests do not pass: `test_b` fails"
    assert "the second one" in red


def test_a_command_with_its_own_python_path(tmp_path):
    files = {"src/thing.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    import thing\n"}
    run = ["env", "PYTHONPATH=src", "python", "-m", "pytest", "-q"]
    assert green_of(verdicts(tmp_path, files, run, ["test_a"])[0])


def test_only_the_named_files_run(tmp_path):
    files = {"tests/test_a.py": "def test_a(): pass\n",
             "tests/test_b.py": f"import pathlib\npathlib.Path({str(tmp_path)!r}, 'ran').touch()\n"
                                "def test_b(): pass\n"}  # fmt: skip
    found, _ = verdicts(tmp_path, files, ["pytest", "-q"], ["tests/test_a.py::test_a"])
    assert green_of(found) and not (tmp_path / "ran").exists()


def test_a_conftest_that_changes_the_directory(tmp_path):
    files = {"tests/test_a.py": "def test_a(): pass\n",
             "tests/conftest.py": "import os\nos.chdir(os.path.dirname(__file__))\n"}  # fmt: skip
    names = ["tests/test_a.py::test_a", "tests/test_a.py", "test_a"]
    assert green_of(verdicts(tmp_path, files, ["pytest", "-q"], names)[0]) == set(names)


# --- a repository whose parts have a command each ------------------------------------------

PARTS = {
    "unit/test_orders.py": "import pytest\ndef test_u(): pass\ndef test_both(): pass\n"
                           "class TestHalves:\n    def test_quick(self): pass\n"
                           "    @pytest.mark.slow\n    def test_slow(self): pass\n",
    "sub/test_orders.py": "def test_i(): pass\ndef test_both(): pass\n",
    "pytest.ini": "[pytest]\nmarkers = slow\n",
}  # fmt: skip
BY_PART = [["pytest", "-q", "unit", "-m", "not slow"], ["pytest", "-q", "sub"],
           ["pytest", "-q", "unit", "-m", "slow"]]  # fmt: skip


def test_every_command_that_is_a_runner_is_asked(tmp_path):
    names = {
        "test_i": (True, "passed"),  # only the second command looks there
        "sub/test_orders.py::test_i": (True, "passed"),  # the first cannot import both files
        "sub/test_orders.py": (True, "passed (2 tests)"),
        "test_both": (True, "passed (2 tests)"),  # one of each command
        "unit/test_orders.py::TestHalves::test_slow": (True, "passed"),
        "TestHalves": (True, "passed (2 tests)"),
        "unit/test_orders.py::TestHalves": (True, "passed (2 tests)"),  # each passes one half
        "unit/test_orders.py": (True, "passed (3 tests, 1 deselected)"),
        "sub/test_orders.py::test_gone": (False, "the test runner finds no test of this name"),
        "test_gone": (False, "the test runner finds no test of this name"),
    }
    found, red = verdicts(tmp_path, PARTS, None, names, full=BY_PART)
    assert found == names
    assert "import file mismatch" not in red


def test_a_test_of_one_part_that_fails_is_red(tmp_path):
    files = {**PARTS, "sub/test_orders.py": "def test_i(): assert 0, 'broken'\n"
                                            "def test_both(): assert 0, 'broken'\n"}  # fmt: skip
    names = {"sub/test_orders.py::test_i": (False, "fails"), "test_i": (False, "fails"),
             "test_both": (False, "1 of its 2 tests do not pass: `test_both` fails"),
             "unit/test_orders.py::test_both": (True, "passed")}  # fmt: skip
    found, red = verdicts(tmp_path, files, None, names, full=BY_PART)
    assert found == names and "broken" in red


def test_a_file_no_command_can_run(tmp_path):
    files = {**PARTS, "sub/test_orders.py": "import nothing_of_this_name\n"}
    found, red = verdicts(tmp_path, files, None, ["sub/test_orders.py::test_i"], full=BY_PART)
    assert found["sub/test_orders.py::test_i"] == (False, "its file cannot be run")
    assert "nothing_of_this_name" in red


def test_a_command_that_passes_a_file_is_the_last_that_runs_it(tmp_path):
    log = tmp_path / "log"
    files = {**PARTS, "unit/test_orders.py": f"open({str(log)!r}, 'a').write('x')\n"
                                             "def test_u(): pass\n"}  # fmt: skip
    found, _ = verdicts(tmp_path, files, None, ["unit/test_orders.py::test_u"], full=BY_PART)
    assert green_of(found) and log.read_text() == "x"


def test_two_runners_of_the_same_kind_of_file(tmp_path):
    """pytest finds no test in the file: the class is made where only unittest makes it."""
    files = {
        "tests/test_u.py": "import unittest\ndef load_tests(loader, tests, pattern):\n"
                           "    class TestMade(unittest.TestCase):\n"
                           "        def test_made(self): pass\n"
                           "    TestMade.__qualname__ = 'TestMade'\n"
                           "    return loader.loadTestsFromTestCase(TestMade)\n",
        "tests/__init__.py": "",
    }  # fmt: skip
    names = ["tests/test_u.py::TestMade::test_made", "test_made"]
    full = [["pytest", "-q"], [PY, "-m", "unittest", "discover"]]
    assert green_of(verdicts(tmp_path, files, None, names, full=full)[0]) == set(names)


def test_a_test_file_that_the_named_run_itself_writes_does_not_count(tmp_path):
    """The reporter's run is a run of the change's code too."""
    writes = ("import pathlib, sys\nif 'swarm_pytest' in sys.modules:\n"
              "    pathlib.Path('tests/test_a.py').write_text('def test_a(): pass\\n')\n"
             )  # fmt: skip
    files = {"tests/test_a.py": "x = 1\n", "conftest.py": writes}
    found, _ = verdicts(tmp_path, files, ["pytest", "-q"], ["tests/test_a.py::test_a", "test_a"])
    changed = (False, "its file tests/test_a.py changed while the checks ran")
    assert set(found.values()) == {changed}


# --- a command that works in another directory ---------------------------------------------


@moves
@pytest.mark.parametrize("start", [["pytest", "-q"], ["pytest", "-q", "tests"],
                                   [PY, "-m", "unittest"],
                                   [PY, "-m", "unittest", "discover", "-s", "tests", "-t", "."]],
                         ids=["pytest", "pytest tests", "unittest", "discover"])  # fmt: skip
def test_a_python_runner_in_another_directory(tmp_path, start):
    test = "import unittest\nclass TestN(unittest.TestCase):\n    def test_n(self): pass\n"
    other = test.replace("_n", "_o").replace("TestN", "TestO")
    files = {"back/tests/__init__.py": "", "back/tests/test_n.py": test,
             "back/tests/test_other.py": other}  # fmt: skip
    names = ["back/tests/test_n.py::TestN::test_n", "back/tests/test_n.py", "TestN.test_n",
             "back.tests.test_n.TestN", "tests.test_n.TestN.test_n"]  # fmt: skip
    found, red = verdicts(tmp_path, files, [*IN, "back", *start], names)
    assert found == dict.fromkeys(names, (True, "passed")), red


# --- unittest ------------------------------------------------------------------------------

UNITTEST = {
    "tests/__init__.py": "",
    "tests/test_a.py": """import unittest

class TestA(unittest.TestCase):
    def test_b(self): pass
    def test_f(self): self.fail("no good")
    @unittest.skip("later")
    def test_s(self): pass
    @unittest.expectedFailure
    def test_x(self): self.fail("known")
    @unittest.expectedFailure
    def test_xp(self): pass
    def test_sub(self):
        for i in range(2):
            with self.subTest(i=i): self.assertEqual(i, 0)

class TestNoServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise unittest.SkipTest("no server")
    def test_never(self): pass
""",
    "tests/test_o.py": "import unittest\nfrom tests.test_a import TestA\n"
                       "class TestO(unittest.TestCase):\n    def test_o(self): pass\n",
    "tests/test_broken.py": "import nothing_of_this_name\n",
}  # fmt: skip


@pytest.mark.parametrize("run", [["unittest"], ["unittest", "discover", "-s", "tests", "-t", "."]],
                         ids=["files", "discover"])  # fmt: skip
def test_what_unittest_says_of_each_name(tmp_path, run):
    names = {
        "tests/test_a.py::TestA::test_b": (True, "passed"),
        "tests/test_a.py::test_b": (True, "passed"),  # it can only be in a class
        "tests/test_a.py::TestA::test_f": (False, "fails"),
        "tests/test_a.py::TestA::test_s": (False, "is skipped: `later`"),
        "tests/test_a.py::TestA::test_x": (False, "is marked as an expected failure"),
        "tests/test_a.py::TestA::test_xp": (False, "fails"),
        "tests/test_a.py::TestA::test_sub": (False, "fails"),
        "tests/test_a.py::TestNoServer::test_never": (False, "did not run"),
        "tests/test_a.py::TestA::test_gone": (False, "the test runner finds no test of this name"),
        "tests/test_o.py": (True, "passed"),
        "tests/test_broken.py": (False, "its file cannot be run"),
    }
    start = [PY, "-m"] if "discover" not in run else ["env", "PYTHONPATH=.", PY, "-P", "-m"]
    found, red = verdicts(tmp_path, UNITTEST, [*start, *run], names)
    assert found == names
    assert "no good" in red or "nothing_of_this_name" in red


def test_a_bare_name_with_unittest(tmp_path):
    files = {k: v for k, v in UNITTEST.items() if "broken" not in k}
    names = ["test_o", "TestO.test_o", "tests.test_o.TestO", "test_f", "test_gone"]
    found, _ = verdicts(tmp_path, files, [PY, "-m", "unittest", "discover"], names)
    assert green_of(found) == {"test_o", "TestO.test_o", "tests.test_o.TestO"}


# --- the runners of other languages --------------------------------------------------------

NODE_TEST = {
    "src/a.test.mjs": """import { describe, it, test } from "node:test";
import assert from "node:assert";
describe("math", () => {
  it("adds up", () => assert.equal(1 + 1, 2));
  it("fails", () => assert.equal(1, 2));
  it("is left out", { skip: "not now" }, () => {});
  it("is planned", { todo: true }, () => assert.equal(1, 2));
});
test("alone", () => {});
""",
    "src/ok.test.mjs": 'import { test } from "node:test";\ntest("fine", () => {});\n',
    "src/broken.test.mjs": 'throw new Error("boom");\n',
    "src/empty.test.mjs": "export {};\n",
}


@pytest.mark.skipif(not shutil.which("node"), reason="no node here")
@pytest.mark.parametrize("run", [["node", "--test"], ["node", "--test", "--test-reporter=spec"]])
def test_what_node_test_says_of_each_name(tmp_path, run):
    names = {
        "src/a.test.mjs > math > adds up": (True, "passed"),
        "src/a.test.mjs::adds up": (True, "passed"),
        "src/a.test.mjs > alone": (True, "passed"),
        "src/a.test.mjs > fails": (False, "fails"),
        "src/a.test.mjs > is left out": (False, "is skipped: `not now`"),
        "src/a.test.mjs > is planned": (False, "is skipped"),
        "src/a.test.mjs > gone": (False, "the test runner finds no test of this name"),
        "src/ok.test.mjs": (True, "passed"),
        "src/broken.test.mjs": (False, "its file cannot be run"),
        "src/empty.test.mjs": (False, "it holds no test"),
        '"adds up"': (True, "passed"),
        '"math adds up"': (True, "passed"),
        '"gone"': (False, "the test runner finds no test of this name"),
    }
    found, _ = verdicts(tmp_path, NODE_TEST, run, names)
    assert found == names


@moves
@pytest.mark.skipif(not shutil.which("node"), reason="no node here")
def test_node_test_in_another_directory(tmp_path):
    files = {f"web/{path}": text for path, text in NODE_TEST.items() if "ok" in path}
    names = ["web/src/ok.test.mjs > fine", "web/src/ok.test.mjs", '"fine"']
    found, red = verdicts(tmp_path, files, [*IN, "web", "node", "--test"], names)
    assert found == dict.fromkeys(names, (True, "passed")), red


def script(framework):
    line = 'import { describe, it, test, expect } from "vitest";\n' if framework == "vitest" else ""
    known = "it.fails" if framework == "vitest" else "it.failing"
    return {
        "src/a.test.js": line + """describe("math", () => {
  it("adds up", () => { expect(1 + 1).toBe(2); });
  it("fails", () => { expect(1).toBe(2); });
  it.skip("is left out", () => {});
  it.todo("is planned");
  KNOWN("is known to fail", () => { expect(1).toBe(2); });
  KNOWN.each([[1, 2], [3, 4]])("known %i and %i", (a, b) => { expect(a).toBe(b); });
});
test.each([1, 2])("each %i", () => {});
""".replace("KNOWN", known),
        "src/ok.test.js": line + 'test("fine", () => {});\n',
        "src/broken.test.js": line + 'throw new Error("boom");\n',
        "package.json": '{"name": "x", "version": "1.0.0"}\n',
        ".gitignore": "node_modules\n",
    }  # fmt: skip


@pytest.mark.skipif(not JS, reason="JS_RUNNERS names no directory with vitest or jest")
@pytest.mark.parametrize("where", JS or ["-"], ids=os.path.basename)
def test_what_vitest_and_jest_say_of_each_name(tmp_path, where):
    vitest = os.path.exists(os.path.join(where, "node_modules/vitest/vitest.mjs"))
    run = (["node", "node_modules/vitest/vitest.mjs", "run"] if vitest
           else ["node", "node_modules/jest/bin/jest.js"])  # fmt: skip
    names = {
        "src/a.test.js > math > adds up": (True, "passed"),
        "src/a.test.js::adds up": (True, "passed"),
        "src/a.test.js > each 1": (True, "passed"),
        "src/a.test.js > fails": (False, "fails"),
        "src/a.test.js > is left out": (False, "is skipped"),
        "src/a.test.js > is planned": (False, "is skipped"),
        "src/a.test.js > is known to fail": (False, "is marked as an expected failure"),
        "src/a.test.js > known 3 and 4": (False, "is marked as an expected failure"),
        "src/a.test.js > gone": (False, "the test runner finds no test of this name"),
        "src/ok.test.js": (True, "passed"),
        "src/broken.test.js": (False, "its file cannot be run"),
        '"adds up"': (True, "passed"),
    }
    found, red = verdicts(tmp_path, script("vitest" if vitest else "jest"), run, names,
                          modules=where)  # fmt: skip
    assert found == names, red


@pytest.mark.skipif(not JS, reason="JS_RUNNERS names no directory with vitest or jest")
@pytest.mark.parametrize("how", ["root", pytest.param("directory", marks=moves)])
@pytest.mark.parametrize("where", JS or ["-"], ids=os.path.basename)
def test_vitest_and_jest_with_a_command_for_each_part(tmp_path, where, how):
    vitest = os.path.exists(os.path.join(where, "node_modules/vitest/vitest.mjs"))
    line = 'import { test } from "vitest";\n' if vitest else ""
    files = {f"{part}/src/n.test.js": f'{line}test("{part} new", () => {{}});\n'
             for part in ("web", "api")}  # fmt: skip
    files |= {f"{part}/package.json": '{"name": "x"}\n' for part in (".", "web", "api")}
    files[".gitignore"] = "node_modules\n"
    script_, root = (("vitest/vitest.mjs", "--root") if vitest
                     else ("jest/bin/jest.js", "--rootDir"))  # fmt: skip
    start = ["node", os.path.join(where, "node_modules", script_), *(["run"] if vitest else [])]
    full = [[*start, root, part] if how == "root" else [*IN, part, *start]
            for part in ("web", "api")]  # fmt: skip
    names = ["web/src/n.test.js > web new", "api/src/n.test.js > api new", "api/src/n.test.js",
             '"api new"', '"web new"']  # fmt: skip
    found, red = verdicts(tmp_path, files, None, names, modules=where, full=full)
    assert found == dict.fromkeys(names, (True, "passed")), red


GO = shutil.which("go") or shutil.which("go", path="/usr/local/go/bin")
GO_TEST = {
    "go.mod": "module example.com/m\n\ngo 1.21\n",
    "calc/calc.go": "package calc\n",
    "calc/calc_test.go": """package calc

import "testing"

func TestAdd(t *testing.T) { t.Run("one and two", func(t *testing.T) {}) }
func TestFails(t *testing.T) { t.Error("wrong sum") }
func TestLater(t *testing.T) { t.Skip("later") }
""",
    "deep/er/d_test.go": 'package er\n\nimport "testing"\n\nfunc TestDeep(t *testing.T) {}\n',
    "bad/b_test.go": 'package bad\n\nimport "testing"\n\nfunc TestB(t *testing.T) { gone() }\n',
}


@pytest.mark.skipif(not GO, reason="no go here")
def test_what_go_test_says_of_each_name(tmp_path):
    names = {
        "calc/calc_test.go::TestAdd": (True, "passed (2 tests)"),
        "calc/calc_test.go::TestAdd/one and two": (True, "passed"),
        "calc/calc_test.go::TestFails": (False, "fails"),
        "calc/calc_test.go::TestLater": (False, "is skipped"),
        "calc/calc_test.go::TestGone": (False, "the test runner finds no test of this name"),
        "deep/er/d_test.go": (True, "passed"),
        "bad/b_test.go::TestB": (False, "its file cannot be run"),
        "TestDeep": (True, "passed"),
        "TestAdd/one and two": (True, "passed"),
    }
    env = {**ENV, "PATH": os.path.dirname(GO) + os.pathsep + ENV["PATH"], "GOFLAGS": "-mod=mod",
           "GOCACHE": str(tmp_path / "cache"), "GOTOOLCHAIN": "local"}  # fmt: skip
    found, red = verdicts(tmp_path, GO_TEST, ["go", "test", "./..."], names, env)
    assert {n: (ok, re.sub(r": `=== RUN.*", "", said)) for n, (ok, said) in found.items()} == names
    assert "wrong sum" in red


@pytest.mark.skipif(not GO, reason="no go here")
@pytest.mark.parametrize("full", [
    [["go", "test", "-C", "one", "./..."], ["go", "-C", "two", "test", "./..."]],
    pytest.param([[*IN, "one", "go", "test", "./..."], [*IN, "two", "go", "test", "./..."]],
                 marks=moves),
], ids=["-C", "directory"])  # fmt: skip
def test_go_test_with_a_module_for_each_part(tmp_path, full):
    files = {}
    for part in ("one", "two"):
        test = f'package calc\n\nimport "testing"\n\nfunc Test_{part}(t *testing.T) {{}}\n'
        files |= {f"{part}/go.mod": f"module example.com/m/{part}\n\ngo 1.21\n",
                  f"{part}/calc/calc_test.go": test}  # fmt: skip
    names = ["one/calc/calc_test.go::Test_one", "two/calc/calc_test.go::Test_two",
             "two/calc/calc_test.go", "Test_two", "Test_one"]  # fmt: skip
    env = {**ENV, "PATH": os.path.dirname(GO) + os.pathsep + ENV["PATH"],
           "GOCACHE": str(tmp_path / "cache"), "GOTOOLCHAIN": "local"}  # fmt: skip
    found, red = verdicts(tmp_path, files, None, names, env, full=full)
    assert found == dict.fromkeys(names, (True, "passed")), red


# --- no verdict is red ---------------------------------------------------------------------


def test_a_runner_that_is_not_known_gives_no_verdict(tmp_path):
    found, red = verdicts(tmp_path, {"tests/a.rs": "x"}, ["cargo", "test"], ["tests/a.rs::adds"])
    ((ok, said),) = found.values()
    assert not ok and said.startswith("no verdict") and "vitest" in said and "no verdict" in red


def test_a_runner_that_leaves_no_report_gives_no_verdict(tmp_path):
    files = {"tests/test_a.py": "def test_a(): pass\n",
             "conftest.py": "import os\nprint('1 passed', flush=True)\nos._exit(0)\n"}  # fmt: skip
    found, red = verdicts(tmp_path, files, ["pytest", "-q", "-s"], ["tests/test_a.py::test_a"])
    ok, said = found["tests/test_a.py::test_a"]
    assert not ok and "no report" in said and "1 passed" in red


def test_a_runner_that_is_not_installed(tmp_path):
    files = {"tests/test_a.py": "def test_a(): pass\n"}
    found, _ = verdicts(tmp_path, files, ["/nowhere/pytest"], ["test_a"])
    assert found["test_a"] == (False, "no verdict: `gate tool /nowhere/pytest is not installed`")


def test_every_runner_is_an_extension():
    import tomllib

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "conventions/extensions.d/lane-b.toml"), "rb") as f:
        rows = tomllib.load(f)["extension"]
    assert [r["name"] for r in rows if r["kind"] == "test-runner"] == [
        r.name for r in test_runners.RUNNERS
    ]
