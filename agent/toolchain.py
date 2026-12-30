"""What `[toolchain]` of a checks profile may name, beside node, python, uv_groups,
uv_extras and apt (PHC-fit round, lane D, D1; docs/STACKS.md):

    [toolchain]
    bun = "1"                      # a tool of deploy/tools.lock: the newest recorded
    opa = "1.12"                   #   version that begins so
    python_skip = ["cupy-cuda12x"]  # packages of the lockfile that are not installed: no GPU
    containerfile = ".swarm/Containerfile"   # anything else, built on the agent image;
                                   #   it lies under .swarm/, which is its build context

    [[toolchain.tools]]            # a further tool, by name and version
    name = "squawk"
    version = "2.0.0"
    license = "MIT"
    url = "https://example.org/v{version}/squawk-linux-{arch}"
    arch = { amd64 = "x64", arm64 = "arm64" }   # what {arch} stands for; optional
    sha256 = { amd64 = "…", arm64 = "…" }       # of the file, per architecture
    bin = "squawk"                 # its path in an archive, or { command = "path" }

Everything is fetched while the image is built and compared with the recorded checksum
(deploy/target/place_tools.py); nothing is fetched at task time. A profile that names
none of this gives the image it gave before.

`parse` judges the form (the gate reads every profile with it); `resolve` finds the
files (scripts/target_image.py). The gate's side of a dependency cache of a new kind
is here too: an image that has such caches says so in <SWARM_DEPS_ROOT>/kinds, so a
repository whose profile does not name the tool is handled as before.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
import tempfile
import tomllib
from typing import Any

from agent.manifests import jsonc

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LOCK = os.path.join(ROOT, "deploy", "tools.lock")
ARCHES = ("amd64", "arm64")
# lockfiles whose tool the profile has to name -> the kind of their cache
LOCKFILES = {"bun.lock": "bun", "bun.lockb": "bun", "deno.lock": "deno", "poetry.lock": "poetry"}
MANIFESTS = {"bun": ("package.json",), "deno": ("deno.json", "deno.jsonc"),
             "poetry": ("pyproject.toml",)}  # fmt: skip
# deploy/Containerfile.target leads `node_writes` there; new before every gate (fresh)
SCRATCH = "/tmp/swarm-deps"  # nosec B108 - the container's own tmpfs
# commands the agent itself runs: a further tool may not stand in front of them
RESERVED = re.compile(r"(python|pip|pytest|node|uv|git|sh|bash|env|aider|codex|jq)[\d.]*\Z")
_NAME = r"[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9])?"
_VERSION = r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}"
_TOOL_KEYS = {"name", "version", "license", "url", "arch", "sha256", "bin"}


class ToolchainError(ValueError):
    """`[toolchain]` names something in a form nobody can build."""


def _inside(path: Any) -> bool:
    """A relative path that stays where it is put."""
    return (isinstance(path, str) and bool(re.fullmatch(r"[\w.@+-][\w./@+-]*", path, re.ASCII))
            and ".." not in path.split("/"))  # fmt: skip


def commands(tool: dict) -> dict[str, str]:
    """command -> its path in the archive ("" = the file that was fetched is it)."""
    given = tool.get("bin", "")
    return dict(given) if isinstance(given, dict) else {tool["name"]: given}


def _tool(entry: Any, where: str) -> dict:
    if not isinstance(entry, dict):
        raise ToolchainError(f"{where} must be a table")
    extra = set(entry) - _TOOL_KEYS
    if extra:
        raise ToolchainError(f"{where}: unknown key(s) {', '.join(sorted(extra))}")
    name, version = entry.get("name"), entry.get("version")
    if not (isinstance(name, str) and re.fullmatch(_NAME, name)):
        raise ToolchainError(f"{where}: `name` is lower case letters, digits, '.', '_' and '-'")
    where += f" ({name})"
    if not (isinstance(version, str) and re.fullmatch(_VERSION, version)):
        raise ToolchainError(f'{where}: `version` is one version, such as "2.0.0"')
    if "url" not in entry:  # one of deploy/tools.lock, by name and version
        if set(entry) - {"name", "version"}:
            raise ToolchainError(f"{where}: `url` is missing")
        return entry
    if not re.fullmatch(r"https://[^\s\"'\\]+", str(entry["url"])):
        raise ToolchainError(f"{where}: `url` begins with https://")
    if not (isinstance(entry.get("license"), str) and entry["license"].strip()):
        raise ToolchainError(f"{where}: `license` is missing (its SPDX name)")
    sums, arch = entry.get("sha256"), entry.get("arch", {})
    if (
        not isinstance(sums, dict)
        or not sums
        or set(sums) - set(ARCHES)
        or not all(isinstance(s, str) and re.fullmatch(r"[0-9a-f]{64}", s) for s in sums.values())
    ):
        raise ToolchainError(f"{where}: `sha256` is {{ amd64 = \"…\", arm64 = \"…\" }}, 64 "
                             "hexadecimal digits each (one is enough)")  # fmt: skip
    if (
        not isinstance(arch, dict)
        or set(arch) - set(ARCHES)
        or not all(
            isinstance(a, str) and re.fullmatch(r"[\w.-]+", a, re.ASCII) for a in arch.values()
        )
    ):
        raise ToolchainError(f'{where}: `arch` is {{ amd64 = "…", arm64 = "…" }}')
    given = entry.get("bin", "")
    paths = given if isinstance(given, dict) else {name: given}
    if not paths or not all(
        re.fullmatch(_NAME, c) and (p == "" and len(paths) == 1 or _inside(p))
        for c, p in paths.items()
    ):
        raise ToolchainError(f"{where}: `bin` is the command's path in the archive, or "
                             "{ command = \"path\" }")  # fmt: skip
    taken = sorted(c for c in paths if RESERVED.match(c))
    if taken:
        raise ToolchainError(f"{where}: {', '.join(taken)} is a command the agent itself runs")
    return entry


def parse(chain: dict) -> list[str]:
    """Judge the parts of `[toolchain]` this module knows. -> the paths a change must not
    touch. The next image is built from the Containerfile and what it copies, with a
    network: both lie under .swarm/, which no pull request of the swarm can change in
    Forgejo (scripts/forgejo_admin.py), and here neither."""
    tools = chain.get("tools", [])
    if not isinstance(tools, list):
        raise ToolchainError("tools must be an array of tables ([[toolchain.tools]])")
    seen: set[str] = set()
    for i, entry in enumerate(tools):
        tool = _tool(entry, f"[[toolchain.tools]] #{i + 1}")
        if tool["name"] in seen or tool["name"] in chain:
            raise ToolchainError(f"[toolchain] names {tool['name']} twice")
        seen.add(tool["name"])
    skip = chain.get("python_skip", [])
    if not isinstance(skip, list) or not all(
        isinstance(n, str) and re.fullmatch(_NAME, n) for n in skip
    ):
        raise ToolchainError("python_skip is a list of Python packages, in lower case")
    writes = chain.get("node_writes", [])
    if not isinstance(writes, list) or not all(
        isinstance(n, str) and re.fullmatch(rf"\.{_NAME}", n) and n not in (".bin", ".pnpm")
        for n in writes
    ):
        raise ToolchainError("node_writes is a list of folders of node_modules that a tool "
                             'writes to, such as ".vite-temp"')  # fmt: skip
    ignored = chain.get("ignore", [])
    if not isinstance(ignored, list) or not all(isinstance(p, str) and p for p in ignored):
        raise ToolchainError("ignore is a list of paths whose lockfiles are not this project's")
    if "containerfile" not in chain:
        return []
    path = chain["containerfile"]
    if not _inside(path) or not path.startswith(".swarm/"):
        raise ToolchainError("containerfile is a path under .swarm/, the folder no pull request "
                             "of the swarm can change")  # fmt: skip
    return [".swarm/**"]


# --- which files ------------------------------------------------------------------------


def recorded(lock: str = LOCK) -> dict[str, list[dict]]:
    """deploy/tools.lock: name -> its entries, the newest version first."""
    with open(lock, "rb") as f:
        entries = tomllib.load(f).get("tool", [])
    out: dict[str, list[dict]] = {}
    for entry in entries:
        out.setdefault(entry["name"], []).append(entry)

    def order(entry: dict) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", entry["version"])]

    return {name: sorted(them, key=order, reverse=True) for name, them in out.items()}


def _recorded(name: str, version: str, known: dict[str, list[dict]]) -> dict:
    there = known.get(name, [])
    for entry in there:
        if entry["version"] == version or entry["version"].startswith(version + "."):
            return entry
    has = ", ".join(e["version"] for e in there) or "none"
    raise ToolchainError(f"{name} {version} has no recorded checksum (deploy/tools.lock has "
                         f"{has}): describe it in [[toolchain.tools]]")  # fmt: skip


def _file(url: str, digest: str) -> dict:
    return {"url": url, "sha256": digest}


def resolve(chain: dict, lock: str = LOCK) -> list[dict]:
    """The tools of a parsed `[toolchain]`, each with its files per architecture, as the
    build reads them (tools.json). Whatever cannot be found is a ToolchainError."""
    known = recorded(lock)
    out = []
    wanted = [{"name": k, "version": v} for k, v in chain.items() if k in known]
    for tool in [*wanted, *chain.get("tools", [])]:
        if "url" not in tool:
            out.append(_recorded(tool["name"], tool["version"], known))
            continue
        files = {}
        for arch, digest in tool["sha256"].items():
            url = tool["url"].replace("{version}", tool["version"])
            url = url.replace("{arch}", tool.get("arch", {}).get(arch, arch))
            files[arch] = _file(url, digest)
        out.append({"name": tool["name"], "version": tool["version"], "license": tool["license"],
                    "bin": commands(tool), "files": files})  # fmt: skip
    return out


# --- the gate's side of a cache of a new kind -----------------------------------------------


def kinds(root: str) -> set[str]:
    """The kinds of cache this image has beside those every target image can have."""
    try:
        with open(os.path.join(root, "kinds")) as f:
            return set(f.read().split())
    except OSError:
        return set()


def lockfile_kind(name: str, root: str) -> str | None:
    kind = LOCKFILES.get(name)
    return kind if kind and kind in kinds(root) else None


# what bun reads of a package.json beside the fields every runner knows
BUN_DEPENDENCIES = ("catalog", "catalogs", "patchedDependencies", "trustedDependencies")


# what of a .yarnrc.yml changes what a lockfile means. The rest is about the machine or a
# registry's password, or names files (yarnPath, plugins) that are not in the build
YARN_SETTINGS = ("catalog", "catalogs", "packageExtensions", "supportedArchitectures",
                 "compressionLevel", "nmHoistingLimits")  # fmt: skip


# what a repository can do whose packages cannot be in a cache
OWN = "give a `containerfile` that has them, and name this lockfile in `ignore`"


def yarn_later(lock: str, manifest: str, settings: str) -> tuple[str, str, list[str]] | None:
    """(the Yarn of 3 or later that wrote this yarn.lock, with the checksum the repository
    gives it; what the build needs of its settings; the patches it needs); None for one of
    Yarn 1, which the build installs as it always did."""
    if not re.search(r"(?m)^__metadata:", lock):
        return None
    try:
        package = json.loads(manifest)
        package = package if isinstance(package, dict) else {}
    except ValueError:
        package = {}
    said = str(package.get("packageManager", ""))
    path = re.search(r"(?m)^yarnPath:.*?yarn-(\d[\w.-]*?)\.c?js", settings)
    found = re.fullmatch(r"yarn@(\d+\.\d+\.\d+(-[\w.]+)?(\+sha\d+\.[0-9a-f]+)?)", said) or path
    if not found:
        raise ToolchainError("nothing says which Yarn it is of: package.json needs "
                             '`"packageManager": "yarn@<version>"`')  # fmt: skip
    if int(found[1].split(".")[0]) < 3:
        raise ToolchainError(f"it is of Yarn {found[1]}: 1, or 3 and later")
    if "workspaces" in package:  # their links lead into a checkout
        raise ToolchainError(f"it has workspaces, whose packages a cache cannot hold: {OWN}")
    patches = []
    for one in re.findall(r"(?m)^  resolution: \"?([^\"\n]*?)\"?\r?$", lock):
        # `exec:` and git run what they bring; link:, portal: and file: lead into a checkout
        kind = re.match(r"(@[^@/]+/)?[^@/]+@(npm|patch|workspace):(.*)", one)
        if not kind or (kind[2] == "workspace" and kind[3] != "."):
            raise ToolchainError(f"{one}: only packages of the registry, and patches of them, "
                                 f"can be in a cache: {OWN}")  # fmt: skip
        for name in kind[3].partition("#")[2].split("::")[0].split("&") * (kind[2] == "patch"):
            name = name.removeprefix("optional!")
            if re.fullmatch(r"~?builtin<[\w./-]+>", name):  # ~ is Yarn 3's `optional!`
                continue
            name = re.sub(r"^(~/|\./)", "", name)
            if not re.fullmatch(r"\.yarn/patches/[\w@+-][\w.@+-]*", name):
                raise ToolchainError(f"{one}: a patch has to lie in .yarn/patches")
            patches.append(name)
    settings = re.sub(r"(?m)^[ \t]*#.*\n?", "", settings)
    blocks = re.findall(r"(?m)^([A-Za-z]\w*):(.*(?:\n(?:[ \t-].*)?)*)", settings)
    kept = "".join(f"{k}:{v.rstrip()}\n" for k, v in blocks if k in YARN_SETTINGS)
    return found[1], kept, patches


def deno_stand_in(lock: str) -> tuple[str, str, str]:
    """A project that needs everything a deno.lock records, whatever file of the repository
    asks for it: (its deno.json, its deno.lock, a module that names the remote ones). The
    build installs it, so the cache holds what no manifest names (`import "jsr:…"`)."""
    data = json.loads(lock)
    if not isinstance(data, dict) or str(data.get("version")) not in ("4", "5"):
        raise ToolchainError("a deno.lock of version 4 or 5 is needed: `deno install` writes it")
    wanted = sorted(data.get("specifiers") or {})
    remote = sorted(u for u in data.get("remote") or {} if u.startswith("https://"))
    config = {"imports": {f"swarm-{i}": s for i, s in enumerate(wanted)}, "nodeModulesDir": "none"}
    data["workspace"] = {"dependencies": wanted}
    return (json.dumps(config), json.dumps(data),
            "".join(f"import {json.dumps(u)};\n" for u in remote))  # fmt: skip


def poetry_dependencies(data: dict) -> dict:
    """The dependency fields of a parsed pyproject.toml's [tool.poetry]."""
    table = data.get("tool", {}).get("poetry", {})
    return {k: table[k] for k in ("dependencies", "dev-dependencies", "group", "extras", "source")
            if k in table} if isinstance(table, dict) else {}  # fmt: skip


def deno_dependencies(text: str) -> dict:
    """The dependency fields of a deno.json or deno.jsonc."""
    data = jsonc(text)
    return {k: data[k] for k in ("imports", "scopes", "workspace", "importMap", "links")
            if k in data} if isinstance(data, dict) else {}  # fmt: skip


def deno_workspace(folder: str) -> bool:
    """Does the deno.json or deno.jsonc in this folder name members of a workspace?"""
    for name in ("deno.json", "deno.jsonc"):
        try:
            with open(os.path.join(folder, name), errors="replace") as f:
                if "workspace" in deno_dependencies(f.read()):
                    return True
        except (OSError, ValueError):
            continue
    return False


def fresh(root: str) -> None:
    """The folders the profile's `node_writes` names are links out of the read-only
    `node_modules` of the caches in `root`. What they lead to is empty before every gate and
    every scratch worktree: what a tool kept there, or the code under test put there, was made
    of another state of the repository. One gate runs at a time in a container."""
    if os.path.lexists(SCRATCH):
        old = tempfile.mkdtemp(prefix="swarm-deps-", dir=os.path.dirname(SCRATCH))
        if os.path.isdir(SCRATCH) and not os.path.islink(SCRATCH):
            os.chmod(SCRATCH, 0o700)  # whatever the code under test made of it
        os.rename(SCRATCH, os.path.join(old, "x"))
        for here, folders, _ in os.walk(old):
            for name in folders:
                if not os.path.islink(os.path.join(here, name)):
                    os.chmod(os.path.join(here, name), 0o700)
        shutil.rmtree(old, ignore_errors=True)
    for modules in glob.glob(os.path.join(glob.escape(root), "*", "node_modules")):
        with os.scandir(modules) as entries:
            links = [os.readlink(e.path) for e in entries if e.name[0] == "." and e.is_symlink()]
        for path in links:
            if path.startswith(SCRATCH + "/"):
                os.makedirs(path, mode=0o700, exist_ok=True)


def deno_env(cache: str) -> dict[str, str]:
    """Deno's own cache as the image has it; it is read only, and Deno asks nobody."""
    return {"DENO_DIR": os.path.join(cache, "deno"), "DENO_NO_UPDATE_CHECK": "1"}


def launcher(program: str, env: dict) -> str:
    """A command that sets what the caller left unset and becomes the program."""
    sets = "".join(f'[ "${{{k}+set}}" ] || export {k}={shlex.quote(v)}\n'
                   for k, v in sorted(env.items()))  # fmt: skip
    return f'#!/bin/sh\n{sets}exec {program} "$@"\n'


def write_plan(tools: list[dict], path: str) -> None:
    """tools.json; a tool with settings of its own gets a launcher for each command."""
    tools = [{**t, "launch": {c: launcher(f"/opt/swarm-tools/{t['name']}/{m or t['name']}",
                                          t["env"]) for c, m in t["bin"].items()}}
             if t.get("env") else t for t in tools]  # fmt: skip
    with open(path, "w") as f:
        json.dump(tools, f, indent=1, sort_keys=True)
        f.write("\n")
