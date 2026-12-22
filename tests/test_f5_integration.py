"""Finish loop F5: defects `make verify-integration` found on a real runtime."""

import importlib.util
import io
import os
import shutil
import signal
import subprocess
import tarfile
import time

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def script(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tar(files: dict[str, bytes], mode="w") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def runtime(tmp_path, store: str, saved: bytes = b"") -> str:
    """A runtime whose `inspect` says 1112 and whose `save` gives these layers."""
    (tmp_path / "saved").write_bytes(saved)
    exe = tmp_path / "rt"
    exe.write_text(
        f"#!/bin/sh\ncase $1 in info) echo '{store}' ;; image) echo 1112 ;; "
        f"save) cat '{tmp_path}/saved' ;; esac\n"
    )
    exe.chmod(0o755)
    return str(exe)


def test_image_size_is_the_layers_files_whatever_the_store(tmp_path):
    """Docker's containerd store adds the compressed layers to .Size."""
    size = script("image_bytes").size
    assert size(runtime(tmp_path, "[[Backing Filesystem extfs]]"), "x") == 1112
    saved = tar({
        "manifest.json": b"[]",
        "blobs/sha256/a": tar({"usr/bin/x": b"x" * 700}, "w:gz"),
        "blobs/sha256/b": tar({"app/y": b"y" * 50, "app/z": b"z" * 5}),
    })  # fmt: skip
    containerd = "[[driver-type io.containerd.snapshotter.v1]]"
    assert size(runtime(tmp_path, containerd, saved), "x") == 755


def test_a_layer_it_cannot_read_is_an_error_not_a_small_image(tmp_path):
    size = script("image_bytes").size
    containerd = "[[driver-type io.containerd.snapshotter.v1]]"
    saved = tar({"blobs/sha256/a": b"\x28\xb5\x2f\xfd...", "blobs/sha256/b": tar({"y": b"y"})})
    with pytest.raises(SystemExit):
        size(runtime(tmp_path, containerd, saved), "x")
    for bad in (b"garbage", tar({"y": b"y" * 5000})[:700]):
        with pytest.raises(SystemExit):
            size(runtime(tmp_path, containerd, tar({"a": bad, "b": tar({"y": b"y"})})), "x")
    with pytest.raises(SystemExit):
        size(runtime(tmp_path, containerd, tar({"manifest.json": b"[]"})), "x")


def test_the_size_step_measures_with_it():
    text = open(os.path.join(ROOT, "scripts", "image_sizes.sh")).read()
    assert "scripts/image_bytes.py" in text and "'{{.Size}}'" not in text
    assert (
        subprocess.run(["bash", "-n", os.path.join(ROOT, "scripts", "image_sizes.sh")]).returncode
        == 0
    )


def test_the_gateways_local_route_names_a_model_ollama_has():
    """Ollama answers 404 for vLLM's served name, so no request got through."""
    with open(os.path.join(ROOT, "deploy", "litellm", "config.yaml")) as f:
        routes = {m["model_name"]: m["litellm_params"] for m in yaml.safe_load(f)["model_list"]}
    local = routes["swarm-local"]
    assert "OLLAMA" in local["api_base"]
    tag = local["model"].removeprefix("openai/")
    assert f"ollama pull {tag}\n" in open(os.path.join(ROOT, "Makefile")).read()


def test_the_step_runner_records_only_the_steps_it_is_asked_for(tmp_path):
    env = {**os.environ, "STEPS": "^Q8 ", "GIT_CONFIG_GLOBAL": "/dev/null"}
    for name in ("finish_step.sh", "finish_record.sh", "finish_lib.sh"):
        (tmp_path / "scripts").mkdir(exist_ok=True)
        shutil.copy2(os.path.join(ROOT, "scripts", name), tmp_path / "scripts" / name)
    (tmp_path / "docs/loop").mkdir(parents=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *cmd], cwd=tmp_path, env=env, check=True)
    dry = subprocess.run(["scripts/finish_step.sh", "Q8 dry", "true"], cwd=tmp_path,
                         env=env | {"MAKEFLAGS": "n"})  # fmt: skip
    assert dry.returncode == 0 and not (tmp_path / "docs/loop/verify-integration.tsv").exists()
    for args in (["--reset"], ["Q8 a target (it's 1 >= 0)", "true"], ["Q9 other", "touch", "ran"],
                 ["Q8 b", "false"]):  # fmt: skip
        r = subprocess.run(["scripts/finish_step.sh", *args], cwd=tmp_path, env=env)
        assert r.returncode == 0
    rows = (tmp_path / "docs/loop/verify-integration.tsv").read_text().splitlines()[1:]
    assert [x.split("\t")[:2] for x in rows] == [
        ["Q8 a target (it's 1 >= 0)", "PASS"],
        ["Q8 b", "FAIL"],
    ]
    assert not (tmp_path / "ran").exists()


@pytest.mark.parametrize("stop", [False, True])
def test_the_lock_step_leaves_no_worktree(tmp_path, stop):
    tree, tmp = tmp_path / "t", tmp_path / "tmp"
    (tree / "scripts").mkdir(parents=True)
    tmp.mkdir()
    for name in ("finish_step.sh", "finish_record.sh", "finish_lib.sh"):
        shutil.copy2(os.path.join(ROOT, "scripts", name), tree / "scripts" / name)
    (tree / "docs/loop").mkdir(parents=True)
    (tree / "docs/loop/x").write_text("x")
    env = {**os.environ, "STEPS": "^L1.1 ", "GIT_CONFIG_GLOBAL": "/dev/null", "TMPDIR": str(tmp)}
    env.pop("MAKEFLAGS", None)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *cmd], cwd=tree, env=env, check=True)
    cmd = ["sleep", "30"] if stop else ["sh", "-c", "echo changed > scripts/new"]
    proc = subprocess.Popen(["scripts/finish_step.sh", "L1.1 x", *cmd], cwd=tree, env=env,
                            start_new_session=True)  # fmt: skip
    if stop:
        for _ in range(100):
            if any(tmp.glob("tmp.*/scripts")):
                break
            time.sleep(0.05)
        os.killpg(proc.pid, signal.SIGTERM)
    proc.wait(20)
    for _ in range(60):
        if not list(tmp.glob("tmp.*/scripts")):
            break
        time.sleep(0.1)
    listed = subprocess.run(["git", "worktree", "list"], cwd=tree, capture_output=True, text=True)
    assert len(listed.stdout.splitlines()) == 1, listed.stdout
    assert not (tree / "scripts/new").exists()
    if not stop:
        row = (tree / "docs/loop/verify-integration.tsv").read_text().splitlines()[1].split("\t")
        assert row[1] == "PASS" and not row[2].endswith("-dirty")
