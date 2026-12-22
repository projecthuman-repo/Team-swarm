"""Finish loop F2: scripts/finish_tools.sh installs only what its checksum names."""

import os
import re
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "scripts", "finish_tools.sh")


def pinned(name):
    return re.search(rf"^install_tool {name} (\S+)", open(SCRIPT).read(), re.M)[1]


def install(tmp_path, curl, on_path=True):
    stub = tmp_path / "stub"
    stub.mkdir(exist_ok=True)
    path = f"{tmp_path}/.local/bin:" if on_path else ""
    (stub / "curl").write_text(f"#!/bin/bash\n{curl}\n")
    (stub / "curl").chmod(0o755)
    env = {"PATH": f"{path}{stub}:/usr/bin:/bin", "HOME": str(tmp_path), "PAYLOAD": str(tmp_path)}
    return subprocess.run([SCRIPT], env=env, capture_output=True, text=True, timeout=30)


def test_an_archive_with_another_checksum_is_not_installed(tmp_path):
    # a good archive with a syft of the pinned version: only its digest is wrong
    (tmp_path / "syft").write_text(f"#!/bin/bash\necho {pinned('syft')}\n")
    (tmp_path / "syft").chmod(0o755)
    deliver = 'while [ "$1" != -o ]; do shift; done; tar -czf "$2" -C "$PAYLOAD" syft'
    r = install(tmp_path, deliver)
    assert r.returncode != 0 and "checksum did NOT match" in r.stderr
    assert not (tmp_path / ".local/bin/syft").exists()


def test_installed_tools_of_the_pinned_version_are_left_alone(tmp_path):
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    for name in ("syft", "percli"):
        (bin_dir / name).write_text(f"#!/bin/bash\necho 'version: {pinned(name)}'\n")
        (bin_dir / name).chmod(0o755)
    r = install(tmp_path, "exit 1")  # nothing is downloaded
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("is installed") == 2
    r = install(tmp_path, "exit 1", on_path=False)
    assert r.returncode == 1 and "first on PATH" in r.stderr  # the gates call them by name


def test_percli_is_the_pinned_perses():
    compose = open(os.path.join(ROOT, "deploy", "compose.yaml")).read()
    assert f"persesdev/perses:v{pinned('percli')}\n" in compose
