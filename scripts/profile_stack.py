"""What `make profile-init` proposes beside its first four detectors (PHC-fit round, lane D,
D1 to D3; docs/STACKS.md). scripts/profile_init.py calls `extend` on its proposal and
`lines` for the text; a repository with none of this gets the proposal it got before.

Each detector looks at files alone and names what it saw. What a repository has that
cannot be checked in a sealed image (GPU libraries, native mobile builds) is a note, a
comment at the head of the profile: nothing is left out in silence.
"""

from __future__ import annotations

import configparser
import contextlib
import fnmatch
import json
import os
import re
import shlex
import tomllib
from collections.abc import Callable, Iterable

from agent import canon, checks_profile, manifests, services, toolchain
from scripts import profile_gpu

SKIPPED = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next",
           "vendor", "fixtures", "testdata"}  # fmt: skip
ENV_FILES = (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.test")
JS_FILES = ["**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx", "**/*.mjs", "**/*.cjs"]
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


def runners(tree: Tree, out: dict) -> None:
    """What `make profile-init` knew before is Vitest, Jest by its own name, and ESLint."""
    names_, was = tree.npm, ["node", "--test"]
    said = str(table(tree.json("package.json"), "scripts").get("test", ""))
    if re.search(r"\bnode\b[^&|;]*\s--test\b", said):
        names_ = names_ - {"jest-expo", "mocha"}  # its own tests are Node's: another suite's runner
    instead = (
        ["node", "node_modules/jest/bin/jest.js"] if "jest-expo" in names_ else
        ["node", "node_modules/mocha/bin/mocha.js"] if "mocha" in names_ else was
    )  # fmt: skip
    for one in (*out["full"], out["tests"]):
        if one.get("run") == was:
            one["run"] = instead
    if "oxlint" in names_:
        check(out, "fast", ["node", "node_modules/oxlint/bin/oxlint",
                            "--no-error-on-unmatched-pattern"], files=JS_FILES)  # fmt: skip


_BRACES = re.compile(  # a brace in a string or a comment is none
    r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/|[{}]""", re.S
)


def _without(text: str, keys: str) -> str:
    """`text` without the blocks of `keys`, however deep they are."""
    while m := re.search(rf"\b({keys})\b[\"']?\s*:\s*\{{", text):
        depth, end = 1, len(text)
        for one in _BRACES.finditer(text, m.end()):
            depth += {"{": 1, "}": -1}.get(one[0], 0)
            if not depth:
                end = one.end()
                break
        text = text[: m.start()] + text[end:]
    return text


def _patterns(text: str) -> list[str]:
    """The test files a runner's settings name, as globs; what is no plain glob is left out."""
    found = []
    # settings with an `include` of another kind: the files to measure, to check, to bundle
    text = _without(text, "coverage|typecheck|benchmark|optimizeDeps|deps")
    for listed in re.findall(r"\b(?:include|testMatch)\b[\"']?\s*:\s*\[([^\]]*)\]", text):
        for glob in re.findall(r"[\"'`]([^\"'`]+)[\"'`]", listed):
            m = re.search(r"\{([^{}]*)\}", glob)
            ends = m.group(1).split(",") if m else [""]
            found += [glob.replace(m.group(0), e) if m else glob for e in ends]
    for said in re.findall(r"\btestRegex\b[\"']?\s*:\s*[\"']([^\"']+)\$[\"']", text):
        found.append("**/*" + said.removeprefix(".*").replace("\\", ""))
    return [g.removeprefix("./") for g in found if re.fullmatch(r"[\w./*-]+", g)]


# a script that runs all of a suite has only these words; one more may leave a part of it out
WHOLE = re.compile(
    r"(\s+(run|--run|(--config|-c)(=|\s+)\S+|--runInBand|-i|--passWithNoTests|--forceExit|--verbose"
    r"|--silent(=\S+)?|--detectOpenHandles|--no-file-parallelism|--no-cache|--no-coverage|--ci"
    r"|--no-isolate|--logHeapUsage|--bail(=\d+)?|--(watch|watchAll|coverage)=false"
    r"|--poolOptions\.[\w.]+(=\S+)?|--root(Dir)?(=|\s+)\."
    r"|--(reporters?|pool|environment|testTimeout|hookTimeout|maxWorkers|retry|mode)"
    r"(=|\s+)[\w./@%-]+))+"
)
A_TEST = re.compile(  # the name of a script that tests, and does not only prepare for it
    r"(test|e2e)s?([\W_](?!install$)|$)"
    r"|(?!.*\b(build|start|serve|dev|up|down|install|setup|reset|migrate|seed|docker|open|report|lint)\b)"
    r".*[\W_](test|e2e)s?$"
)
ANOTHER_WAY = re.compile(r"\s(--(watch|ui|inspect|coverage|update)|-[uw]\b)", re.IGNORECASE)


def suites(tree: Tree, out: dict) -> None:
    """Further suites, each a script with settings of its own: `test:e2e` of a new Nest project
    is `vitest run --config ./vitest.config.e2e.ts` (`jest --config ./test/jest-e2e.json` before
    its version 12). The runner by itself leaves their files out, and is green."""
    runs = {"vitest": ["node", "node_modules/vitest/vitest.mjs", "run"],
            "jest": ["node", "node_modules/jest/bin/jest.js"]}  # fmt: skip
    seen = {p for p in tree.paths if re.fullmatch(r"(vite|vitest|jest)\.config\.\w+", p)}
    usual = [g for p in sorted(seen) for g in _patterns(tree.read(p))]
    usual += _patterns(json.dumps(tree.json("package.json").get("jest") or {}))
    usual = usual or ["**/*.test.*", "**/*.spec.*", "**/__tests__/**"]
    scripts = {n: str(s) for n, s in (tree.json("package.json").get("scripts") or {}).items()}
    by_file: dict[str, list[str]] = {}
    for name, said in scripts.items():
        m = re.search(r"\b(vitest|jest)\b.*\s(?:--config|-c)(?:=|\s+)(\S+)", said)
        file = os.path.normpath(m.group(2)) if m else ""
        if name != "test" and A_TEST.match(name) and file in tree.paths and file not in seen:
            by_file.setdefault(file, []).append(name)
    for file, those in by_file.items():
        # one that watches, measures, writes the snapshots anew or takes some of the tests
        # (`-t smoke`, `--shard=1/2`) does not stand for the suite
        plain = [n for n in those if re.fullmatch(r"[\w./,:=@* -]+", scripts[n])
                 and {"run": runs.get(scripts[n].split()[0])} in out["full"]
                 and WHOLE.fullmatch(" " + " ".join(scripts[n].split()[1:]))]  # fmt: skip
        name = (plain or those)[0]
        runner, *words = scripts[name].split()
        if plain:
            check(out, "full", [*runs[runner], *(w for w in words if w not in ("run", "--run"))])
            for glob in _patterns(tree.read(file)):  # its tests are not `[tests] run`'s
                mine = [p for p in tree.paths if checks_profile.matches(p, [glob])]
                if mine and not any(checks_profile.matches(p, usual) for p in mine):
                    out["tests"]["also"] = sorted({*out["tests"].get("also", []), glob})
        else:
            out["notes"].append(f"Tests that none of these commands runs: `{name}` in package.json."
                                " Add its command by hand.")  # fmt: skip


def vite(tree: Tree, out: dict) -> None:
    if tree.npm & {"vite", "vitest"}:
        # it bundles its settings into .vite-temp, and keeps what it learnt in .vite;
        # TypeScript's notes go to .tmp where Vite's templates have them. Vitest's cache of
        # translated modules stays read only: its key does not know tsconfig.json
        out["toolchain"]["node_writes"] = [".tmp", ".vite", ".vite-temp"]
    if "vite" in tree.npm and tree.has("index.html"):  # an application: it has to build
        there = "/tmp/vite-build"  # nosec B108 - in the gate's own container
        check(out, "full", ["node", "node_modules/vite/bin/vite.js", "build",
                            "--outDir", there, "--emptyOutDir"])  # fmt: skip


def projects(tree: Tree, out: dict) -> None:
    """A tsconfig.json that only refers to others, as Vite's templates have it: `tsc --noEmit`
    checks nothing there and is green. `tsc -b` alone reads references, but writes its notes
    where they say, for those templates into node_modules: each project by itself, unless one
    builds on another."""
    plain = ["node", "node_modules/typescript/bin/tsc", "--noEmit"]
    config = tree.json("tsconfig.json")
    paths = [os.path.normpath(r["path"]) for r in config.get("references") or []]
    if not paths or config.get("files") != [] or config.get("include"):
        return
    those = [tree.json(p if p.endswith(".json") else f"{p}/tsconfig.json") for p in paths]
    each = [[*plain, "-p", p] for p in paths]
    if any(one.get("references") for one in those):
        each = [[*plain[:2], "-b"]]
        if "tsbuildinfo" not in tree.read(".gitignore"):
            out["notes"].append("`tsc -b` writes *.tsbuildinfo files: name them in .gitignore, or "
                                "a change brings them along.")  # fmt: skip
    if {"run": plain} in out["types"]:
        out["types"].remove({"run": plain})
        out["types"] += [{"run": run} for run in each]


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


def uninstalled(tree: Tree, out: dict) -> None:
    """Where uv or Poetry installs the project itself beside its packages, its tests import it.
    A target image holds the packages alone: pytest is told the folder, unless its settings do."""
    data = tree.toml("pyproject.toml")
    settings = ("pyproject.toml", "pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini",
                "tox.ini", "setup.cfg")  # fmt: skip
    if (
        "build-system" not in data
        or table(data, "tool", "uv").get("package") is False
        or any(re.search(r"(?m)^\s*pythonpath\s*=", tree.read(p)) for p in settings)
    ):
        return
    code = [p for p in tree.paths if re.fullmatch(r"(src/.+|[^/]+/__init__)\.py", p)]
    folders = {"src" if p.startswith("src/") else "." for p in code
               if p.split("/")[0] not in ("tests", "test")}  # fmt: skip
    if folders:
        where = "src" if "src" in folders else "."
        for one in (*out["full"], out["tests"]):
            if one.get("run", [])[:1] == ["pytest"]:
                one["run"] = [*one["run"], "-o", f"pythonpath={where}"]


def gpu(tree: Tree, out: dict) -> None:
    """What jax and the like bring for a GPU is not installed where that is safe
    (scripts/profile_gpu.py), the tests that need a GPU are not run, and the profile says so."""
    options = _pytest(tree)
    given = options.get("markers", [])
    lines = (
        given.splitlines() if isinstance(given, str) else given if isinstance(given, list) else []
    )
    marked = sorted({re.split(r"[:(]", str(m))[0].strip() for m in lines} & {"gpu", "cuda"})
    skipped, kept = set[str](), set[str]()
    locks = tree.like("uv.lock", "requirements.txt", "poetry.lock")
    for path in locks:
        if path.endswith("requirements.txt"):  # it does not say what its packages bring
            text = tree.read(path)
            names = {manifests.requirement(x) or "": x for x in text.splitlines()}
            kept |= profile_gpu.found(names, plain="/whl/cpu" not in text)
        elif path.endswith("uv.lock"):
            some, others = profile_gpu.spare(tree.toml(path))
            skipped, kept = skipped | some, kept | others
    # one python_skip serves every lockfile, and Poetry reads none
    if len(locks) > 1 or skipped and profile_gpu.named(tree.root):
        skipped, kept = set(), kept | skipped
    if kept:
        first = tree.pypi | set(profile_gpu.TORCH)
        named = ", ".join(sorted(kept, key=lambda n: (n not in first, n)))
        out["notes"].append(f"For a GPU, in a lockfile and not left out: {named}. "
                            + ("" if "poetry" in out["toolchain"] else
                               "Where the checks are green without one, `python_skip` leaves it "
                               "out, which can save some GB. ")
                            + "What only an extra or a group wants that the image does not "
                              "install is not there anyway.")  # fmt: skip
    if skipped:
        out["toolchain"]["python_skip"] = sorted(skipped)
        out["notes"].append("Not installed and not tested here, for want of a GPU: "
                            + ", ".join(sorted(skipped)) + ".")  # fmt: skip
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


def _pytest(tree: Tree) -> dict:
    """pytest's settings. pytest 9 reads [tool.pytest] itself, those before it only the table
    below it."""
    pytest = table(tree.toml("pyproject.toml"), "tool", "pytest")
    options = {**pytest, **table(pytest, "ini_options")}
    if own_file := tree.has("pytest.toml", ".pytest.toml"):  # pytest 9: it goes first
        options = table(tree.toml(own_file), "pytest")
    for path, section in (("pytest.ini", "pytest"), (".pytest.ini", "pytest"),
                          ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):  # fmt: skip
        own = configparser.RawConfigParser()
        with contextlib.suppress(configparser.Error):
            own.read_string(tree.read(path))
        if own.has_section(section) and not own_file:
            return dict(own[section])
    return options


def expo(tree: Tree, out: dict) -> None:
    if not tree.npm & {"expo", "react-native"}:
        return
    out["notes"].append(
        "Only the JavaScript tests run here. Native iOS and Android builds need Xcode or "
        "the Android SDK and stay outside the swarm's checks."
    )
    # Jest's cache is empty in each run: the first test that renders also compiles React
    # Native, and on a busy machine that alone takes longer than Jest's 5 seconds for a test
    if not any("testTimeout" in tree.read(p) for p in tree.like("package.json", "jest.config.*")):
        for one in (*out["full"], out["tests"]):
            if one.get("run") == ["node", "node_modules/jest/bin/jest.js"]:
                one["run"] = [*one["run"], "--testTimeout=30000"]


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


def also(tree: Tree, out: dict, tests: list[str]) -> None:
    """[tests] also: tests another check runs. One pattern for a folder's files of one kind,
    where all of them are tests; else each by its name."""
    found = []
    for path in tests:
        top, name = tops([path])[0], os.path.basename(path)
        kind = "*.test" + os.path.splitext(name)[1] if ".test." in name else (
            "*" + os.path.splitext(name)[1])  # fmt: skip
        pattern = f"{top}/**/{kind}"
        all_ = [p for p in tree.paths if checks_profile.matches(p, [pattern])]
        found.append(pattern if top != "." and set(all_) <= set(tests) else path)
    out["tests"]["also"] = sorted({*out["tests"].get("also", []), *found})


def semgrep(tree: Tree, out: dict) -> None:
    files = tree.like("*.yml", "*.yaml")
    rules = [p for p in files if re.search(r"(?m)^rules:\s*$", tree.read(p))
             and re.search(r"(?m)^\s+languages:", tree.read(p))]  # fmt: skip
    if not rules:
        return
    tool(out, "semgrep")
    # the rules are read and must be valid, also where they have tests: a rule that cannot be
    # read has none that fail. /media is an empty folder. Where other YAML files lie between
    # them, as in the root, the rules are named one by one
    configs: list[str] = []
    for top in tops(rules):
        there = [p for p in files if top == "." or p.startswith(f"{top}/")]
        only = top != "." and all(p in rules or ".test." in p for p in there)
        configs += [top] if only else [p for p in there if p in rules]
    check(out, "full", ["semgrep", "scan", "--metrics=off",
                        *(w for c in configs for w in ("--config", c)), "/media"])  # fmt: skip
    stems = {os.path.splitext(p)[0].removesuffix(".test") for p in rules}
    tested = {os.path.splitext(p)[0].removesuffix(".test") for p in tree.paths if p not in rules}
    if stems & tested:  # each rule's own examples, `ruleid:` and `ok:`
        for top in tops(rules):
            check(out, "full", ["semgrep", "scan", "--test", top])
        also(tree, out, [p for p in tree.paths if p not in rules
                         and os.path.splitext(p)[0].removesuffix(".test") in stems])  # fmt: skip


def kyverno(tree: Tree, out: dict) -> None:
    tests = tree.like("kyverno-test.yaml", "kyverno-test.yml")
    if tests:
        text = "\n".join(tree.read(p) for p in tree.like("*.yaml", "*.yml"))
        # 1.20 no longer runs the kyverno.io policies
        old = re.search(r"(?m)^apiVersion: kyverno\.io/v\w+\s*$", text)
        tool(out, "kyverno", "1.19" if old else "")
        for top in tops(tests):
            check(out, "full", ["kyverno", "test", top])
        out["tests"]["also"] = sorted({*out["tests"].get("also", []), *(
            "**/.kyverno-test/**" if ".kyverno-test/" in p else f"**/{os.path.basename(p)}"
            for p in tests)})  # fmt: skip


def supabase(tree: Tree, out: dict) -> None:
    # `supabase init` makes a config.jsonc by now, and the CLI reads all of these
    if tree.has(*(f"supabase/config.{kind}" for kind in ("toml", "jsonc", "json"))):
        tool(out, "supabase")  # `supabase migration new`; most of it needs Docker or a network
    if any(p.startswith("supabase/migrations/") and p.endswith(".sql") for p in tree.paths):
        tool(out, "squawk")  # a change's own: those before it have run, and stay as they are
        # the CLI runs a file whole or not at all: no statement has to stand a second run.
        # Settings of the repository's own have the say
        run = (
            ["squawk"] if tree.has(".squawk.toml") else ["squawk", "--exclude=prefer-robust-stmts"]
        )
        check(out, "fast", run, files=["supabase/migrations/*.sql"])


def worker(tree: Tree, out: dict) -> None:
    config = tree.has("wrangler.toml", "wrangler.json", "wrangler.jsonc")
    if not config:
        return
    there = "/tmp/worker-build"  # nosec B108 - in the gate's own container
    dry = ["deploy", "--dry-run", "--outdir", there]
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


PARTS = {  # a connection said in parts, as POSTGRES_SERVER, POSTGRES_PORT, … do: what each is
    "host": ("HOST", "HOSTNAME", "SERVER"),
    "port": ("PORT",),
    "user": ("USER", "USERNAME"),
    "password": ("PASSWORD", "PASS"),
    "database": ("DB", "DATABASE", "DBNAME", "DB_NAME", "NAME"),
}


def in_parts(settings: dict[str, str], known: dict) -> dict[str, str]:
    """The settings that name one part of the service's address each. Whose they are says the
    name before them (POSTGRES_…, REDIS_…) or, for a database, its usual port (DB_PORT=5432)."""
    env, there = {}, {"host", "port", *known.get("values", {})}
    words = {s.upper() for s in known.get("signs", {}).get("schemes", [])}
    for key in settings:
        whose = next(
            (key.removesuffix("_" + w) for w in PARTS["host"] if key.endswith("_" + w)), ""
        )
        if not whose:
            continue
        port = settings.get(f"{whose}_PORT", "")
        if words & set(whose.split("_")) or (
            "database" in there and port == str(known.get("port"))
        ):
            env |= {f"{whose}_{w}": f"{{{part}}}" for part, said in PARTS.items() for w in said
                    if part in there and f"{whose}_{w}" in settings}  # fmt: skip
    return env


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
        env = in_parts(settings, known)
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


LAUNCHERS = {"npx", "bunx", "c8", "nyc", "cross-env", "dotenv", "env", "--"}
AROUND = {"echo", "exit", "true", "rm", "rimraf", "mkdir", "cp", "sleep", "wait-on"}
ELSEWHERE = {"--filter", "-F", "-r", "--recursive", "--workspaces", "--workspace", "-w", "-ws",
             "--prefix", "-C", "--cwd"}  # fmt: skip
ASIDE = {"test", "tests", "fixtures", "examples", "example", "testdata", "templates"}


def _left(said: str, runs: list[list[str]]) -> str:
    """The part of a package.json script that none of `runs` stands for, or ""."""
    known = {os.path.basename(w).split(".")[0] for run in runs for w in run[:2]} - {"node"}
    # the same place, said once more
    same = r"--root(Dir)?(=|\s+)\.|--workspace(=|\s+)(\./)?vitest\.workspace\.\w+"
    said = re.sub(rf"\s({same})(?=\s|$)", "", said)
    for part in re.split(r"&&|\|\||;", said):
        words = part.split()
        if words[:1] == ["dotenv"] and "--" in words:
            words = words[words.index("--") + 1 :]
        while words and ("=" in words[0] or words[0] in LAUNCHERS):
            words.pop(0)
        name = os.path.basename(words[0]) if words else "true"
        if name in ("npm", "pnpm", "yarn", "bun") and words[:2] != ["bun", "test"]:
            if words[1:2] and words[1] in ("exec", "dlx", "x"):
                name = os.path.basename(next((w for w in words[2:] if w != "--"), "true"))
            elif not ELSEWHERE & {w.split("=")[0] for w in words}:
                continue  # another script, which is looked at by itself
        elif {"--root", "--rootDir", "--workspace"} & {w.split("=")[0] for w in words} or (
            name == "cd" and words[1:2] not in ([], ["."], ["./"])
        ):
            return said  # the runner, in another folder
        elif name == "cd":
            continue
        if name == "node":
            inside = [w for w in words[1:] if "node_modules/" in w]
            name = os.path.basename(inside[0]).split(".")[0] if inside else name
            if "--test" in words and any(run[:2] == ["node", "--test"] for run in runs):
                continue
        if name not in known | AROUND or name in ("npm", "pnpm", "yarn"):
            return " ".join(words)
    return ""


def unrun(tree: Tree, out: dict) -> None:
    """Tests somebody wrote a script or a project for, and none of the commands runs: said."""
    runs = [c["run"] for stage in ("fast", "types", "full") for c in out[stage]]
    said = " ".join(out["notes"])
    for name, script in (tree.json("package.json").get("scripts") or {}).items():
        left = _left(str(script), runs) if A_TEST.match(name) else ""
        if left and f"`{name}`" not in said and not ANOTHER_WAY.search(f" {left}"):
            out["notes"].append(f"Not run by any of these commands: `{name}` of package.json "
                                f"({left[:80]}). Add what works without a network.")  # fmt: skip
    below: list[str] = []
    for path in tree.like("package.json", "pyproject.toml", "pytest.ini", "requirements*.txt"):
        folder = os.path.dirname(path)
        if not folder or ASIDE & set(folder.split("/")):
            continue
        if path.endswith(".json"):
            test = str(table(tree.json(path), "scripts").get("test", ""))
            if test and "no test specified" not in test and _left(test, runs):
                below.append(path)
        elif not any(run[0] == "pytest" for run in runs):
            wants = {n for w, n in names(path, tree.read(path)) if w == "pypi"}
            if path.endswith(".txt") and not any(
                re.search(r"(^|/)(test_\w+|\w+_test)\.py$", p)
                for p in tree.paths
                if p.startswith(f"{folder}/")
            ):
                continue
            settings = path.endswith(".toml") and table(tree.toml(path), "tool", "pytest")
            if (path.endswith(".ini") or settings or "pytest" in wants) and not any(
                os.path.dirname(p) == folder for p in below
            ):
                below.append(path)
    if below:
        out["notes"].append("Projects of their own with tests that none of these commands runs: "
                            + ", ".join(below[:5]) + (" and more" if below[5:] else "") + ". Add "
                            'each by hand, as `["sh", "-c", "cd <folder> && …"]`.')  # fmt: skip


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
    python, uv_groups, uninstalled, gpu, runners, suites, bun, vite, projects, deno, expo, worker,
    supabase, protobuf, rego, semgrep, kyverno, beside, used, unrun,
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
