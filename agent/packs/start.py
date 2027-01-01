"""`make pack` and `make pack-continue`: what a person starts and lets go on (lane B, B2).

    … | python -m agent.packs start [--repo-name NAME] [--from N] [--to N] [--engine E] [--model M]
    python -m agent.packs continue --pack NAME [--anyway]

`start` reads the packs as `make pack-check` does and starts nothing that has a problem.
Then it only writes rows: the pack runner (runner.py) releases the prompts. The same file
again changes nothing; a prompt that is not released yet takes its new text, one that is
out keeps the text it went out with, and a file that says otherwise is refused as a whole.

Every write is one transaction under a lock of the table, after a look at whether the rows
are still what the decision was made on: the runner, and another person, may be at it too.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass
from itertools import zip_longest
from typing import Any

import asyncpg

from agent import repos
from agent.openbao import lease_secret
from ingest.engine_route import LOCAL, engine_named, model_fits

from . import check, checklist, forms, program, verdict
from .forge import Forge, Unreachable, work_on
from .model import Pack, Prompt
from .registry import Repository
from .release import Changed
from .runner import (
    ALIVE,
    DATABASE_URL,
    given,
    held_for,
    kept,
    look,
    needs_you,
    of_program,
    parsed,
    prompts_of,
    tally,
    unchanged,
)
from .status import ACTIVE, waits_for

DEFAULT_ROLE = "backend"


class Refused(Exception):
    """Nothing was changed; the text says why."""


@dataclass
class Typed:
    """What the command line says beside the file."""

    first: str = ""  # FROM=
    last: str = ""  # TO=
    engine: str = ""
    model: str = ""
    repository: str = ""
    strict: bool = True  # STRICT=1; without it `make pack` takes a pack with notes


def agents_model() -> str:
    from agent.verifier import AGENT_MODEL_DEFAULT

    return os.environ.get("AIDER_MODEL") or AGENT_MODEL_DEFAULT


def runs_on(pack: Pack, prompt: Prompt, engine: str, model: str) -> tuple[str, str, str]:
    """(engine, model, a model of the pack that is left out) of a prompt as the task says
    them: "" is the agents' own. What is typed (`engine`, `model`) wins over the prompt, the
    prompt over the header; a typed engine keeps the pack's model where it can run it."""
    named = pack.engine_of(prompt) or LOCAL
    runs = engine or named
    of_pack = pack.model_of(prompt)
    if not model and of_pack and (runs == named or runs != LOCAL and model_fits(runs, of_pack)):
        model = of_pack
    left = of_pack if of_pack and not model else ""
    if not model_fits(runs, model):
        raise Refused(f"prompt {prompt.number}: engine {runs} does not run `{model}`")
    if runs != LOCAL:
        return runs, model, left
    if model and model.lower() not in agents_model().lower():
        raise Refused(f"prompt {prompt.number}: the agents of this machine run {agents_model()}, "
                      f"not `{model}`. Their model is a setting (AIDER_MODEL); a hosted model "
                      "needs its engine: ENGINE=claude or ENGINE=codex")  # fmt: skip
    return "", "", left


def position(pack: Pack, number: str, what: str) -> int:
    """The place of the prompt that is numbered so: 2, P2, `Prompt 2`."""
    wanted = number.strip().lower().removeprefix("prompt").strip()
    for i, prompt in enumerate(pack.prompts, 1):
        if wanted in (prompt.number.lower(), f"p{prompt.number}".lower()):
            return i
    raise Refused(f"{what}={number}: {pack.name} has no such prompt; it has "
                  + ", ".join(p.number for p in pack.prompts))  # fmt: skip


def for_this_repository(packs: list[Pack], typed: str, here: str) -> None:
    """One repository at a time: the active one. An owner on another host may differ. A pack
    of which some prompts are for another one runs up to these, and is held there."""

    if typed and not verdict.same(typed, here):
        raise Refused(f"REPO={typed}: the active repository is {here} (make add-repo changes it)")
    for pack in packs if not typed else []:
        names = [p.repository or pack.repository for p in pack.prompts]
        if all(name and not verdict.same(name, here) for name in names):
            its = verdict.registered(names[0])
            raise Refused(f"{pack.path} is for {names[0]}, the active repository is {here}: "
                          + (f"REPO={its} to run it there" if its else "make add-repo")
                          + f", or REPO={here} to run it here")  # fmt: skip


async def _locked(conn) -> None:
    await conn.execute("LOCK TABLE packs IN SHARE ROW EXCLUSIVE MODE")


async def write(conn, repo: str, packs: list[Pack], texts: dict[str, str], typed: Typed,
                seen: dict, asks: dict | None = None) -> list[str]:  # fmt: skip
    """The rows of `packs`; -> what changed. Raises Refused, and then nothing did. `seen`:
    pack -> its red prompt, whose task was looked at. `asks`: pack -> place of a prompt that
    needs a person -> why."""
    said: list[str] = []
    given = [pack.name.lower() for pack in packs]
    places = {(pack.program, pack.number) for pack in packs if pack.number is not None}
    left = {}  # a program: a pack that leaves it
    async with conn.transaction():
        await _locked(conn)
        for pack in packs:
            row = await named(conn, repo, pack.name)
            if row and row["program"] not in ("", pack.program):
                left[row["program"]] = row
            lines = await prompts_of(conn, row["pack_id"]) if row else []
            if not any(p["task_id"] for p in lines):
                said += await _needs(conn, repo, pack, given, places, row)
            if row is None:
                said += await _new(conn, repo, pack, texts[pack.path], typed)
            else:
                said += await _again(conn, row, pack, texts[pack.path], typed,
                                     seen.get(pack.name.lower()),
                                     (asks or {}).get(pack.name.lower()))  # fmt: skip
        for pack in packs:  # each may have changed what the others wait for
            row = await named(conn, repo, pack.name)
            said += [await _go(conn, row)] if row["status"] == "waiting" else []
        for row in left.values():  # what waited for it builds on it: a person starts that
            first = await _first_waiting(conn, row)
            if first and not waits_for(await of_program(conn, row), first):
                said.append(f"{first['name']}: nothing is before it any more; make pack-continue "
                            f"PACK={first['name']}")  # fmt: skip
    return said


async def named(conn, repo: str, name: str):
    return await conn.fetchrow(
        "SELECT * FROM packs WHERE repo=$1 AND lower(name)=lower($2)", repo, name
    )


async def _needs(conn, repo: str, pack: Pack, given: list[str], places: set,
                 row=None) -> list[str]:  # fmt: skip
    """`depends_on:` of a pack of which nothing is out: a new one, or that in `row`. Within a
    program its order sees to that."""
    said = []
    for name in pack.depends_on:  # as the header of the other one may write it
        name = forms.slug(f"{pack.program}-{name}" if name.isdecimal() else name)
        if name == pack.name.lower():
            continue
        other = await named(conn, repo, name)
        place = program.place_of(name, pack.program)
        if other is None and place is not None:  # its header calls it otherwise
            other = await conn.fetchrow(
                "SELECT * FROM packs WHERE repo=$1 AND program=$2 AND number=$3 "
                "ORDER BY pack_id DESC",
                repo, pack.program, place)  # fmt: skip
        if other is None:
            if name not in given and (pack.program, place) not in places:
                said.append(f"{pack.name} depends on {name}, which was not run here")
        elif other["status"] != "passed" and not (
                pack.program and other["program"] == pack.program):  # fmt: skip
            stays = f". As it was given before, it is {_stands(row['status'])}" if row else ""
            raise Refused(f"{pack.name} depends on {other['name']}, which is "
                          f"{_stands(other['status'])}: give it when that is done, or name one "
                          f"`program:` in both, and they follow each other{stays}")  # fmt: skip
    return said


async def _new(conn, repo: str, pack: Pack, text: str, typed: Typed) -> list[str]:
    first = position(pack, typed.first, "FROM") if typed.first else 1
    until = position(pack, typed.last, "TO") if typed.last else None
    if until and until < first:
        raise Refused(f"TO={typed.last} comes before FROM={typed.first}")
    row = await conn.fetchrow(
        "INSERT INTO packs(repo, name, program, number, title, path, text, engine, model, until) "
        "VALUES($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING *",
        repo, pack.name, pack.program, pack.number, pack.title, pack.path, text, typed.engine,
        typed.model, until)  # fmt: skip
    count = len(pack.prompts) - first + 1
    said = [
        f"{pack.name}: {count} prompt{'' if count == 1 else 's'} to run"
        + (f", from prompt {pack.prompts[first - 1].number}" if first > 1 else "")
        + (f", held after prompt {pack.prompts[until - 1].number}" if until else "")
    ]
    for i, prompt in enumerate(pack.prompts, 1):
        values, left = _row(pack, prompt, typed.engine, typed.model,
                            "waiting" if i >= first else "skipped")  # fmt: skip
        if typed.first and i == first:
            values["reason"] = verdict.named(values["digest"])
        await _put(conn, row["pack_id"], i, values)
        said += [f"{pack.name}: {left}"] if left else []
    before = [r["number"] for r in await of_program(conn, row) if r["pack_id"] != row["pack_id"]]
    place = pack.number or 1
    if pack.program and place > 1 and place - 1 not in before:
        said.append(f"{pack.name} is number {place} of {pack.program}, and number {place - 1} was "
                    "not run here")  # fmt: skip
    return said


def _row(pack: Pack, prompt: Prompt, engine: str, model: str, status: str) -> tuple[dict, str]:
    """(the prompt's columns, what a person has to know about its model). Whether the engine
    runs the model of one that is left out is asked when it comes back."""
    try:
        runs, wants, left = runs_on(pack, prompt, engine, model)
    except Refused:
        if status != "skipped":
            raise
        runs, wants, left = pack.engine_of(prompt), pack.model_of(prompt), ""
    values = {"number": prompt.number, "title": prompt.title, "digest": prompt.digest(),
              "role": prompt.role or pack.role or DEFAULT_ROLE, "engine": runs, "model": wants,
              "status": status}  # fmt: skip
    return values, (f"prompt {prompt.number} asks for `{left}`, which {runs or 'local'} does not "
                    "run: it gets the engine's own model"
                    if left and status != "skipped" else "")  # fmt: skip


# what a prompt that was started before takes along to its new place
PAST = {"tries": 0, "sent": "", "issue": None, "task_id": None, "pr_number": None,
        "merged_sha": None, "reason": None, "released_at": None}  # fmt: skip


async def _put(conn, pack_id: int, at: int, values: dict) -> None:
    given = {**PAST, **values}
    names = ", ".join(given)
    places = ", ".join(f"${i}" for i in range(3, len(given) + 3))
    await conn.execute(f"INSERT INTO pack_prompts(pack_id, position, {names}) "  # noqa: S608 - names of ours
                       f"VALUES($1, $2, {places})", pack_id, at, *given.values())  # nosec B608 # fmt: skip


async def _go(conn, row) -> str:
    """Starts the pack, unless another one of its program comes first."""
    if other := waits_for(await of_program(conn, row), row):
        return f"{row['name']}: waits for the pack {other['name']}"
    await conn.execute(
        "UPDATE packs SET status='running', reason='starts', updated_at=now() WHERE pack_id=$1",
        row["pack_id"])  # fmt: skip
    return f"{row['name']}: starts"


async def _first_waiting(conn, row) -> Any:
    """Of the packs in the program of `row`."""
    return next((r for r in await of_program(conn, row) if r["status"] == "waiting"), None)


def found_again(old: list, pack: Pack) -> dict[int, Any]:
    """The rows of before by the place their prompt has in the file now: a prompt is known by
    its text, whatever its number has become, else by its title, else by its number."""
    found: dict[int, Any] = {}
    left = {p["position"]: p for p in old}
    ways = (lambda p: (p["number"].lower(), p["digest"]), lambda p: p["digest"],
            lambda p: (p["number"].lower(), p["title"]), lambda p: p["title"],
            lambda p: p["number"].lower())  # fmt: skip
    now = {at: {"number": p.number, "title": p.title, "digest": p.digest()}
           for at, p in enumerate(pack.prompts, 1)}  # fmt: skip
    for way in ways:
        by: dict[Any, Any] = {}
        for p in left.values():
            by.setdefault(way(p), p)
        for at, prompt in now.items():
            if at not in found and way(prompt) in by:
                found[at] = by.pop(way(prompt))
                del left[found[at]["position"]]
    for at, p in left.items():  # one that was started, and another stands in its place
        if at in now and p["status"] != "skipped" and (p["tries"] or p["status"] == "red"):
            found.setdefault(at, p)
    return found


async def _again(conn, row, pack: Pack, text: str, typed: Typed, seen=None,
                 asks: dict[int, str] | None = None) -> list[str]:  # fmt: skip
    """The same pack once more: up to the last prompt that is out nothing changes, what comes
    after it follows the file."""
    name, status = row["name"], row["status"]
    pack.name = name
    old = await prompts_of(conn, row["pack_id"])
    now = found_again(old, pack)
    place = {p["position"]: at for at, p in now.items()}
    red: Any = next((p for p in old if p["status"] == "red"), None)
    first, out = _from(pack, old, place, typed)
    engine, model = _typed(row, pack, typed)
    want, changes = _follow(pack, now, out, first, _begins(old, place), engine, model)
    if first:
        want[first]["reason"] = verdict.named(want[first]["digest"])
    if red and first:  # it starts again, or is left out
        if seen is None or seen["tries"] != red["tries"]:
            raise Changed(f"prompt {red['number']} of {name} was changed at this moment")
        await _over(conn, red)
    elif red:
        _red_stays(pack, red, place.get(red["position"], 0), want)
    gone = [p for p in old if p["position"] not in place]
    for p in gone:
        if p["tries"] and (p["status"] != "skipped" or p["issue"]):
            raise Refused(f"{name}: prompt {p['number']} was started before, and the file has none "
                          "of it: put it back")  # fmt: skip
    fixed = max(out, place[red["position"]]) if red and not first else out
    until, said_until = _until(row, pack, old, place, typed, max(fixed, first), fixed)
    changes += [f"prompt {p['number']} is gone" for p in gone]
    if status == "passed" and (changes or until != row["until"]):
        raise Refused(f"{name} has run and its STOP gate is passed: what comes now is a new pack, "
                      "with a name and a number of its own")  # fmt: skip
    if status in ACTIVE and pack.program and pack.program != row["program"]:
        await _alone(conn, row, pack.program)
    said = list(changes)
    if (engine, model) != (row["engine"], row["model"]) and not any(" runs on " in c for c in said):
        said.append(f"what starts from now on runs {f'on {engine}' if engine else f'`{model}`'}"
                    + (f", {model}" if engine and model else ""))  # fmt: skip
    if not said and row["text"] != text:
        said = ["the text around the prompts is taken as it is now"]
    await conn.execute(
        "UPDATE packs SET text=$2, path=$3, title=$4, program=$5, number=$6, engine=$7, model=$8, "
        "until=$9 WHERE pack_id=$1",
        row["pack_id"], text, pack.path, pack.title, pack.program, pack.number, engine, model,
        until)  # fmt: skip
    await conn.execute("DELETE FROM pack_prompts WHERE pack_id=$1 AND position > $2",
                       row["pack_id"], out)  # fmt: skip
    for at, values in want.items():
        await _put(conn, row["pack_id"], at, values)
    if red and first:
        said.append(_starts_again(pack, place.get(red["position"], 0), first, want))
    said += said_until
    if status == "waiting":  # what else there is to say of it, `write` says
        return [f"{name}: {line}" for line in said]
    after = next((at for at, values in want.items() if values["status"] == "waiting"), 0)
    held = until is not None and after > until
    asked = after in (asks or {}) and not verdict.settled(want[after])
    stays = bool(asked and status == "held" and (row["reason"] or "").startswith(
        held_for(want[after]["number"])))  # fmt: skip
    looked_at = [[(i.name, checklist.names_of(i.name, p)) for i in p.checklist]
                 + [p.allow_missing_gates] for p in (parsed(row), pack)]  # fmt: skip
    if ((red and first) or status == "gate" and (after or looked_at[0] != looked_at[1])
            or status == "held" and not held and not stays):  # fmt: skip
        await _goes_on(conn, row)
        said += [] if held else ["goes on"]
    if stays and asks:
        said.append(f"it stays held: {held_for(want[after]['number'])} {asks[after]}")
    if held and said and not said_until:
        said.append(f"TO= holds it {_after(pack, until or 0)}")
    said = said or [f"nothing changed; it is {_stands(status)}"]
    return [f"{name}: {line}" for line in said]


def _typed(row, pack: Pack, typed: Typed) -> tuple[str, str]:
    """ENGINE= and MODEL=, now or before. A model belongs to the engine it was typed for."""
    if row["status"] == "passed":
        return row["engine"], row["model"]
    engine = typed.engine or row["engine"]
    same = engine in (row["engine"], row["engine"] or pack.engine or LOCAL)
    return engine, typed.model or (row["model"] if same else "")


def _follow(pack: Pack, now: dict[int, Any], out: int, first: int, begins: int, engine: str,
            model: str) -> tuple[dict[int, dict], list[str]]:  # fmt: skip
    """(the prompts behind the place `out` as the file has them now, what is new of them)"""
    want, said, notes = {}, [], []
    for at, prompt in enumerate(pack.prompts[out:], out + 1):
        was = now.get(at)
        if was and not first:
            state = was["status"]
        else:
            state = "waiting" if at >= (first or begins) else "skipped"
        want[at], note = _row(pack, prompt, engine, model, state)
        want[at] |= {k: was[k] for k in PAST} if was else PAST
        if was and want[at]["tries"] and state == "waiting" and was["digest"] != want[at]["digest"]:
            want[at]["reason"] = verdict.NEW_TEXT
        said += _change(was, want[at])
        notes += [note] if note else []
    return want, [*said, *(notes if said else [])]


def _starts_again(pack: Pack, at: int, first: int, want: dict[int, dict]) -> str:
    """What FROM= does to the red prompt, which stands at `at` now."""
    runs = f" on {want[first]['engine']}" if want[first]["engine"] else ""
    if first == at:
        return f"prompt {pack.prompts[at - 1].number} starts again, as a new task{runs}"
    after = f", prompt {pack.prompts[at - 1].number} starts again after it" if first < at else ""
    return f"goes on with prompt {pack.prompts[first - 1].number}{runs}{after}"


async def _over(conn, line) -> None:
    """In a transaction: the task of a red prompt is over still. `make dlq-replay` takes the
    row for itself, and asks in turn whether the prompt has gone on (release.gone_on)."""
    status = await conn.fetchval("SELECT status FROM tasks WHERE task_id=$1 FOR SHARE",
                                 line["task_id"])  # fmt: skip
    if status in ALIVE:
        raise Changed(f"the task of prompt {line['number']} was started again at this moment")


async def _alone(conn, row, name: str) -> None:
    """A pack that has begun joins a program only when none of it is at work."""
    other = await conn.fetchrow(
        "SELECT name, status FROM packs WHERE repo=$1 AND program=$2 AND pack_id <> $3 AND "
        "status = ANY($4::text[])", row["repo"], name, row["pack_id"], list(ACTIVE))  # fmt: skip
    if other:
        raise Refused(f"{row['name']} has begun, and {other['name']} of the program {name} is "
                      f"{_stands(other['status'])}: one at a time. Leave `program:` as it was "
                      "until one of them is done")  # fmt: skip


def _out(old: list) -> int:
    """The place of the last prompt that is released or merged."""
    return max((p["position"] for p in old if p["status"] in ("released", "merged")), default=0)


def _from(pack: Pack, old: list, place: dict[int, int], typed: Typed) -> tuple[int, int]:
    """(FROM= as a place, that of the last prompt that is out). Behind what is out, FROM=
    names the first prompt to run: a red one starts again, or is left out. 0: it is not
    typed, or says once more where the pack began."""
    first, out = position(pack, typed.first, "FROM") if typed.first else 0, _out(old)
    _kept(pack, old[:out], place)
    if first > out:
        return first, out
    if first and first != next(p["position"] for p in old if p["status"] != "skipped"):
        raise Refused(f"{pack.name}: FROM={typed.first}: prompt {old[out - 1]['number']} is "
                      "released already")  # fmt: skip
    return 0, out


def _red_stays(pack: Pack, red, at: int, want: dict[int, dict]) -> None:
    """Without FROM= a red prompt, which stands at `at` now, is what it was, and nothing is
    to run before it. What is left out there follows the file."""
    is_red = f"{pack.name}: prompt {red['number']} is red, and"
    if not at:
        raise Refused(f"{is_red} gone from the file: put it back, and leave it out with make "
                      f"pack-continue PACK={pack.name} ANYWAY=1")  # fmt: skip
    new = pack.prompts[at - 1]
    first = next((i for i, values in want.items() if values["status"] != "skipped"), at)
    if first < at:
        what, does = "another before it", "begins with that"
    elif (new.number, new.digest()) != (red["number"], red["digest"]):
        what, does = "another text in its place", "starts it again with that"
    else:
        return
    back = ", ".join(values["number"] for i, values in want.items()
                     if i > first and values["status"] == "skipped")  # fmt: skip
    raise Refused(f"{is_red} the file has {what}: FROM={want[first]['number']} {does}"
                  + (f", and brings back prompt {back}" if back else ""))  # fmt: skip


def _begins(old: list, place: dict[int, int]) -> int:
    """The place of the first prompt to run where FROM= left out those before it: what the
    file gets among them is left out too. 0: nothing is."""

    def by_from(p) -> bool:  # the others that are left out were started
        return p["status"] == "skipped" and not p["tries"]

    there = [(place[p["position"]], p) for p in old if p["position"] in place]
    if not by_from(old[0]) or not there:
        return 0
    return min((at for at, p in there if not by_from(p)), default=max(there)[0] + 1)


def _kept(pack: Pack, rows: list, place: dict[int, int]) -> None:
    """Up to the last prompt that is out the file says what it said, of those that were left
    out as well: nothing that stands there is released any more."""
    for p, new in zip_longest(rows, pack.prompts[: len(rows)]):
        if new is None or (new.number, new.digest()) != (p["number"], p["digest"]):
            there = place.get(p["position"]) if new else None  # where the file has it
            raise Refused(f"{pack.name}: {_differs(rows, p, new, there)}")


def _differs(rows: list, p, new: Any, there: int | None) -> str:
    last = next(q for q in rows[p["position"] - 1 :] if q["status"] in ("released", "merged"))
    before = {"skipped": "left out", "waiting": "waiting", "red": "red"}.get(p["status"])
    before = f"{before} before prompt {last['number']}, " if before else ""
    is_ = "merged" if last["status"] == "merged" else "at work"
    what = f"prompt {p['number']}, {before}which is {is_}"
    if there is None:
        return f"{what}, is gone from the file: put it back"
    if there != p["position"]:
        return f"the file has “{new.title}” in the place of {what}: what is new goes after it"
    if new.digest() == p["digest"]:
        return f"{what}, is numbered {new.number} in the file: it keeps its number"
    return (f"the file has another text for {what}. What stands up to there is not changed any "
            "more: put its text back, and write what is to be different as a new prompt after "
            "it")  # fmt: skip


def _until(row, pack: Pack, old: list, place: dict[int, int], typed: Typed, reached: int,
           fixed: int) -> tuple[int | None, list[str]]:  # fmt: skip
    """TO=, as typed now or before: the place of the last prompt to release, and what there
    is to say of it. 0: hold before the first."""
    kept, said = row["until"], []
    if kept and kept not in place:  # its prompt is gone: after the last before it
        lost = old[kept - 1]["number"]
        kept = max((at for was, at in place.items() if was < kept), default=0)
        said = [f"prompt {lost}, where TO= holds, is gone: held {_after(pack, kept)}"]
    elif kept:
        kept = place[kept]
    until = position(pack, typed.last, "TO") if typed.last else kept
    if until == kept or row["status"] == "passed":
        return kept, said
    if until >= reached:
        return until, [f"held {_after(pack, until)}"]
    if len(pack.prompts) > fixed:
        raise Refused(f"{pack.name}: TO={typed.last} comes before prompt "
                      f"{pack.prompts[max(reached, 1) - 1].number}")  # fmt: skip
    return kept, said  # all are out: there is nothing to hold, now or later


def _after(pack: Pack, at: int) -> str:
    return f"after prompt {pack.prompts[at - 1].number}" if at else "before the first prompt"


def _stands(status: str) -> str:
    return {"gate": "at its STOP gate", "passed": "done, and its STOP gate is passed",
            "waiting": "waiting for its turn"}.get(status, status)  # fmt: skip


def _change(old: Any, want: dict) -> list[str]:
    """What is new about a prompt that is not out."""
    number, out = want["number"], want["status"] == "skipped"
    if old is None:
        return [f"prompt {number} is new" + (", and left out: the pack begins after it" if out
                                             else "")]  # fmt: skip
    said = []
    if old["number"] != number:
        said.append(f"was prompt {old['number']}")
    if old["digest"] != want["digest"]:
        said.append("takes its new text")
    if out:
        if old["status"] != "skipped":
            said.append("is left out")
        elif said:
            said.append(f"stays left out: FROM={number} brings it back")
        return [f"prompt {number} {words}" for words in said]
    if old["status"] == "skipped":
        said.append("is back")
    if any(old[k] != want[k] for k in ("engine", "model", "role")):
        model = f", {want['model']}" if want["model"] else ""
        runs = want["engine"] or "the agents of this machine"
        said.append(f"runs on {runs}{model}, as {want['role']}")
    return [f"prompt {number} {words}" for words in said]


async def _goes_on(conn, row) -> None:
    # the runner closes the needs-human issue, `issue`
    await conn.execute("UPDATE packs SET status='running', reason='goes on', checklist='[]', "
                       "updated_at=now() WHERE pack_id=$1", row["pack_id"])  # fmt: skip


# --- the two commands ---------------------------------------------------------------------


async def start(files, repository: Repository, typed: Typed, conn, forge) -> int:
    for path, data in files:
        if b"\0" in data:  # the database holds no such text
            raise Refused(f"{path} holds a NUL byte: no text, or not in UTF-8")
    packs = check.read_all(files, typed.strict)
    texts = {path: data.decode(errors="replace") for path, data in files}
    names = {p.name.lower() for p in packs}
    programs = {p.program for p in packs}
    if len(packs) > 1:
        if typed.first or typed.last:
            raise Refused("FROM= and TO= go with one pack")
        if len(names) < len(packs):
            raise Refused("two of the packs have the same name")
        if len(programs) > 1 or not all(programs):
            named_ = ", ".join(f"{p.path}: {p.program or 'none'}" for p in packs)
            raise Refused("several packs run one after the other when their headers name one "
                          f"`program:` and their `number:` in it ({named_}). Or give each by "
                          "itself, when the one before is done")  # fmt: skip
    rows = [r for r in await conn.fetch(
        "SELECT * FROM packs WHERE repo=$1 AND program = ANY($2::text[]) AND program <> ''",
        forge.repo, list(programs)) if r["name"].lower() not in names]  # fmt: skip
    repository.without([*texts.values(), *(given(r["text"])[0] for r in rows)])
    before = [parsed(r) for r in rows]
    program.check(program.in_order(before), repository)
    known = {(p.name, x.message) for p in before for x in p.problems}
    earlier = [parsed(r) for r in rows]
    program.check(program.in_order([*earlier, *packs]), repository, every=True)
    # what is only wrong with these packs beside them
    new = [x for p in earlier for x in p.problems if (p.name, x.message) not in known]
    if any(p.problems for p in packs) or new:
        check.show(packs, repository)
        for problem in new:
            print(f"with what was given before: {problem}")
        print("pack: nothing was started")
        return 1
    for_this_repository(packs, typed.repository, forge.repo)
    asks = {}
    for pack in packs:
        names = {pack.repository, *(p.repository for p in pack.prompts)} - {""}
        pack.placed = bool(typed.repository) and (pack.makes_repository or any(
            not verdict.same(name, forge.repo) for name in names))  # fmt: skip
        why = {at: verdict.person_for(pack, p, repository, forge.repo)
               for at, p in enumerate(pack.prompts, 1)}  # fmt: skip
        asks[pack.name.lower()] = {at: "; ".join(said) for at, said in why.items() if said}
        for note in pack.notes:
            print(f"note: {note}")
    texts = {pack.path: kept(texts[pack.path], pack) for pack in packs}
    seen = {pack.name.lower(): await _red(conn, forge, pack, typed) for pack in packs}
    for line in await write(conn, forge.repo, packs, texts, typed, seen, asks):
        print(line)
    for pack in packs:
        for line in await _stops(conn, forge.repo, pack, asks[pack.name.lower()]):
            print(line)
    return 0


async def _stops(conn, repo: str, pack: Pack, asks: dict[int, str]) -> list[str]:
    """Where a pack that runs now will wait for a person."""
    row = await named(conn, repo, pack.name)
    if not asks or row is None or row["status"] not in ("running", "waiting"):
        return []
    waiting = [p for p in await prompts_of(conn, row["pack_id"]) if p["status"] == "waiting"]
    ahead = [p for p in waiting if p["position"] in asks and not verdict.settled(p)
             and p["position"] <= (row["until"] or p["position"])]  # fmt: skip
    if not ahead:
        return []
    more = f" (and {len(ahead) - 1} more further on)" if len(ahead) > 1 else ""
    return [f"{pack.name}: runs up to prompt {ahead[0]['number']}, and is held before it: "
            f"{held_for(ahead[0]['number'])} {asks[ahead[0]['position']]}{more}"]  # fmt: skip


async def _red(conn, forge, pack: Pack, typed: Typed):
    """The red prompt that FROM= starts again or leaves out, when it is still red."""
    row = await named(conn, forge.repo, pack.name) if typed.first else None
    lines = await prompts_of(conn, row["pack_id"]) if row else []
    red = next((p for p in lines if p["status"] == "red"), None)
    if red and red["task_id"] and position(pack, typed.first, "FROM") > _out(lines):
        state, why, _ = await look(conn, forge, red)
        if state != "red":
            raise Refused(f"{pack.name}: prompt {red['number']} is not red any more ({why}): "
                          f"make pack-continue PACK={pack.name} goes on from there")  # fmt: skip
    return red


async def go_on(conn, forge, name: str, anyway: bool = False, ask=None) -> int:
    """`make pack-continue PACK=`: past a STOP gate, a red prompt or a TO=."""
    row = await named(conn, forge.repo, name)
    if row is None:
        rows = await conn.fetch(
            "SELECT repo, name FROM packs WHERE status <> 'passed' OR lower(name)=lower($1) "
            "ORDER BY pack_id", name)  # fmt: skip
        other = [r["repo"] for r in rows if r["name"].lower() == name.lower()]
        if other and other[0] != forge.repo and other[0] in repos.served():
            work_on(other[0])  # lane C: it is served beside this one
            return await go_on(conn, Forge(forge.token), name, anyway, ask)
        there = [r["name"] for r in rows if r["repo"] == forge.repo]
        raise Refused(
            f"the pack `{name}` is on {other[0]}, and the active repository is {forge.repo}: make "
            "add-repo switches back" if other else f"no pack `{name}` on {forge.repo}"
            + (f"; there are {', '.join(there)}" if there else ""))  # fmt: skip
    name, status = row["name"], row["status"]
    if status == "waiting":  # the pack behind a gate: the gate is what is passed
        other = waits_for(await of_program(conn, row), row)
        if other and other["status"] == "gate":
            print(f"{name} waits behind the STOP gate of {other['name']}")
            return await go_on(conn, forge, other["name"], anyway, ask)
        if other:
            why = f": {other['reason']}" if other["reason"] else ""
            raise Refused(f"{name} waits for the pack {other['name']}, which is "
                          f"{_stands(other['status'])}{why}")  # fmt: skip
        said = await _written(conn, row, None, lambda: _go(conn, row))
    elif status == "running":
        said = f"{name} is running: {row['reason'] or ''}"
    elif status == "held":
        said = await _past_held(conn, forge, row, anyway)
    elif status == "red":
        said = await _past_red(conn, forge, row, anyway)
    elif status == "gate":
        said = await _past_gate(conn, forge, row, anyway, ask)
    else:
        said = await _written(conn, row, None, lambda: _next(conn, row))
    print(said)
    return 0


async def _written(conn, row, line, change):
    """`change`, if the pack and its prompt are still what the decision was made on."""
    async with conn.transaction():
        await _locked(conn)
        await unchanged(conn, row, line)
        return await change()


async def _past_held(conn, forge, row, anyway: bool) -> str:
    """Past a TO=, or a prompt that an agent cannot do: when it can by now, or behind it."""
    lines = await prompts_of(conn, row["pack_id"])
    line = next((p for p in lines if p["status"] == "waiting"), None)
    if line is None or not (row["reason"] or "").startswith(held_for(line["number"])):
        return await _written(conn, row, None, lambda: _lifted(conn, row))
    if not anyway and (why := needs_you(parsed(row), line, forge)):
        raise Refused(
            f"{row['name']}: prompt {line['number']} needs you still: {why}\n  ANYWAY=1 goes on "
            f"behind it, when you have done its work yourself; make pack FILE=<the pack> "
            f"FROM={line['number']} gives it to an agent all the same")  # fmt: skip

    async def change() -> str:
        if anyway:
            await conn.execute(
                "UPDATE pack_prompts SET status='skipped', reason='done by a person' "
                "WHERE pack_id=$1 AND position=$2", row["pack_id"], line["position"])  # fmt: skip
        await _goes_on(conn, row)
        said = f"behind prompt {line['number']}" if anyway else f"with prompt {line['number']}"
        return f"{row['name']}: goes on {said}"

    return await _written(conn, row, line, change)


async def _lifted(conn, row) -> str:
    await conn.execute("UPDATE packs SET until=NULL WHERE pack_id=$1", row["pack_id"])
    await _goes_on(conn, row)
    return f"{row['name']}: goes on"


async def _next(conn, row) -> str:
    """The pack that waits behind this one, which is passed."""
    if first := await _first_waiting(conn, row):
        return await _go(conn, first)
    more = ": make pack FILE=<the next of its program>" if row["program"] else ""
    return f"no pack waits behind {row['name']}{more}"


async def _past_gate(conn, forge, row, anyway: bool, ask) -> str:
    name, items = row["name"], json.loads(row["checklist"])

    def open_() -> list[dict]:
        return [i for i in items if i["state"] in (checklist.UNMET, checklist.UNKNOWN)]

    if open_() and not anyway:
        print(f"{name}: what was not met is looked at again", flush=True)
        items = await asyncio.to_thread(
            checklist.evaluate, parsed(row), row["base_sha"], forge, ask
        )
        await _written(conn, row, None, lambda: conn.execute(
            "UPDATE packs SET checklist=$2::jsonb, reason=$3 WHERE pack_id=$1",
            row["pack_id"], json.dumps(items), f"checklist: {tally(items)}"))  # fmt: skip
        if still := open_():
            raise Refused("\n  ".join([
                f"{len(still)} of the checklist of {name} {'is' if len(still) == 1 else 'are'} not "
                "met or not looked at (ANYWAY=1 passes the gate all the same):",
                *(f"{i['text']} — {i['said']}" for i in still)]))  # fmt: skip

    async def passed() -> str:
        await conn.execute("UPDATE packs SET status='passed', reason=NULL WHERE pack_id=$1",
                           row["pack_id"])  # fmt: skip
        return f"{name}: its STOP gate is passed\n{await _next(conn, row)}"

    return await _written(conn, row, None, passed)


async def _past_red(conn, forge, row, anyway: bool) -> str:
    line = next((p for p in await prompts_of(conn, row["pack_id"]) if p["status"] == "red"), None)
    if line is None:
        raise Refused(f"{row['name']} is red and no prompt of it is: make pack FILE=<the pack>")
    state, why = "red", ""
    if line["task_id"]:
        state, why, _ = await look(conn, forge, line)

    async def change() -> str:
        said = why
        if state == "red":
            await _over(conn, line)
        if state == "red" and not anyway:
            pack = parsed(row)
            values, _ = _row(pack, pack.prompts[line["position"] - 1], row["engine"], row["model"],
                             "waiting")  # fmt: skip
            await conn.execute("UPDATE pack_prompts SET status='waiting', reason=NULL, role=$3, "
                               "engine=$4, model=$5 WHERE pack_id=$1 AND position=$2",
                               row["pack_id"], line["position"],
                               *(values[k] for k in ("role", "engine", "model")))  # fmt: skip
            runs = f" on {values['engine']}" if values["engine"] else ""
            said = f"prompt {line['number']} starts again, as a new task{runs}"
        else:  # left out; or a person merged it, or put it right: the runner looks again
            await conn.execute("UPDATE pack_prompts SET status=$3, reason=$4 "
                               "WHERE pack_id=$1 AND position=$2", row["pack_id"], line["position"],
                               "skipped" if state == "red" else "released", why)  # fmt: skip
            said = f"without prompt {line['number']}" if state == "red" else why
        await _goes_on(conn, row)
        return f"{row['name']}: goes on: {said}"

    return await _written(conn, row, line, change)


async def _connected(work) -> int:
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        return await work(conn)
    except Changed as err:
        print(f"pack: {err}, nothing was done: make pack-status, and type it again",
              file=sys.stderr)  # fmt: skip
    except (Refused, Unreachable) as err:
        print(f"pack: {err}", file=sys.stderr)
    except asyncpg.UndefinedTableError:
        print("pack: the database has no table of packs yet: make start", file=sys.stderr)
    finally:
        await conn.close()
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pack", description=__doc__)
    check.add_input(parser)
    parser.add_argument("--repo-name", default="")
    parser.add_argument("--from", dest="first", default="")
    parser.add_argument("--to", dest="last", default="")
    parser.add_argument("--engine", default="")
    parser.add_argument("--model", default="")
    args = parser.parse_args(argv)
    engine = engine_named(args.engine) if args.engine else ""
    if engine is None:
        print(f"pack: no engine `{args.engine}`: local, claude or codex", file=sys.stderr)
        return 1
    args.active = True
    files, repository = check.taken(args)
    if not files or repository is None:
        print("pack: no pack given", file=sys.stderr)
        return 2
    typed = Typed(args.first, args.last, engine, args.model, args.repo_name, check.is_strict())
    forge = Forge(lease_secret("forgejo"))
    return asyncio.run(_connected(lambda conn: start(files, repository, typed, conn, forge)))


def continue_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pack-continue")
    parser.add_argument("--pack", required=True)
    parser.add_argument("--anyway", action="store_true")
    args = parser.parse_args(argv)
    forge = Forge(lease_secret("forgejo"))
    return asyncio.run(_connected(lambda conn: go_on(conn, forge, args.pack, args.anyway)))
