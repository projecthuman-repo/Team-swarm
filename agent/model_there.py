"""Is the model server there? (PHC-fit round, A2; MODEL_WAIT, default 0 = nobody asks, as before)

With MODEL_SERVER=remote the model is at the end of an SSH tunnel, and a laptop that moves or a
machine that is switched off cuts it. That is no fault of a task. With MODEL_WAIT=1, which
`make start` writes for that mode:

  - an agent takes no task while the model server does not answer: tasks wait in their queue;
  - an engine run that ended while it was away is not judged: its task goes back as it was
    (agent/put_back.py), without an attempt counted.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time

import requests

from agent.put_back import PutBack

log = logging.getLogger("model-there")

LOOK_S = 15  # between two looks while it is away
ANSWER_S = 10
SHORT_S = 60  # an outage aider bridges by itself


def waits() -> bool:
    return os.environ.get("MODEL_WAIT", "0") == "1"


def address() -> str:
    """What answers when the engine's model server is there: Ollama's version, or the list of
    models of an OpenAI-compatible one (vLLM)."""
    from agent.sandbox import MODEL

    if MODEL.startswith(("ollama/", "ollama_chat/")):
        return (
            f"{os.environ.get('OLLAMA_API_BASE', 'http://localhost:11434').rstrip('/')}/api/version"
        )
    return f"{os.environ.get('OPENAI_API_BASE', 'http://localhost:11434/v1').rstrip('/')}/models"


def _why_away() -> str:
    where = address()
    try:
        resp = requests.get(where, timeout=ANSWER_S)
    except requests.RequestException as err:
        return f"{where} does not answer ({type(err).__name__})"
    return "" if resp.status_code < 500 else f"{where}: HTTP {resp.status_code}"


async def why_away() -> str:
    """Why nobody can work, or "": the model server answers, or MODEL_WAIT is off."""
    return await asyncio.to_thread(_why_away) if waits() else ""


async def wait() -> None:
    """Until the model server answers; before an agent takes a task."""
    said = ""
    while why := await why_away():
        if why != said:
            log.warning("no task is taken: %s", why)
            said = why
        await asyncio.sleep(LOOK_S)
    if said:
        log.info("the model server is there again")


class ModelAway(PutBack):
    """The model server went away while a task was worked on."""


class Watch:
    """How long the server was away while an engine worked, as far as looks tell."""

    away_s = 0.0


@contextlib.asynccontextmanager
async def watched():
    """A look every LOOK_S while an engine runs: a run that its limit ended after an outage
    is no run that was too slow."""
    seen = Watch()

    async def look() -> None:
        while True:
            await asyncio.sleep(LOOK_S)
            begun = time.monotonic()
            while await why_away():
                await asyncio.sleep(LOOK_S)
            seen.away_s += max(0.0, time.monotonic() - begun - ANSWER_S)

    looking = asyncio.create_task(look()) if waits() else None
    try:
        yield seen
    finally:
        if looking:
            looking.cancel()


async def judged_only_when_there(seen: Watch | None = None, timed_out: bool = False) -> None:
    """After an engine or a reviewer: ModelAway when the server is away, whatever the run left.
    Two looks: one answer that is late takes nobody's work away."""
    if timed_out and seen is not None and seen.away_s >= SHORT_S:
        raise ModelAway(f"the model server was away for {seen.away_s:.0f} s of the work, "
                        "which its time limit then ended")  # fmt: skip
    if await why_away():
        await asyncio.sleep(LOOK_S)
        if why := await why_away():
            raise ModelAway(f"the model server went away during the work: {why}")
