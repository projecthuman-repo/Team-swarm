"""`make pack-write`: a pack drafted from a plan (lane B, row B4; docs/PACKS.md).

    … | python -m agent.packs write [--active] [--repo CHECKOUT] [--engine E] < the plan

The writer is the strongest engine or model this machine has turned on. It gives the
parts — first the decisions and the list of prompts, then each prompt's sections — and
the pack is put together here: so the ADR numbers are assigned before a prompt is
written, and the form is always PHC's chained one. Then the draft goes through the check
of `make pack-check`, with the earlier packs of its program; what the check finds goes
back to the writer. At most ROUNDS drafts are asked for, and an answer nobody can read
counts as one. Nothing here starts a pack.

The pack goes to standard output, everything else to standard error. Exit 0: the check
finds nothing; 1: it does (the draft is written all the same, with what was found in a
comment at its end); 2: there is no draft.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tomllib
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import asyncpg
import requests
import yaml

from ingest.engine_route import ENGINES, HOSTED, LOCAL, engine_named

from . import check, forms, header, markdown, program
from .model import ID, Pack, id_key
from .registry import Repository, _is_pack, words

ROUNDS = 3
MOST_PROMPTS = 12
MAX_SPEC = 40_000  # characters; a longer plan is more than one pack
TIMEOUT_S = 3600  # a small machine writes a few tokens a second

Ask = Callable[[str, dict], dict]


class NoDraft(Exception):
    """The writer gave nothing to go on with; the text says why."""


class Unread(NoDraft):
    """There is an answer, and it is not what was asked for: worth asking again."""


def _strings(what: str, most: int = 12) -> dict:
    return {"type": "array", "maxItems": most, "items": {"type": "string"}, "description": what}


def _text(what: str) -> dict:
    return {"type": "string", "description": what}


def _object(**fields: dict) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}  # fmt: skip


OUTLINE = _object(
    title=_text("the pack in a few words"),
    decisions=_strings("each architecture decision this pack takes: a title that decides; "
                       "none: an empty list", 6),
    prompts={"type": "array", "minItems": 1, "maxItems": MOST_PROMPTS, "items": _object(
        title=_text("the change in a few words"),
        objective=_text("what is true afterwards, in one or two sentences"))},
)  # fmt: skip


def _draft_schema(gates: list[str], count: int) -> dict:
    prompt = _object(
        title=_text("the change in a few words"),
        context=_text("what somebody who sees only this prompt has to know"),
        objective=_text("what is true afterwards"),
        constraints=_strings("IDs only, from the list of rules and the pack's own ADRs"),
        steps=_strings("what to do, in order, with the exact files", 15),
        tests=_strings("exact test names, like tests/test_x.py::test_name"),
        gates={"type": "array", "minItems": 1, "items": {"type": "string", "enum": gates}},
        out_of_scope=_strings("what this pull request leaves alone"),
        idempotency=_text("what happens when this is run a second time"),
    )
    return _object(
        prompts={"type": "array", "minItems": count, "maxItems": count, "items": prompt},
        checklist=_strings("what is true of `integration` when the pack is done; tests, gates and "
                           "files in backticks"),
        stop=_text("what a person looks at before the next pack may start"),
    )  # fmt: skip


@dataclass
class Setting:
    """What the pack stands in: the repository, the program, the numbers that are next."""

    repository: Repository
    earlier: list[Pack]
    program: str
    number: int
    gates: list[str]
    adr: int  # the first free number
    rules: list[tuple[str, str, str]] = field(default_factory=list)  # ID, title, who assigns it
    may_miss: list[str] = field(default_factory=list)  # gates that may be missing here


def _program(name: str, spec: str) -> str:
    """`program:` of the plan's front matter, else its file's name. A plan may as well begin with
    a rule: what is never closed, or no YAML, is an error only where it names a program."""
    lines = spec.splitlines()
    span = header.find(lines)
    said, naming = {}, r"(?:program(?:me)?|product)\s*:"
    if span and lines[span[1].start].rstrip() == "---":
        inner = "\n".join(lines[i] for i in span[0])
        if span[0].stop == span[1].stop:  # the lines right below it say what the --- is
            if re.match(rf"(?:[^#\n].*\n)*?{naming}", inner, re.I):
                raise NoDraft(f"{name}:{span[1].start + 1}: the front matter that names the "
                              "program is never closed: its second --- is missing")  # fmt: skip
            inner = ""
        try:
            node = yaml.compose(inner, yaml.SafeLoader)
        except yaml.YAMLError as err:
            node, mark = None, getattr(err, "problem_mark", None)
            if re.search(f"^{naming}", inner, re.M | re.I):
                raise NoDraft(f"{name}:{span[0].start + 1 + (mark.line if mark else 0)}: the lines "
                              "between the two --- are not valid YAML: "
                              f"{getattr(err, 'problem', None) or err}") from err  # fmt: skip
        if isinstance(node, yaml.MappingNode):
            said = {str(key.value).strip().lower(): value.value for key, value in node.value
                    if isinstance(value, yaml.ScalarNode)}  # fmt: skip
    stem = re.sub(r"\.[^.]*$", "", name.replace("\\", "/").rsplit("/", 1)[-1])
    return next((said[k] for k in ("program", "programme", "product") if said.get(k)), stem)


def setting(name: str, spec: str, repository: Repository, earlier: list[Pack],
            taken: Iterable[str] = ()) -> Setting:  # fmt: skip
    """`earlier`: every version of every pack there is, whatever its program; of two with one
    name the first counts, but the numbers of both are taken. `taken`: more ADR numbers that
    are not free."""
    called = _program(name, spec)
    programme = forms.slug(called)
    versions = [p for p in earlier if p.program == programme]
    first: dict[str, Pack] = {}
    for pack in versions:
        first.setdefault(pack.name.lower(), pack)
    before = program.in_order(list(first.values()))
    adrs = {id_key(i) for i in [*repository.rules, *taken, *(i for p in earlier for i in p.adrs)]}
    numbers = [int(i.rsplit("-", 1)[1]) for i in adrs if re.fullmatch(r"ADR-\d+", i)]
    gates = _gates(repository, [*before, *versions])
    number = max((p.number or 0 for p in versions), default=0) + 1
    while f"{programme}-{number}" in {p.name.lower() for p in earlier}:
        number += 1
    # what a name would lose here, two plans could have alike: they are no one program
    lost = re.search(r"[^\W\d_]", called) and not re.search(r"[a-z]", programme)
    if lost or forms.slug(whole := f"{programme}-{number}") != whole:
        why = "too long" if programme and not lost else "without letters from a to z"
        raise NoDraft(f"`{_line(called)[:80]}` as a program's name is {why}: say `program: "
                      f"<name>` at the top of {name}, between two lines of ---")  # fmt: skip
    told = [(r.id, r.title or r.text, "") for r in repository.rules.values()]
    told += [(i, title, f" (assigned by pack {p.name})") for p in before
             for i, (title, _) in {**p.adrs, **p.invariants}.items()
             if id_key(i) not in repository.rules]  # fmt: skip
    return Setting(
        repository=repository,
        earlier=before,
        program=programme,
        number=number,
        gates=gates,
        adr=max(numbers, default=0) + 1,
        rules=[(i, _line(title)[:120], by) for i, title, by in told],
        may_miss=[g for g in gates if any(g in p.allow_missing_gates for p in versions)],
    )


def _gates(repository: Repository, earlier: list[Pack]) -> list[str]:
    """The stages of the repository's profile, and every gate of an earlier pack."""
    stages = ["fast", "full"]
    if repository.has(".swarm/checks.toml"):
        try:
            profile = tomllib.loads(repository.read(".swarm/checks.toml"))
            stages = [s for s in ("fast", "types", "full") if profile.get(s)] or stages
        except tomllib.TOMLDecodeError:
            pass
    return list(dict.fromkeys([*(g.name for p in earlier for g in p.all_gates()), *stages]))


def _nearest(lines: list[str], spec: str, most: int) -> str:
    """The lines that share most words with the plan, and how many are left out."""
    words = {w for w in re.findall(r"[a-z]{4,}", spec.lower())}

    def shared(line: str) -> int:
        return len(words & set(re.findall(r"[a-z]{4,}", line.lower())))

    shown = sorted(lines, key=shared, reverse=True)[:most]
    more = [f"… and {len(lines) - most} more"] if len(lines) > most else []
    return "\n".join([*(line for line in lines if line in set(shown)), *more])


def _seen(around: Setting, spec: str) -> str:
    """The repository as a writer without a checkout needs it: files, rules, gates."""
    paths = [p for p in around.repository.paths if not p.startswith((".git/", "node_modules/"))]
    paths.sort(key=lambda p: (p.count("/"), p))
    rules = [f"{name} — {title}{by}" for name, title, by in around.rules]
    before = [f"- pack {p.number} `{p.name}`: " + "; ".join(q.title for q in p.prompts)
              for p in around.earlier]  # fmt: skip
    return "\n\n".join([
        f"# The repository {around.repository.name}",
        f"Files:\n{_nearest(paths, spec, 150)}",
        "Its rules (a constraint is one of these IDs):\n"
        + (_nearest(rules, spec, 60) or "none: no ID but the pack's own"),
        f"Its gates: {', '.join(around.gates)}",
        "Earlier packs of this program:\n" + ("\n".join(before) or "none"),
    ])  # fmt: skip


HOW = """You plan work for coding agents. A pack is a list of prompts; each prompt is one pull
request that a small coding model writes alone, seeing only that prompt and the repository. So a
prompt is small (a file or two and their tests), says exactly which files and names, and stands on
its own. Each builds on the ones before it, which are merged by then. Take only what the plan asks
for."""
FIRST = """First the outline: the decisions this pack takes and its prompts in order, at most
{most}: one prompt for each step of the plan, more only where a step is more than one pull
request. A test belongs to the prompt whose change it tests, never to a prompt of its own. A
decision is a choice between ways to build it that later work has to follow, as a title without a
number; what the plan tells to build is none. When the pack takes none, the list is empty. What is
among the rules below is decided already: it is not listed again, the prompts name its ID."""
THEN = """Now the prompts of this outline, in this order, every section of each:
{prompts}

{adrs}

Constraints are IDs and nothing else; none when no rule binds the prompt. Tests are exact names in
this repository's own way of naming them; every test a prompt names is written in that prompt. The
checklist is about the repository when the pack is done, not about how the pack is written: which
tests pass and which files are there, each in backticks."""
ADRS = """This pack assigns these ADR numbers; each is a constraint of the prompt that writes it
down (docs/adr/<number>-<name>.md) and of those that follow it:
"""
DECIDED = """These are decided already and get no new number; each is a constraint, by this ID, of
the prompts it binds: """
AGAIN = """# Your last draft

{draft}

# What the check found in it

The lines are those of the pack that was made of it.

{found}

Give the whole draft again, with all of this put right and the rest as it is."""
UNREAD = """

# Your last answer

It could not be used: {why}

Give the whole answer again: one JSON object of the form that is asked for, and nothing else."""


def _asked(what: str, spec: str, around: Setting) -> str:
    return "\n\n".join([HOW, what, _seen(around, spec), f"# The plan\n\n{spec}"])


_ID_FIRST = re.compile(rf"^(?:{ID.pattern}|ADR ?\d+)\s*[:.—–-]*\s*")
_ADR_FIRST = re.compile(r"^ADR[- ]?(\d+(?:-\d+)?)\s*(?::\s*|[.—–-]+\s+|$)")


def outline(spec: str, around: Setting, ask: Ask, wrong: str = "") -> dict:
    """`wrong`: what was wrong with the answer before this one."""
    said = ask(_asked(FIRST.format(most=MOST_PROMPTS), spec, around) + wrong, OUTLINE)
    if misfits := _misfits(said, OUTLINE, "the answer"):
        raise Unread("; ".join(misfits[:10]))
    prompts: list[dict] = []
    ruled = {id_key(name) for name, _, _ in around.rules}
    for p in filter(None, _list(said.get("prompts"))):
        objective = _line(p.get("objective"))
        title = _line(p.get("title"))
        # a small writer numbers its prompts as decisions: ADR-0002 is none of the repository's
        if (number := _ADR_FIRST.match(title)) and id_key(f"ADR-{number[1]}") not in ruled:
            title = title[number.end() :] or ("" if objective else title)
        prompt = {"title": title or objective[:80], "objective": objective}
        if prompt["title"] and prompt not in prompts:
            prompts.append(prompt)
    if not prompts:
        raise Unread("the writer named no prompt")
    if len(prompts) > MOST_PROMPTS:
        raise NoDraft(f"the writer needs {len(prompts)} prompts for this plan, and a pack has at "
                      f"most {MOST_PROMPTS}: one pack for each part of the plan")  # fmt: skip
    decided, titles, left = [], [], []
    for decision in filter(None, map(_line, _list(said.get("decisions")))):
        # why there is none may follow: "None: the plan only renames a file"
        if _none(re.split(r"(?<=\w)(?:\s*[:;,(—–]|\.\s(?!\s*\d)|\s-\s)", decision)[0]):
            left.append(f"left out as no decision: {decision}")
        elif known := _decided(decision, around):
            decided.append(known)
            left.append(f"left out, {known} says it already: {decision}")
        else:
            titles.append(_ID_FIRST.sub("", decision))
    adrs = {f"ADR-{around.adr + i:04d}": title
            for i, title in enumerate(dict.fromkeys(filter(None, titles)))}  # fmt: skip
    title = _line(said.get("title")) or around.program
    return {"title": title, "prompts": prompts, "adrs": adrs,
            "decided": list(dict.fromkeys(decided)), "left": left}  # fmt: skip


def _decided(decision: str, around: Setting) -> str:
    """The ID of the rule there is already that an entry of the outline repeats, or names and
    no more; or nothing. A number alone says little, a small writer counts from 1. In doubt
    the entry is a new decision: a person sees one that is there twice, and not a lost one."""
    named = {id_key(i) for i in ID.findall(decision)}
    said = words(ID.sub(" ", decision))
    ours = [w for w in said.split() if w not in _LITTLE]
    for name, title, _ in around.rules:
        if said and said == words(title):
            return name
        if id_key(name) in named and (set(ours) <= _AGAIN or _shorter(ours, words(title).split())):
            return name
    return ""


def _shorter(ours: list[str], title: list[str]) -> bool:
    """Whether these words are most of a title's, in its order, and nothing but them; without
    a "no" or a "never" of the title they would be the opposite."""
    theirs = [w for w in title if w not in _LITTLE]
    rest = iter(theirs)
    return (2 * len(ours) > len(theirs) and all(w in rest for w in ours)
            and not (set(theirs) - set(ours)) & (_NO | _NEVER))  # fmt: skip


def assignment(spec: str, plan: dict, around: Setting) -> str:
    """What the writer is told before the first draft."""
    adrs = "\n".join(f"- {name}: {title}" for name, title in plan["adrs"].items())
    prompts = "\n".join(f"{i}. {_line(p['title'])}: {_line(p.get('objective'))}"
                        for i, p in enumerate(plan["prompts"], 1))  # fmt: skip
    told = ADRS + adrs if adrs else "This pack assigns no ADR number: name none of its own."
    if plan["decided"]:
        told += f"\n\n{DECIDED}{', '.join(plan['decided'])}."
    return _asked(THEN.format(prompts=prompts, adrs=told), spec, around)


def _misfits(value, schema: dict, where: str) -> list[str]:
    """What in an answer is not of the type the form gives it. What is missing is none, the
    check says what is empty; and one text is as good as a list of one."""
    kind = schema["type"]
    if kind == "array" and isinstance(value, str) and schema["items"]["type"] == "string":
        kind = "string"
    if value is None:
        return []
    if not isinstance(value, {"object": dict, "array": list, "string": str}[kind]):
        what = {"object": "an object", "array": "a list", "string": "plain text"}[kind]
        return [f"{where} is {json.dumps(value, ensure_ascii=False)[:100]}, and {what} belongs "
                "there"]  # fmt: skip
    if kind == "object":
        return [m for key, inner in schema["properties"].items()
                for m in _misfits(value.get(key), inner, f"`{key}` of {where}")]  # fmt: skip
    if kind == "array":
        return [m for i, item in enumerate(value, 1)
                for m in _misfits(item, schema["items"], f"entry {i} of {where}")]  # fmt: skip
    return []


def _list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


# what no YAML header takes, and no database; the kinds of line break stay
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1b\x7f-\x84\x86-\x9f\ufffe\uffff]")


def _written(value) -> str:
    return _CONTROL.sub("", str(value or ""))


def _line(value) -> str:
    return " ".join(_written(value).split())


# An entry made of these words alone, one of _NO among them, says that there is none: "None
# required", "No new decisions", "TBD", "keine neuen Entscheidungen", "entfällt". Changes,
# records and what exists are not among them: "No changes to existing records" decides something
_NO = set("""no none not nothing nil null tbd todo undecided isn't aren't kein keine keinen keiner
    keins nicht nichts entfällt offen aucun aucune rien ninguno ninguna nada nessuno nessuna
    nenhum nenhuma geen""".split())  # fmt: skip
_NEVER = set("never without cannot nor neither nie niemals ohne".split())
_LITTLE = set("""a an any the this there it is are be was were to for of in at all as yet here so
    far now we ever per an es gibt ist sind wird werden zu für im dieses diesem der die das den
    """.split())  # fmt: skip
_ABOUT = set("""new other further more additional major significant architecture architectural
    design technical decision decisions decided adr adrs test tests gate gates constraint
    constraints rule rules pack needed needs required requires necessary applicable apply applies
    relevant available given found identified specified made makes taken takes follow follows use
    uses see
    paket neue neuen weitere weiteren entscheidung entscheidungen architekturentscheidung
    architekturentscheidungen architekturänderung architekturänderungen regel regeln nötig
    notwendig erforderlich benötigt zutreffend anwendbar vorhanden getroffen treffen fallen
    décision décisions decisión decisiones decisione decisioni decisão decisões beslissing
    beslissingen""".split())  # fmt: skip
# beside the ID of a rule these say no more than that it is one: "Follow ADR-0004"
_AGAIN = set("""follow follows followed see use uses used apply applies already existing decided
    decision adr rule above siehe wie gilt bereits schon entschieden""".split())  # fmt: skip
_SAME = ((re.compile(r"\bn\W{0,2}a\b|\bto be (?:decided|determined|defined)\b"), "none"),
         (re.compile(r"\barchitectur(?:e|al) changes?\b|\bdecision records?\b"), "decisions"),
         (re.compile(r"\b(?:the|this) plan\b"), "pack"))  # fmt: skip


def _none(entry: str) -> bool:
    """Whether an entry says that there is none, or nothing at all."""
    entry = entry.lower().replace("’", "'")
    for same, word in _SAME:
        entry = same.sub(word, entry)
    found = {word.strip("-'/") for word in re.findall(r"[\w'/-]+", entry)} - {""}
    if found <= _NO:
        return True
    # "Not now" and "Not yet" put something off, and the entry says what
    later = found <= {"not", "nicht"} | _LITTLE
    return bool(found & _NO) and found <= _NO | _LITTLE | _ABOUT and not later


def _names(value) -> list[str]:
    """A list of names, without the entries that say there is none. In quotes stands the title
    of a test, whatever it says."""
    return [str(v) for v in _list(value) if re.search(r'"[^"]*\w', _line(v)) or not _none(_line(v))]


def _title(value) -> str:
    return _line(value).replace("<!--", "&lt;!--")


def _prose(value) -> str:
    """Text of the writer's, which can begin no section and close none. What stands in a
    block of code or a code span stays as it is."""
    lines = _written(value).strip().splitlines()
    skip, out = markdown.fenced(lines), []
    for i, line in enumerate(lines):
        if i not in skip:
            line = re.sub(r"(`+)(.+?)\1|<!--", lambda m: m[0] if m[1] else "&lt;!--", line)
            if markdown.heading(line):
                line = re.sub(r"^(\s*)#", r"\1\\#", line)
            elif (m := markdown.LABEL.match(line)) and _begins(m[2]):
                line = f"{line[: m.start(1)]}*{m[2]}* {m[3]}".rstrip()
            elif (m := markdown.PLAIN_LABEL.match(line)) and _begins(m[1]):
                line = f"*{m[1]}:* {m[2] or ''}".rstrip()
        out.append(line)
    begun = markdown.open_fence(lines)
    if begun is not None and (fence := markdown.FENCE.match(lines[begun])):
        out.append(fence[1])
    return "\n".join(out)


def _begins(label: str) -> bool:
    """A label the reader takes for the beginning of another section."""
    return bool(markdown.named(label, forms.CHAINED) or markdown.words(label) in markdown.OTHERS)


def _items(value, mark: str = "- ") -> str:
    out = []
    for i, item in enumerate(filter(_line, _list(value)), 1):
        text = _prose(re.sub(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+", "", str(item)))
        lead = f"{i}. " if mark == "1. " else mark
        out.append(lead + text.replace("\n", "\n" + " " * len(lead)))
    return "\n".join(out)


def _bare(name) -> str:
    """Without the backticks around it."""
    m = re.fullmatch(r"(`+)([^`]+)\1", _line(name))
    return m[2].strip() if m else _line(name)


def _code(name) -> str:
    """As a code span, whatever backticks are in it."""
    name = _bare(name)
    longest = max(map(len, re.findall(r"`+", name)), default=0)
    return f"{'`' * (longest + 1)} {name} {'`' * (longest + 1)}" if longest else f"`{name}`"


def _quoted(names) -> str:
    return "\n".join(f"- {_code(n)}" for n in _names(names))


def rendered(plan: dict, said: dict, around: Setting) -> str:
    """The parts as a pack in PHC's chained form."""
    name = f"{around.program}-{around.number}"
    head = [f"pack: {name}", f"program: {around.program}", f"number: {around.number}",
            f"title: {json.dumps(_title(plan['title']), ensure_ascii=False)}"]  # fmt: skip
    if re.fullmatch(r"[\w.-]+(/[\w.-]+)?", around.repository.name):
        head.append(f"repository: {around.repository.name}")
    head.append(f"engine: {LOCAL}")
    if plan["adrs"]:
        head.append("adrs:")
        head += [f"  {adr}: {json.dumps(_title(title), ensure_ascii=False)}"
                 for adr, title in plan["adrs"].items()]  # fmt: skip
    head.append(f"gates: {json.dumps(around.gates, ensure_ascii=False)}")
    if around.may_miss:
        head.append(f"allow_missing_gates: {json.dumps(around.may_miss, ensure_ascii=False)}")
    out = ["---", *head, "---", "", f"# Pack {name}", ""]
    for n, prompt in enumerate(_drafted(plan, said), 1):
        out += [
            f"## Prompt {n} — {_title(prompt['title'])}", "",
            "### Context", "", _prose(prompt.get("context")), "",
            "### Objective", "", _prose(prompt.get("objective")), "",
            "### Constraints", "", _items(_names(prompt.get("constraints"))) or "none", "",
            "### Steps", "", _items(prompt.get("steps"), "1. "), "",
            "### Acceptance Criteria", "", "Tests:", _quoted(prompt.get("tests")), "",
            "CI gates: " + ", ".join(map(_code, _names(prompt.get("gates")))), "",
            "### Out-of-scope", "", _items(prompt.get("out_of_scope")), "",
            "### Idempotency Note", "", _prose(prompt.get("idempotency")), "",
        ]  # fmt: skip
    stop = _prose(said.get("stop"))
    out += ["## Pack Completion Checklist", "", _items(said.get("checklist"), "- [ ] "), "",
            "## STOP gate", "", stop if _bare(stop).strip(" .").lower() not in ("", "none", "n/a")
            else "A person reads what was merged.",
            ""]  # fmt: skip
    # half of a character, which JSON can spell, is no text
    return "\n".join(out).encode("utf-8", "replace").decode()


def _drafted(plan: dict, said: dict) -> list[dict]:
    """The prompts of an answer, each with a title: its own, else the outline's."""
    out = []
    for i, prompt in enumerate(_list(said.get("prompts"))):
        prompt = prompt if isinstance(prompt, dict) else {}
        known = plan["prompts"][i]["title"] if i < len(plan["prompts"]) else ""
        out.append({**prompt, "title": _line(prompt.get("title")) or known})
    return out


def misread(plan: dict, said: dict, pack: Pack) -> list[str]:
    """What the writer gave and the pack that was read does not have, or has otherwise."""
    given = _drafted(plan, said)
    if len(given) != len(plan["prompts"]):
        return [f"the outline has {len(plan['prompts'])} prompts, the draft {len(given)}"]
    if len(given) != len(pack.prompts):
        return [f"{len(given)} prompts were given and {len(pack.prompts)} are read: a block of "
                "code in one of them takes the next one in"]  # fmt: skip
    found = []
    before: list[list] = []
    for n, (want, got) in enumerate(zip(given, pack.prompts, strict=True), 1):
        for what, wanted, read in (
                ("title", [markdown.plain(_title(want["title"]))], [got.title]),
                ("tests", [*map(_bare, _names(want.get("tests")))], [t.name for t in got.tests]),
                ("gates", [*map(_bare, _names(want.get("gates")))], [g.name for g in got.gates]),
                ("constraints", [id_key(i) if ID.fullmatch(i) else i for i in
                                 map(_bare, _names(want.get("constraints")))],
                 [id_key(c.name) for c in got.constraints])):  # fmt: skip
            if list(dict.fromkeys(wanted)) != list(dict.fromkeys(read)):
                found.append(f"prompt {n}: {what} {', '.join(wanted) or 'none'} are read as "
                             f"{', '.join(read) or 'none'}: exact names, one each, and nothing "
                             "beside them")  # fmt: skip
        if not got.tests:
            found.append(f"prompt {n} names no test: nothing would show that it is done")
        same = [want.get(key) for key in ("title", "steps", "tests")]
        if same in before:
            found.append(f"prompt {n} is prompt {before.index(same) + 1} once more: nothing is "
                         "left to do in it")  # fmt: skip
        before.append(same)
    return found


def found_by_check(name: str, text: str, around: Setting) -> tuple[Pack, list[str]]:
    """The draft as `make pack-check` sees it with the program's earlier packs."""
    pack = forms.read(name, text)
    program.check([*around.earlier, pack], around.repository, every=True)
    lines = text.splitlines()
    found = []
    for problem in sorted(pack.problems, key=lambda p: p.line):
        line = lines[problem.line - 1].strip() if 0 < problem.line <= len(lines) else ""
        found.append(
            f"line {problem.line}: {problem.message}" + (f"  [{line[:120]}]" if line else "")
        )
    return pack, found


def write(name: str, spec: str, around: Setting, ask: Ask,
          say: Callable[[str], None] = lambda line: None) -> tuple[str, list[str]]:  # fmt: skip
    """-> (the pack, what the check still finds). `name`: of the file it goes to."""
    plan, asked, question, wrong, text = None, "", "", "", ""
    schema: dict = {}
    found, notes = ["no draft"], []
    for turn in range(ROUNDS + 1):  # the outline first; an answer nobody can read is a round too
        try:
            if plan is None:
                plan = outline(spec, around, ask, wrong)
                told = [f"{len(plan['prompts'])} prompts"]
                told += [f"assigns {', '.join(plan['adrs'])}"] if plan["adrs"] else []
                told += [f"{i} is decided already" for i in plan["decided"]]
                for line in (", ".join(told), *plan["left"]):
                    say(line)
                asked = question = assignment(spec, plan, around)
                schema, wrong = _draft_schema(around.gates, len(plan["prompts"])), ""
                continue
            said = ask(question + wrong, schema)
        except NoDraft as err:
            # an outline is of use as long as a draft can follow it
            if isinstance(err, Unread) and turn < ROUNDS - (plan is None):
                say(f"an answer that cannot be used is one of the {ROUNDS} rounds: {err}")
                wrong = UNREAD.format(why=err)
                continue
            if not text:
                raise
            found.append(f"draft {turn} did not come, this is the one before it: {err}")
            say(found[-1])
            break
        text, wrong = rendered(plan, said, around), ""
        pack, found = found_by_check(name, text, around)
        found = [*_misfits(said, schema, "the draft"), *found] or misread(plan, said, pack)
        notes = [note.message for note in pack.notes]
        say(f"draft {turn} of at most {ROUNDS}: " + (f"the check finds {len(found)}" if found else
                                                     "the check finds nothing"))  # fmt: skip
        if not found:
            break
        for line in found:
            say(f"  {line}")
        listed = "\n".join(f"- {line}" for line in found[:40])
        draft = json.dumps(said, ensure_ascii=False)
        question = f"{asked}\n\n{AGAIN.format(draft=draft, found=listed)}"
    for note in dict.fromkeys(notes):
        say(f"note: {note}")
    return text, found


# --- a draft the check refused ------------------------------------------------------------

REFUSED = "<!-- pack-write: a draft that the check refused"


def marked(text: str, found: list[str]) -> str:
    """The draft with what is wrong with it at its end. As long as that stands there the
    next `make pack-write` counts it for no pack."""
    lines = re.sub("-(?=-)", "- ", "\n".join(f"- {line}" for line in found))
    return (f"{text.rstrip()}\n\n{REFUSED}. Put right what it found, then take this comment "
            f"away:\n{lines}\n-->\n")  # fmt: skip


def beside(files: Iterable[tuple[str, bytes]], say) -> tuple[list[Pack], list[str]]:
    """(the packs among these files, ADR numbers of those that cannot be read). A registry, a
    note or another plan is none: only what has a key of a pack's header, or prompts in a
    pack's form that say what they are accepted by. A plan has headings like theirs."""
    packs, taken = [], []
    for path, data in files:
        text = data.decode(errors="replace")
        if REFUSED in text:
            say(f"{path} is a draft that the check refused: it counts for no pack")
            continue
        pack, called = forms.read(path, text), _is_pack(path, text)
        head = header.read(Pack(path=path, form="", lines=text.splitlines()))
        accepted = pack.form != "plain" and any(
            p.tests or p.gates or (pack.form == "charter" and forms._ACCEPT.search(p.text))
            for p in pack.prompts)  # fmt: skip
        if not (called or accepted or head.keys() & {"form", "adrs", "gates"}):
            continue
        if called and not pack.program and pack.problems:
            say(f"{path} cannot be read ({pack.problems[0].message}): only its ADR numbers count")
            taken += [i for i in ID.findall(text) if i.startswith("ADR-")]
        packs.append(pack)
    return packs, taken


def kept(repository: Repository, name: str = "", spec: str = "") -> tuple[list[Pack], list[str]]:
    """The same of the repository's own files. The plan is none of them, nor is what was
    committed of it before it was changed."""

    def of_the_plan(path: str, text: str) -> bool:
        there = f"/{name}".endswith(f"/{path}") and not _is_pack(path, text)
        return there or text.strip() == spec.strip()

    texts = ((path, repository.read(path)) for path in repository.paths if repository.wanted(path))
    return beside(((path, text.encode()) for path, text in texts if not of_the_plan(path, text)),
                  lambda line: None)  # fmt: skip


# --- the writers, strongest first ---------------------------------------------------------


def from_text(text: str) -> dict:
    """The JSON object in an answer, whatever stands around it: the last one with `prompts`,
    as both forms have them. What a model thinks aloud before it may hold others."""
    objects: list[dict] = []
    wrong, furthest, at = "", -1, text.find("{")
    while at >= 0:
        try:
            value, end = json.JSONDecoder(strict=False).raw_decode(text, at)
            objects.append(value)
        except RecursionError:
            wrong = "the JSON of the answer is nested too deeply"
            break
        except ValueError as err:
            end, place = at + 1, getattr(err, "pos", at)
            if place > furthest:
                furthest, near = place, _line(text[max(0, place - 60) : place + 20])
                wrong = f"the JSON of the answer is broken, {getattr(err, 'msg', err)}: `{near}`"
                if place >= len(text.rstrip()):
                    wrong = f"the answer is cut off in the middle of its JSON: `{near}`"
        at = text.find("{", end)
    whole = [o for o in objects if "prompts" in o] or ([] if wrong else objects)
    if not whole:
        raise Unread(wrong or "there is no JSON object in the answer")
    return whole[-1]


def _plain(schema):
    """The form without counts: hosted models do not take them in a schema. `write` counts."""
    if isinstance(schema, dict):
        return {k: _plain(v) for k, v in schema.items() if k not in ("minItems", "maxItems")}
    return [_plain(v) for v in schema] if isinstance(schema, list) else schema


def _chat(base: str, model: str, key: str = "", hosted: bool = False,
          window: Callable[[], int] = lambda: 0, more: dict | None = None) -> Ask:  # fmt: skip
    """`window`: how many tokens the model has for question and answer together, asked when
    it has answered; 0: not known. `more`: what else its server is told."""
    headers = {"Authorization": f"Bearer {key}"} if key not in ("", "none") else {}
    larger = "" if hosted else "a larger window (OLLAMA_CONTEXT_LENGTH in deploy/.env) or "

    def ask(prompt: str, schema: dict) -> dict:
        form = {"name": "pack", "strict": True, "schema": _plain(schema) if hosted else schema}
        try:
            resp = requests.post(f"{base.rstrip('/')}/chat/completions", headers=headers, json={
                "model": model, "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_schema", "json_schema": form},
                **({} if hosted else {"temperature": 0.2}), **(more or {}),
            }, timeout=TIMEOUT_S)  # fmt: skip
            if not resp.ok:
                raise NoDraft(f"{model} did not answer ({resp.status_code}): {resp.text[:300]}")
            try:
                said = resp.json()
            except ValueError:  # whatever answers there, it is no model server
                at = urlsplit(resp.url)  # without a user, a password or a key in its path
                raise NoDraft(
                    f"{model} did not answer: {at.hostname}:{at.port or at.scheme} sent no JSON "
                    f"({resp.status_code}): {resp.text[:300]!r}"
                ) from None
            choice, usage = said["choices"][0], said.get("usage") or {}
            read, wrote = (usage.get(f"{k}_tokens") or 0 for k in ("prompt", "completion"))
            text = choice["message"]["content"] or ""
            if isinstance(text, list):  # in parts
                text = "".join(part.get("text") or "" for part in text)
        except (requests.RequestException, ValueError, LookupError, TypeError,
                AttributeError) as err:  # fmt: skip
            raise NoDraft(f"{model} did not answer: {type(err).__name__}: {err}") from err
        size = window() if read else 0
        # without a window to compare with: no plan has six characters to a token
        if _was_cut(read, size) if size else read and read * 6 < len(prompt):
            of = f", its window is {size}" if size else ""
            raise NoDraft(f"{model} read only {read} tokens of a question of {len(prompt)} "
                          f"characters{of}: it needs {larger}a shorter plan")  # fmt: skip
        if choice.get("finish_reason") == "length" or 0 < size <= read + wrote:
            raise NoDraft(f"the answer of {model} was cut off at its window: it needs {larger}"
                          "a shorter plan")  # fmt: skip
        return from_text(text)

    return ask


def _was_cut(read: int, window: int) -> bool:
    """Ollama cuts a question that is longer than the window and says so in its log alone. It
    leaves half of the window and half of the model's `num_keep`, which is a few tokens
    (contextShiftPromptLimit in its llm/llama_server.go, 0.40); older ones fill the window."""
    return read >= window or 0 <= read - window // 2 <= 16


def _window(model: str) -> int:
    """The window Ollama has loaded the model with (/api/ps), else the one it is told to."""
    ollama = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    try:
        loaded = requests.get(f"{ollama}/api/ps", timeout=10).json()["models"]
        sizes = {m["name"].lower().removesuffix(":latest"): m["context_length"] for m in loaded}
        if size := int(sizes[model.lower().removesuffix(":latest")]):
            return size
    except (requests.RequestException, ValueError, LookupError, TypeError, AttributeError):
        pass  # no Ollama, an old one, or one that keeps no model loaded
    told = os.environ.get("OLLAMA_CONTEXT_LENGTH", "")
    return int(told) if told.isdecimal() else 0


def local() -> tuple[str, Ask]:
    """The agents' own model."""
    from agent import verifier

    base, model = verifier.agent_endpoint()
    ollama = (os.environ.get("AIDER_MODEL") or verifier.AGENT_MODEL_DEFAULT).startswith("ollama")
    # Ollama holds an answer to its form only after the model has thought aloud, and a small
    # one thinks in circles for an hour (measured: 32 minutes without an end, 59 seconds so)
    return model, _chat(base, model, os.environ.get("OPENAI_API_KEY", ""),
                        window=lambda: _window(model) if ollama else 0,
                        more={"reasoning_effort": "none"} if ollama else None)  # fmt: skip


def gateway() -> tuple[str, Ask] | None:
    """The first hosted route of the model gateway that is on, in the declared order."""
    from agent import gateway as gate

    try:
        names = gate.names()
        return (names[0], _chat(gate.url(), names[0], gate.key(), hosted=True)) if names else None
    except requests.RequestException:
        return None  # no gateway here, or none of its routes is on


def _unlinked(clone: str) -> None:
    """A link is a file with its text there, as in the copy that is made of REPO=: one could
    lead an engine out of it."""
    for where, directories, files in os.walk(clone):
        for path in (os.path.join(where, name) for name in [*directories, *files]):
            if os.path.islink(path):
                to = os.fsencode(os.readlink(path))
                os.unlink(path)
                with open(path, "wb") as f:
                    f.write(to)


def engine(name: str, checkout: str) -> tuple[str, Ask]:
    """Claude Code or Codex of this machine, reading `checkout` and changing nothing. One
    command is one task to the owner's limits, however often it asks: what is left of the
    turns, minutes and tokens goes on to the next question, and the money is counted by ID."""
    from agent.hosted import session, settings

    task, left = str(uuid.uuid4()), None

    def ask(prompt: str, schema: dict) -> dict:
        nonlocal left
        try:
            left = left or settings.allowance()
            said = asyncio.run(session.run(name, prompt, checkout, purpose="pack", task_id=task,
                                           schema=_plain(schema), allow=left))  # fmt: skip
        except (session.Refused, session.Trouble, settings.SettingError) as err:
            raise NoDraft(str(err)) from err
        if said.outcome != "ok" or not isinstance(said.data, dict):
            again = Unread if said.outcome in ("ok", "failed") else NoDraft  # else at a limit
            raise again(f"{name} gave no draft ({said.outcome}): {said.text[:300]}")
        return said.data

    return name, ask


def strongest(typed: str, checkout: str) -> tuple[str, Ask]:
    """The writer: a hosted engine that is turned on (they run on the host, where there is
    a checkout to read), else a hosted route of the gateway, else the local model."""
    from agent.hosted import settings

    on = settings.turned_on()
    if typed in HOSTED and typed not in on:
        raise NoDraft(
            f"ENGINE={typed} is not turned on here (HOSTED_ENGINES): docs/HOSTED_ENGINES.md"
        )
    if typed in HOSTED or (on and typed != LOCAL):
        if not checkout:
            raise NoDraft("a hosted engine runs on the host and reads a checkout: make pack-write")
        return engine(typed or on[0], checkout)
    return (None if typed == LOCAL else gateway()) or local()


async def _given(repository: str) -> list[Pack]:
    """The packs that were given to `make pack` on this repository, by its bare name."""
    conn = await asyncpg.connect(os.environ.get("DATABASE_URL", ""), timeout=10)
    try:
        rows = await conn.fetch(
            "SELECT name, path, text FROM packs WHERE lower(split_part(repo, '/', 2)) = lower($1) "
            "ORDER BY pack_id", repository.rsplit("/", 1)[-1])  # fmt: skip
    finally:
        await conn.close()
    packs = [forms.read(r["path"] or f"{r['name']}.md", r["text"]) for r in rows]
    for pack, row in zip(packs, rows, strict=True):
        pack.name = row["name"]
    return packs


def _plan(name: str, data: bytes) -> str:
    try:
        spec = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        spec = "\0"
    if "\0" in spec:
        raise NoDraft(f"{name} is not a text file (UTF-8)")
    if not spec.strip():
        raise NoDraft(f"{name} is empty")
    if len(spec) > MAX_SPEC:
        raise NoDraft(f"{name} has {len(spec)} characters, at most {MAX_SPEC} are read: one pack "
                      "for each part of the plan")  # fmt: skip
    return spec


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pack-write", description=__doc__)
    check.add_input(parser)
    parser.add_argument("--engine", default="")
    parser.add_argument("--checkout", default="",
                        help="what a hosted engine reads; --active clones to it")  # fmt: skip
    args = parser.parse_args(argv)

    def say(line: str) -> None:
        print(f"pack-write: {line}", file=sys.stderr, flush=True)

    files, repository = check.taken(args)
    if not files or repository is None:
        say("no plan given")
        return 2
    (name, plan), *others = files
    try:
        spec, typed = _plan(name, plan), engine_named(args.engine) if args.engine else ""
        if typed is None:
            raise NoDraft(f"no engine `{args.engine}`: one of {', '.join(ENGINES)}")
        if args.active and not args.repo:  # the clone was made just now, for the writer
            _unlinked(args.checkout)
        writer, ask = strongest(typed, args.checkout)
        # which files define rules the registry says, to this command as to the check
        near, taken = beside(others, say)
        inside, more = kept(repository, name, spec)
        try:
            given = asyncio.run(_given(repository.name))
        except (OSError, asyncpg.PostgresError) as err:
            say(
                f"the packs that `make pack` was given are not counted: {err or type(err).__name__}"
            )
            given = []
        # a pack that was given to `make pack` counts as it was given
        around = setting(name, spec, repository, [*given, *near, *inside], [*taken, *more])
        say(f"{writer} writes pack {around.number} of the program {around.program}")
        text, found = write(name, spec, around, ask, say)
    except (NoDraft, OSError) as err:
        say(str(err))
        return 2
    print(marked(text, found) if found else text, end="")
    if found:
        say(f"{len(found)} still in the last draft: put them right, or write a clearer plan")
    else:
        say("read it before you run it: nothing here starts a pack")
    return 1 if found else 0
