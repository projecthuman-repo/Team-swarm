#!/usr/bin/env python3
"""Fetch the tools of a target image, while it is built (PHC-fit round, lane D, D1).

    python -I place_tools.py <plan directory> <destination>
    python -I place_tools.py --kept <deno.lock> <deno.lock after an install>

The plan is what agent/toolchain.py resolved: tools.json, and for a tool that comes from
a package index its hash-locked requirements (pypi/<name>.txt). Every file is compared
with its recorded SHA-256 before anything reads it; a difference, or no checksum for
this machine's architecture, ends the build. A tool lies in <destination>/<name>/, its
commands are linked in <destination>/bin/. Each recorded tool then has to say its
version. Runs in a build stage of deploy/Containerfile.target, with the standard library
and uv alone; the proxy and the certificates are the stage's environment.
"""

from __future__ import annotations

import bz2
import gzip
import hashlib
import io
import json
import lzma
import os
import platform
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile

ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
MAX_BYTES = 600 << 20


class Refused(Exception):
    pass


def download(url: str) -> bytes:
    """The file; tried again when the network fails, never when the server says no."""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as answer:  # nosec B310 - https only
                if not answer.geturl().startswith("https://"):
                    raise Refused(f"{url} leads to {answer.geturl()}")
                data = answer.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise Refused(f"{url} is larger than {MAX_BYTES >> 20} MB")
            return data
        except urllib.error.HTTPError as err:
            if err.code < 500 or attempt == 3:
                raise Refused(f"{url}: {err}") from err
        except (urllib.error.URLError, OSError) as err:
            if attempt == 3:
                raise Refused(f"{url}: {err}") from err
        time.sleep(2 * 2**attempt)
    raise Refused(url)


def unpack(data: bytes, url: str, into: str, name: str) -> None:
    """An archive's files, or the file itself as <into>/<name>."""
    path = url.lower().split("?")[0]
    if path.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")):
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(into, filter="data")
        return
    if path.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.infolist():
                there = archive.extract(member, into)  # never leaves `into`; says where it is
                mode = member.external_attr >> 16 & 0o777
                if mode and not member.is_dir():
                    os.chmod(there, mode | 0o444)
        return
    if path.endswith(".gz"):
        data = gzip.decompress(data)
    elif path.endswith(".xz"):
        data = lzma.decompress(data)
    elif path.endswith(".bz2"):
        data = bz2.decompress(data)
    elif path.endswith((".zst", ".7z", ".deb", ".rpm", ".apk")):
        raise Refused(f"{url} is in a form this does not unpack: take another, or a containerfile")
    with open(os.path.join(into, name), "wb") as f:
        f.write(data)


def from_file(tool: dict, home: str) -> dict[str, str]:
    """-> its commands: this architecture's archive may have other paths"""
    arch = ARCH.get(platform.machine().lower(), platform.machine())
    file = tool["files"].get(arch)
    if file is None:
        raise Refused(f"no checksum is recorded for {arch}")
    data = download(file["url"])
    digest = hashlib.sha256(data).hexdigest()
    if digest != file["sha256"]:
        raise Refused(f"WRONG CHECKSUM: {file['url']} is sha256:{digest}, recorded is "
                      f"sha256:{file['sha256']}")  # fmt: skip
    unpack(data, file["url"], home, tool["name"])
    return file.get("bin") or tool["bin"]


def from_pypi(tool: dict, home: str, plan: str) -> None:
    """Its own virtual environment, each wheel by the hash in the lock."""
    locked = os.path.join(plan, "pypi", tool["name"] + ".txt")
    python = os.path.join(home, "bin", "python")
    for cmd in (["uv", "venv", "-q", "--python", sys.executable, home],
                ["uv", "pip", "install", "-q", "--python", python, "--require-hashes", "--no-deps",
                 "--only-binary=:all:", "-r", locked]):  # fmt: skip
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             timeout=1200)  # fmt: skip
        if out.returncode:
            raise Refused(out.stdout.strip()[-2000:])


def install(tool: dict, plan: str, dest: str) -> list[str]:
    """-> the commands it brought"""
    home = os.path.join(dest, tool["name"])
    brought = tool["bin"]
    if tool.get("from") == "pypi":
        from_pypi(tool, home, plan)
    else:
        os.makedirs(home)
        brought = from_file(tool, home)
    for command, member in brought.items():
        path = os.path.realpath(os.path.join(home, member or tool["name"]))
        if not path.startswith(os.path.realpath(home) + os.sep) or not os.path.isfile(path):
            raise Refused(f"there is no {member or tool['name']} in it")
        os.chmod(path, 0o755)  # nosec B103 - a program everybody may run
        there = os.path.join(dest, "bin", command)
        if command in tool.get("launch", {}):
            with open(there, "x") as f:
                f.write(tool["launch"][command])
            os.chmod(there, 0o755)  # nosec B103 - the same
        else:
            os.symlink(os.path.join(home, member or tool["name"]), there)
    return list(brought)


def says_its_version(tool: dict, dest: str) -> None:
    if not tool.get("asks"):
        return
    command = next(iter(tool["bin"]))
    env = {**os.environ, "HOME": "/tmp"}  # nosec B108 - a build stage
    out = subprocess.run([os.path.join(dest, "bin", command), *tool["asks"]], env=env, timeout=120,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)  # fmt: skip
    if out.returncode or tool["version"] not in out.stdout:
        raise Refused(f"it does not say it is {tool['version']}: {out.stdout.strip()[-500:]}")


def kept(before: str, after: str) -> list[str]:
    """What a deno.lock recorded and Deno's own copy of it no longer says."""
    with open(before) as f, open(after) as g:
        was, now = json.load(f), json.load(g)
    out = []
    for part in ("specifiers", "jsr", "npm", "remote"):
        for name, said in (was.get(part) or {}).items():
            there = (now.get(part) or {}).get(name)
            if isinstance(said, dict):  # a package: by its sum; what it needs may be said now
                said, there = said.get("integrity"), (there or {}).get("integrity")
            if said != there:
                out.append(name)
    return out


def main(plan: str, dest: str) -> int:
    with open(os.path.join(plan, "tools.json")) as f:
        tools = json.load(f)
    os.makedirs(os.path.join(dest, "bin"), exist_ok=True)
    for tool in tools:
        if tool.get("from") == "npm":
            continue  # the Node stage installs it from its own lockfile
        try:
            brought = install(tool, plan, dest)
            says_its_version(tool, dest)
        except (Refused, OSError, tarfile.TarError, zipfile.BadZipFile, ValueError,
                subprocess.SubprocessError) as err:  # fmt: skip
            print(f"place-tools: {tool['name']} {tool['version']}: {err}", file=sys.stderr)
            return 1
        print(f"place-tools: {tool['name']} {tool['version']}: {', '.join(brought)}")
    return 0


if __name__ == "__main__":
    if sys.argv[1] == "--kept":
        lost = kept(sys.argv[2], sys.argv[3])
        print(f"place-tools: not as deno.lock records it: {lost}" if lost else "deno.lock: kept")
        sys.exit(1 if lost else 0)
    sys.exit(main(sys.argv[1], sys.argv[2]))
