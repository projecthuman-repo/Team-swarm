"""The other engine reads what one engine wrote, before it is pushed.

With both engines in HOSTED_ENGINES (and the other one usable here), a green change goes to
the other one: a session that can only read, in a clean clone that holds the change, with
the prompt, the form and the rule of the Codex review the swarm has (agent/codex_review.py):
a finding of priority 0 or 1 blocks. A reviewer that gives no verdict is named in the pull
request and blocks nothing — unless CODEX_REVIEW_REQUIRED=1, as for that review: then
nothing is pushed without a verdict, and nothing is written while the reviewer is away.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

from agent import codex_review, review_gate
from agent.hosted import engines, ledger, probe, session, settings
from agent.hosted.errors import Refused, Trouble

log = logging.getLogger("hosted")


@dataclass
class Verdict:
    said: str  # for the pull request
    blocks: str = ""  # what it found, when that stops the push
    missing: str = ""  # why there is no verdict
    trouble: Trouble | None = None  # the same, when waiting can bring one


_away: set[str] = set()  # reviewers that could not work when they were last asked


def other(engine: str) -> str:
    """The engine that reviews `engine`'s work, or nothing."""
    return next((name for name in settings.turned_on() if name != engine), "")


async def can_review(reviewer: str, task, repo: str, allow: settings.Allowance) -> None:
    """Refused or Trouble when the reviewer could not give a verdict now. What a session
    needs is looked at each time: the lane may have started days ago. Only one that was away
    the last time is asked a question."""
    program, _ = await asyncio.to_thread(engines.usable, reviewer)
    await probe.held(reviewer, program, write=False)
    if settings.auth(reviewer) == settings.KEY:
        await asyncio.to_thread(session.lease_key, reviewer)
        async with session.database() as conn:
            await ledger.check(conn)
    if reviewer in _away:
        await session.run(reviewer, "Reply with the word: ready", repo, purpose="review",
                          task_id=task.task_id, allow=allow)  # fmt: skip
        _away.discard(reviewer)


async def judge(reviewer: str, task, diff: str, base: str, repo: str,
                allow: settings.Allowance) -> tuple[Verdict, int]:  # fmt: skip
    """(what the reviewer says of the change, the tokens it used)"""
    title, used = engines.adapter(reviewer).TITLE, 0
    try:
        if len(diff) > codex_review.MAX_DIFF_CHARS:  # no verdict on a part of a change
            raise codex_review.ReviewFailed(
                f"the change has {len(diff)} characters, a reviewer is given "
                f"{codex_review.MAX_DIFF_CHARS} (CODEX_REVIEW_MAX_DIFF_CHARS)"
            )
        prompt = (
            f"{codex_review.REVIEW_PROMPT.format(base=base, diff=diff)}\n\n"
            f"The task the change was made for:\n\n{task.title}"
        )
        answer = await session.run(reviewer, prompt, repo, purpose="review",
                                   task_id=task.task_id, schema=codex_review.REVIEW_SCHEMA,
                                   allow=allow)  # fmt: skip
        used = answer.tokens_in + answer.tokens_out
        if answer.outcome != "ok":
            raise codex_review.ReviewFailed(f"{answer.outcome} {answer.text}".strip())
        found = codex_review.judge_document(json.dumps(answer.data))
    except (codex_review.ReviewFailed, Refused, Trouble) as err:
        why = " ".join(str(err).split())[:300]
        log.warning("task %s: no review by %s: %s", task.task_id, title, why)
        away = err if isinstance(err, Trouble) else None
        if away:
            _away.add(reviewer)
        return Verdict(f"not {title}: it gave no verdict ({why})", missing=why, trouble=away), used
    by = f"{title}, model {answer.model or 'of its own choice'}"
    if found["verdict"] == "PASS":
        return Verdict(f"{by}: {found['notes']}"), used
    return Verdict(f"{by}: blocked", blocks=found["notes"]), used


def required() -> bool:
    return review_gate.CODEX_REVIEW_REQUIRED
