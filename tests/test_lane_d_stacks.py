"""D3 (PHC-fit round, lane D): the eight stack shapes of tests/fixtures/stacks/.

What is judged with containers is `scripts/lane_d_proofs.sh shape <name>` (the gate, offline)
and `scripts/lane_d_shapes.sh <name>` (add-repo and two pull requests on the running swarm).
Here: what they stand on. `make profile-init` proposes for each the profile that is recorded
beside it, and the two changes are changes a task may make.
"""

import os
import re
import shutil
import subprocess
import tomllib

import pytest

from agent import canon, checks_profile, toolchain
from scripts import profile_init

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STACKS = os.path.join(ROOT, "tests", "fixtures", "stacks")
# shape -> what its profile has to have: its tools, its services, and words of a note
SHAPES = {
    "nest-postgres-buf": ({"node", "buf"}, {"postgres", "nats"}, ""),
    "fastapi-pgvector": ({"python"}, {"postgres"}, ""),
    "vite-react-bun": ({"node", "bun"}, set(), ""),
    "worker-supabase": ({"node", "supabase", "squawk"}, set(), ""),
    "express-jsonschema": ({"node"}, set(), 'allow = ["Express"]'),
    "expo-jest": ({"node"}, set(), "Native iOS and Android builds need Xcode"),
    "python-scientific": ({"python", "python_skip"}, set(),
                          "for want of a GPU: jax-cuda13-pjrt, "),
    "policy-opa-semgrep": ({"opa", "semgrep", "kyverno"}, set(), ""),
}  # fmt: skip


@pytest.fixture(autouse=True)
def the_switch_as_shipped(monkeypatch):
    monkeypatch.delenv("PROFILE_STACK", raising=False)  # whatever this machine has chosen


@pytest.fixture(autouse=True)
def shipped(monkeypatch):
    """The proposals answer the canon as it was shipped; the live one is the owner's to edit."""
    path = os.path.join(ROOT, "tests", "fixtures", "canon", "shipped.toml")
    monkeypatch.setattr(canon, "PATH", path)


def read(*parts):
    with open(os.path.join(STACKS, *parts)) as f:
        return f.read()


# a further one is a folder here and one in _with, and is held to the same without a line here
EVERY = sorted(d.name for d in os.scandir(STACKS) if d.is_dir() and d.name != "_with")


def test_these_are_the_shapes():
    assert set(SHAPES) <= set(EVERY)
    assert set(os.listdir(os.path.join(STACKS, "_with"))) == set(EVERY)
    with open(os.path.join(ROOT, "docs", "STACKS.md")) as f:
        said = f.read()
    assert all(f"`{name}`" in said for name in EVERY)


@pytest.mark.parametrize("name", EVERY)
def test_the_proposal_needs_no_edit(name, tmp_path):
    """The recorded profile is what profile-init says today, and what add-repo will commit."""
    tree = tmp_path / name
    shutil.copytree(os.path.join(STACKS, name), tree)
    assert not (tree / ".swarm").exists()
    text = profile_init.render(profile_init.propose(str(tree)))
    assert text == read("_with", name, "checks.toml")
    profile = checks_profile.parse(text)
    toolchain.resolve(profile.toolchain)  # each tool has its recorded checksum
    if name in SHAPES:
        tools, services, note = SHAPES[name]
        assert tools <= set(profile.toolchain)
        assert set(profile.services) == services
        assert note in text
    assert profile.full and profile.tests_run


@pytest.mark.parametrize("change", ["green", "failing"])
@pytest.mark.parametrize("name", EVERY)
def test_the_changes_are_a_tasks(name, change, tmp_path):
    """Each applies, has a test in it or beside it, and leaves dependencies and checks alone."""
    tree = tmp_path / name
    shutil.copytree(os.path.join(STACKS, name), tree)
    patch = os.path.join(STACKS, "_with", name, f"{change}.patch")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["commit", "-qm", "x"],
        ["apply", "--index", patch],
    ):
        subprocess.run([*git, *args], cwd=tree, check=True)
    listed = subprocess.run([*git, "diff", "--cached", "--name-only"], cwd=tree, check=True,
                            capture_output=True, text=True).stdout.split()  # fmt: skip
    profile = checks_profile.parse(read("_with", name, "checks.toml"))
    of_tests = [*profile.tests_paths, *profile.tests_also]
    assert any(not checks_profile.matches(p, of_tests) for p in listed)
    if change == "failing":  # its first line is the name of a test that fails with it
        first = read("_with", name, "failing.patch").splitlines()[0]
        assert first.startswith("Fails: ")
        tests = [p for p in map(str, tree.rglob("*")) if checks_profile.matches(
            os.path.relpath(p, tree), of_tests) and os.path.isfile(p)]  # fmt: skip
        words = first.removeprefix("Fails: ")
        said = "\n".join(open(p, errors="replace").read() for p in tests)
        each = [re.escape(t).replace("%s", ".+") for t in re.findall(r"'([^'\n]*%s)'", said)]
        assert words in said or any(re.fullmatch(t, words) for t in each)
    if change == "green":  # no test that was there is touched: the swarm would put it back
        added = [p for p in listed if not os.path.exists(os.path.join(STACKS, name, p))]
        assert any(checks_profile.matches(p, of_tests) for p in added)
        assert not [p for p in listed if checks_profile.matches(p, of_tests) and p not in added]
    manifests = re.compile(
        r"(^|/)(package\.json|pyproject\.toml|[\w.-]*lock[\w.-]*|\.swarm|\.github)"
    )
    assert not [p for p in listed if manifests.search(p)]


@pytest.mark.parametrize("name", [n for n in EVERY if os.path.exists(
    os.path.join(STACKS, "_with", n, "unsafe.patch"))])  # fmt: skip
def test_an_unsafe_change_is_one_a_check_before_the_tests_sees(name):
    """Its first lines say what the check has to say and what the change does."""
    said = read("_with", name, "unsafe.patch").splitlines()
    assert said[0].startswith("Fails: ") and said[1].startswith("It ")
    paths = [p.removeprefix("+++ b/") for p in said if p.startswith("+++ ")]
    fast = checks_profile.parse(read("_with", name, "checks.toml")).fast
    assert paths and all(any(checks_profile.matches(p, c.files) for c in fast) for p in paths)


def test_the_migrations_of_the_worker_have_one():
    assert os.path.exists(os.path.join(STACKS, "_with", "worker-supabase", "unsafe.patch"))


@pytest.mark.parametrize("name", EVERY)
def test_every_dependency_is_fixed(name):
    """By a lockfile, and none of what a build leaves is in the tree."""
    files = [os.path.relpath(os.path.join(d, f), os.path.join(STACKS, name))
             for d, _, names in os.walk(os.path.join(STACKS, name)) for f in names]  # fmt: skip
    manifest = {f for f in files if os.path.basename(f) in ("package.json", "pyproject.toml")}
    if manifest:
        assert {"package-lock.json", "bun.lock", "uv.lock"} & set(files)
    assert not [f for f in files if re.search(r"(^|/)(node_modules|\.venv|dist|__pycache__)/", f)]
    assert os.path.getsize(os.path.join(STACKS, name, "README.md")) > 200


def test_the_swarms_own_image_leaves_them_out():
    """This repository is one the swarm works on: their lockfiles are not its own."""
    with open(os.path.join(ROOT, ".swarm", "checks.toml"), "rb") as f:
        ignored = tomllib.load(f)["toolchain"]["ignore"]
    for path in (
        "tests/fixtures/stacks/python-scientific/uv.lock",
        "tests/fixtures/services/outbox/uv.lock",
    ):
        assert os.path.exists(os.path.join(ROOT, path)) and checks_profile.matches(path, ignored)
    for path in (
        "uv.lock",
        "relay/package-lock.json",
        "deploy/codex/package-lock.json",
        "tests/fixtures/ts-target/package-lock.json",
    ):
        assert os.path.exists(os.path.join(ROOT, path)) and not checks_profile.matches(
            path, ignored
        )
