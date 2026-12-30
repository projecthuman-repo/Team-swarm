"""`make conformance [KIND=] [NAME=]` (lane C, C6): is every registered piece of this swarm
what its kind has to be? docs/EXTENDING.md says how to add one.

A piece is a table in a file of conventions/extensions.d/, one file per lane:

    [[extension]]
    kind = "task-source"
    name = "github"
    entry = "ingest/github_issues.py"       # a file, or <file>#<a part of it>
    check = "tests/test_lane_c_github.py"   # its own check

`check` is a file of tests, `<file>::<test>`, either with words for pytest after it, or a
command: `make <target>`, or a script of this repository. A symbol after one colon, or a
part after `#`, has to be in the file.

What is run for each: first what its kind requires, where a kind has requirements here
(CONTRACTS: tests that take the piece's entry), then its own check. A kind that another
lane registers is run by its own check alone. Read once, before all: that the defaults
which decide what the model writes are the shipped ones, or have their `ADOPT`
(conventions/evaluation.md). A check that runs nothing has not passed, and neither has one
that prints a secret.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTENSIONS = os.path.join(ROOT, "conventions", "extensions.d")
KEYS = ("kind", "name", "entry", "check")
# What a kind requires of any piece: tests that read SWARM_EXTENSIONS and take each entry.
# To require something of a further kind: its tests, and a line here
CONTRACTS = {
    kind: f"tests/test_lane_c_contracts.py::Test{kind.title().replace('-', '')}"
    for kind in ("task-source", "result-place", "swarm-service")
}
# conventions/evaluation.md: these change on an `ADOPT` and on nothing else
SHIPPED = {
    "AGENT_ENGINE": "aider", "AIDER_MODEL": "ollama/maxwell1500/ornith-9b:Q4_K_M",
    "AIDER_EDITOR_MODEL": "", "SWARM_ARCHITECT": "1", "SWARM_MODEL_SETTINGS": "1",
    "SWARM_GUIDANCE_FILES":
        "AGENTS.md,identity.md,user.md,guardrails.md,karpathy-guidelines.md",
    "CONTEXT_PACK": "0", "SPECULATIVE_CANDIDATES": "1", "LESSONS_FROM_OUTCOMES": "0",
    "RUBRIC_ENABLED": "0", "VERIFIER_MODEL": "", "ROUTE_API_FALLBACK": "0",
    "ROUTER_ENABLED": "0", "HEADROOM_ENABLED": "0",
}  # fmt: skip
ADOPTED = os.path.join(ROOT, "eval", "reports", "DECISIONS.md")
SETTINGS = os.path.join(ROOT, "deploy", "agent-settings.toml")
TOKEN = re.compile(r"\b(gh[pousr]_|github_pat_|glpat-|hvs\.|sk-ant-)[A-Za-z0-9_-]{16,}")
SECRET_NAME = re.compile(r"TOKEN|KEY|SECRET|PASS(WORD|WD)?$|CREDENTIAL")
LIMIT_S = int(os.environ.get("CONFORMANCE_TIMEOUT_S") or 1800)


@dataclass
class Piece:
    kind: str
    name: str
    entry: str
    check: str
    file: str
    wrong: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return f"{self.kind}/{self.name}"


def place(words: str) -> tuple[str, str]:
    """`<file>#<part>`, `<file>::<test>` or `<file>:<symbol>` -> the file, and the rest."""
    path, _, part = re.sub(r"^([^#:]+)(::|:|#)", r"\1\0", words, count=1).partition("\0")
    return path, part


def held(words: str) -> str | None:
    """What is wrong with this place, or None."""
    path, part = place(words)
    there = os.path.join(ROOT, path)
    if not os.path.exists(there):
        return f"{path} does not exist"
    if part and (os.path.isdir(there) or part not in open(there, errors="replace").read()):
        return f"{part!r} is not in {path}"
    return None


def pieces(folder: str) -> tuple[list[Piece], list[str]]:
    """Every registered piece, and what is wrong with the files themselves."""
    found, wrong, seen = [], [], {}
    for path in sorted(glob.glob(os.path.join(folder, "*.toml"))):
        file = os.path.basename(path)
        try:
            with open(path, "rb") as f:
                tables = tomllib.load(f).get("extension", [])
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
            wrong.append(f"{file}: {err}")
            continue
        for n, table in enumerate(tables if isinstance(tables, list) else [{}], 1):
            bad = [k for k in KEYS if not isinstance(table.get(k), str) or not table[k].strip()]
            if bad:
                wrong.append(f"{file}: piece {n} has no {', '.join(bad)}")
                continue
            piece = Piece(*(table[k] for k in KEYS), file=file)
            key = (piece.kind, piece.name)
            if key in seen:
                piece.wrong.append(f"{seen[key]} has a piece of this kind and name too")
            seen.setdefault(key, file)
            piece.wrong += filter(None, [held(piece.entry)])
            found.append(piece)
    return found, wrong


def pytest(*words: str) -> list[str]:
    return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *words]


def command(check: str) -> tuple[list[str], bool]:
    """(what to run, whether pytest runs it). ValueError: why it is no check."""
    words = shlex.split(check)
    path, part = place(words[0])
    if path.endswith(".py") and path.startswith("tests/"):
        name = part.partition("[")[0].split("::")[-1]
        if wrong := held(f"{path}#{name}" if name else path):
            raise ValueError(wrong)
        test = "::" in words[0] or f"def {name}(" in open(os.path.join(ROOT, path)).read()
        return pytest(f"{path}::{part}" if part and test else path, *words[1:]), True
    if words[0] == "make" and len(words) > 1 and words[1] != "conformance":
        return words, False
    script = os.path.join(ROOT, path)
    if os.path.isfile(script) and os.access(script, os.X_OK) and words[0] == path:
        return [script, *words[1:]], False
    raise ValueError(f"{check!r} is neither a file of tests, nor `make <target>`, nor a script")


def secrets() -> list[str]:
    """What must not be printed: what deploy/.secrets holds, and this shell's own."""
    found = [v for k, v in os.environ.items() if SECRET_NAME.search(k)]
    for path in glob.glob(os.path.join(ROOT, "deploy", ".secrets", "*")):
        with open(path, errors="replace") as f:
            found += f.read().split()
    return [s for s in found if len(s) >= 8 and s != "dev-root"]


def ran(cmd: list[str], tests: bool, env: dict[str, str]) -> tuple[str, str, ET.Element | None]:
    """(why it did not pass or "", what it printed, pytest's account)."""
    keep = {k: v for k, v in os.environ.items() if k not in ("KIND", "NAME", "MAKEFLAGS")}
    with tempfile.TemporaryDirectory() as tmp:
        account = os.path.join(tmp, "account.xml")
        words = [*cmd, f"--junitxml={account}"] if tests else cmd
        try:
            r = subprocess.run(words, cwd=ROOT, env=keep | env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               errors="replace", timeout=LIMIT_S)  # fmt: skip
        except subprocess.TimeoutExpired as err:
            said = err.stdout or b""
            said = said if isinstance(said, str) else said.decode(errors="replace")
            return f"still running after {LIMIT_S} s", said, None
        except OSError as err:
            return str(err), "", None
        tree = ET.parse(account).getroot() if tests and os.path.exists(account) else None
    why = "" if r.returncode == 0 else f"exit {r.returncode}"
    if tests and not why:
        cases = [] if tree is None else tree.findall(".//testcase")
        skipped = [c for c in cases if c.find("skipped") is not None]
        if len(skipped) == len(cases):
            why = "nothing of it ran"
            if skipped:
                why += f": {skipped[0].find('skipped').get('message', '')}"
    return why, r.stdout, tree


def told(printed: str, hidden: list[str]) -> bool:
    return bool(TOKEN.search(printed)) or any(s in printed for s in hidden)


def contract(kind: str, folder: str, name: str, hidden: list[str]) -> dict[str, list[str]]:
    """The kind's requirements, all its pieces in one run: name -> what it does not keep."""
    env = {"SWARM_EXTENSIONS": folder, "CONFORMANCE_NAME": name, "REQUIRE_POSTGRES": "1"}
    why, printed, tree = ran(pytest(CONTRACTS[kind]), True, env)
    broken: dict[str, list[str]] = {}
    for case in [] if tree is None else tree.findall(".//testcase"):
        test, _, which = (case.get("name") or "").partition("[")
        lines = broken.setdefault(which.rstrip("]"), [])
        for result in ("failure", "error", "skipped"):
            if (bad := case.find(result)) is not None:
                said = (bad.get("message") or bad.text or "").strip().splitlines()
                lines.append(f"{test.removeprefix('test_').replace('_', ' ')}: "
                             f"{(said or ['?'])[0][:300]}")  # fmt: skip
    if told(printed, hidden):
        broken = {n: [*lines, "a secret is in the output"] for n, lines in broken.items()}
    if not broken:
        broken[""] = [f"its requirements did not run: {why or printed[-400:]}"]
    return broken


def defaults() -> list[str]:
    """The shipped defaults that are others now, without an ADOPT for it."""
    with open(SETTINGS, "rb") as f:
        now = {s["name"]: s["default"] for s in tomllib.load(f)["setting"]}
    rows = open(ADOPTED).read().splitlines() if os.path.exists(ADOPTED) else []
    adopted = [row for row in rows if re.search(r"\|\s*\**ADOPT\**\s*\|\s*$", row)]
    return [
        f"{name} is {now.get(name)!r} and was shipped as {was!r}: a default changes on an "
        "ADOPT (conventions/evaluation.md), and eval/reports/DECISIONS.md has none for it"
        for name, was in SHIPPED.items()
        if now.get(name) != was
        and not any(f"{name}={now.get(name)}" in row.replace("`", "") for row in adopted)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="conformance")
    parser.add_argument("--kind", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--folder", default=EXTENSIONS, help="for its tests")
    a = parser.parse_args(argv)
    every, wrong = pieces(a.folder)
    asked = [p for p in every if a.kind in ("", p.kind) and a.name in ("", p.name)]
    for line in wrong:
        print(f"FAIL {line}")
    if not asked:
        kinds = ", ".join(sorted({str(p) for p in every})) or "none"
        print(f"conformance: no such piece; there are: {kinds}")
        return 1
    changed = defaults()
    for line in changed:
        print(f"FAIL defaults: {line}")
    if not changed:
        print(f"ok   defaults: the {len(SHIPPED)} that decide what the model writes are as shipped")
    hidden, failed, checked = secrets(), 0, {}
    kinds = sorted({p.kind for p in asked if not p.wrong} & set(CONTRACTS))
    with ThreadPoolExecutor(max_workers=max(len(CONTRACTS), 1)) as pool:  # each has its own world
        folder = os.path.abspath(a.folder)
        kept = dict(zip(kinds, pool.map(lambda k: contract(k, folder, a.name, hidden), kinds),
                        strict=True))  # fmt: skip
    for piece in asked:
        why, printed = list(piece.wrong), ""
        if piece.kind in kept and not why:
            broken = kept[piece.kind]
            why += broken.get(piece.name, broken.get("", ["its requirements did not run for it"]))
        if not piece.wrong:
            try:
                cmd, tests = command(piece.check)
                key = tuple(cmd)
                if key not in checked:
                    said = ran(cmd, tests, {})
                    checked[key] = said[0], said[1]
                bad, printed = checked[key]
                if bad:
                    why.append(f"its check {piece.check}: {bad}")
                if told(printed, hidden):
                    why.append("a secret is in the output of its check")
                    printed = ""
                elif not bad:
                    printed = ""
            except ValueError as err:
                why.append(f"its check: {err}")
        failed += bool(why)
        rule = "the kind's requirements and " if piece.kind in CONTRACTS else ""
        print(f"FAIL {piece} ({piece.file})" if why else f"ok   {piece}: {rule}its own check")
        for line in why:
            print(f"     {line}")
        for line in printed.rstrip().splitlines()[-15:]:
            print(f"     | {line[:300]}")
    print(f"conformance: {len(asked)} piece(s), "
          f"{'all keep to their kind' if not failed else f'{failed} do not'}")  # fmt: skip
    return 1 if failed or wrong or changed else 0


if __name__ == "__main__":
    sys.exit(main())
