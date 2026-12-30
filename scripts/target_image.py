#!/usr/bin/env python3
"""Build a target image for one repository (code-quality round Q8) —
`make target-image TARGET=<checkout> [TARGET_IMAGE=<tag>] [AGENT_IMAGE=<tag>]`.

Reads the checkout's checks profile (`.swarm/checks.toml`) for `[toolchain]`
— Node and Python in this round, dependency groups and extras of a uv.lock
(uv_groups, uv_extras) and Debian packages (apt); anything else stops here with
a message naming it — and every lockfile it tracks (package-lock.json,
npm-shrinkwrap.json, pnpm-lock.yaml, yarn.lock, uv.lock, requirements.txt).
Writes the build context — `deploy/target/deps/<sha256 of the lockfile>/`
with the lockfile, its manifest and its kind — and runs

    <runtime> build -f deploy/Containerfile.target --build-arg AGENT_IMAGE=…
        --build-arg NODE_VERSION=… --build-arg NODE_IMAGE=… --build-arg WITH_NODE=…
        -t <tag> <context>

`--context-only DIR` writes the context and prints the build command
without running it. Set AGENT_IMAGE to the printed tag on the agents (and
FORGEJO_OWNER / FORGEJO_REPO to the repository): the sandbox then uses each
cache whose key matches the lockfile at the task's base commit.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from agent.checks_profile import PATH as PROFILE  # noqa: E402
from agent.checks_profile import TOOLCHAIN_LISTS  # noqa: E402
from agent.sandbox import LOCKFILES  # noqa: E402

SUPPORTED = {"node", "python"}
DEPS = os.path.join("deploy", "target", "deps")  # where Containerfile.target copies from
PYTHON = "3.12"  # the agent image's Python (python:3.12-slim)
MANIFEST = {"npm": "package.json", "pnpm": "package.json", "yarn": "package.json",
            "uv": "pyproject.toml", "pip": None}  # fmt: skip


class TargetError(SystemExit):
    pass


def toolchain(target: str) -> dict[str, str | list[str]]:
    try:
        with open(os.path.join(target, PROFILE), "rb") as f:
            chain = tomllib.load(f).get("toolchain", {})
    except FileNotFoundError:
        raise TargetError(f"target-image: {target} has no {PROFILE} (make profile-init)") from None
    unknown = sorted(set(chain) - SUPPORTED - set(TOOLCHAIN_LISTS))
    if unknown:
        raise TargetError(
            f"target-image: toolchain {', '.join(unknown)} is not supported in this round "
            f"(only {', '.join(sorted(SUPPORTED))}); nothing built"
        )
    node = str(chain.get("node", "22"))
    check = os.environ.get("TARGET_NODE_Q16", "1") != "0"  # 0: passed unchecked, as before Q16
    if check and not re.fullmatch(r"\d{1,3}", node):  # Q16 (C21): node:<major>-slim names it
        raise TargetError(f"target-image: [toolchain] node = {node!r} — give a major version, "
                          "such as \"22\"; nothing built")  # fmt: skip
    python = chain.get("python")
    if python and python not in ("3", PYTHON):
        raise TargetError(f"target-image: python {python} — the agent image has {PYTHON} only")
    for name in TOOLCHAIN_LISTS:  # each becomes words of a command in the build
        words = chain.get(name, [])
        # a last `-` tells apt to remove the package
        one = r"[a-z0-9]([a-z0-9+.-]*[a-z0-9+])?" if name == "apt" else r"[A-Za-z0-9][\w.-]*"
        if not isinstance(words, list) or not all(
            isinstance(w, str) and re.fullmatch(one, w, re.ASCII) for w in words
        ):
            raise TargetError(f"target-image: [toolchain] {name} = {words!r} — give a list of "
                              "names; nothing built")  # fmt: skip
    return chain


def tracked_lockfiles(target: str) -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=target, capture_output=True, text=True,
                         check=True).stdout  # fmt: skip
    return [p for p in out.splitlines()
            if os.path.basename(p) in LOCKFILES and "node_modules/" not in p]  # fmt: skip


def key(target: str, path: str) -> str:
    with open(os.path.join(target, path), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def write_context(target: str, context: str) -> tuple[dict, list[tuple[str, str, str]]]:
    chain = toolchain(target)
    caches = []
    locks = tracked_lockfiles(target)
    uv = [p for p in locks if LOCKFILES[os.path.basename(p)] == "uv"]
    first = min(uv, key=lambda p: (p.count("/"), p), default=None)  # its venv leads on PATH
    for path in locks:
        kind = LOCKFILES[os.path.basename(path)]
        if kind in ("npm", "pnpm", "yarn") and "node" not in chain:
            raise TargetError(f"target-image: {path} needs [toolchain] node in {PROFILE}")
        digest = key(target, path)
        out = os.path.join(context, DEPS, digest)
        os.makedirs(out, exist_ok=True)
        shutil.copyfile(os.path.join(target, path), os.path.join(out, os.path.basename(path)))
        manifest = MANIFEST[kind]
        if manifest:
            src = os.path.join(target, os.path.dirname(path), manifest)
            if not os.path.exists(src):
                raise TargetError(f"target-image: {path} has no {manifest} beside it")
            shutil.copyfile(src, os.path.join(out, manifest))
        with open(os.path.join(out, "kind"), "w") as f:
            f.write(kind + "\n")
        if kind == "uv":  # read by the build's `uv sync`, one word a line
            words = [w for g in chain.get("uv_groups", []) for w in ("--group", g)]
            words += [w for x in chain.get("uv_extras", []) for w in ("--extra", x)]
            words = words if path == first else []  # another project may not have them
            with open(os.path.join(out, "sync-args"), "w") as f:
                f.writelines(w + "\n" for w in words)
        caches.append((path, kind, digest))
    os.makedirs(os.path.join(context, DEPS), exist_ok=True)
    return chain, caches


def fetch_flags() -> list[str]:
    """F3: what a machine behind a proxy hands to a build; nothing by default."""
    script = os.path.join(ROOT, "scripts", "runtime_inputs.sh")
    out = subprocess.run([script, "build"], stdout=subprocess.PIPE, text=True, check=True)
    return out.stdout.splitlines()


def node_image(major: str) -> str:
    """node:<major>-slim as deploy/images.lock fixes it; another major floats, and says so."""
    with open(os.path.join(ROOT, "deploy", "images.lock")) as f:
        for ref, _, digest in (line.strip().partition("\t") for line in f):
            if re.fullmatch(rf"node:{re.escape(major)}\.[\d.]+-slim", ref):
                return f"{ref}@{digest}"
    floating = f"node:{major}-slim"
    print(f"target-image: {floating} is not in deploy/images.lock: whatever that tag is today",
          file=sys.stderr)  # fmt: skip
    return floating


def build_args(chain: dict, agent_image: str) -> list[str]:
    return ["--build-arg", f"AGENT_IMAGE={agent_image}",
            "--build-arg", f"NODE_VERSION={chain.get('node', '22')}",
            "--build-arg", f"NODE_IMAGE={node_image(str(chain.get('node', '22')))}",
            "--build-arg", f"WITH_NODE={1 if 'node' in chain else 0}",
            *([] if not chain.get("apt") else
              ["--build-arg", "APT_PACKAGES=" + " ".join(chain["apt"])])]  # fmt: skip


def build_command(runtime: str, context: str, chain: dict, tag: str, agent_image: str) -> list[str]:
    return [runtime, "build", "-f", os.path.join(ROOT, "deploy", "Containerfile.target"),
            *build_args(chain, agent_image), "-t", tag, context, *fetch_flags()]  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("target", help="a checkout of the target repository")
    p.add_argument("--tag", default=os.environ.get("TARGET_IMAGE") or "")
    p.add_argument("--agent-image", default=os.environ.get("AGENT_BASE_IMAGE") or "swarm-agent:dev")
    p.add_argument("--context-only", metavar="DIR", help="write the context; print, do not build")
    p.add_argument("--args-file", metavar="FILE",
                   help="with --context-only: the build arguments, one a line")  # fmt: skip
    args = p.parse_args(argv)
    target = os.path.abspath(args.target)
    # an image name is lower case, its parts joined by single separators
    name = os.path.basename(target.rstrip("/"))
    if not re.fullmatch(r"[a-z0-9]+((\.|__?|-+)[a-z0-9]+)*", name):
        name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    tag = args.tag or f"swarm-target-{name or 'repo'}:dev"
    context = args.context_only or tempfile.mkdtemp(prefix="swarm-target-")
    chain, caches = write_context(target, context)
    for path, kind, digest in caches:
        print(f"target-image: cache {digest[:12]} for {path} ({kind})")
    runtime = (os.environ.get("RUNTIME") or shutil.which("podman") or shutil.which("docker")
               or "docker")  # fmt: skip
    cmd = build_command(runtime, context, chain, tag, args.agent_image)
    print("target-image: " + " ".join(cmd))
    if args.args_file:
        with open(args.args_file, "w") as f:
            f.writelines(a + "\n" for a in build_args(chain, args.agent_image))
    if args.context_only:
        return 0
    try:
        subprocess.run(cmd, check=True)
    finally:
        shutil.rmtree(context, ignore_errors=True)
    print(f"target-image: built {tag} — set AGENT_IMAGE={tag} for the agents")
    return 0


if __name__ == "__main__":
    sys.exit(main())
