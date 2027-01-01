"""`make pack-check`: what a pack holds, and everything about it that cannot be read.

Prints the prompts in order — each with its line, its named tests and gates, what binds
it, its engine, model and repository, and whether an agent can do it — then the problems,
one a line, as `<file>:<line>: <what>`. Several packs get a line each, and more than a few
nothing else. The last line sums up. Exit 0: every pack can be run, as far as it is ready.
"""

from __future__ import annotations

import argparse
import os
import sys

from agent import repos
from ingest.engine_route import LOCAL

from . import asked, forms, from_pdf, known, layouts, program, verdict, verify
from .model import Pack, Prompt, id_key
from .registry import Repository, unpacked

HOUSE = {form.name for form in forms.FORMS}  # the forms of conventions/packs.md
FEW = 3  # more packs than these are not shown one prompt after the other
REPO = "@repo/"  # the prefix of the repository's files in the archive on standard input


def is_strict() -> bool:
    """STRICT=1: what an older pack may lack, or leans on and nobody has, is refused."""
    return os.environ.get("STRICT") == "1"


def read_all(files: list[tuple[str, bytes]], strict: bool = True) -> list[Pack]:
    """Every pack, in the program's order."""
    packs = []
    for path, data in files:
        if from_pdf.is_pdf(data):
            pack = Pack(path=path, form="")
            pack.problem(0, "a PDF is never run as it is. This writes a Markdown pack beside it, "
                            f"to be compared with it: make pack-import FILE={path}")  # fmt: skip
            packs.append(pack)
            continue
        try:
            packs.append(forms.read(path, data.decode(), strict))
        except UnicodeDecodeError:
            pack = Pack(path=path, form="")
            pack.problem(0, "not a text file (UTF-8)")
            packs.append(pack)
    return program.in_order(packs)


def report(pack: Pack, repository: Repository | None, more: tuple[Pack, ...] = (),
           verdicts: list[verdict.Verdict] | None = None) -> list[str]:  # fmt: skip
    """What was found in one pack."""
    head = f"{pack.path}  {pack.form} pack"
    if pack.form == layouts.FORM:
        head += f" ({layouts.layout_of(pack)})"
    if pack.name:
        head += f" `{pack.name}`"
    if pack.program:
        head += f", program {pack.program}"
    if pack.number is not None:
        head += f", number {pack.number}"
    out = [f"{head}: {len(pack.prompts)} prompt{'' if len(pack.prompts) == 1 else 's'}"]
    if pack.title:
        out.append(f"  {pack.title}")
    if pack.prompts:
        out.append(f"  {layouts.told(pack)}")
    assigned = {id_key(n): p for p in (*more, pack) for n in (*p.adrs, *p.invariants)}
    for name, (title, line) in {**pack.adrs, **pack.invariants}.items():
        out.append(f"  assigns {name}{f' — {title}' if title else ''} (line {line})")
    if pack.gates:
        out.append("  gates   " + ", ".join(g.name for g in pack.gates)
                   + (f"; may be missing: {', '.join(pack.allow_missing_gates)}"
                      if pack.allow_missing_gates else ""))  # fmt: skip
    for prompt, said in zip(pack.prompts, verdicts or [None] * len(pack.prompts), strict=True):
        out.append(f"  {prompt.number:<4} {prompt.title}  (line {prompt.line})")
        if said:
            out.append(f"         {said}")
        older = asked.is_written(pack)
        none = "none named" + (f": judged by {asked.judged_by(pack, prompt, repository)}"
                               if older else "")  # fmt: skip
        rows = [("tests", ", ".join(t.name for t in prompt.tests) or none),
                ("gates", ", ".join(g.name for g in prompt.gates) or "none named")]  # fmt: skip
        if older:
            rows += _asked(prompt, repository)
        if prompt.constraints:
            where = []
            for c in prompt.constraints:
                rule = repository.rule(c.name) if repository else None
                own = assigned.get(id_key(c.name))
                place = f"{rule.path}:{rule.line}" if rule else own.path if own else "nowhere"
                if pack.form == known.WRITTEN:
                    place = known.where(c.name, pack, (*more, pack), repository)
                where.append(f"{c.name} ({place})")
            rows.append(("bound", ", ".join(where)))
        repo = prompt.repository or pack.repository or (repository.name if repository else "")
        rows.append(("runs", f"engine {pack.engine_of(prompt) or LOCAL}, "
                             f"model {pack.model_of(prompt) or 'the engine’s own'}, "
                             f"repository {repo or 'the active one'}"))  # fmt: skip
        out += [f"         {name:<6} {text}" for name, text in rows]
    if pack.checklist:
        out.append(
            f"  checklist  {len(pack.checklist)} item"
            f"{'' if len(pack.checklist) == 1 else 's'} (line {pack.checklist[0].line})"
        )
    if pack.stop:
        out.append(f"  STOP gate  line {pack.stop.line}")
    return out


def _asked(prompt: Prompt, repository: Repository | None) -> list[tuple[str, str]]:
    """What else an older pack's prompt asks for, and who looks at it."""
    rows = []
    for one in verify.of(prompt, repository):
        first = one.command.name.strip().splitlines()[0]
        what = (
            f"not run: {one.why}"
            if one.why
            else f"is {one.by} here"
            if one.by
            else "the gate runs it" + (f" as {one.runs}" if one.runs != one.command.name else "")
        )
        rows.append(("verify", f"{first} — {what}"))
    if prompt.files:
        rows.append(("files", ", ".join(f.name for f in prompt.files)))
    if prompt.stops:
        rows.append(("stops", "; ".join(s.name for s in prompt.stops)))
    return rows


def elsewhere(packs: list[Pack], repository: Repository) -> None:
    """A pack for another repository than the one its IDs are looked up in."""
    here = repository.name.rsplit("/", 1)[-1].lower()
    for pack in packs:
        named = {r for r in (pack.repository, *(p.repository for p in pack.prompts)) if r}
        for name in sorted(n for n in named if n.rsplit("/", 1)[-1].lower() != here):
            pack.note(0, f"it is for {name}, and its IDs were looked up in {repository.name}")


def judged(packs: list[Pack], repository: Repository | None,
           here: str = "") -> list[list[verdict.Verdict]]:  # fmt: skip
    """The verdict of each prompt, pack by pack."""
    return [[verdict.of(pack, p, packs, repository, here) for p in pack.prompts] for pack in packs]


def _in_a_line(pack: Pack, verdicts: list[verdict.Verdict]) -> str:
    """One pack of several: how many of its prompts are ready, and which need somebody."""
    count = f"{len(pack.prompts)} prompt{'' if len(pack.prompts) == 1 else 's'}"
    if pack.problems:
        first = min(pack.problems, key=lambda p: p.line)
        many = f"{len(pack.problems)} problem{'' if len(pack.problems) == 1 else 's'}"
        where = f"line {first.line}: " if first.line else ""
        return (f"{pack.path}: {count}: {verdict.counted(verdicts)} (refused: {many}, {where}"
                f"{first.message})")  # fmt: skip
    why: dict[str, list[str]] = {}
    for prompt, said in zip(pack.prompts, verdicts, strict=True):
        if said.kind == verdict.PERSON:
            why.setdefault("; ".join(said.why), []).append(prompt.number)
    said = "; ".join(f"{', '.join(n) if len(n) < len(pack.prompts) or len(n) == 1 else 'each'}: {w}"
                     for w, n in why.items())  # fmt: skip
    return f"{pack.path}: {count}: {verdict.counted(verdicts)}" + (f" ({said})" if said else "")


def summary(packs: list[Pack]) -> str:
    prompts, problems = sum(len(p.prompts) for p in packs), sum(len(p.problems) for p in packs)

    def count(n: int, what: str) -> str:
        return f"{n} {what}{'' if n == 1 else 's'}"

    return (f"pack-check: {count(len(packs), 'pack')}, {count(prompts, 'prompt')}, "
            f"{count(problems, 'problem') if problems else 'no problem'}")  # fmt: skip


def show(packs: list[Pack], repository: Repository | None, here: str = "") -> int:
    verdicts = judged(packs, repository, here)
    if len(packs) <= FEW:
        for i, pack in enumerate(packs):
            print("\n".join(report(pack, repository, tuple(packs[:i]), verdicts[i])))
        for pack in packs:
            for note in pack.notes:
                print(f"note: {note}")
        for pack in packs:
            for problem in sorted(pack.problems, key=lambda p: p.line):
                print(problem)
    if len(packs) > 1:
        for pack, said in zip(packs, verdicts, strict=True):
            print(_in_a_line(pack, said))
    counts = verdict.counted(v for said in verdicts for v in said)
    if all(p.form in HOUSE for p in packs):
        print(f"verdicts: {counts}\n{summary(packs)}")
    else:
        print(f"{summary(packs)}: {counts}")
    return 1 if any(p.problems for p in packs) else 0


def add_input(parser: argparse.ArgumentParser) -> None:
    """The packs and the repository, as every command of packs takes them."""
    parser.add_argument("files", nargs="*", help="packs; none: a tar archive on standard input")
    parser.add_argument("--repo", default="", help="a local clone to look the IDs up in")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--active", action="store_true",
                        help="look the IDs up in the swarm's active repository")  # fmt: skip


def taken(args: argparse.Namespace) -> tuple[list[tuple[str, bytes]], Repository | None]:
    """(the packs' files, the repository) the arguments and standard input give. On
    standard input the packs come in the order of the names in PACK_FILES."""
    files: list[tuple[str, bytes]] = []
    repository = None
    if args.files:
        for path in args.files:
            with open(path, "rb") as f:
                files.append((path, f.read()))
    else:
        packs, inside = unpacked(sys.stdin.buffer, REPO)
        names = [n for n in os.environ.get("PACK_FILES", "").splitlines() if n]
        if len(names) != len(packs):
            raise ValueError(f"{len(names)} names in PACK_FILES for {len(packs)} packs")
        files = list(zip(names, packs, strict=True))
        if inside:
            repository = Repository.archived(inside, os.environ.get("PACK_REPO_NAME", "REPO"))
    if args.repo:
        repository = Repository.at(args.repo, args.ref)
    elif args.active and repository is None:
        repository = Repository.active(getattr(args, "checkout", ""))
    return files, repository


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pack-check", description=__doc__)
    add_input(parser)
    files, repository = taken(parser.parse_args(argv))
    if not files:
        print("pack-check: no pack given", file=sys.stderr)
        return 2
    packs = read_all(files, is_strict())
    if repository:
        repository.without(data.decode(errors="replace") for _, data in files)
        elsewhere(packs, repository)
    packs = program.check_each(packs, repository)
    return show(packs, repository, repos.mine())
