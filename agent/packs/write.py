"""`make pack-write`: a pack drafted from a plan (lane B, row B4; docs/PACKS.md).

    … | python -m agent.packs write [--active] [--repo CHECKOUT] [--engine E] < the plan

The writer is the strongest engine or model this machine has turned on. It gives the
parts — first the decisions and the list of prompts, then each prompt's sections — and
the pack is put together here: so the ADR numbers are assigned before a prompt is
written, and the form is always PHC's chained one. Then the draft goes through the check
of `make pack-check`, with the earlier packs of its program; what the check finds goes
back to the writer, at most ROUNDS times. Nothing here starts a pack.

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
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import asyncpg
import requests

from ingest.engine_route import ENGINES, HOSTED, LOCAL, engine_named

from . import check, forms, header, markdown, program
from .model import ID, Pack, id_key
from .registry import Repository, _is_pack

ROUNDS = 3
MOST_PROMPTS = 12
MAX_SPEC = 40_000  # characters; a longer plan is more than one pack
TIMEOUT_S = 3600  # a small machine writes a few tokens a second

Ask = Callable[[str, dict], dict]


class NoDraft(Exception):
    """The writer gave nothing to go on with; the text says why."""


def _strings(what: str, most: int = 12) -> dict:
    return {"type": "array", "maxItems": most, "items": {"type": "string"}, "description": what}


def _text(what: str) -> dict:
    return {"type": "string", "description": what}


def _object(**fields: dict) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}  # fmt: skip


OUTLINE = _object(
    title=_text("the pack in a few words"),
    decisions=_strings("each architecture decision this pack takes: a title that decides", 6),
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
    rules: list[str] = field(default_factory=list)  # `ID — title`
    may_miss: list[str] = field(default_factory=list)  # gates that may be missing here


def setting(name: str, spec: str, repository: Repository, earlier: list[Pack],
            taken: Iterable[str] = ()) -> Setting:  # fmt: skip
    """`earlier`: every pack there is, whatever its program; `taken`: more ADR numbers that
    are not free."""
    said = header.read(Pack(path=name, form="", lines=spec.splitlines()))
    programme = said["program"].text() if "program" in said else ""
    if not programme:
        programme = re.sub(r"\.[^.]*$", "", name.replace("\\", "/").rsplit("/", 1)[-1])
    programme = forms.slug(programme)[:40].strip("-.") or "pack"
    before = program.in_order([p for p in earlier if p.program == programme])
    adrs = {id_key(i) for i in [*repository.rules, *taken, *(i for p in earlier for i in p.adrs)]}
    numbers = [int(i.rsplit("-", 1)[1]) for i in adrs if re.fullmatch(r"ADR-\d+", i)]
    gates = _gates(repository, before)
    number = max((p.number or 0 for p in before), default=0) + 1
    while f"{programme}-{number}" in {p.name.lower() for p in earlier}:
        number += 1
    return Setting(
        repository=repository,
        earlier=before,
        program=programme,
        number=number,
        gates=gates,
        adr=max(numbers, default=0) + 1,
        rules=[*(f"{r.id} — {_line(r.title or r.text)[:120]}" for r in repository.rules.values()),
               *(f"{i} — {_line(title)[:120]} (assigned by pack {p.name})" for p in before
                 for i, (title, _) in {**p.adrs, **p.invariants}.items()
                 if id_key(i) not in repository.rules)],
        may_miss=[g for g in gates if any(g in p.allow_missing_gates for p in before)],
    )  # fmt: skip


def kept(repository: Repository) -> list[Pack]:
    """The packs in the repository itself."""
    return [forms.read(path, text) for path in repository.paths if repository.wanted(path)
            and _is_pack(path, text := repository.read(path))]  # fmt: skip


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
    rules = _nearest(around.rules, spec, 60) or "none: no ID but the pack's own"
    before = [f"- pack {p.number} `{p.name}`: " + "; ".join(q.title for q in p.prompts)
              for p in around.earlier]  # fmt: skip
    return "\n\n".join([
        f"# The repository {around.repository.name}",
        f"Files:\n{_nearest(paths, spec, 150)}",
        f"Its rules (a constraint is one of these IDs):\n{rules}",
        f"Its gates: {', '.join(around.gates)}",
        "Earlier packs of this program:\n" + ("\n".join(before) or "none"),
    ])  # fmt: skip


HOW = """You plan work for coding agents. A pack is a list of prompts; each prompt is one pull
request that a small coding model writes alone, seeing only that prompt and the repository. So a
prompt is small (a file or two and their tests), says exactly which files and names, and stands on
its own. Each builds on the ones before it, which are merged by then. Take only what the plan asks
for."""
FIRST = """First the outline: the decisions this pack takes (none, when it takes none) and its
prompts in order, at most {most}."""
THEN = """Now the prompts of this outline, in this order, every section of each:
{prompts}

{adrs}

Constraints are IDs and nothing else; none when no rule binds the prompt. Tests are exact names in
this repository's own way of naming them; every test a prompt names is written in that prompt."""
ADRS = """This pack assigns these ADR numbers; each is a constraint of the prompt that writes it
down (docs/adr/<number>-<name>.md) and of those that follow it:
"""
AGAIN = """# Your last draft

{draft}

# What the check found in it

The lines are those of the pack that was made of it.

{found}

Give the whole draft again, with all of this put right and the rest as it is."""


def _asked(what: str, spec: str, around: Setting) -> str:
    return "\n\n".join([HOW, what, _seen(around, spec), f"# The plan\n\n{spec}"])


def outline(spec: str, around: Setting, ask: Ask) -> dict:
    said = ask(_asked(FIRST.format(most=MOST_PROMPTS), spec, around), OUTLINE)
    prompts = []
    for p in _list(said.get("prompts")):
        p = p if isinstance(p, dict) else {"title": p}
        objective = _line(p.get("objective"))
        if title := _line(p.get("title")) or objective[:80]:
            prompts.append({"title": title, "objective": objective})
    if not prompts:
        raise NoDraft("the writer named no prompt")
    if len(prompts) > MOST_PROMPTS:
        raise NoDraft(f"the writer needs {len(prompts)} prompts for this plan, and a pack has at "
                      f"most {MOST_PROMPTS}: one pack for each part of the plan")  # fmt: skip
    titles = [
        re.sub(r"^ADR[- ]?\d+\s*[:.—–-]*\s*", "", _line(d)) for d in _names(said.get("decisions"))
    ]
    adrs = {f"ADR-{around.adr + i:04d}": title for i, title in enumerate(filter(None, titles))}
    title = _line(said.get("title")) or around.program
    return {"title": title, "prompts": prompts, "adrs": adrs}


def assignment(spec: str, plan: dict, around: Setting) -> str:
    """What the writer is told before the first draft."""
    adrs = "\n".join(f"- {name}: {title}" for name, title in plan["adrs"].items())
    prompts = "\n".join(f"{i}. {_line(p['title'])}: {_line(p.get('objective'))}"
                        for i, p in enumerate(plan["prompts"], 1))  # fmt: skip
    told = ADRS + adrs if adrs else "This pack assigns no ADR number: name none."
    return _asked(THEN.format(prompts=prompts, adrs=told), spec, around)


def _list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _line(value) -> str:
    return " ".join(str(value or "").split())


_NONE = re.compile(
    r"(?:none|no|n/?a|nothing|null|-+|no (?:tests?|gates?|decisions?|constraints?|rules?|adrs?))"
    r"[.!]?", re.I)  # fmt: skip


def _names(value) -> list[str]:
    """A list of names, without the word that says there is none."""
    return [str(v) for v in _list(value) if _line(v) and not _NONE.fullmatch(_line(v))]


def _title(value) -> str:
    return _line(value).replace("<!--", "&lt;!--")


def _prose(value) -> str:
    """Text of the writer's, which can begin no section and close none. What stands in a
    block of code or a code span stays as it is."""
    lines = str(value or "").strip().splitlines()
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
    out += ["## Pack Completion Checklist", "", _items(said.get("checklist"), "- [ ] "), "",
            "## STOP gate", "", _prose(said.get("stop")) or "A person reads what was merged.",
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
    return found


def found_by_check(name: str, text: str, around: Setting) -> tuple[Pack, list[str]]:
    """The draft as `make pack-check` sees it with the program's earlier packs."""
    pack = forms.read(name, text)
    program.check([*around.earlier, pack], around.repository)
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
    plan = outline(spec, around, ask)
    assigns = f", assigns {', '.join(plan['adrs'])}" if plan["adrs"] else ""
    say(f"{len(plan['prompts'])} prompts{assigns}")
    told = assignment(spec, plan, around)
    schema = _draft_schema(around.gates, len(plan["prompts"]))
    question, text, found, notes = told, "", ["no draft"], []
    for turn in range(1, ROUNDS + 1):
        try:
            said = ask(question, schema)
        except NoDraft as err:
            if not text:
                raise
            found.append(f"draft {turn} did not come, this is the one before it: {err}")
            say(found[-1])
            break
        text = rendered(plan, said, around)
        pack, found = found_by_check(name, text, around)
        found = found or misread(plan, said, pack)
        notes = [note.message for note in pack.notes]
        say(f"draft {turn} of at most {ROUNDS}: " + (f"the check finds {len(found)}" if found else
                                                     "the check finds nothing"))  # fmt: skip
        if not found:
            break
        for line in found:
            say(f"  {line}")
        listed = "\n".join(f"- {line}" for line in found[:40])
        draft = json.dumps(said, ensure_ascii=False)
        question = f"{told}\n\n{AGAIN.format(draft=draft, found=listed)}"
    for note in dict.fromkeys(notes):
        say(f"note: {note}")
    return text, found


# --- a draft the check refused ------------------------------------------------------------

REFUSED = "<!-- pack-write: a draft that the check refused"


def marked(text: str, found: list[str]) -> str:
    """The draft with what is wrong with it at its end. As long as that stands there the
    next `make pack-write` counts it for no pack."""
    lines = "\n".join(f"- {line}" for line in found).replace("--", "- -")
    return (f"{text.rstrip()}\n\n{REFUSED}. Put right what it found, then take this comment "
            f"away:\n{lines}\n-->\n")  # fmt: skip


def beside(files: list[tuple[str, bytes]], say) -> tuple[list[Pack], list[str]]:
    """(the packs that lie where the new one goes, ADR numbers of those that cannot be
    read)."""
    packs, taken = [], []
    for path, data in files:
        text = data.decode(errors="replace")
        if REFUSED in text:
            say(f"{path} is a draft that the check refused: it counts for no pack")
            continue
        pack = forms.read(path, text)
        if _is_pack(path, text) and not pack.program and pack.problems:
            say(f"{path} cannot be read ({pack.problems[0].message}): only its ADR numbers count")
            taken += [i for i in ID.findall(text) if i.startswith("ADR-")]
        packs.append(pack)
    return packs, taken


# --- the writers, strongest first ---------------------------------------------------------


def from_text(text: str) -> dict:
    """The JSON object in an answer, whatever stands around it."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start = text.find("{")
    if start >= 0:
        try:
            found, _ = json.JSONDecoder().raw_decode(text[start:])
            return found
        except ValueError:
            pass
    raise NoDraft("the writer's answer is no JSON of the form it was asked for (cut off?)")


def _plain(schema):
    """The form without counts: hosted models do not take them in a schema. `write` counts."""
    if isinstance(schema, dict):
        return {k: _plain(v) for k, v in schema.items() if k not in ("minItems", "maxItems")}
    return [_plain(v) for v in schema] if isinstance(schema, list) else schema


def _chat(base: str, model: str, key: str = "", hosted: bool = False) -> Ask:
    headers = {"Authorization": f"Bearer {key}"} if key not in ("", "none") else {}

    def ask(prompt: str, schema: dict) -> dict:
        form = {"name": "pack", "strict": True, "schema": _plain(schema) if hosted else schema}
        try:
            resp = requests.post(f"{base.rstrip('/')}/chat/completions", headers=headers, json={
                "model": model, "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_schema", "json_schema": form},
                **({} if hosted else {"temperature": 0.2}),
            }, timeout=TIMEOUT_S)  # fmt: skip
            if not resp.ok:
                raise NoDraft(f"{model} did not answer ({resp.status_code}): {resp.text[:300]}")
            said = resp.json()
            choice, read = said["choices"][0], (said.get("usage") or {}).get("prompt_tokens")
            text = choice["message"]["content"] or ""
            if isinstance(text, list):  # in parts
                text = "".join(part.get("text") or "" for part in text)
        except (requests.RequestException, ValueError, LookupError, TypeError,
                AttributeError) as err:  # fmt: skip
            raise NoDraft(f"{model} did not answer: {type(err).__name__}: {err}") from err
        # a server with a small window cuts the question without a word: no plan has six
        # characters to a token
        if read and read * 6 < len(prompt):
            raise NoDraft(f"{model} read only {read} tokens of a question of {len(prompt)} "
                          "characters: give it a larger window (OLLAMA_CONTEXT_LENGTH in "
                          "deploy/.env) or a shorter plan")  # fmt: skip
        if choice.get("finish_reason") == "length":
            raise NoDraft(f"the answer of {model} was cut off at its window: a larger one is "
                          "OLLAMA_CONTEXT_LENGTH in deploy/.env; or a shorter plan")  # fmt: skip
        return from_text(text)

    return ask


def local() -> tuple[str, Ask]:
    """The agents' own model."""
    from agent.verifier import agent_endpoint

    base, model = agent_endpoint()
    return model, _chat(base, model, os.environ.get("OPENAI_API_KEY", ""))


def gateway() -> tuple[str, Ask] | None:
    """The first hosted route of the model gateway that is on, in the declared order."""
    from agent import gateway as gate

    try:
        names = gate.names()
        return (names[0], _chat(gate.url(), names[0], gate.key(), hosted=True)) if names else None
    except requests.RequestException:
        return None  # no gateway here, or none of its routes is on


def engine(name: str, checkout: str) -> tuple[str, Ask]:
    """Claude Code or Codex of this machine, reading `checkout` and changing nothing."""
    from agent.hosted import session

    def ask(prompt: str, schema: dict) -> dict:
        try:
            said = asyncio.run(
                session.run(name, prompt, checkout, purpose="pack", schema=_plain(schema))
            )
        except (session.Refused, session.Trouble) as err:
            raise NoDraft(str(err)) from err
        if said.outcome != "ok" or not isinstance(said.data, dict):
            raise NoDraft(f"{name} gave no draft ({said.outcome}): {said.text[:300]}")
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
        writer, ask = strongest(typed, args.checkout)
        near, taken = beside(others, say)
        repository.without(data.decode(errors="replace") for _, data in others)
        try:
            given = asyncio.run(_given(repository.name))
        except (OSError, asyncpg.PostgresError) as err:
            say(
                f"the packs that `make pack` was given are not counted: {err or type(err).__name__}"
            )
            given = []
        packs: dict[str, Pack] = {}
        # a pack that was given to `make pack` counts as it was given
        for pack in [*given, *near, *kept(repository)]:
            packs.setdefault(pack.name.lower(), pack)
        around = setting(name, spec, repository, list(packs.values()), taken)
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
