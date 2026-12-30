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
from typing import Any

import asyncpg

from agent.openbao import lease_secret
from ingest.engine_route import LOCAL, engine_named, model_fits

from . import check, checklist, program
from .forge import Forge, Unreachable
from .model import Pack, Prompt
from .registry import Repository
from .release import Changed
from .runner import DATABASE_URL, look, of_program, parsed, prompts_of, tally, unchanged

DEFAULT_ROLE = "backend"
OUT = ("released", "merged", "red")  # a prompt that has a task
ACTIVE = ("running", "red", "held", "gate")  # a pack that has begun and is not passed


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
    """One repository at a time: the active one. An owner on another host may differ."""

    def same(name: str) -> bool:
        return name.rsplit("/", 1)[-1].lower() == here.rsplit("/", 1)[-1].lower()

    if typed and not same(typed):
        raise Refused(f"REPO={typed}: the active repository is {here} (make add-repo changes it)")
    for pack in packs if not typed else []:
        for name in (pack.repository, *(p.repository for p in pack.prompts)):
            if name and not same(name):
                raise Refused(f"{pack.path} is for {name}, the active repository is {here}: make "
                              f"add-repo, or REPO={here} to run it here")  # fmt: skip


async def _locked(conn) -> None:
    await conn.execute("LOCK TABLE packs IN SHARE ROW EXCLUSIVE MODE")


async def write(
    conn, repo: str, packs: list[Pack], texts: dict[str, str], typed: Typed, seen: dict
) -> list[str]:
    """The rows of `packs`; -> what changed. Raises Refused, and then nothing did. `seen`:
    pack -> its red prompt, whose task was looked at."""
    said: list[str] = []
    async with conn.transaction():
        await _locked(conn)
        for pack in packs:
            row = await named(conn, repo, pack.name)
            if row is None:
                said += await _new(conn, repo, pack, texts[pack.path], typed)
            else:
                said += await _again(conn, row, pack, texts[pack.path], typed,
                                     seen.get(pack.name.lower()))  # fmt: skip
    return said


async def named(conn, repo: str, name: str):
    return await conn.fetchrow(
        "SELECT * FROM packs WHERE repo=$1 AND lower(name)=lower($2)", repo, name
    )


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
        await _put(conn, row["pack_id"], i, values)
        said += [f"{pack.name}: {left}"] if left else []
    before = [r["number"] for r in await of_program(conn, row) if r["pack_id"] != row["pack_id"]]
    place = pack.number or 1
    if pack.program and place > 1 and place - 1 not in before:
        said.append(f"{pack.name} is number {place} of {pack.program}, and number {place - 1} was "
                    "not run here")  # fmt: skip
    return said + [await _go(conn, row)]


def _row(pack: Pack, prompt: Prompt, engine: str, model: str, status: str) -> tuple[dict, str]:
    """(the prompt's columns, what a person has to know about its model)."""
    runs, wants, left = runs_on(pack, prompt, engine, model)
    values = {"number": prompt.number, "title": prompt.title, "digest": prompt.digest(),
              "role": prompt.role or pack.role or DEFAULT_ROLE, "engine": runs, "model": wants,
              "status": status}  # fmt: skip
    return values, (f"prompt {prompt.number} asks for `{left}`, which {runs or 'local'} does not "
                    "run: it gets the engine's own model" if left else "")  # fmt: skip


async def _put(conn, pack_id: int, at: int, values: dict) -> None:
    """The prompt at this place. One that was started before keeps its earlier issue, task
    and pull request, which are closed when it goes out again."""
    await conn.execute(
        "INSERT INTO pack_prompts(pack_id, position, number, title, digest, role, engine, model, "
        "status) VALUES($1, $2, $3, $4, $5, $6, $7, $8, $9) ON CONFLICT (pack_id, position) DO "
        "UPDATE SET number=$3, title=$4, digest=$5, role=$6, engine=$7, model=$8, status=$9, "
        "reason=NULL",
        pack_id, at, *values.values())  # fmt: skip


async def _go(conn, row) -> str:
    """Starts the pack, unless an earlier one of its program is not passed or a later one
    has begun: one at a time, each on what the one before has merged."""
    before = True
    for other in await of_program(conn, row):
        if other["pack_id"] == row["pack_id"]:
            before = False
        elif (before and other["status"] != "passed") or other["status"] in ACTIVE:
            why = f"waits for the pack {other['name']}"
            await conn.execute("UPDATE packs SET reason=$2, updated_at=now() WHERE pack_id=$1",
                               row["pack_id"], why)  # fmt: skip
            return f"{row['name']}: {why}"
    await conn.execute(
        "UPDATE packs SET status='running', reason='starts', updated_at=now() WHERE pack_id=$1",
        row["pack_id"])  # fmt: skip
    return f"{row['name']}: starts"


async def _again(conn, row, pack: Pack, text: str, typed: Typed, seen=None) -> list[str]:
    """The same pack once more: what is out stays as it is, what waits follows the file."""
    name = pack.name = row["name"]
    old: dict[int, Any] = {p["position"]: p for p in await prompts_of(conn, row["pack_id"])}
    begun = {at: p for at, p in old.items() if p["status"] in OUT}
    red: Any = next((p for p in begun.values() if p["status"] == "red"), None)
    first = _first(pack, old, red, typed)
    over = red is not None and first >= red["position"]  # it starts again, or is left out
    if over and (seen is None or seen["tries"] != red["tries"]):
        raise Changed(f"prompt {red['number']} of {name} was changed at this moment")
    fixed = red["position"] - 1 if over else max(begun, default=0)
    _kept(pack, [p for at, p in begun.items() if at <= fixed])
    if 0 < first <= fixed:
        raise Refused(f"{name}: FROM={typed.first}: prompt {pack.prompts[fixed - 1].number} is "
                      "released already")  # fmt: skip
    until = _until(row, pack, old, typed, max(fixed, first))
    engine = typed.engine or row["engine"]
    # a model that was typed belongs to the engine that was typed with it
    model = typed.model or (row["model"] if engine == row["engine"] else "")
    want, left = {}, []
    for at, prompt in enumerate(pack.prompts[fixed:], fixed + 1):
        skip = at < first if first else at in old and old[at]["status"] == "skipped"
        want[at], note = _row(pack, prompt, engine, model, "skipped" if skip else "waiting")
        left += [note] if note else []
    for at, p in old.items():
        if at > len(pack.prompts) and p["tries"]:
            raise Refused(f"{name}: prompt {p['number']} was started before, and the file has none "
                          "in its place: put it back")  # fmt: skip
    changes = [c for at in sorted({*want, *old}) if at > fixed
               for c in _change(old.get(at), want.get(at))]  # fmt: skip
    if row["status"] == "passed" and (changes or until != row["until"]):
        raise Refused(f"{name} has run and its STOP gate is passed: what comes now is a new pack, "
                      "with a name and a number of its own")  # fmt: skip
    said = [*changes, *(left if changes else [])]
    if not said and row["text"] != text:
        said = ["the text around the prompts is taken as it is now"]
    now = await conn.fetchrow(
        "UPDATE packs SET text=$2, path=$3, title=$4, program=$5, number=$6, engine=$7, model=$8, "
        "until=$9 WHERE pack_id=$1 RETURNING *",
        row["pack_id"], text, pack.path, pack.title, pack.program, pack.number, engine, model,
        until)  # fmt: skip
    if changes or over:
        await conn.execute("DELETE FROM pack_prompts WHERE pack_id=$1 AND position > $2",
                           row["pack_id"], len(pack.prompts))  # fmt: skip
        for at, values in want.items():
            await _put(conn, row["pack_id"], at, values)
    if over:
        again = first == red["position"]
        said.append(f"prompt {pack.prompts[first - 1].number} starts again, as a new task" if again
                    else f"goes on without prompt {red['number']}")  # fmt: skip
    if until and until != row["until"]:
        said.append(f"held after prompt {pack.prompts[until - 1].number}")
    status = row["status"]
    if status == "waiting":
        return [f"{name}: {line}" for line in said] + [await _go(conn, now)]
    items = [[i.name for i in p.checklist] for p in (parsed(row), pack)]
    if (over or status == "gate" and (changes or items[0] != items[1])
            or status == "held" and (changes or until != row["until"])):  # fmt: skip
        await _goes_on(conn, row)
        said.append("goes on")
    return [f"{name}: {line}" for line in said or [f"nothing changed; it is {_stands(status)}"]]


def _first(pack: Pack, old: dict, red, typed: Typed) -> int:
    """FROM= as a place; 0: not typed, or where the pack began: the same command again."""
    if not typed.first:
        return 0
    first = position(pack, typed.first, "FROM")
    began = min((at for at, p in old.items() if p["status"] != "skipped"), default=0)
    return 0 if first == began and not (red and red["position"] == first) else first


def _kept(pack: Pack, begun: list) -> None:
    """What is released is not changed any more."""
    for p in begun:
        new = pack.prompts[p["position"] - 1] if p["position"] <= len(pack.prompts) else None
        if new and new.digest() == p["digest"]:
            continue
        if p["status"] == "red":
            raise Refused(
                f"{pack.name}: prompt {p['number']} is red, and the file has "
                + (f"another text in its place: FROM={new.number} starts it again with that" if new
                   else "none in its place: put one there, or go on without it: make pack-continue "
                        f"PACK={pack.name} ANYWAY=1"))  # fmt: skip
        raise Refused(f"{pack.name}: the file has another text for prompt {p['number']}, which is "
                      f"{'merged' if p['status'] == 'merged' else 'at work'}. What is released is "
                      "not changed any more: put its text back, and write what is to be different "
                      "as a new prompt after it")  # fmt: skip


def _until(row, pack: Pack, old: dict, typed: Typed, reached: int) -> int | None:
    """TO=, as typed now or before: the place of the last prompt to release."""
    if typed.last:
        until = position(pack, typed.last, "TO")
        if until >= reached or until == row["until"]:
            return until
        if any(p["status"] in ("waiting", "red") for p in old.values()):
            raise Refused(f"{pack.name}: TO={typed.last} comes before prompt "
                          f"{pack.prompts[reached - 1].number}")  # fmt: skip
        return row["until"]  # all are out: there is nothing to hold
    if row["until"] is None:
        return None
    held = old[row["until"]]["number"] if row["until"] in old else ""
    return next((i for i, p in enumerate(pack.prompts, 1) if p.number == held),
                min(row["until"], len(pack.prompts)))  # fmt: skip


def _stands(status: str) -> str:
    return {"gate": "at its STOP gate", "passed": "done, and its STOP gate is passed",
            "waiting": "waiting for its turn"}.get(status, status)  # fmt: skip


def _change(old: Any, want: Any) -> list[str]:
    """What is new about a prompt that is not out."""
    if want is None:
        return [f"prompt {old['number']} is gone"]
    if old is None:
        return [f"prompt {want['number']} is new"]
    said = []
    if old["digest"] != want["digest"]:
        said.append("takes its new text")
    if (old["status"] == "skipped") != (want["status"] == "skipped") and old["status"] != "red":
        said.append("is back" if old["status"] == "skipped" else "is skipped")
    if any(old[k] != want[k] for k in ("engine", "model", "role")):
        model = f", {want['model']}" if want["model"] else ""
        runs = want["engine"] or "the agents of this machine"
        said.append(f"runs on {runs}{model}, as {want['role']}")
    return [f"prompt {want['number']} {words}" for words in said]


async def _goes_on(conn, row) -> None:
    # the runner closes the needs-human issue, `issue`
    await conn.execute("UPDATE packs SET status='running', reason='goes on', checklist='[]', "
                       "updated_at=now() WHERE pack_id=$1", row["pack_id"])  # fmt: skip


# --- the two commands ---------------------------------------------------------------------


async def start(files, repository: Repository, typed: Typed, conn, forge) -> int:
    packs = check.read_all(files)
    texts = {path: data.decode(errors="replace") for path, data in files}
    given = {p.name.lower() for p in packs}
    programs = {p.program for p in packs}
    if len(packs) > 1:
        if typed.first or typed.last:
            raise Refused("FROM= and TO= go with one pack")
        if len(given) < len(packs):
            raise Refused("two of the packs have the same name")
        if len(programs) > 1 or not all(programs):
            named_ = ", ".join(f"{p.path}: {p.program or 'none'}" for p in packs)
            raise Refused("several packs run one after the other when their headers name one "
                          f"`program:` and their `number:` in it ({named_}). Or give each by "
                          "itself, when the one before is done")  # fmt: skip
    rows = [r for r in await conn.fetch(
        "SELECT * FROM packs WHERE repo=$1 AND program = ANY($2::text[]) AND program <> ''",
        forge.repo, list(programs)) if r["name"].lower() not in given]  # fmt: skip
    repository.without([*texts.values(), *(r["text"] for r in rows)])
    before = [parsed(r) for r in rows]
    program.check(program.in_order(before), repository)
    known = {(p.name, x.message) for p in before for x in p.problems}
    earlier = [parsed(r) for r in rows]
    program.check(program.in_order([*earlier, *packs]), repository)
    # what is only wrong with these packs beside them
    new = [x for p in earlier for x in p.problems if (p.name, x.message) not in known]
    if any(p.problems for p in packs) or new:
        check.show(packs, repository)
        for problem in new:
            print(f"with what was given before: {problem}")
        print("pack: nothing was started")
        return 1
    for_this_repository(packs, typed.repository, forge.repo)
    for pack in packs:
        for note in pack.notes:
            print(f"note: {note}")
    seen = {pack.name.lower(): await _red(conn, forge, pack, typed) for pack in packs}
    for line in await write(conn, forge.repo, packs, texts, typed, seen):
        print(line)
    return 0


async def _red(conn, forge, pack: Pack, typed: Typed):
    """The red prompt that FROM= starts again or leaves out, when it is still red."""
    row = await named(conn, forge.repo, pack.name) if typed.first else None
    lines = await prompts_of(conn, row["pack_id"]) if row else []
    red = next((p for p in lines if p["status"] == "red"), None)
    if red and red["task_id"] and position(pack, typed.first, "FROM") >= red["position"]:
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
        there = [r["name"] for r in rows if r["repo"] == forge.repo]
        raise Refused(
            f"the pack `{name}` is on {other[0]}, and the active repository is {forge.repo}: make "
            "add-repo switches back" if other else f"no pack `{name}` on {forge.repo}"
            + (f"; there are {', '.join(there)}" if there else ""))  # fmt: skip
    name, status = row["name"], row["status"]
    if status == "waiting":  # the pack behind a gate: the gate is what is passed
        before = True
        for other in await of_program(conn, row):
            if other["pack_id"] == row["pack_id"]:
                before = False
            elif before and other["status"] == "gate":
                print(f"{name} waits behind the STOP gate of {other['name']}")
                return await go_on(conn, forge, other["name"], anyway, ask)
            elif (before and other["status"] != "passed") or other["status"] in ACTIVE:
                raise Refused(f"{name} waits for the pack {other['name']}, which is "
                              f"{_stands(other['status'])}: {other['reason'] or ''}")  # fmt: skip
        said = await _written(conn, row, None, lambda: _go(conn, row))
    elif status == "running":
        said = f"{name} is running: {row['reason'] or ''}"
    elif status == "held":
        said = await _written(conn, row, None, lambda: _lifted(conn, row))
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


async def _lifted(conn, row) -> str:
    await conn.execute("UPDATE packs SET until=NULL WHERE pack_id=$1", row["pack_id"])
    await _goes_on(conn, row)
    return f"{row['name']}: goes on"


async def _next(conn, row) -> str:
    """The pack that waits behind this one, which is passed."""
    waiting = [r for r in await of_program(conn, row) if r["status"] == "waiting"]
    if waiting:
        return await _go(conn, waiting[0])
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
        if state == "red" and not anyway:
            pack = parsed(row)
            values, _ = _row(pack, pack.prompts[line["position"] - 1], row["engine"], row["model"],
                             "waiting")  # fmt: skip
            await _put(conn, row["pack_id"], line["position"], values)
            said = f"prompt {line['number']} starts again, as a new task"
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
    typed = Typed(args.first, args.last, engine, args.model, args.repo_name)
    forge = Forge(lease_secret("forgejo"))
    return asyncio.run(_connected(lambda conn: start(files, repository, typed, conn, forge)))


def continue_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pack-continue")
    parser.add_argument("--pack", required=True)
    parser.add_argument("--anyway", action="store_true")
    args = parser.parse_args(argv)
    forge = Forge(lease_secret("forgejo"))
    return asyncio.run(_connected(lambda conn: go_on(conn, forge, args.pack, args.anyway)))
