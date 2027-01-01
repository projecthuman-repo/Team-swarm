"""The pack runner (lane B, row B2): the next prompt when the one before is merged.

    python -m agent.packs run

A service of its own (deploy/compose.packs.yaml), for the packs that are running on the
repositories the swarm serves (SWARM_REPOS; without it, the active one). Each look: is the
pull request of the prompt that is out merged into `integration`? Then the next prompt becomes
an issue and a task. Is it red? Then the pack stops, with a needs-human issue. After the last
prompt the completion checklist is evaluated and the pack stands at its STOP gate, until a
person types `make pack-continue`.

Everything it needs is in Postgres and Forgejo: it can be stopped at any moment, and what
it finds half done it finishes. One at a time, by an advisory lock.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re

import asyncpg
import requests

from agent import repos
from ingest import engine_route

from . import checklist, forms, known, verdict
from .forge import Forge, Unreachable, active, work_on
from .model import Pack
from .registry import Repository
from .release import Changed, TooLong, Unresolved, let_go, release

log = logging.getLogger("pack-runner")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
LOCK = 0x7061636B  # "pack": the advisory lock of the one that advances packs
ALIVE = ("pending", "claimed", "escalated")  # a task that may still open a pull request


# the last line of a text in the table: whether it was read with STRICT=1, and which IDs of the
# pack the repository defined then. One of these that it defines no more is gone, and stops the
# prompt; of any other the task says that nothing defines it
_TAKEN = re.compile(r"\n<!-- make pack (with|without) STRICT=1( and with REPO=)?\. The repository "
                    r"defined: ([^\n]*) -->\n\Z")  # fmt: skip


def kept(text: str, pack: Pack) -> str:
    """What the table holds of a pack: its file, and how it was read. A pack in one of the
    forms here that was read with STRICT=1 is its file alone, unless that ends like this."""
    if pack.strict and not pack.placed and pack.form != known.WRITTEN and not _TAKEN.search(text):
        return text
    names = ", ".join(sorted(pack.defined or ())) or "none of them"
    how = "with" if pack.strict else "without"
    how += " STRICT=1" + (" and with REPO=" if pack.placed else "")
    return f"{text}\n<!-- make pack {how}. The repository defined: {names} -->\n"


def placed(kept_text: str) -> bool:
    """Whether somebody typed the repository the pack runs in: what it names itself is past."""
    m = _TAKEN.search(kept_text)
    return bool(m and m[2])


def given(kept_text: str) -> tuple[str, bool, set[str] | None]:
    """(the file's text, whether it was read with STRICT=1, the IDs the repository defined
    then; None: every one)"""
    m = _TAKEN.search(kept_text)
    if not m:
        return kept_text, True, None
    names = set() if m[3] == "none of them" else set(m[3].split(", "))
    return kept_text[: m.start()], m[1] == "with", names


def parsed(row) -> Pack:
    text, strict, defined = given(row["text"])
    pack = forms.read(row["path"] or f"{row['name']}.md", text, strict=strict)
    pack.name = row["name"]
    pack.defined, pack.placed = defined, placed(row["text"])
    return pack


async def of_program(conn, row) -> list:
    """The packs of the same program, in its order; a pack without a program is alone."""
    if not row["program"]:
        return [row]
    return await conn.fetch(
        "SELECT * FROM packs WHERE repo=$1 AND program=$2 "
        "ORDER BY number NULLS LAST, pack_id", row["repo"], row["program"])  # fmt: skip


async def prompts_of(conn, pack_id: int) -> list:
    return await conn.fetch(
        "SELECT * FROM pack_prompts WHERE pack_id=$1 ORDER BY position", pack_id
    )


async def unchanged(conn, row, line=None) -> None:
    """In a transaction, before anything is written: the pack, and its prompt `line`, are
    what they were when they were read. The update waits for whoever else is at it (`make
    pack` locks the table), and who comes later waits for this transaction."""
    same = await conn.fetchval(
        "UPDATE packs SET updated_at=now() WHERE pack_id=$1 AND status=$2 AND text=$3 "
        "AND until IS NOT DISTINCT FROM $4 RETURNING 1",
        row["pack_id"], row["status"], row["text"], row["until"])  # fmt: skip
    if same and line:
        same = await conn.fetchval(
            "SELECT 1 FROM pack_prompts WHERE pack_id=$1 AND position=$2 AND status=$3 AND "
            "digest=$4 AND tries=$5 AND role=$6 AND engine=$7 AND model=$8 AND number=$9",
            *(line[k] for k in ("pack_id", "position", "status", "digest", "tries", "role",
                                "engine", "model", "number")))  # fmt: skip
    if not same:
        what = f"prompt {line['number']} of {row['name']}" if line else row["name"]
        raise Changed(f"{what} was changed at this moment")


async def look(conn, forge: Forge, line) -> tuple[str, str, dict | None]:
    """(wait|merged|red, why, its pull request) of a prompt that is out."""
    task = await conn.fetchrow(
        "SELECT status, attempt, failure_reason, pr_number, blocked, engine FROM tasks "
        "WHERE task_id=$1", line["task_id"])  # fmt: skip
    if task is None:
        return "red", "its task is gone from the database", None
    ended = task["status"] in ("done", "failed")
    pull = None
    if ended or task["pr_number"]:
        pull = forge.pull(task["pr_number"], f"feature/{line['task_id']}")
    if pull and pull.get("merged"):
        into = pull["base"]["ref"]
        if into != forge.base:
            return "red", f"pull request #{pull['number']} was merged into {into}", pull
        return "merged", f"pull request #{pull['number']} is merged", pull
    if task["status"] == "failed":
        said = " ".join((task["failure_reason"] or "no reason recorded").split())
        return "red", f"its task {'was declined' if task['blocked'] else 'failed'}: {said}", pull
    if task["status"] == "escalated":
        return "wait", "waits for the escalation lane", pull
    if not ended:
        if task["status"] == "claimed":
            return "wait", "at work", pull
        if task["engine"]:
            return "wait", f"waits for the engine lane of {task['engine']}", pull
        return "wait", "waits for its turn" + (" again" if task["attempt"] else ""), pull
    if pull is None:
        return "red", "its task opened no pull request (SWARM_OPEN_PR=0?)", None
    if pull["state"] != "open":
        return "red", f"pull request #{pull['number']} was closed without a merge", pull
    colour, words = forge.verdict(pull)
    return "red" if colour == "red" else "wait", f"pull request #{pull['number']}: {words}", pull


async def advance(conn, forge: Forge, ask=None) -> list[str]:
    """Every running pack of the repository as far as it goes now. -> what was done"""
    done: list[str] = []
    rows = await conn.fetch(
        "SELECT pack_id, name, issue FROM packs WHERE repo=$1 AND "
        "(status='running' OR status='passed' AND issue IS NOT NULL) ORDER BY pack_id",
        forge.repo)  # fmt: skip
    for row in rows:
        try:
            if row["issue"]:  # a person has let it go on
                forge.close_issue(row["issue"], "It goes on: `make pack-continue` or `make pack`.")
                await conn.execute("UPDATE packs SET issue=NULL WHERE pack_id=$1 AND issue=$2",
                                   row["pack_id"], row["issue"])  # fmt: skip
            while said := await step(conn, forge, row["pack_id"], ask):
                log.info("%s: %s", row["name"], said)
                done.append(f"{row['name']}: {said}")
        except Changed as err:
            log.info("%s", err)
        except (Unreachable, requests.RequestException) as err:
            log.warning("%s: %s", row["name"], err)
            await _waits(conn, row["pack_id"], f"tried again soon: {err}"[:300])
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
            raise  # the connection, not the pack
        except Exception as err:  # one pack does not keep the others from running
            log.exception("%s", row["name"])
            await _waits(conn, row["pack_id"],
                         f"tried again soon: {type(err).__name__}: {err}"[:300])  # fmt: skip
    return done


async def _waits(conn, pack_id: int, why: str) -> None:
    await conn.execute(
        "UPDATE packs SET reason=$2, updated_at=now() "
        "WHERE pack_id=$1 AND status='running' AND reason IS DISTINCT FROM $2",
        pack_id, why)  # fmt: skip


async def step(conn, forge: Forge, pack_id: int, ask=None) -> str:
    """One change to the pack. "": there is none to make now."""
    row = await conn.fetchrow("SELECT * FROM packs WHERE pack_id=$1", pack_id)
    if row is None or row["status"] != "running":
        return ""
    lines = await prompts_of(conn, pack_id)
    for line in lines:
        if line["status"] == "skipped" and line["issue"]:  # a person went past it
            if said := await _left(conn, forge, row, line):
                return said
    out = next((p for p in lines if p["status"] in ("released", "red")), None)
    if out:
        state, why, pull = await look(conn, forge, out)
        number = pull["number"] if pull else None
        if state == "wait":
            await conn.execute(
                "UPDATE pack_prompts SET pr_number=$3, reason=$4 WHERE pack_id=$1 AND position=$2",
                pack_id, out["position"], number, why)  # fmt: skip
            await _waits(conn, pack_id, f"prompt {out['number']}: {why}")
            return ""
        if state == "red":
            return await stop_red(conn, forge, row, out, why, number)
        await merged(conn, forge, row, out, pull or {})
        return f"prompt {out['number']} is merged: {why}"
    after = next((p for p in lines if p["status"] == "waiting"), None)
    if after is None:
        return await finish(conn, forge, row, ask)
    if row["until"] is not None and after["position"] > row["until"]:
        forge.sweep(row["name"], [], "Nothing of the pack is out: it is held.")
        await conn.execute(
            "UPDATE packs SET status='held', reason=$2, updated_at=now() "
            "WHERE pack_id=$1 AND status='running' AND until=$3",
            pack_id, f"TO= ends before prompt {after['number']}", row["until"])  # fmt: skip
        return f"held before prompt {after['number']}"
    if after["task_id"]:  # it starts again: is the earlier try really over?
        state, why, pull = await look(conn, forge, after)
        if state != "red" and after["sent"] == after["digest"]:
            return await _taken_back(conn, row, after, why)
        if state == "merged":
            return await stop_red(conn, forge, row, after, f"{why}, with the text the prompt had "
                                  "before", pull["number"] if pull else None)  # fmt: skip
        if state == "wait":
            await _waits(conn, pack_id, f"prompt {after['number']}: its earlier task, with the "
                         f"text it had before, is not over: {why}")  # fmt: skip
            return ""
    if not row["base_sha"]:
        await conn.execute("UPDATE packs SET base_sha=$2 WHERE pack_id=$1", pack_id, forge.tip())
    packs = [parsed(r) for r in await of_program(conn, row)]
    pack = next(p for p in packs if p.name == row["name"])
    if why := needs_you(pack, after, forge):
        return await _asks(conn, forge, row, after, why)
    try:
        issue, task = await release(
            conn, forge, row, after, pack, packs, forge.snapshot(), unchanged
        )
    except (Unresolved, TooLong) as err:
        return await stop_red(conn, forge, row, after, str(err), None)
    await _waits(conn, pack_id, f"prompt {after['number']}: waits for its turn")
    lane = f", engine {after['engine']}" if after["engine"] else ""
    return f"prompt {after['number']} is out: issue #{issue}, task {task[:8]}{lane}"


def needs_you(pack: Pack, line, forge: Forge, repository: Repository | None = None) -> str:
    """Why an agent cannot do the prompt in `line`. One that has run before, or that a person
    named with FROM=, is not asked again."""
    if line["tries"] or line["reason"] == verdict.NAMED:
        return ""
    prompt = pack.prompts[line["position"] - 1]
    return "; ".join(verdict.person_for(pack, prompt, repository or forge.snapshot(), forge.repo))


async def _asks(conn, forge: Forge, row, line, why: str) -> str:
    """The pack is held before a prompt that an agent cannot do, and a person gets an issue."""
    name, number = row["name"], line["number"]
    text = [
        f"The pack `{name}` is held before prompt {number}, “{line['title']}”: {why}.",
        "",
        "What goes on from here, typed by a person:",
        "",
        f"- `make pack-continue PACK={name}`: when what was missing is there, goes on with the "
        "prompt;",
        f"- `make pack-continue PACK={name} ANYWAY=1`: when you have done its work yourself, goes "
        "on behind it;",
        f"- `make pack FILE=<the pack> FROM={number}`: gives it to an agent all the same.",
    ]
    mark = f"<!-- pack-held:{name}/{number} -->"
    issue = forge.needs_human(mark, f"Pack {name}: prompt {number} needs you", "\n".join(text))
    forge.sweep(name, [issue], f"Nothing of the pack is out: it is held, see #{issue}.")
    try:
        async with conn.transaction():
            await unchanged(conn, row, line)
            await conn.execute(
                "UPDATE packs SET status='held', reason=$2, issue=$3, updated_at=now() "
                "WHERE pack_id=$1", row["pack_id"], f"{held_for(number)} {why}", issue)  # fmt: skip
    except Changed:
        forge.close_issue(issue, "The pack was changed at this moment, and goes on.")
        raise
    return f"held before prompt {number}, which needs you: {why}"


def held_for(number: str) -> str:
    """How `packs.reason` begins where a pack is held for a person, and not by a TO=."""
    return f"prompt {number} needs you:"


async def _left(conn, forge: Forge, row, line) -> str:
    """What a prompt that was left out has open still is closed. Merged all the same, it
    counts as merged; with another text than the file's it stays left out, and that is said."""
    state, why, pull = await look(conn, forge, line)
    if state != "merged":
        pull = await let_go(conn, forge, line, "The pack goes on without this prompt.")
    if pull and line["sent"] == line["digest"]:
        await merged(conn, forge, row, line, pull)
        return f"prompt {line['number']} was left out, and is merged: #{pull['number']}"
    if pull:
        why = f"pull request #{pull['number']} is merged, with the text the prompt had before"
        await let_go(conn, forge, line, f"Merged with #{pull['number']}.")
    await conn.execute(
        "UPDATE pack_prompts SET issue=NULL, reason=COALESCE($3, reason), merged_sha=$4 "
        "WHERE pack_id=$1 AND issue=$2 AND status='skipped'", row["pack_id"], line["issue"],
        why if pull else None, pull["merge_commit_sha"] if pull else None)  # fmt: skip
    return ""


async def _taken_back(conn, row, line, why: str) -> str:
    """The earlier try of a prompt that was to start again goes on: somebody replayed its
    task, or put its pull request right. No second one beside it."""
    async with conn.transaction():
        await unchanged(conn, row, line)
        await conn.execute("UPDATE pack_prompts SET status='released' "
                           "WHERE pack_id=$1 AND position=$2",
                           line["pack_id"], line["position"])  # fmt: skip
    return f"prompt {line['number']}: its earlier task goes on: {why}"


async def merged(conn, forge: Forge, row, line, pull: dict) -> None:
    said = f"Merged with #{pull.get('number')}."
    await let_go(conn, forge, line, said)
    forge.sweep(row["name"], [], said)
    await conn.execute(
        "UPDATE pack_prompts SET status='merged', pr_number=$3, merged_sha=$4, merged_at=now(), "
        "reason=NULL WHERE pack_id=$1 AND task_id=$2 AND digest=$5",
        line["pack_id"], line["task_id"], pull.get("number"), pull.get("merge_commit_sha"),
        line["digest"])  # fmt: skip


async def stop_red(conn, forge: Forge, row, line, why: str, pull: int | None) -> str:
    """The pack stops at this prompt, and a person gets an issue."""
    name, number = row["name"], line["number"]
    other = pull and line["status"] == "waiting"  # merged, with another text than the file's
    after = await conn.fetchval(
        "SELECT count(*) FROM pack_prompts WHERE pack_id=$1 AND status='waiting' AND position > $2",
        row["pack_id"], line["position"])  # fmt: skip
    text = [
        f"The pack `{name}` stopped at prompt {number}, “{line['title']}”: {why}.",
        "",
        *([f"- its issue: #{line['issue']}"] if line["issue"] else []),
        *([f"- its pull request: #{pull}"] if pull else []),
        *(
            [f"- its task: `make status TASK={str(line['task_id'])[:8]}`"]
            if line["task_id"]
            else []
        ),
        f"- not released: {after} more prompt{'' if after == 1 else 's'}",
        *_stops_of(row, line),
        "",
        "What goes on from here, typed by a person:",
        "",
        *([f"- `make pack-continue PACK={name}`: goes on, and what was merged counts as the "
           "prompt. What its new text adds goes into a new prompt after it."] if other else [
            f"- `make pack-continue PACK={name}`: goes on if its pull request is merged by now, "
            "else starts the prompt again, as a new task;",
            f"- `make pack FILE=<the pack> FROM={number}`: starts it again with the text you "
            "changed. FROM= names the first prompt that runs, so name one you put before it to "
            "begin with that. ENGINE= and MODEL= give it to another engine;",
            f"- `make pack-continue PACK={name} ANYWAY=1`: goes on without it."]),
    ]  # fmt: skip
    mark = f"<!-- pack-red:{name}/{number}/{line['tries']} -->"
    issue = forge.needs_human(mark, f"Pack {name}: prompt {number} is red", "\n".join(text))
    triaged = await conn.fetchval("SELECT triage_issue FROM tasks WHERE task_id=$1",
                                  line["task_id"]) if line["task_id"] else None  # fmt: skip
    if triaged != issue:  # the morning triage saw the task first
        forge.close_issue(triaged, f"The task is a prompt of the pack `{name}`: see #{issue}.")
    forge.sweep(name, [issue, line["issue"]], f"The pack stopped: see #{issue}.")
    try:
        await _stopped(conn, row, line, why, pull, issue)
    except Changed:
        forge.close_issue(issue, "The pack was changed at this moment, and goes on.")
        raise
    return f"red at prompt {number} ({why}): issue #{issue}"


def _stops_of(row, line) -> list[str]:
    """The conditions on which the prompt itself wants to end, for the person who is asked."""
    pack = parsed(row)
    at = line["position"] - 1
    stops = pack.prompts[at].stops if at < len(pack.prompts) else []
    if not stops:
        return []
    return ["", "The prompt says when to stop:", "", *(f"- {s.name}" for s in stops)]


async def _stopped(conn, row, line, why: str, pull: int | None, issue: int) -> None:
    async with conn.transaction():
        await unchanged(conn, row, line)
        await conn.execute(
            "UPDATE packs SET status='red', reason=$2, issue=$3, updated_at=now() "
            "WHERE pack_id=$1", row["pack_id"], f"prompt {line['number']}: {why}",
            issue)  # fmt: skip
        await conn.execute(
            "UPDATE pack_prompts SET status='red', reason=$3, pr_number=$4 "
            "WHERE pack_id=$1 AND position=$2",
            row["pack_id"], line["position"], why, pull)  # fmt: skip
        if line["task_id"]:  # the morning triage opens no second issue for it
            await conn.execute(
                "UPDATE tasks SET triaged_at=now(), triage_issue=$2 "
                "WHERE task_id=$1 AND status='failed' AND triaged_at IS NULL",
                line["task_id"], issue)  # fmt: skip


def tally(items: list[dict]) -> str:
    states = [i["state"] for i in items]
    said = [f"{states.count(state)} {words}" for state, words in (
        ("met", "met"), ("unmet", "not met"), ("unknown", "not looked at"),
        ("person", "for a person")) if state != "unknown" or state in states]  # fmt: skip
    return ", ".join(said)


async def finish(conn, forge: Forge, row, ask=None) -> str:
    """The checklist, item by item, and the STOP gate."""
    pack = parsed(row)
    if pack.checklist:
        await _waits(conn, row["pack_id"], "no prompt is left; the checklist is looked at")
    lines = await prompts_of(conn, row["pack_id"])
    done = [p["number"] for p in lines if p["status"] == "merged"]
    left_out = [p["number"] + (f" ({p['reason']})" if p["merged_sha"] else "")
                for p in lines if p["status"] == "skipped"]  # fmt: skip
    since = await conn.fetchval("SELECT base_sha FROM packs WHERE pack_id=$1", row["pack_id"])
    items = await asyncio.to_thread(checklist.evaluate, pack, since, forge, ask)
    signs = {"met": "[x]", "unmet": "[ ] **not met:**", "unknown": "[ ] **not looked at:**",
             "person": "[ ] for a person:"}  # fmt: skip
    text = [f"Every prompt of the pack `{row['name']}` is merged into `{forge.base}`."
            if not left_out else
            f"Of the pack `{row['name']}` are merged into `{forge.base}`: "
            f"{', '.join(done) or 'none'}. Left out by a person: {', '.join(left_out)}.",
            ""]  # fmt: skip
    if items:
        text += ["### Completion checklist", ""]
        text += [f"- {signs[i['state']]} {i['text']} — {i['said']}" for i in items]
        text.append("")
    if pack.stop:
        text += ["### STOP gate", "", pack.stop.name, ""]
    text.append(
        f"The pack goes no further by itself. `make pack-continue PACK={row['name']}`, typed by a "
        "person, passes the gate; the next pack of its program starts then."
    )
    issue = forge.needs_human(
        f"<!-- pack-gate:{row['name']}/{len(pack.prompts)} -->",
        f"Pack {row['name']}: at its STOP gate", "\n".join(text))  # fmt: skip
    forge.sweep(row["name"], [issue], f"The pack is at its STOP gate: see #{issue}.")
    at_gate = await conn.fetchval(
        "UPDATE packs SET status='gate', checklist=$2::jsonb, issue=$3, reason=$4, "
        "updated_at=now() WHERE pack_id=$1 AND status='running' AND text=$5 AND NOT EXISTS "
        "(SELECT 1 FROM pack_prompts WHERE pack_id=$1 AND status NOT IN ('merged', 'skipped')) "
        "RETURNING 1", row["pack_id"], json.dumps(items), issue,
        f"checklist: {tally(items)}" if items else "waits for a person", row["text"])  # fmt: skip
    if not at_gate:  # `make pack` gave it another text while the checklist was looked at
        forge.close_issue(issue, "The pack was changed meanwhile.")
        raise Changed(f"{row['name']} was changed at its STOP gate")
    return f"at its STOP gate{f' (checklist: {tally(items)})' if items else ''}: issue #{issue}"


async def tick() -> bool:
    """One look at everything. False: another runner is at it."""
    from agent.openbao import lease_secret

    conn = await asyncpg.connect(DATABASE_URL)
    try:
        if not await conn.fetchval("SELECT pg_try_advisory_lock($1)", LOCK):
            return False
        if await conn.fetchval(
            "SELECT 1 FROM packs WHERE status='running' OR issue IS NOT NULL LIMIT 1"
        ):
            token = lease_secret("forgejo")
            for repo in repos.served() or [active()]:
                work_on(repo)
                await advance(conn, Forge(token))
        return True
    finally:
        await conn.close()  # and the lock with it


async def run() -> None:
    poll = int(os.environ.get("PACK_POLL_S") or 15)
    log.info("looking every %d s; engines with a lane: %s", poll, ", ".join(engine_route.HOSTED))
    while True:
        try:
            if not await tick():
                log.info("another runner is at work")
        except asyncpg.UndefinedTableError:
            log.warning("the database has no table of packs yet: make start brings it")
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError,
                requests.RequestException, KeyError) as err:  # fmt: skip
            log.warning("tried again in %d s: %s: %s", poll, type(err).__name__, err)
        await asyncio.sleep(poll)


def main(argv: list[str]) -> int:
    logging.basicConfig(level="INFO", format="%(asctime)s %(name)s %(levelname)s %(message)s")
    asyncio.run(run())
    return 0
