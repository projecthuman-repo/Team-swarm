#!/usr/bin/env python3
"""Build a target image for one repository (code-quality round Q8) —
`make target-image TARGET=<checkout> [TARGET_IMAGE=<tag>] [AGENT_IMAGE=<tag>]`.

Reads the checkout's checks profile (`.swarm/checks.toml`) for `[toolchain]`
— Node and Python, dependency groups and extras of a uv.lock (uv_groups,
uv_extras), Debian packages (apt), the tools of deploy/tools.lock, further tools
and a Containerfile (agent/toolchain.py); anything else stops here with
a message naming it — and every lockfile it tracks (package-lock.json,
npm-shrinkwrap.json, pnpm-lock.yaml, yarn.lock, uv.lock, requirements.txt; and
bun.lock, deno.lock, poetry.lock when the profile names bun, deno or poetry).
Writes the build context — `deploy/target/deps/<sha256 of the lockfile>/`
with the lockfile, its manifest and its kind, `deploy/target/tools/` with the
tools' files and checksums — and runs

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
import contextlib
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

from agent import checks_profile  # noqa: E402
from agent import toolchain as tools  # noqa: E402
from agent.checks_profile import PATH as PROFILE  # noqa: E402
from agent.checks_profile import TOOLCHAIN_LISTS  # noqa: E402
from agent.sandbox import LOCKFILES  # noqa: E402

SUPPORTED = {"node", "python"}
DEPS = os.path.join("deploy", "target", "deps")  # where Containerfile.target copies from
PYTHON = "3.12"  # the agent image's Python (python:3.12-slim)
MANIFEST = {"npm": "package.json", "pnpm": "package.json", "yarn": "package.json",
            "uv": "pyproject.toml", "pip": None}  # fmt: skip
TOOLS = os.path.join("deploy", "target", "tools")  # what the build fetches, with its checksums


class TargetError(SystemExit):
    pass


def toolchain(target: str) -> dict[str, str | list[str]]:
    try:
        with open(os.path.join(target, PROFILE), "rb") as f:
            chain = tomllib.load(f).get("toolchain", {})
    except FileNotFoundError:
        raise TargetError(f"target-image: {target} has no {PROFILE} (make profile-init)") from None
    ours = {
        "tools",
        "containerfile",
        "python_skip",
        "node_writes",
        "ignore",
        *tools.recorded(),
    }  # agent/toolchain.py
    unknown = sorted(set(chain) - SUPPORTED - set(TOOLCHAIN_LISTS) - ours)
    if unknown:
        those = [n for n in unknown if n in ("pnpm", "yarn")]  # lane D
        raise TargetError(
            f"target-image: toolchain {', '.join(unknown)} is not supported in this round "
            f"(only {', '.join(sorted(SUPPORTED | set(tools.recorded())))}, or a table "
            "[[toolchain.tools]]); nothing built"
            + (f". `node` alone brings {' and '.join(those)}, in the version `packageManager` of "
               "package.json names" if those else "")
        )  # fmt: skip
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
    try:
        tools.parse(chain)
        plan = tools.resolve(chain)
    except tools.ToolchainError as err:
        raise TargetError(f"target-image: {err}; nothing built") from None
    if any(t.get("from") == "npm" for t in plan) and "node" not in chain:
        raise TargetError("target-image: wrangler needs [toolchain] node; nothing built")
    return chain


def named_kind(chain: dict, path: str) -> str | None:
    """The kind of a lockfile whose tool the profile names (bun, deno, poetry)."""
    kind = tools.LOCKFILES.get(os.path.basename(path))
    return kind if kind in chain else None


def ignored(chain: dict, path: str) -> bool:
    """The profile says that this lockfile is not the project's (`ignore`)."""
    return checks_profile.matches(path, chain.get("ignore", []))


def write_writes(chain: dict, home: str) -> None:
    """The folders of its node_modules a tool writes to, read by the build."""
    if chain.get("node_writes"):
        with open(os.path.join(home, "writes"), "w") as f:
            f.writelines(n + "\n" for n in chain["node_writes"])


def write_yarn(target: str, path: str, home: str) -> None:
    """What the build needs for a yarn.lock of Yarn 3 or later: its version, its settings and
    the patches it names. A lockfile of Yarn 1 gets nothing more than before."""
    folder = os.path.join(target, os.path.dirname(path))
    said = []
    for name in ("yarn.lock", "package.json", ".yarnrc.yml"):
        said.append("")
        there = os.path.join(folder, name)
        with contextlib.suppress(OSError), open(there, encoding="utf-8", errors="replace") as f:
            said[-1] = f.read()
    try:
        later = tools.yarn_later(*said)
    except tools.ToolchainError as err:
        raise TargetError(f"target-image: {path}: {err}; nothing built") from None
    if later is None:
        return
    version, settings, patches = later
    for name, text in (("yarn", version), (".yarnrc.yml", settings)):
        with open(os.path.join(home, name), "w") as f:
            f.write(text)
    for name in patches:
        there = os.path.join(folder, name)
        if os.path.realpath(there) != os.path.join(os.path.realpath(folder), name):
            raise TargetError(f"target-image: {path}: {name} is a link; nothing built")
        if not os.path.isfile(there):
            raise TargetError(f"target-image: {path}: {name} is not there; nothing built")
        os.makedirs(os.path.join(home, ".yarn", "patches"), exist_ok=True)
        shutil.copyfile(there, os.path.join(home, name))
    # Yarn resolves what the lockfile lacks before it refuses it, and an `exec:` package's
    # script runs in that step: Yarn's process can start no other
    shutil.copyfile(os.path.join(ROOT, "deploy", "target", "no_child.cjs"),
                    os.path.join(home, "no_child.cjs"))  # fmt: skip


def write_tools(chain: dict, target: str, context: str) -> list[tuple[str, str, str]]:
    """The build's plan for the tools, and the caches of the kinds they bring."""
    plan = tools.resolve(chain)
    if not plan:
        return []
    out = os.path.join(context, TOOLS)
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "deploy", "target", "place_tools.py"),
                    os.path.join(out, "place_tools.py"))  # fmt: skip
    tools.write_plan(plan, os.path.join(out, "tools.json"))
    for tool in plan:
        locked = os.path.join(ROOT, "deploy", "tools", tool["name"])
        if tool.get("from") == "pypi":
            os.makedirs(os.path.join(out, "pypi"), exist_ok=True)
            shutil.copyfile(os.path.join(locked, "requirements.txt"),
                            os.path.join(out, "pypi", tool["name"] + ".txt"))  # fmt: skip
        elif tool.get("from") == "npm":
            home = os.path.join(out, "npm", tool["name"])
            os.makedirs(home, exist_ok=True)
            for name in ("package.json", "package-lock.json"):
                shutil.copyfile(os.path.join(locked, name), os.path.join(home, name))
            os.makedirs(os.path.join(home, "bin"), exist_ok=True)
            for command, member in tool["bin"].items():
                program = f"node /opt/swarm-tools/{tool['name']}/node_modules/{member}"
                with open(os.path.join(home, "bin", command), "w") as f:
                    f.write(tools.launcher(program, tool.get("env", {})))
    caches = []
    listing = subprocess.run(["git", "ls-files"], cwd=target, capture_output=True, text=True,
                             check=True).stdout  # fmt: skip
    for path in listing.splitlines():
        kind = named_kind(chain, path)
        if kind is None or "node_modules/" in path or ignored(chain, path):
            continue
        if kind == "poetry" and chain.get("python_skip"):
            raise TargetError("target-image: python_skip works with uv.lock and requirements.txt")
        digest = key(target, path)
        home = os.path.join(context, DEPS, digest)
        os.makedirs(home, exist_ok=True)
        shutil.copyfile(os.path.join(target, path), os.path.join(home, os.path.basename(path)))
        beside = [m for m in (*tools.MANIFESTS[kind], "package.json") if os.path.exists(
            os.path.join(target, os.path.dirname(path), m))]  # fmt: skip
        if not set(beside) & set(tools.MANIFESTS[kind]):
            raise TargetError(f"target-image: {path} has no {' or '.join(tools.MANIFESTS[kind])} "
                              "beside it")  # fmt: skip
        for manifest in beside:
            shutil.copyfile(os.path.join(target, os.path.dirname(path), manifest),
                            os.path.join(home, manifest))  # fmt: skip
        if kind == "deno":
            try:
                with open(os.path.join(target, path)) as f:
                    stand_in = tools.deno_stand_in(f.read())
            except (tools.ToolchainError, ValueError) as err:
                raise TargetError(f"target-image: {path}: {err}; nothing built") from None
            os.makedirs(os.path.join(home, "stand-in"), exist_ok=True)
            for name, text in zip(("deno.json", "deno.lock", "remote.ts"), stand_in, strict=True):
                if text:
                    with open(os.path.join(home, "stand-in", name), "w") as f:
                        f.write(text)
        elif kind == "bun":
            with open(os.path.join(home, "package.json")) as f:
                if re.search(r'"workspaces"\s*:', f.read()):  # their links lead into a checkout
                    raise TargetError(
                        f"target-image: {path} has workspaces, whose packages a cache cannot "
                        f"hold: {tools.OWN}; nothing built"
                    )
        if kind in ("bun", "deno"):
            write_writes(chain, home)
        with open(os.path.join(home, "kind"), "w") as f:
            f.write(kind + "\n")
        caches.append((path, kind, digest))
    if caches:  # the gate looks for these kinds only in an image that says it has them
        with open(os.path.join(context, DEPS, "kinds"), "w") as f:
            f.write(" ".join(sorted({kind for _, kind, _ in caches})) + "\n")
    return caches


def base_tag(tag: str) -> str:
    """The image of the repository's own Containerfile, which the target image stands on."""
    name, _, version = tag.rpartition(":")
    return f"{name}-base:{version}" if name and "/" not in version else f"{tag}-base"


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
    locks = [p for p in tracked_lockfiles(target) if not ignored(chain, p)]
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
            words += [f"--no-install-package={n}" for n in chain.get("python_skip", [])]  # lane D
            with open(os.path.join(out, "sync-args"), "w") as f:
                f.writelines(w + "\n" for w in words)
        if kind in ("npm", "pnpm", "yarn"):  # lane D
            write_writes(chain, out)
        if kind == "yarn":  # lane D
            write_yarn(target, path, out)
        if kind == "pip" and chain.get("python_skip"):  # lane D: read by `uv pip install`
            with open(os.path.join(out, "excludes.txt"), "w") as f:
                f.writelines(n + "\n" for n in chain["python_skip"])
        caches.append((path, kind, digest))
    os.makedirs(os.path.join(context, DEPS), exist_ok=True)
    caches += write_tools(chain, target, context)
    if "containerfile" in chain:  # read by scripts/target_build.sh
        with open(os.path.join(context, "containerfile"), "w") as f:
            f.write(chain["containerfile"] + "\n")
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
              ["--build-arg", "APT_PACKAGES=" + " ".join(chain["apt"])]),
            *([] if not tools.resolve(chain) else
              ["--build-arg", "TARGET_BASE=with-tools"])]  # fmt: skip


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
    agent_image = base_tag(tag) if "containerfile" in chain else args.agent_image
    cmd = build_command(runtime, context, chain, tag, agent_image)
    print("target-image: " + " ".join(cmd))
    if args.args_file:
        with open(args.args_file, "w") as f:
            f.writelines(a + "\n" for a in build_args(chain, agent_image))
    if args.context_only:
        return 0
    try:
        if "containerfile" in chain:
            subprocess.run([os.path.join(ROOT, "scripts", "target_base.sh"), target,
                            chain["containerfile"], args.agent_image, agent_image],
                           env={**os.environ, "RUNTIME": runtime}, check=True)  # fmt: skip
        subprocess.run(cmd, check=True)
    finally:
        shutil.rmtree(context, ignore_errors=True)
    print(f"target-image: built {tag} — set AGENT_IMAGE={tag} for the agents")
    return 0


if __name__ == "__main__":
    sys.exit(main())
