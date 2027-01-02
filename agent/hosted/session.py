"""One session with a hosted engine, held to everything that holds a task's: the switch,
the sandbox proven here, the limits, the credentials and the money.

    answer = await session.run("claude", "Review this.", "/path/to/checkout",
                               purpose="review", schema=SCHEMA)

For the engine lane (flow.py) and for whatever else asks one of these engines something on
this machine. Without `write` the session reads the directory and can change nothing.
Raises Refused (nothing was started, and the message says what to do) or Trouble (the
engine cannot work now); everything else is an Answer, whose `outcome` says how it ended.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from decimal import Decimal

import asyncpg
import requests

from agent.hosted import adapter, drive, engines, ledger, prices, probe, settings
from agent.hosted.adapter import Plan
from agent.hosted.errors import Refused, Trouble
from agent.openbao import lease_secret
from agent.sandbox import SANDBOX_WORKDIR

log = logging.getLogger("hosted")

NOTE_S = 10.0  # how often a run's row says what it has used so far
_usable: dict[str, str] = {}  # what was looked at once in this process: engine -> program


@dataclass
class Answer:
    text: str
    data: dict | None  # with `schema`, and when it answered in that form
    cost_usd: Decimal | None  # None: `login` mode, or not known
    tokens_in: int
    tokens_out: int
    turns: int
    outcome: str  # ok, failed (text says why), or `stopped: <the setting that ended it>`
    model: str = ""


@contextlib.asynccontextmanager
async def database():
    conn = await asyncpg.connect(
        os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
    )
    try:
        yield conn
    finally:
        await asyncio.shield(conn.close())


def secret_name(engine: str) -> str:
    return f"hosted-{engines.adapter(engine).PROVIDER}"


def lease_key(engine: str) -> str:
    """The API key from OpenBao, for the environment of the tool's process and no other
    place. Not there, or empty — a tool without a key would take its owner's own login —:
    what to do about it."""
    provider = engines.adapter(engine).PROVIDER
    try:
        key = lease_secret(secret_name(engine), field="api_key")
        why = "" if isinstance(key, str) and key.strip() else "what is there is empty"
    except (requests.RequestException, KeyError, TypeError) as err:
        why = type(err).__name__
    if why:
        raise Trouble(
            f"OpenBao gave no key at secret/swarm/{secret_name(engine)} ({why}); "
            "its development server forgets every secret when it restarts. Store the key "
            f"again: make hosted-key PROVIDER={provider}"
        )
    return key.strip()


async def ready(engine: str) -> str:
    """The tool's path, once everything that must be so before a session is: turned on,
    installed, signed in or budgeted, and held by its sandbox."""
    if engine not in _usable:
        _usable[engine], _ = await asyncio.to_thread(engines.usable, engine)
    return _usable[engine]


async def run(engine: str, prompt: str, cwd: str, *, purpose: str, task_id: str | None = None,
              model: str = "", write: bool = False, schema: dict | None = None,
              allow: settings.Allowance | None = None) -> Answer:  # fmt: skip
    """`purpose`: write, repair, review or pack (the row in hosted_runs says it). `allow`:
    what is left to the task over several sessions; without it this session has it all."""
    try:
        allow, reads = allow or settings.allowance(), tuple(settings.read_paths())
        if why := drive.spent(allow):
            return Answer("", None, None, 0, 0, 0, adapter.STOPPED + why, model)
        program = await ready(engine)
        proven = await probe.held(engine, program, write)
        return await _run(engine, prompt, cwd, purpose, task_id, write, schema,
                          model=model or settings.model(engine), asked=bool(model),
                          program=program, sandboxed=proven, reads=reads, allow=allow)  # fmt: skip
    except settings.SettingError as err:
        raise Refused(str(err)) from err


async def used(task_id: str) -> settings.Allowance:
    async with database() as conn:
        return await ledger.used(conn, task_id)


async def _ended(noting: asyncio.Task, writing) -> None:
    """The last word on a run, once nothing else speaks on its connection."""
    await asyncio.wait([noting])
    await writing


async def _notes(conn, run_id: int, seen: adapter.Seen, over: asyncio.Event) -> None:
    """What the run has used is in its row while it goes on: a killed lane writes no end."""
    while True:
        try:
            await asyncio.wait_for(over.wait(), NOTE_S)
            return
        except TimeoutError:
            pass
        try:
            await ledger.note(conn, run_id, tokens_in=seen.tokens_in, tokens_out=seen.tokens_out,
                              turns=seen.turns)  # fmt: skip
        except Exception as err:  # noqa: BLE001 - its end is written all the same
            log.warning("run %d: what it has used so far was not noted: %s", run_id, err)


async def _run(engine, prompt, cwd, purpose, task_id, write, schema, *, model, asked,
               program, sandboxed, reads, allow) -> Answer:  # fmt: skip
    tool, mode = engines.adapter(engine), settings.auth(engine)
    key, token = "", os.environ.get(tool.TOKEN_ENV, "")
    if mode == settings.KEY:
        if tool.PRICED:
            prices.of(model)  # refused before anything is held or started
        key, token = await asyncio.to_thread(lease_key, engine), ""
    async with database() as conn:
        run_id, most, why = await ledger.begin(conn, engine=engine, mode=mode, purpose=purpose,
                                               task_id=task_id, model=model)  # fmt: skip
        seen, scratch, over = adapter.Seen(), "", asyncio.Event()
        noting = asyncio.create_task(_notes(conn, run_id, seen, over))
        try:
            os.makedirs(SANDBOX_WORKDIR, exist_ok=True)
            scratch = tempfile.mkdtemp(prefix="task-session-", dir=SANDBOX_WORKDIR)
            plan = Plan(program=program, cwd=cwd, scratch=scratch, model=model, write=write,
                        schema=schema, key=key, token=token, max_turns=allow.turns, max_usd=most,
                        read_paths=reads, sandboxed=sandboxed)  # fmt: skip
            await drive.run(tool, plan, prompt, allow, seen)
            if seen.ended == adapter.STOPPED + adapter.MONEY:
                seen.ended = adapter.STOPPED + why
            if schema and seen.ended == "ok" and seen.data is None:
                seen.ended, seen.error = "failed", "it did not answer in the form it was asked for"
        except asyncio.CancelledError:
            seen.ended = "stopped with its lane"
            raise
        finally:  # whatever ended it: a row without an end holds its money
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)
            over.set()
            await asyncio.shield(_ended(noting, ledger.end(
                conn, run_id, outcome=seen.ended or "failed", model=seen.model,
                turns=seen.turns, cost=seen.cost if key else None, tokens_in=seen.tokens_in,
                tokens_out=seen.tokens_out)))  # fmt: skip
    if seen.trouble and not (seen.no_model and asked):  # a model the task named is its own fault
        raise Trouble(f"{tool.TITLE}: {seen.error[:500]}")
    return Answer(text=seen.text if seen.ended == "ok" else seen.error, data=seen.data,
                  cost_usd=seen.cost if key else None, tokens_in=seen.tokens_in,
                  tokens_out=seen.tokens_out, turns=seen.turns, outcome=seen.ended,
                  model=seen.model or model)  # fmt: skip
