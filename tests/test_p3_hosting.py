"""Product round P3, the hosting bullets: the model server's calls home, what a
Strix scan sees, node_modules at the licence gate, a help line."""

import importlib.util
import json
import os
import re
import shutil
import subprocess

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


# --- no cloud calls means none -----------------------------------------------------


def ollama_service(*files, **env):
    docker = shutil.which("docker") or shutil.which("podman")
    if not docker or subprocess.run([docker, "compose", "version"], capture_output=True).returncode:
        pytest.skip("no docker/podman compose to render the configuration")
    cmd = [docker, "compose"]
    for name in ("compose.yaml", *files):
        cmd += ["-f", f"deploy/{name}"]
    clean = {k: v for k, v in os.environ.items() if k != "OLLAMA_NO_CLOUD"}
    r = subprocess.run([*cmd, "config", "--format", "json"], cwd=ROOT, env=clean | env,
                       capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 0, r.stderr[-500:]
    return json.loads(r.stdout)["services"]["ollama"]


def test_the_model_server_has_no_cloud_unless_asked():
    for files in ((), ("compose.ollama-nvidia.yaml",)):
        assert ollama_service(*files)["environment"] == {"OLLAMA_NO_CLOUD": "1"}
        on = ollama_service(*files, OLLAMA_NO_CLOUD="0")
        assert on["environment"] == {"OLLAMA_NO_CLOUD": "0"}
    [pod] = [d for d in yaml.safe_load_all(read("deploy", "k8s", "embeddings.yaml"))
             if d and d["kind"] == "Deployment"]  # fmt: skip
    [server] = pod["spec"]["template"]["spec"]["containers"]
    assert {"name": "OLLAMA_NO_CLOUD", "value": "1"} in server["env"]


def test_the_forwarder_of_the_host_mode_is_no_model_server():
    assert "OLLAMA_NO_CLOUD" in ollama_service()["environment"]
    assert ollama_service("compose.ollama-host.yaml")["environment"].keys() == {
        "MODEL_SERVER_HOST", "MODEL_SERVER_PORT"}  # fmt: skip


@pytest.mark.parametrize("value, sent", [(None, "1"), ("0", "0")])
def test_the_server_that_pulls_through_a_proxy_has_none_either(tmp_path, value, sent):
    log = tmp_path / "log"
    fake = tmp_path / "docker"
    fake.write_text(f'#!/bin/sh\necho "$*" >> {log}\n[ "$1" != ps ] || echo c0ffee\n')
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "OLLAMA_NO_CLOUD"}
    env |= {"RUNTIME": str(fake), "FETCH_PROXY": "http://127.0.0.1:1"}
    env |= {"OLLAMA_NO_CLOUD": value} if value else {}
    subprocess.run([os.path.join(ROOT, "scripts", "model_server.sh"), "ollama", "pull", "m:1"],
                   env=env, check=True, capture_output=True)  # fmt: skip
    assert f"-e OLLAMA_NO_CLOUD={sent} " in log.read_text()


# --- a Strix scan never sees a secret ------------------------------------------------

SECRETS = (".env", "deploy/.env", "deploy/.secrets/bot.token")
STRIX = """#!/bin/sh
while [ "$1" != -t ]; do shift; done
echo "$2" > "$SEEN/target"
cd "$2" && find . -type f -not -path './.git/*' | sort > "$SEEN/files"
git rev-parse --verify -q origin/integration > "$SEEN/base" || true
"""


@pytest.fixture
def lane(tmp_path):
    """The lane in a tree with secrets; a fake strix writes down what it is given."""
    tree, seen = tmp_path / "swarm", tmp_path / "seen"
    seen.mkdir()
    (tree / "scripts").mkdir(parents=True)
    shutil.copy(os.path.join(ROOT, "scripts", "strix_quick_scan.sh"), tree / "scripts")
    (tree / ".gitignore").write_text(".env\ndeploy/.secrets/\nstrix_runs/\n")
    (tree / "code.py").write_text("x = 1\n")
    for name in SECRETS:
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text("a secret\n")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "strix").write_text(STRIX)
    (tmp_path / "bin" / "strix").chmod(0o755)
    (tmp_path / "bin" / "uv").symlink_to("/bin/true")

    def run(**env):
        base = {k: v for k, v in os.environ.items() if not k.startswith("STRIX_")}
        base |= {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "STRIX_ENV": str(tmp_path),
                 "SEEN": str(seen), "LLM_API_KEY": "k"}  # fmt: skip
        subprocess.run([str(tree / "scripts" / "strix_quick_scan.sh")], env=base | env, check=True,
                       capture_output=True)  # fmt: skip
        target = (seen / "target").read_text().strip()
        return target, (seen / "files").read_text().split(), (seen / "base").read_text().strip()

    run.tree = tree
    return run


def test_a_scan_sees_the_committed_tree_only(lane):
    def git(*args):
        return subprocess.run(["git", *args], cwd=lane.tree, check=True, capture_output=True,
                              text=True).stdout.strip()  # fmt: skip

    git("init", "-qb", "work")
    git("add", ".")
    git("commit", "-qm", "one")
    git("update-ref", "refs/remotes/origin/integration", "HEAD")
    base = git("rev-parse", "HEAD")
    git("config", "http.extraHeader", "Authorization: a secret")
    # what git keeps beside its branches: a stash of everything, a file staged and unstaged
    git("stash", "--all")
    git("stash", "apply")
    (lane.tree / "staged.txt").write_text("a secret once staged\n")
    git("add", "staged.txt")
    git("reset", "-q", "staged.txt")
    (lane.tree / "staged.txt").unlink()
    (lane.tree / "notes.txt").write_text("not committed\n")
    target, files, seen_base = lane()
    assert files == ["./.gitignore", "./code.py", "./scripts/strix_quick_scan.sh"]
    assert seen_base == base  # --diff-base origin/integration still means something
    assert os.path.basename(target) == "swarm" and not os.path.exists(target)
    # the switch: this directory as it is
    target, files, _ = lane(STRIX_TARGET="./")
    assert target == "./" and {f"./{name}" for name in SECRETS} <= set(files)


def test_a_scan_of_an_unpacked_archive_sees_no_secret(lane):
    deep = [".env.local", "relay/.env", "a/b/.secrets/token"]
    for name in deep:
        (lane.tree / name).parent.mkdir(parents=True, exist_ok=True)
        (lane.tree / name).write_text("a secret\n")
    target, files, _ = lane()
    assert files == ["./.gitignore", "./code.py", "./scripts/strix_quick_scan.sh"]
    assert not os.path.exists(target)
    for name in SECRETS:  # those alone, and the directory is still not given as it is
        (lane.tree / name).unlink()
    assert lane()[0] != "./"


# --- the README's `npm install` in relay/ and the licence gate ---------------------------


@pytest.fixture
def gate(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "license_gate", os.path.join(ROOT, ".forgejo", "scripts", "license_gate.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "relay" / "node_modules" / "esbuild").mkdir(parents=True)
    (tmp_path / "relay" / "node_modules" / "esbuild" / "x").write_text("")
    (tmp_path / "relay" / "package-lock.json").write_text("{}")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.setattr(module, "ROOT", str(tmp_path))
    module.calls = []

    def syft(cmd, cwd, env):
        module.calls.append(cmd)
        return b'{"packages": []}'

    monkeypatch.setattr(module.subprocess, "check_output", syft)
    return module


def test_installed_node_modules_are_not_what_ships(gate, tmp_path):
    gate.scan(["relay", "relay/package-lock.json"])
    folder, lock = gate.calls
    assert folder[-3:] == ["--exclude", "**/node_modules/**", f"dir:{tmp_path}/relay"]
    assert "--exclude" not in lock  # the closure is judged from the lock
    assert "relay/package-lock.json" in gate.DEFAULT_PATHS["C"]
    assert "**/node_modules" in read(".dockerignore").splitlines()
    assert "cd relay && npm install" in read("README.md")


def test_nothing_is_left_out_that_is_committed_or_linked(gate, tmp_path):
    gate.scan(["relay"])
    assert "--exclude" in gate.calls.pop()
    gate.scan(["dir:."], "B")
    assert "--exclude" not in gate.calls.pop()
    subprocess.run(["git", "add", "relay/node_modules"], cwd=tmp_path, check=True)
    gate.scan(["relay"])
    assert "--exclude" not in gate.calls.pop()
    shutil.rmtree(tmp_path / ".git")  # git cannot say: everything is scanned
    gate.scan(["relay"])
    assert "--exclude" not in gate.calls.pop()


# --- the help line ------------------------------------------------------------------------


def test_the_help_line_of_finish_up_says_what_it_does():
    line = re.search(r"^finish-up: ## (.*)$", read("Makefile"), re.M).group(1)
    assert "so far" not in line
    for part in ("container daemon", "syft and percli", "images", "spine", "Forgejo", "models"):
        assert part in line, part
