"""Finish loop F6: what building a target image of this very repository found."""

import os
import subprocess
import sys

import pytest

from agent import checks_profile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import target_image  # noqa: E402


def target(tmp_path, toolchain, name="repo", files=("uv.lock", "pyproject.toml")):
    repo = tmp_path / name
    (repo / ".swarm").mkdir(parents=True)
    (repo / ".swarm" / "checks.toml").write_text(f"[toolchain]\n{toolchain}\n")
    for file in files:
        (repo / file).write_text("version = 1\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    return str(repo)


def context(repo, tmp_path, capsys, *more):
    out = str(tmp_path / "context")
    assert target_image.main([repo, "--context-only", out, *more]) == 0
    [line] = [x for x in capsys.readouterr().out.splitlines() if " build -f " in x]
    [cache] = os.listdir(os.path.join(out, "deploy", "target", "deps"))
    with open(os.path.join(out, "deploy", "target", "deps", cache, "sync-args")) as f:
        return line, f.read().split()


def test_groups_extras_and_packages_reach_the_build(tmp_path, capsys):
    repo = target(tmp_path, 'uv_groups = ["agent", "x"]\nuv_extras = ["y"]\napt = ["make", "g++"]')
    line, words = context(repo, tmp_path, capsys)
    assert words == ["--group", "agent", "--group", "x", "--extra", "y"]
    assert "--build-arg APT_PACKAGES=make g++ -t" in line
    text = open(os.path.join(ROOT, "deploy", "Containerfile.target")).read()
    assert '--project "$dir" $(cat "$dir/sync-args" 2>/dev/null)' in text
    assert "ARG APT_PACKAGES=\n" in text.rsplit("\nFROM ", 1)[1]  # the final stage


def test_a_second_project_is_not_asked_for_the_roots_groups(tmp_path):
    repo = target(tmp_path, 'uv_groups = ["agent"]')
    os.makedirs(os.path.join(repo, "tools"))
    for file in ("uv.lock", "pyproject.toml"):
        with open(os.path.join(repo, "tools", file), "w") as f:
            f.write("version = 2\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    _, caches = target_image.write_context(repo, str(tmp_path / "c"))
    asked = {}
    for path, _, key in caches:
        with open(tmp_path / "c" / "deploy" / "target" / "deps" / key / "sync-args") as f:
            asked[path] = f.read().split()
    assert asked == {"uv.lock": ["--group", "agent"], "tools/uv.lock": []}


def test_without_them_the_command_is_what_it_was(tmp_path, capsys):
    line, words = context(target(tmp_path, 'python = "3.12"'), tmp_path, capsys)
    assert words == [] and "APT_PACKAGES" not in line


@pytest.mark.parametrize(
    "bad", ['apt = "make"', 'apt = ["make; id"]', 'apt = ["git-"]', 'uv_groups = ["--all-groups"]']
)
def test_only_names_reach_the_builds_commands(tmp_path, bad):
    with pytest.raises(SystemExit, match="give a list of names; nothing built"):
        target_image.toolchain(target(tmp_path, bad))


def test_the_gate_reads_a_profile_that_names_them():
    text = '[toolchain]\nnode = "22"\napt = ["make"]\n'
    assert checks_profile.parse(text).toolchain == {"node": "22", "apt": ["make"]}
    for bad in ("apt = 1", "apt = [1]", 'node = ["22"]'):
        with pytest.raises(checks_profile.ProfileError):
            checks_profile.parse(f"[toolchain]\n{bad}\n")


@pytest.mark.parametrize("folder, image", [
    ("Team-swarm", "team-swarm"), ("my_repo", "my_repo"), ("a.b-c", "a.b-c"),
    ("My Repo_", "my-repo"), ("___", "repo"),
])  # fmt: skip
def test_the_image_name_is_one_a_runtime_takes(tmp_path, capsys, folder, image):
    """`swarm-target-Team-swarm` was refused: names are lower case."""
    line, _ = context(target(tmp_path, 'python = "3.12"', name=folder), tmp_path, capsys)
    assert f"-t swarm-target-{image}:dev " in line


def test_this_repositorys_profile_can_build_its_image(tmp_path):
    """The image could not be built: npm lockfiles, and no node."""
    chain, caches = target_image.write_context(ROOT, str(tmp_path))
    assert {kind for _, kind, _ in caches} == {"npm", "uv", "pip"} and "make" in chain["apt"]
