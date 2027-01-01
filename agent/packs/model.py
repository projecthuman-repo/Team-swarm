"""What a prompt pack is once it has been read (conventions/packs.md)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

# INV-027, ADR-0041, D-107, SEC-API-3, ADR-2024-003, SEC-1.2; never a part of a longer number
ID = re.compile(r"\b(?:[A-Z][A-Z0-9]{0,15}-){1,4}(?:(?:19|20)\d\d-)?\d{1,5}(?:\.\d{1,3}){0,3}\b"
                r"(?!-\d+\b)(?!\.\d)")  # fmt: skip


def id_key(name: str) -> str:
    """ADR-41 and ADR-0041 are one ID, ADR-2024-3 and ADR-2024-4 are two."""
    prefix, _, number = name.rpartition("-")
    if not re.fullmatch(r"\d+(?:\.\d+)*", number):  # INV-004a, INV-004-A
        return re.sub(r"(?<=[-.])0+(?=\d)", "", name)
    return f"{prefix}-{'.'.join(str(int(part)) for part in number.split('.'))}"


@dataclass(frozen=True)
class Problem:
    """What the check found, and where: `line` counts from 1; 0 is the whole file."""

    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}" if self.line else (
            f"{self.path}: {self.message}")  # fmt: skip


@dataclass(frozen=True)
class Named:
    """A test, a gate or a constraint as the pack names it, with its line."""

    name: str
    line: int


@dataclass
class Prompt:
    """One prompt: one task and one pull request."""

    number: str
    title: str
    line: int
    text: str = ""  # as written, without its heading
    constraints: list[Named] = field(default_factory=list)
    tests: list[Named] = field(default_factory=list)
    gates: list[Named] = field(default_factory=list)
    engine: str = ""  # empty: the pack's
    model: str = ""
    repository: str = ""
    role: str = ""
    span: range = range(0)  # its lines, from 0
    accept: list[tuple[int, str]] = field(default_factory=list)  # what is read as its acceptance
    shared: str = ""  # what its phase says before its first prompt
    above: list[range] = field(default_factory=list)  # and where that stands
    phase: str = ""  # the headings above it, without the pack's title
    # what an older pack says in its own words (agent.packs.parts)
    files: list[Named] = field(default_factory=list)  # that may be touched
    stops: list[Named] = field(default_factory=list)  # when to stop, and a person is asked
    commands: list[Named] = field(default_factory=list)  # that verify it
    left: dict[str, str] = field(default_factory=dict)  # those nobody runs here, and why
    done: list[int] = field(default_factory=list)  # the lines where its acceptance begins

    def digest(self) -> str:
        """Changes with what the prompt says, and with nothing else of its file: not with its
        number, which a prompt put before it may change."""
        text = "\n".join(line.rstrip() for line in self.text.strip().splitlines())
        return hashlib.sha256(json.dumps([self.title, text]).encode()).hexdigest()


@dataclass
class Pack:
    """One file: its prompts in order, and what its header says about all of them."""

    path: str
    form: str
    name: str = ""
    title: str = ""
    program: str = ""
    number: int | None = None  # its place in the program
    part: str = ""  # what stands behind the number: the B of Pack 01-B
    engine: str = ""
    model: str = ""
    repository: str = ""
    role: str = ""
    context: str = ""  # the text above the first prompt that every prompt needs
    prompts: list[Prompt] = field(default_factory=list)
    # ID -> (title, line): what this pack assigns
    adrs: dict[str, tuple[str, int]] = field(default_factory=dict)
    invariants: dict[str, tuple[str, int]] = field(default_factory=dict)
    gates: list[Named] = field(default_factory=list)  # the header's list
    new_gates: list[Named] = field(default_factory=list)  # of these, what this pack brings
    allow_missing_gates: list[str] = field(default_factory=list)
    # ID -> (title, line): what the header puts in scope, defined by whoever has it
    scope: dict[str, tuple[str, int]] = field(default_factory=dict)
    paths: list[Named] = field(default_factory=list)  # where the pack's prompts may work
    told: Named | None = None  # how many prompts the header says there are
    depends_on: list[str] = field(default_factory=list)  # packs that are to be done before
    depends_at: int = 0  # the line that names them
    migrations: list[Named] = field(default_factory=list)
    checklist: list[Named] = field(default_factory=list)
    stop: Named | None = None
    # after so many prompts a person is asked, before the end: a STOP between two phases
    holds: dict[int, Named] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    raw: list[str] = field(default_factory=list)  # the file as it is; `lines` is what is searched
    header: set[int] = field(default_factory=set)  # the header's lines, from 0, blank in `lines`
    places: list[str] = field(default_factory=list)  # where each line went (layouts.PLACES)
    strict: bool = True  # STRICT=1: what an older pack may lack is a problem, no note
    # of the IDs it names, those the repository defined when it was given; None: all of them
    defined: set[str] | None = None
    placed: bool = False  # a person typed REPO=: it runs there, whatever it names
    makes_repository: bool = False  # its header says that its repository is yet to be made
    headed: bool = False  # it has a header, which is blank in `lines`
    unused: list[tuple[int, str, str]] = field(default_factory=list)  # its (line, key, value)
    says: list[str] = field(default_factory=list)  # what the header says to every prompt
    settings: set[int] = field(default_factory=set)  # the lines, from 0, a prompt's were read from
    shared: list[range] = field(default_factory=list)  # the lines that go to more than one prompt
    problems: list[Problem] = field(default_factory=list)
    notes: list[Problem] = field(default_factory=list)
    memory: dict = field(default_factory=dict, repr=False, compare=False)  # what was worked out
    absent: set[str] = field(default_factory=set)  # of the problems: what is not there

    def problem(self, line: int, message: str) -> None:
        self._say(self.problems, line, message)

    def lacks(self, line: int, message: str) -> None:
        """A problem that is no mistake in a pack of another house: something is not there."""
        self.problem(line, message)
        self.absent.add(message)

    def note(self, line: int, message: str) -> None:
        self._say(self.notes, line, message)

    def doubt(self, line: int, message: str) -> None:
        """A problem with STRICT=1, else a note."""
        (self.problem if self.strict else self.note)(line, message)

    def _say(self, to: list[Problem], line: int, message: str) -> None:
        seen = self.memory.setdefault(("said", id(to)), set())
        if len(seen) != len(to):  # somebody else has put something into the list
            seen.clear()
            seen.update(to)
        if (one := Problem(self.path, line, message)) not in seen:
            seen.add(one)
            to.append(one)

    def engine_of(self, prompt: Prompt) -> str:
        """The prompt's own, else the pack's; empty: neither names one."""
        return prompt.engine or self.engine

    def model_of(self, prompt: Prompt) -> str:
        """The pack's model is the pack's engine's: a prompt with another engine and no
        model of its own takes that engine's."""
        same = not prompt.engine or prompt.engine == self.engine
        return prompt.model or (self.model if same else "")

    def all_gates(self) -> list[Named]:
        """The header's gates, else every gate a prompt names, in order."""
        if self.gates:
            return self.gates
        first: dict[str, Named] = {}
        for prompt in self.prompts:
            for gate in prompt.gates:
                first.setdefault(gate.name, gate)
        return list(first.values())
