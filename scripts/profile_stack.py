"""What `make profile-init` proposes beside its first four detectors (PHC-fit round, lane D,
D1 to D3; docs/STACKS.md). scripts/profile_init.py calls `extend` on its proposal and
`lines` for the text; a repository with none of this gets the proposal it got before.

Each detector looks at files alone and names what it saw. What a repository has that
cannot be checked in a sealed image (GPU libraries, native mobile builds) is a note, a
comment at the head of the profile: nothing is left out in silence.
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import re
import shlex
import tomllib
from collections.abc import Callable, Iterable

from agent import canon, checks_profile, manifests, services, toolchain

SKIPPED = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next",
           "vendor", "fixtures", "testdata"}  # fmt: skip
# Python packages that need a GPU's own libraries: some GB each, and no GPU is there
GPU = ("cupy*", "nvidia-*", "cuda-*", "cudf*", "cuml*", "cugraph*", "pylibcudf*", "rmm-cu*",
       "dask-cudf*", "jax-cuda*", "jaxlib-cuda*", "tensorrt*", "triton", "flash-attn", "vllm",
       "bitsandbytes", "deepspeed", "onnxruntime-gpu", "faiss-gpu*")  # fmt: skip
TORCH = ("torch", "torchvision", "torchaudio")  # with nvidia-* beside them they are CUDA builds
ENV_FILES = (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.test")
FAST_FILES = {"python": ["**/*.py"], "proto": ["**/*.proto"]}


def names(path: str, text: str) -> set[tuple[str, str]]:
    try:
        return manifests.names_in(path, text) if manifests.speaks(path) else set()
    except manifests.NotRead:
        return set()


class Tree:
    """The repository's files, once."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.paths: list[str] = []
        for here, folders, names in os.walk(root):
            folders[:] = sorted(f for f in folders if f not in SKIPPED)
            rel = os.path.relpath(here, root)
            self.paths += [n if rel == "." else f"{rel}/{n}" for n in sorted(names)]
        self.npm, self.pypi = self._names("npm"), self._names("pypi")

    def read(self, path: str) -> str:
        try:
            with open(os.path.join(self.root, path), encoding="utf-8", errors="replace") as f:
                return f.read(20_000_000)  # a large uv.lock whole
        except OSError:
            return ""

    def has(self, *names: str) -> str:
        return next((n for n in names if n in self.paths), "")

    def like(self, *globs: str) -> list[str]:
        return [p for p in self.paths if any(fnmatch.fnmatch(p, g) or fnmatch.fnmatch(
            os.path.basename(p), g) for g in globs)]  # fmt: skip

    def _names(self, where: str) -> set[str]:
        """What the manifests at the root name."""
        root = [p for p in self.paths if "/" not in p]
        return {n for p in root for w, n in names(p, self.read(p)) if w == where}

    def json(self, path: str) -> dict:
        try:
            data = manifests.jsonc(self.read(path))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def toml(self, path: str) -> dict:
        try:
            return tomllib.loads(self.read(path))
        except tomllib.TOMLDecodeError:
            return {}


def table(data: object, *keys: str) -> dict:
    """data[key][key]…, or {} where one of them is something else."""
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def tops(paths: Iterable[str]) -> list[str]:
    """The folders of the first level that hold these files; "." for the root's own."""
    found = sorted({p.split("/")[0] if "/" in p else "." for p in paths})
    return ["."] if "." in found else found


def tool(out: dict, name: str, version: str = "") -> None:
    """The profile names the tool, in the major version deploy/tools.lock has."""
    newest = toolchain.recorded()[name][0]["version"]
    out["toolchain"].setdefault(name, version or newest.split(".")[0])


def check(out: dict, stage: str, run: list[str], **more: object) -> None:
    if not any(c["run"] == run for c in out[stage]):
        out[stage].append({"run": run, **more})


# --- the detectors ---------------------------------------------------------------------------


def bun(tree: Tree, out: dict) -> None:
    if not tree.has("bun.lock", "bun.lockb"):
        return
    tool(out, "bun")
    said = tree.json("package.json").get("scripts") or {}
    own = "bun test" in str(said.get("test", "")) or tree.npm & {"@types/bun", "bun-types"}
    if own and not tree.npm & {"vitest", "jest"}:  # its own runner, not Node's
        out["full"] = [c for c in out["full"] if c["run"] != ["node", "--test"]]
        check(out, "full", ["bun", "test"])
        out["tests"] = {**out["tests"], "run": ["bun", "test"]}


def vite(tree: Tree, out: dict) -> None:
    if "vite" in tree.npm and tree.has("index.html"):  # an application: it has to build
        check(out, "full", ["node", "node_modules/vite/bin/vite.js", "build",
                            "--outDir", "/tmp/vite-build", "--emptyOutDir"])  # fmt: skip


def deno(tree: Tree, out: dict) -> None:
    config = tree.has("deno.json", "deno.jsonc")
    if not config:
        return
    tool(out, "deno")
    check(
        out,
        "fast",
        ["deno", "lint", "--permit-no-files"],
        files=["**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx"],
    )
    tasks = tree.json(config).get("tasks")
    task = tasks.get("test", "") if isinstance(tasks, dict) else ""
    words = str(task.get("command", "") if isinstance(task, dict) else task).split()
    words = [w for w in words if not w.startswith("--watch")]
    plain = words[:2] == ["deno", "test"] and all(re.fullmatch(r"[\w./,:=@*-]+", w) for w in words)
    run = ["deno", "test", "--cached-only", *(words[2:] if plain else [])]
    check(out, "full", run)
    paths = ["**/*_test.*", "**/*.test.*", "tests/**"]
    out["tests"] = out["tests"] or {"paths": paths, "run": run}


def python(tree: Tree, out: dict) -> None:
    """Poetry's groups, and requirements files without a pyproject.toml."""
    if tree.has("poetry.lock"):
        tool(out, "poetry")
    if not tree.like("requirements*.txt") and not tree.has("pyproject.toml"):
        return
    names = set(tree.pypi)
    groups = table(toolchain.poetry_dependencies(tree.toml("pyproject.toml")), "group")
    for name in groups:
        names |= {manifests.requirement(n) for n in table(table(groups, name), "dependencies")}
    out["toolchain"].setdefault("python", "3.12")
    said = {c["run"][0] for stage in ("fast", "types", "full") for c in out[stage]}
    if "ruff" in names and "ruff" not in said:
        check(out, "fast", ["ruff", "check", "--force-exclude"], files=FAST_FILES["python"])
        check(out, "full", ["ruff", "check", "."])
    if "mypy" in names and "mypy" not in said:
        check(out, "types", ["mypy", "."])
    if "pytest" in names and "pytest" not in said:
        check(out, "full", ["pytest", "-q"], ok=[0, 5])
        out["tests"] = out["tests"] or {
            "paths": ["tests/**", "test/**", "**/test_*.py", "**/*_test.py"],
            "run": ["pytest", "-q"],
        }


def uv_groups(tree: Tree, out: dict) -> None:
    """The groups and extras of a uv.lock that hold what the checks run."""
    data = tree.toml("pyproject.toml")
    if not tree.has("uv.lock") or not data:
        return
    wanted = {c["run"][0] for stage in ("fast", "types", "full") for c in out[stage]}

    def holds(lines: object) -> bool:
        return isinstance(lines, list) and bool(wanted & {manifests.requirement(x) for x in lines})

    groups = data.get("dependency-groups") or {}
    default = (data.get("tool", {}).get("uv") or {}).get("default-groups", ["dev"])
    extra_groups = [g for g, lines in groups.items() if holds(lines) and g not in default]
    if extra_groups and default != "all":
        out["toolchain"]["uv_groups"] = sorted(extra_groups)
    extras = (data.get("project") or {}).get("optional-dependencies") or {}
    if found := sorted(e for e, lines in extras.items() if holds(lines)):
        out["toolchain"]["uv_extras"] = found


def gpu(tree: Tree, out: dict) -> None:
    """GPU libraries are not installed, their tests not run, and the profile says which."""
    locked = tree.has("uv.lock")
    if locked:
        packages = tree.toml(locked).get("package") or []
        names = {p["name"]: str(p.get("version", "")) for p in packages if "name" in p}
    else:
        lines = tree.read("requirements.txt").splitlines()
        names = {manifests.requirement(x): x for x in lines if manifests.requirement(x)}
    if tree.has("poetry.lock"):  # it has no way to leave a package out
        names = {}
    found = {n for n in names if any(fnmatch.fnmatch(n, g) for g in GPU)}
    cuda = any(n.startswith("nvidia-") for n in found) or not locked
    found |= {n for n in TORCH if n in names and cuda and "+cpu" not in names[n]}
    if found:
        out["toolchain"]["python_skip"] = sorted(found)
        own = sorted(found & (tree.pypi | set(TORCH))) or sorted(found)
        out["notes"].append("Not installed and not tested here, for want of a GPU: "
                            + ", ".join(own) + ".")  # fmt: skip
    options = table(tree.toml("pyproject.toml"), "tool", "pytest", "ini_options")
    given = options.get("markers", [])
    lines = (
        given.splitlines() if isinstance(given, str) else given if isinstance(given, list) else []
    )
    marked = sorted({re.split(r"[:(]", str(m))[0].strip() for m in lines} & {"gpu", "cuda"})
    if marked:
        expression = " and ".join(f"not {m}" for m in marked)
        said = options.get("addopts", "")
        with contextlib.suppress(ValueError):  # a second -m takes the place of the first
            words = shlex.split(said) if isinstance(said, str) else [str(x) for x in said]
            if "-m" in words[:-1]:
                expression = f"({words[words.index('-m') + 1]}) and {expression}"
        for one in (*out["full"], out["tests"]):
            if one.get("run", [])[:1] == ["pytest"] and "-m" not in one["run"]:
                one["run"] = [*one["run"], "-m", expression]
        out["notes"].append(f"Tests marked {' or '.join(marked)} are not run: there is no GPU.")


def expo(tree: Tree, out: dict) -> None:
    if tree.npm & {"expo", "react-native"}:
        out["notes"].append(
            "Only the JavaScript tests run here. Native iOS and Android builds need Xcode or "
            "the Android SDK and stay outside the swarm's checks."
        )


def protobuf(tree: Tree, out: dict) -> None:
    files = tree.like("*.proto")
    modules = sorted({os.path.dirname(p) for p in tree.like("buf.yaml", "buf.work.yaml")})
    if modules:
        tool(out, "buf")
        for here in modules if "" not in modules else [""]:  # the root's own has the others
            check(out, "full", ["buf", "lint", *([here] if here else [])])
            check(out, "full", ["buf", "build", *([here] if here else []), "-o", "/dev/null"])
        locks = [tree.read(p) for p in tree.like("buf.lock")]
        if any(re.search(r"(?m)^\s*-?\s*(name|remote):", text) for text in locks):
            out["notes"].append("buf.lock names modules of a registry, which no check can reach: "
                                "copy them into the repository (`buf export`).")  # fmt: skip
    elif files:
        tool(out, "protoc")
        roots = [t for t in tops(files)]
        check(out, "full", ["protoc", *(f"--proto_path={r}" for r in roots),
                            "--descriptor_set_out=/dev/null", *files])  # fmt: skip


def rego(tree: Tree, out: dict) -> None:
    files = tree.like("*.rego")
    if files:
        tool(out, "opa")
        where = tops(files)
        if where == ["."]:  # it takes every JSON and YAML file it finds for data
            data = tree.has("data.json", "data.yaml", "data.yml")
            where = (
                [] if data else ["--ignore", "*.json", "--ignore", "*.yaml", "--ignore", "*.yml"]
            )
            where.append(".")
        check(out, "full", ["opa", "check", "--strict", *where])
        if any(p.endswith("_test.rego") for p in files):
            # with the policies: a new test file alone is appended, and tests nothing by itself
            check(out, "full", ["opa", "test", *where])
            out["tests"] = out["tests"] or {"paths": ["**/*_test.rego"],
                                            "run": ["opa", "test", *where]}  # fmt: skip


def semgrep(tree: Tree, out: dict) -> None:
    rules = [p for p in tree.like("*.yml", "*.yaml") if re.search(r"(?m)^rules:\s*$", tree.read(p))
             and re.search(r"(?m)^\s+languages:", tree.read(p))]  # fmt: skip
    if not rules:
        return
    tool(out, "semgrep")
    stems = {os.path.splitext(p)[0].removesuffix(".test") for p in rules}
    tested = {os.path.splitext(p)[0].removesuffix(".test") for p in tree.paths if p not in rules}
    if stems & tested:  # each rule's own examples, `ruleid:` and `ok:`
        for top in tops(rules):
            check(out, "full", ["semgrep", "scan", "--test", top])
        return
    # the rules are read and must be valid; /media is an empty folder. In the root's own are
    # other YAML files, which are no rules
    where = tops(rules)
    configs = [w for top in (rules if where == ["."] else where) for w in ("--config", top)]
    check(out, "full", ["semgrep", "scan", "--metrics=off", *configs, "/media"])


def kyverno(tree: Tree, out: dict) -> None:
    tests = tree.like("kyverno-test.yaml", "kyverno-test.yml")
    if tests:
        text = "\n".join(tree.read(p) for p in tree.like("*.yaml", "*.yml"))
        # 1.20 no longer runs the kyverno.io policies
        old = re.search(r"(?m)^apiVersion: kyverno\.io/v\w+\s*$", text)
        tool(out, "kyverno", "1.19" if old else "")
        for top in tops(tests):
            check(out, "full", ["kyverno", "test", top])


def supabase(tree: Tree, out: dict) -> None:
    if tree.has("supabase/config.toml"):
        tool(out, "supabase")  # `supabase migration new`; most of it needs Docker or a network
    if any(p.startswith("supabase/migrations/") and p.endswith(".sql") for p in tree.paths):
        tool(out, "squawk")  # a change's own: those before it have run, and stay as they are
        check(out, "fast", ["squawk"], files=["supabase/migrations/*.sql"])


def worker(tree: Tree, out: dict) -> None:
    config = tree.has("wrangler.toml", "wrangler.json", "wrangler.jsonc")
    if not config:
        return
    dry = ["deploy", "--dry-run", "--outdir", "/tmp/worker-build"]
    if "wrangler" in tree.npm:  # the repository's own version, from its lockfile
        check(out, "full", ["env", "WRANGLER_SEND_METRICS=false", "WRANGLER_HIDE_BANNER=true",
                            "node", "node_modules/wrangler/bin/wrangler.js", *dry])  # fmt: skip
    else:
        out["toolchain"].setdefault("node", "22")
        tool(out, "wrangler")
        check(out, "full", ["wrangler", *dry])


# the services speak without TLS: nobody but the run is there to listen
PLAIN = {"rediss": "redis", "valkeys": "valkey"}


def query(address: str) -> str:
    """What follows the `?` of an address, as far as it holds for a service of ours."""
    said = address.split("?", 1)[1] if "?" in address else ""
    kept = [x for x in said.split("&") if x and not re.search(r"[{}$]", x)
            and not re.match(r"(sslmode|ssl|tls|sslrootcert|sslcert|sslkey)=", x)]  # fmt: skip
    if re.search(r"(^|&)sslmode=", said):
        kept.append("sslmode=disable")
    return "?" + "&".join(kept) if kept else ""


def beside(tree: Tree, out: dict) -> None:
    """[services]: by the packages, the settings' example and the compose files. What is a
    sign of which service is deploy/services/services.toml's (`signs`)."""
    settings: dict[str, str] = {}
    for path in tree.like(*ENV_FILES):
        for line in tree.read(path).splitlines():
            m = re.match(
                r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*[\"']?([^\s\"'#]*)", line
            )
            if m:
                settings.setdefault(m.group(1), m.group(2))
    composed = [p for p in tree.like("*compose*.yaml", "*compose*.yml")]
    images = {n for p in composed for w, n in names(p, tree.read(p)) if w == "images"}
    for name, known in services.catalog().items():
        signs, default = known.get("signs", {}), known.get("env", {})
        env = {}
        for key, value in settings.items():
            scheme, there, rest = value.partition("://")
            if there and scheme.split("+")[0] in signs.get("schemes", []):
                path = "/{database}" if "database" in known.get("values", {}) else ""
                who = "{user}:{password}@" if "user" in known.get("values", {}) else ""
                env[key] = (
                    f"{PLAIN.get(scheme, scheme)}://{who}{{host}}:{{port}}{path}{query(rest)}"
                )
        seen = (
            tree.npm & set(signs.get("npm", []))
            or tree.pypi & set(signs.get("pypi", []))
            or {i for i in images if any(fnmatch.fnmatch(i, g) for g in signs.get("images", []))}
            or set(settings) & set(signs.get("settings", []))
            or env
        )
        if seen:
            env = {**default, **env}
            out["services"][name] = {} if env == default else {"env": env}


def used(tree: Tree, out: dict) -> None:
    """[canon]: what the repository already stands on is not what a change brings in."""
    try:
        entries, _ = canon.load()
    except canon.CanonError:
        return
    said = {n for p in tree.paths for n in names(p, tree.read(p))}
    there = sorted({thing for e in entries for thing, avoid in e.avoid.items()
                    if any(canon.hits(n, avoid.get(where, [])) for where, n in said)
                    or any(checks_profile.matches(p, avoid.get("files", []))
                           for p in tree.paths)})  # fmt: skip
    if there:
        out["canon"] = {"allow": there}


DETECTORS: tuple[Callable[[Tree, dict], None], ...] = (
    python, uv_groups, gpu, bun, vite, deno, expo, worker, supabase, protobuf, rego, semgrep,
    kyverno, beside, used,
)  # fmt: skip


def extend(root: str, out: dict) -> None:
    out.update({"notes": [], "services": {}, "canon": {}})
    tree = Tree(root)
    for detect in DETECTORS:
        try:
            detect(tree, out)
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            # a manifest in a form nobody expects costs its own proposal, not all of them
            out["notes"].append(f"Nothing proposed by {detect.__name__}: {type(err).__name__} in "
                                "what a manifest says.")  # fmt: skip


def lines(out: dict) -> tuple[list[str], list[str]]:
    """The text beside the first detectors': (at the head, at the end)"""
    head = [f"# {note}" for note in out.get("notes", [])]
    tail: list[str] = []
    if out.get("canon"):
        allow = json.dumps(out["canon"]["allow"], ensure_ascii=False)
        tail += ["# It already uses these, against conventions/canon.toml: a change may add more.",
                 "[canon]", f"allow = {allow}", ""]  # fmt: skip
    if out.get("services"):
        tail += ["# Beside the tests, new for each run (docs/STACKS.md).", "[services]"]
        tail += [f"{name} = {{}}" for name, said in out["services"].items() if not said]
        tail.append("")
        for name, said in out["services"].items():
            if said:
                tail.append(f"[services.{name}.env]")
                tail += [
                    f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in said["env"].items()
                ] + [""]
    return [*head, ""] if head else [], tail
