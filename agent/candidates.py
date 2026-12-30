"""Candidates in the flow (code-quality round Q14) — off by default.

`SPECULATIVE_CANDIDATES` (default 1). For a swarm-hard task with a value
above 1, and a budget that covers that many runs (the pre-check), the task
is done that many times, each in its own workspace and each through the
whole sandbox flow — the task's own role, labels and verify_cmd, the gate,
the repair loop, Q2–Q8 — and none of them is pushed: each green candidate's
workspace is kept (the flow's delivery hook, as an evaluation's). Then:

  1. cross-testing — a candidate's score is the number of the other green
     candidates' new test files that pass on it (with the profile's
     tests.run, else pytest -q);
  2. the smaller change (changed lines);
  3. the lower token cost;
  4. the earlier candidate.

Only the winner is pushed, on the task's own branch (an evaluation's
delivery grades it instead), and its pull request lists every candidate
with its score. The task's tokens are all candidates'. With no green
candidate the task fails as it would today, with the first candidate's
error. Candidates differ by the engine's own sampling and by an approach
hint after the task text (the first title line, which is the commit and
pull request title, is unchanged).

A value of 1, a task that is not swarm-hard, or a budget that does not pass
the pre-check: the one call the worker always made.
`scripts/speculative_patch.py` (`make speculative TASK=<id>`) calls `run`.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass, field

from agent import checks_profile, sandbox, services, stack_gate
from agent.budget import BudgetExceeded
from agent.planner import should_decompose

log = logging.getLogger("candidates")

APPROACH_HINTS = [
    "Prefer the smallest possible diff; change as few lines as you can.",
    "Prefer the clearest implementation, even if slightly longer.",
    "Prefer reusing existing helpers in the repo over writing new code.",
]


def count() -> int:
    return max(int(os.environ.get("SPECULATIVE_CANDIDATES", "1") or 1), 1)


def is_hard(task) -> bool:
    return should_decompose(task.title, list(sandbox.TASK_LABELS.get()))


def budget_allows(spent: int, limit: int, n: int) -> bool:
    """The pre-check (v4.1 B7): fan out only if the remaining budget covers a
    conservative estimate of n runs. No limit (0): allowed."""
    if not limit:
        return True
    est_per_candidate = max(spent, limit // 10)
    return spent + n * est_per_candidate <= limit


@dataclass
class Candidate:
    index: int
    green: bool
    result: object = None
    error: Exception | None = None
    repo: str = ""
    env: dict = field(default_factory=dict)
    base: str = ""
    tests: list[str] = field(default_factory=list)
    score: int = 0
    tested: int = 0  # the other candidates' new test files run on this one
    overrun: int = 0  # Q16 (C38): the tokens of a candidate the budget stopped (no result)

    @property
    def tokens(self) -> int:
        return getattr(self.result, "tokens_spent", 0) or self.overrun

    def line(self, winner: bool) -> str:
        if not self.green:
            reason = str(self.error).splitlines()[0][:160] if self.error else "red"
            return f"candidate {self.index + 1}: red — {reason}"
        lines = getattr(self.result, "changed_lines", None)
        tokens = getattr(self.result, "tokens_spent", 0)
        return (
            f"candidate {self.index + 1}: green, passes {self.score} of the others' "
            f"{self.tested} new test file(s), {lines} changed line(s), {tokens} tokens"
            + (" — **selected**" if winner else "")
        )


def select(green: list[Candidate]) -> Candidate:
    def key(c: Candidate):
        lines = getattr(c.result, "changed_lines", None)
        return (-c.score, lines if lines is not None else 1 << 30, c.result.tokens_spent, c.index)

    return min(green, key=key)


async def tests_run(repo: str, env: dict, base: str) -> list[str]:
    try:
        profile = await checks_profile.load(sandbox._run, repo, env, base)
    except checks_profile.ProfileError:
        profile = None
    stack_gate.with_services(profile)  # lane D
    return profile.tests_run if profile and profile.tests_run else sandbox.DEFAULT_TESTS_RUN


async def cross_test(green: list[Candidate], scratch: str) -> None:
    """Each candidate's score: the other candidates' new test files that pass on it."""
    for cand in green:
        others = [(o, path) for o in green if o is not cand for path in o.tests]
        cand.tested = len(others)
        if not others:
            continue
        run = await tests_run(cand.repo, cand.env, cand.base)
        for other, path in others:
            trial = tempfile.mkdtemp(prefix=f"cross-{cand.index}-", dir=scratch)
            try:
                work = os.path.join(trial, "repo")
                shutil.copytree(cand.repo, work, symlinks=True)
                target = os.path.join(work, path)
                os.makedirs(os.path.dirname(target) or work, exist_ok=True)
                shutil.copyfile(os.path.join(other.repo, path), target)
                try:
                    async with services.beside(cand.env) as env:  # lane D
                        code, _ = await sandbox._run(
                            [*run, path], work, env, sandbox.QUALITY_CHECK_TIMEOUT_S, check=False
                        )
                except FileNotFoundError:
                    code = 127
                except TimeoutError:  # Q16 (C37): a test that does not finish does not pass
                    log.warning("candidate %d: %s timed out on it", cand.index + 1, path)
                    code = 124
                cand.score += code == 0
            finally:
                shutil.rmtree(trial, ignore_errors=True)


async def run(
    task,
    secret: str,
    *,
    budget,
    hard: bool | None = None,
    n: int | None = None,
    runner=None,
    **flow,
):
    """The task's sandbox run: one, or n candidates and the winner (see above)."""
    runner = runner or sandbox.run_sandboxed_aider
    n = count() if n is None else n
    hard = is_hard(task) if hard is None else hard
    if n <= 1 or not hard:
        return await runner(task, secret, budget=budget, **flow)
    spent = await budget.spent()
    if not budget_allows(spent, task.budget_tokens, n):
        log.warning(
            "task %s: budget pre-check (%d spent of %d) does not cover %d candidates; one run",
            task.task_id,
            spent,
            task.budget_tokens,
            n,
        )
        return await runner(task, secret, budget=budget, **flow)

    outer = sandbox.DELIVERY.get()  # an evaluation's delivery receives the winner
    os.makedirs(sandbox.SANDBOX_WORKDIR, exist_ok=True)
    # Q16 (C41): a `task-` name, so reap_orphans removes it after a killed worker
    scratch = tempfile.mkdtemp(
        prefix=f"task-{task.task_id[:8]}-cands-", dir=sandbox.SANDBOX_WORKDIR
    )
    gate = flow.get("review")
    cands: list[Candidate] = []
    try:
        for i in range(n):
            sandbox._heartbeat(scratch)  # live: reap_orphans leaves it alone
            if gate is not None:  # Q16 (C40): each candidate's own rubric revision
                gate.offset = gate.counted
            cand_task = type(task)()
            cand_task.CopyFrom(task)
            cand_task.title = f"{task.title}\n\nApproach: {APPROACH_HINTS[i % len(APPROACH_HINTS)]}"
            kept: dict = {}

            async def keep(repo, env, base, result, i=i, kept=kept):
                dest = os.path.join(scratch, f"cand{i}")
                shutil.copytree(repo, dest, symlinks=True)
                kept.update(
                    repo=dest,
                    env=env,
                    base=base,
                    tests=await sandbox.new_test_files(repo, env, base),
                )

            token = sandbox.DELIVERY.set(keep)
            fan_out = sandbox.FAN_OUT.set(True)  # Q16 (C48): selection reads the change size
            before = await budget.spent()
            try:
                result = await runner(cand_task, secret, budget=budget, **flow)
                cands.append(Candidate(i, True, result, **kept))
            except sandbox.PoisonError as err:  # red, blocked, a hand-off: this candidate only
                cands.append(Candidate(i, False, getattr(err, "result", None), err))
            except BudgetExceeded as err:
                if i == 0:  # the first run: as the single run
                    raise
                # Q16 (C38): the budget ends the fan-out; the earlier candidates stand
                overrun = max(await budget.spent() - before, 0)
                cands.append(Candidate(i, False, None, err, overrun=overrun))
                log.warning("task %s: %s; no further candidates", task.task_id, err)
                break
            finally:
                sandbox.FAN_OUT.reset(fan_out)
                sandbox.DELIVERY.reset(token)
            log.info(
                "task %s candidate %d: %s",
                task.task_id,
                i + 1,
                "green" if cands[-1].green else "red",
            )
        total = sum(c.tokens for c in cands)  # Q16 (C39): green or not
        green = [c for c in cands if c.green]
        if not green:
            err = cands[0].error
            if getattr(err, "result", None) is not None:
                err.result.tokens_spent = total
            raise err
        sandbox._heartbeat(scratch)
        await cross_test(green, scratch)
        winner = select(green)
        result = winner.result
        # each candidate's own line first: the winner's result then carries the task's total
        lines = [c.line(c is winner) for c in cands]
        result.tokens_spent = total
        result.extra.setdefault("pr_sections", {})["Candidates"] = lines
        try:
            if outer is not None:
                await outer(winner.repo, winner.env, winner.base, result)
            else:
                await sandbox.push_branch(winner.repo, winner.env, result.branch, secret,
                                          base=winner.base)  # fmt: skip
        except sandbox.PoisonError as err:
            err.result = result  # Q3: a refused push still records the run's metrics
            raise
        except (RuntimeError, FileNotFoundError) as err:
            # Q16 (C36): a rejected push fails the task, as in the single run's flow
            poison = sandbox.PoisonError(str(err))
            poison.result = result
            raise poison from err
        return result
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
