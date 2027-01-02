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
that prints a secret; what it skipped is said.
"""

from __future__ import annotations

import argparse
import contextlib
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
# What a kind requires of any piece: tests that read SWARM_EXTENSIONS and take each entry;
# CONFORMANCE_NAME, when it is set, is the one that they are run for.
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
    "ROUTER_ENABLED": "0", "HEADROOM_ENABLED": "0", "PROTECT_TESTS": "1",
    "REPRO_ENFORCE": "1", "REPAIR_NOOP_FALLBACK": "1",
}  # fmt: skip
ADOPTED = os.path.join(ROOT, "eval", "reports", "DECISIONS.md")
SETTINGS = os.path.join(ROOT, "deploy", "agent-settings.toml")
TOKEN = re.compile(r"\b(gh[pousr]_|github_pat_|glpat-|hvs\.|sk-ant-)[A-Za-z0-9_-]{16,}")
SECRET_NAME = re.compile(  # MAX_TOKENS is a number, PATH no PAT, AUTHOR no AUTH
    r"TOKEN(?!S(_|$)|IZER)|KEY|SECRET|PASS(WORD|WD)?(_|$)|CREDENTIAL|(^|_)(PAT|PW|AUTH)(_|$)", re.I
)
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
                every = tomllib.load(f)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
            wrong.append(f"{file}: {err}")
            continue
        tables = every.pop("extension", [])
        if every or not tables:  # [[extensions]] would register nothing, and nobody would know
            wrong.append(f"{file}: " + (f"{', '.join(every)}: a piece is an [[extension]]"
                                        if every else "no [[extension]] in it"))  # fmt: skip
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


def targets() -> set[str]:
    """What this repository's Makefile and mk/*.mk define."""
    found: set[str] = set()
    for path in (os.path.join(ROOT, "Makefile"), *glob.glob(os.path.join(ROOT, "mk", "*.mk"))):
        with open(path) as f:
            for line in re.findall(r"^([\w.-]+(?:[ \t]+[\w.-]+)*)[ \t]*::?(?!=)", f.read(), re.M):
                found |= set(line.split())
    return {name for name in found if not name.startswith(".")}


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
    # targets and settings: with `-n`, `-t` or `-q`, wherever it stands, make runs nothing
    rest = words[1:]
    if words[0] == "make" and rest and all(re.match(r"(?!conformance$)\w", w) for w in rest):
        wanted = [w for w in rest if "=" not in w]
        if not wanted or (not_there := [w for w in wanted if w not in targets()]):
            # `make tests` finds the folder of that name, and has nothing to do
            raise ValueError(f"{check!r}: " + (f"no target {', '.join(not_there)}" if wanted
                                               else "it names no target"))  # fmt: skip
        return words, False
    script = os.path.join(ROOT, path)
    if os.path.isfile(script) and os.access(script, os.X_OK) and words[0] == path:
        return [script, *words[1:]], False
    raise ValueError(f"{check!r} is neither a file of tests, nor `make <target>`, nor a script")


def secrets() -> list[str]:
    """What must not be printed: what deploy/.secrets holds, and this shell's own."""
    found = [v for k, v in os.environ.items() if SECRET_NAME.search(k)]
    for path in glob.glob(os.path.join(ROOT, "deploy", ".secrets", "**"), recursive=True):
        if os.path.isfile(path) and not path.endswith(".pub"):
            with open(path, errors="replace") as f:
                # `NAME=value`, and the lines of a key, whose first and last are everybody's
                lines = [x for x in f.read().splitlines() if not x.startswith("-----")]
                found += [w.split("=", 1)[-1] if re.match(r"[A-Z_]+=", w) else w
                          for x in lines for w in x.split()]  # fmt: skip
    return [s for s in found if len(s) >= 8 and s != "dev-root"]


def ran(cmd: list[str], tests: bool, env: dict[str, str]) -> tuple[str, str, ET.Element | None]:
    """(why it did not pass or "", what it printed, pytest's account)."""
    # not what `make conformance` was told, nor that a make of another one would be the second
    ours = ("KIND", "NAME", "MAKEFLAGS", "MAKELEVEL", "MFLAGS")
    keep = {k: v for k, v in os.environ.items() if k not in ours}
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
        tree = None
        if tests and os.path.exists(account):
            # written by pytest; Python's expat refuses entity expansion attacks
            with contextlib.suppress(ET.ParseError):  # it was stopped while it wrote
                tree = ET.parse(account).getroot()  # nosec B314
    why = "" if r.returncode == 0 else f"exit {r.returncode}"
    if cmd[0] == "make" and not why:
        idle = re.compile(r"make(\[\d+\])?: .*(Nothing to be done for|is up to date)")
        said = [x for x in r.stdout.splitlines() if x.strip()]
        if said and all(map(idle.match, said)):
            why = f"nothing of it ran: {said[-1]}"
    if tests and not why:
        cases = [] if tree is None else tree.findall(".//testcase")
        skipped = [c for c in cases if c.find("skipped") is not None]
        if len(skipped) == len(cases):
            why = "nothing of it ran"
            if skipped:
                why += f": {skipped[0].find('skipped').get('message', '')}"
    return why, r.stdout, tree


def skipped(tree: ET.Element | None) -> str:
    """What of a check did not run, though the check passed."""
    cases = [] if tree is None else tree.findall(".//testcase")
    why = [s.get("message", "") for c in cases if (s := c.find("skipped")) is not None]
    return f" — {len(why)} of its {len(cases)} tests did not run: {why[0][:200]}" if why else ""


def told(printed: str, hidden: list[str]) -> bool:
    return bool(TOKEN.search(printed)) or any(s in printed for s in hidden)


def contract(piece: Piece, folder: str, hidden: list[str]) -> list[str]:
    """What the piece does not keep of its kind's requirements."""
    env = {"SWARM_EXTENSIONS": folder, "CONFORMANCE_NAME": piece.name, "REQUIRE_POSTGRES": "1"}
    why, printed, tree = ran(pytest(CONTRACTS[piece.kind]), True, env)
    if told(printed, hidden):  # what it does not keep quotes what it printed
        return ["a secret is in the output of its requirements: nothing of it is shown"]
    cases = [] if tree is None else tree.findall(".//testcase")
    broken = []
    for case in cases:
        test = (case.get("name") or "").partition("[")[0]
        for result in ("failure", "error", "skipped"):
            if (bad := case.find(result)) is not None:
                said = (bad.get("message") or bad.text or "").strip().splitlines()
                broken.append(f"{test.removeprefix('test_').replace('_', ' ')}: "
                              f"{(said or ['?'])[0][:300]}")  # fmt: skip
    if not cases or (why and not broken):
        return [f"its requirements did not run: {why or printed[-400:]}"]
    return broken


def adopted() -> set[str]:
    """What the adopted side of a comparison had set and the other one had not: `K=V` each.
    A row (scripts/evaluate.py): date, pack, comparison, A, B, tasks, difference, interval,
    verdict; a reviewer comparison's verdict goes on after its word."""
    won: set[str] = set()
    for row in open(ADOPTED).read().splitlines() if os.path.exists(ADOPTED) else []:
        cells = [c.strip().replace("`", "") for c in row.strip().strip("|").split("|")]
        if len(cells) == 9 and re.match(r"\**ADOPT\b", cells[8]):
            a, b = (set(re.split(r",\s+", cell)) for cell in cells[3:5])
            won |= b - a
    return won


def defaults() -> list[str]:
    """The shipped defaults that are others now, without an ADOPT for it."""
    with open(SETTINGS, "rb") as f:
        now = {s["name"]: s["default"] for s in tomllib.load(f)["setting"]}
    won = adopted()
    return [
        f"{name} is {now.get(name)!r} and was shipped as {was!r}: a default changes on an "
        "ADOPT (conventions/evaluation.md), and eval/reports/DECISIONS.md has none for it"
        for name, was in SHIPPED.items()
        if now.get(name) != was and f"{name}={now.get(name)}" not in won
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
    held_to = [p for p in asked if p.kind in CONTRACTS and not p.wrong]
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:  # each has its own world
        folder = os.path.abspath(a.folder)
        kept = dict(zip(map(str, held_to), pool.map(lambda p: contract(p, folder, hidden), held_to),
                        strict=True))  # fmt: skip
    for piece in asked:
        why, printed, but = [*piece.wrong, *kept.get(str(piece), [])], "", ""
        if not piece.wrong:
            try:
                cmd, tests = command(piece.check)
                key = tuple(cmd)
                if key not in checked:
                    checked[key] = ran(cmd, tests, {})
                bad, printed, tree = checked[key]
                but = skipped(tree)
                if told(f"{printed} {bad} {but}", hidden):
                    why.append("a secret is in the output of its check")
                    printed = ""
                elif bad:
                    why.append(f"its check {piece.check}: {bad}")
                elif not bad:
                    printed = ""
            except ValueError as err:
                why.append(f"its check: {err}")
        failed += bool(why)
        rule = "the kind's requirements and " if piece.kind in CONTRACTS else ""
        print(f"FAIL {piece} ({piece.file})" if why else f"ok   {piece}: {rule}its own check{but}")
        for line in why:
            print(f"     {line}")
        for line in printed.rstrip().splitlines()[-15:]:
            print(f"     | {line[:300]}")
    print(f"conformance: {len(asked)} piece(s), "
          f"{'all keep to their kind' if not failed else f'{failed} do not'}")  # fmt: skip
    return 1 if failed or wrong or changed else 0


if __name__ == "__main__":
    sys.exit(main())
