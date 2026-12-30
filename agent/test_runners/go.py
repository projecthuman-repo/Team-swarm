"""`go test`: its own event stream (`-json`, see `go doc test2json`) is the report. An event
names a package and a test, not a file: the file is the one of the package's directory
that declares the function. A repository can have several modules, each with its go.mod."""

from __future__ import annotations

import json
import os
import re

from agent.commands import program, unwrapped

_FUNC = re.compile(r"^func ((?:Test|Example|Fuzz)\w*)\(", re.M)
_MODULE = re.compile(r'^module\s+"?([^\s"]+)', re.M)
_WORDS = {"pass": "passed", "fail": "failed", "skip": "skipped"}


def _without_c(run: list[str]) -> list[str]:
    """`go -C dir test` and `go test -C dir`: go takes this one before every other."""
    return run[2:] if run[:1] == ["-C"] else run[1:] if run[:1] and run[0][:3] == "-C=" else run


def recognised(run: list[str]) -> bool:
    run = unwrapped(run)
    return run[:1] == ["go"] and _without_c(run[1:])[:1] == ["test"]


def command(run: list[str], files: list[str], where: str) -> tuple[list[str], dict[str, str]]:
    """`go test` takes packages: the directories of the files, else all of them."""
    run = [arg for arg in run if arg not in ("-json", "./...")]
    at = run.index("test", [program(arg) for arg in run].index("go")) + 1
    at = len(run) - len(_without_c(run[at:]))
    packages = sorted({os.path.dirname(f) for f in files}) or ["./..."]
    return [*run[:at], "-json", *run[at:], *packages], {}


def _modules(repo: str) -> dict[str, str]:
    """{the name of a module: its directory}"""
    found = {}
    for top, directories, names in os.walk(repo):
        directories[:] = [d for d in directories if d not in (".git", "vendor", "node_modules")]
        if "go.mod" in names:
            with open(os.path.join(top, "go.mod"), errors="replace") as f:
                if declared := _MODULE.search(f.read()):
                    found[declared[1]] = top
    if not found:
        raise ValueError("no go.mod names a module")
    return found


def _directory(package: str, modules: dict[str, str]) -> str:
    """Where a package lies: in the module with the longest name it begins with."""
    module = max((m for m in modules if f"{package}/".startswith(f"{m}/")), key=len, default="")
    return os.path.join(modules[module], package[len(module) + 1 :]) if module else ""


def _declared(directory: str) -> dict[str, str]:
    found: dict[str, str] = {}
    if not os.path.isdir(directory):
        return found
    for name in sorted(os.listdir(directory)):
        if name.endswith("_test.go"):
            with open(os.path.join(directory, name), errors="replace") as f:
                for function in _FUNC.findall(f.read()):
                    found.setdefault(function, os.path.join(directory, name))
    return found


def read(out: str, repo: str) -> dict:
    modules, events = _modules(repo), 0
    functions: dict[str, dict[str, str]] = {}
    said: dict[tuple, str] = {}
    tests, errors = [], []
    for line in out.splitlines():
        try:
            event = json.loads(line)
            action, package = event["Action"], event.get("Package") or event.get("ImportPath")
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # what go itself says: which modules it fetches
        events += 1
        test = event.get("Test", "")
        key = (package, test)
        if action in ("output", "build-output"):
            said[key] = (said.get(key, "") + str(event.get("Output", "")))[-3000:]
            continue
        if action not in _WORDS:
            continue
        directory = _directory(package, modules)
        if not test:
            if action == "fail":
                built = said.get((event.get("FailedBuild"), ""), "")
                errors.append({"file": None, "said": built or said.get(key, "")})
            continue
        if directory not in functions:
            functions[directory] = _declared(directory)
        names = test.split("/")
        tests.append({"file": functions[directory].get(names[0]), "path": names,
                      "outcome": _WORDS[action], "said": said.get(key, "")})  # fmt: skip
    if not events:
        raise ValueError("no event in what go test -json said")
    return {"tests": tests, "errors": errors}
