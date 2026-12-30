"""One task of an engine lane: from its row to a pushed branch.

The lane is an agent worker (agent/agent_worker.py: the claim, the heartbeat, the pull
request, the row, the events) whose engine step is `run` here:

  1. a clone of the base branch, made with the bot's token, that nothing but this lane
     touches; and a second one, made from it, without token or remote, for the engine;
  2. a session of the engine in the second one (session.py), held in it;
  3. what is in its files then, taken out as a patch by the first clone's git: nothing the
     engine wrote into its own `.git` is ever run;
  4. the path the escalation lane has (sandbox.run_escalated_patch): a fresh clone, the
     protected files put back, the two-stage gate in the sealed container, and a clean
     clone that is pushed as feature/<task_id>, only if it is what the gate saw;
  5. between a green gate and the push the reviewers the agents have, when their switches
     are on, and the other hosted engine, when it is turned on (crossreview.py).

Red goes back to the engine with what the gate said, MAX_REPAIR_CYCLES times. A reviewer's
objection goes back once.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass

from agent import (
    acceptance,
    checks_profile,
    codex_review,
    delivery,
    sandbox,
    sealed_gate,
    services,
)
from agent.budget import BudgetExceeded, client
from agent.hosted import adapter, crossreview, engines, ledger, session, settings
from agent.hosted.errors import NoMoney, Refused, Trouble
from agent.openbao import git_auth
from agent.sandbox import (
    MAX_REPAIR_CYCLES,
    NO_CHANGE,
    NO_CHANGE_OUTPUT,
    BlockedError,
    EscalationHandoff,
    PoisonError,
    RedPatch,
    RunResult,
)
from ingest import engine_route

log = logging.getLogger("hosted")

WHERE = """\
You work alone in this directory, a fresh clone of the repository; nobody can answer a
question. Your commands run in a sandbox: they read this directory and the system, write
this directory and $TMPDIR, and have no network, so nothing can be installed. Change the
files and run the tests. Do not commit: what is in the files when you finish is the change.
It is then checked elsewhere, by the repository's own checks, and becomes a pull request."""


def storable(text: str) -> str:
    """What a program or an engine said, as a row of the database can hold it. A text it
    refuses would leave the task without an end."""
    return text.encode(errors="replace").decode().replace("\0", "")


class GivenBack(Exception):
    """The task goes back to the queue as it was: the engine cannot work now. agent_worker
    settles it with `put_back`. `lasting`: waiting alone will not help."""

    def __init__(self, why: str, lasting: bool = False) -> None:
        super().__init__(storable(why))
        self.lasting = lasting

    async def put_back(self, pool, m, task, heartbeat) -> str:
        """The row back to `pending` and a new message for it, in one transaction, while
        this worker holds it; the old message goes. So a task that waits for days uses up
        neither its deliveries nor its attempts."""
        from agent import agent_worker

        async with pool.acquire() as conn, conn.transaction():
            mine = await conn.fetchval(
                "UPDATE tasks SET status='pending', claimed_by=NULL, heartbeat_at=NULL, "
                "last_error=$3, updated_at=now() WHERE task_id=$1 AND status='claimed' "
                "AND claimed_by=$2 RETURNING 1",
                uuid.UUID(task.task_id), agent_worker.WORKER_ID, str(self)[-1500:])  # fmt: skip
            if mine is None:
                raise delivery.ClaimLost(f"task {task.task_id}: taken over before it was put back")
            await queue_again(conn, task, m.data)  # as it came: retrieval may have added text
        if heartbeat is not None:
            await heartbeat.stop()
        await m.ack()
        try:  # this delivery was no attempt at the task (agent.budget.CircuitBreaker)
            await client().decr(f"attempts:{task.task_id}")
        except Exception as err:  # noqa: BLE001 - one attempt more on the count
            log.warning("task %s: its attempt still counts: %s", task.task_id, err)
        log.warning("task %s given back: %s", task.task_id, self)
        await agent_worker.trace("given-back", task.task_id, agent_worker.ROLE, detail=str(self))
        return "given-back"


async def queue_again(conn, task, payload: bytes) -> None:
    """A new message for a task that waits for its engine, by way of the outbox."""
    await conn.execute(
        "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
        engine_route.subject_of(task.engine, task.queue),
        f"again-{task.task_id}-{uuid.uuid4().hex[:8]}", payload)  # fmt: skip


class Revise(Exception):
    """A reviewer objects for the first time: once, the engine gets to answer."""


@dataclass
class Clones:
    """The lane's own clone (`kept`), the engine's (`repo`), and the lane's git."""

    git: list[str]
    env: dict
    workdir: str
    kept: str
    repo: str
    base: str

    async def run(self, *args: str, cwd: str = "") -> str:
        _, out = await sandbox._run([*self.git, *args], cwd or self.kept, self.env, 300)
        return out.strip()

    async def change(self) -> str:
        """What the engine changed, as a patch against the base commit: read with the
        lane's clone's git directory and an index of its own, so no setting, hook or
        filter in the engine's clone is looked at."""
        view = ["--git-dir", os.path.join(self.kept, ".git"), "--work-tree", self.repo]
        env = {**self.env, "GIT_INDEX_FILE": os.path.join(self.workdir, "index")}
        out = os.path.join(self.workdir, "change.patch")

        async def git(*args: str) -> str:
            return (await sandbox._run([*self.git, *view, *args], self.repo, env, 300))[1]

        await git("read-tree", self.base)
        await git("add", "-A", "--", ".", *sandbox._scratch_pathspecs())
        # a repository made inside the clone would be added as a link to nothing
        links = [line.split("\t", 1)[1] for line in (await git("ls-files", "-s")).splitlines()
                 if line.startswith("160000 ")]  # fmt: skip
        at_base = await git("ls-tree", "-r", self.base)
        for path in links:
            if f"\t{path}\n" not in at_base + "\n":
                await git("update-index", "--force-remove", "--", path)
        await git("diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv",
                  f"--output={out}", self.base)  # fmt: skip
        with open(out, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read()


async def clones(task, secret: str, workdir: str, branch: str) -> Clones:
    git, env, _ = sandbox.lane_git_setup()
    kept, repo = os.path.join(workdir, "kept"), os.path.join(workdir, "repo")
    made = Clones(git, env, workdir, kept, repo, "")
    address = sandbox._remote(secret)
    await sandbox._clone([*git, "clone", "--depth", "1"], address, "kept", workdir,
                         git_auth(env, address, secret, sandbox.FORGEJO_BOT_USER))  # fmt: skip
    await made.run("remote", "set-url", "origin", sandbox._remote(""))
    made.base = await made.run("rev-parse", "HEAD")
    # by way of file://: a plain local clone shares its objects with the first
    await made.run("clone", "--depth", "1", f"file://{kept}", repo, cwd=workdir)
    await made.run("remote", "remove", "origin", cwd=repo)
    await made.run("checkout", "-q", "-b", branch, cwd=repo)
    await made.run("config", "user.name", sandbox.FORGEJO_BOT_USER, cwd=repo)
    await made.run("config", "user.email", f"{sandbox.FORGEJO_BOT_USER}@swarm", cwd=repo)
    return made


async def rules_of(place: Clones) -> str | None:
    """The repository's own AGENTS.md in a file of the lane's. It is taken out of the base
    commit: in a checkout it may be a link, and that shows a file of this machine."""
    entry = await place.run("ls-tree", place.base, "--", "AGENTS.md")
    if not entry.startswith(("100644 blob", "100755 blob")):
        return None
    path = os.path.join(place.workdir, "AGENTS.md")
    with open(path, "w") as f:
        f.write(await place.run("cat-file", "blob", f"{place.base}:AGENTS.md"))
    return path


async def prompt_of(task, place: Clones) -> str:
    """The task as the swarm's own engines get it — its text, the swarm's rules, the
    guidance files and the repository's own AGENTS.md at the base commit — and what is
    particular here: where it runs, and the names a pack holds the pull request to."""
    files = sandbox.rendered_guidance(sandbox.guidance_files(), place.workdir)
    paths = sandbox._bounded_guidance(files, await rules_of(place)) if files else []
    parts = [sandbox._guidance_text(paths), WHERE, f"# The task\n\n{sandbox.build_message(task)}"]
    wanted = acceptance.wanted(task)
    if wanted and wanted["tests"]:
        parts.append("The pull request must bring tests with exactly these names, and they must "
                     "pass: " + ", ".join(wanted["tests"]))  # fmt: skip
    if wanted and wanted["gates"]:
        parts.append("These gates of the repository must hold: " + ", ".join(wanted["gates"]))
    return "\n\n---\n\n".join(p for p in parts if p)


@contextlib.contextmanager
def _codex_distrusts(repo: str):
    """The Codex review (CODEX_REVIEW=1) runs in `repo` on this machine, not in a sealed
    container as the agents' does: a .codex/config.toml in the change must not start
    anything there, and the reviewer, who is given the whole change, gets no tool to read
    files with: its sandbox would let it read all of this machine's."""
    before = codex_review.CODEX_REVIEW_FLAGS
    codex_review.CODEX_REVIEW_FLAGS = (
        f'{before} -c \'projects={{"{os.path.realpath(repo)}"={{trust_level="untrusted"}}}}\''
        + "".join(f" -c features.{tool}=false" for tool in ("shell_tool", "unified_exec",
                                                            "view_image"))
    )  # fmt: skip
    try:
        yield
    finally:
        codex_review.CODEX_REVIEW_FLAGS = before


@contextlib.asynccontextmanager
async def _alive(workdir: str):
    """sandbox.reap_orphans, in any worker that starts here, leaves the directory alone."""

    async def touch() -> None:
        while True:
            sandbox._heartbeat(workdir)
            await asyncio.sleep(60)

    beating = asyncio.create_task(touch())
    try:
        yield
    finally:
        beating.cancel()


class Work:
    """The state of one task's run."""

    def __init__(self, engine: str, task, secret: str, budget, review, escalate: bool) -> None:
        self.engine, self.task, self.secret, self.budget = engine, task, secret, budget
        self.review, self.escalate = review, escalate
        self.allow = settings.allowance()  # less what the task's earlier runs used: run()
        self.result = RunResult(branch=task.branch or f"feature/{task.task_id}",
                                first_pass_green=False)  # fmt: skip
        self.place: Clones | None = None
        self.first = True  # the pass through the gate that is on is the task's first
        self.objected = False  # the other engine has had its round of repair
        self.model = ""
        self.reviewed: list[str] = []
        self.sections: dict[str, list[str]] = {}

    async def spend(self, tokens: int) -> None:
        self.result.tokens_spent += tokens
        try:
            await self.budget.spend(tokens)
        except BudgetExceeded:
            pass  # that budget is for the local model; here it is HOSTED_MAX_TOKENS

    async def session(self, prompt: str, purpose: str) -> None:
        """The engine works on its clone; anything but a run that came to its end stops
        the task, or gives it back."""
        assert self.place  # nosec B101 - for the type checker
        try:
            answer = await session.run(self.engine, prompt, self.place.repo, purpose=purpose,
                                       task_id=self.task.task_id, model=self.task.model,
                                       write=True, allow=self.allow)  # fmt: skip
        except NoMoney as err:
            raise GivenBack(str(err), err.lasting) from err
        except Trouble as err:
            raise GivenBack(str(err)) from err
        except Refused as err:  # what the lane itself needs was looked at before the claim
            raise PoisonError(str(err)) from err
        await self.spend(answer.tokens_in + answer.tokens_out)
        self.model = answer.model or self.model
        title = engines.adapter(self.engine).TITLE
        if answer.outcome.startswith(adapter.STOPPED):
            raise PoisonError(
                f"{answer.outcome}: {title} is at the limit for one task, after "
                f"{self.result.tokens_spent} tokens in all; not pushing. Make the task "
                "smaller, or raise the limit in deploy/.env"
            )
        if answer.outcome != "ok":
            raise PoisonError(f"{title} failed; not pushing. {answer.text[-1500:]}")

    async def until_green(self, original: str, purpose: str) -> None:
        """The engine, the gate, and back with what the gate said."""
        assert self.place  # nosec B101 - for the type checker
        prompt, patch, last = original, "", ""
        for cycle in range(MAX_REPAIR_CYCLES + 1):
            await self.session(prompt, purpose if cycle == 0 else "repair")
            patch = await self.place.change()
            self.first = purpose == "write" and cycle == 0
            try:
                if not patch.strip():
                    raise RedPatch(f"{NO_CHANGE}; not pushing.", NO_CHANGE_OUTPUT, RunResult())
                await sandbox.run_escalated_patch(
                    self.task, self.secret, patch, label=self.engine,
                    source=f"file://{self.place.kept}", before_push=self.before_push)  # fmt: skip
                return
            except services.ServicesUnavailable as err:  # lane D: this machine's, not the change's
                raise GivenBack(f"a service beside the checks was not there: {err}") from err
            except RedPatch as red:
                self.measured(red.result or RunResult(), False)
                self.result.repair_cycles += 1
                last = red.check_output
                self.result.check_output = last[-4000:]
                log.warning("task %s red (%d/%d)", self.task.task_id, cycle, MAX_REPAIR_CYCLES)
                prompt = sandbox.repair_message(original, last, cycle + 1)
        reason = (f"red after {MAX_REPAIR_CYCLES} repair cycle(s); not pushing. Last check "
                  f"output:\n{last[-1500:]}")  # fmt: skip
        if self.escalate:
            shown = patch.encode(errors="surrogateescape").decode(errors="replace")
            raise EscalationHandoff(reason, shown, last)
        raise PoisonError(reason)

    def measured(self, one: RunResult, green: bool) -> None:
        """What one pass through the gate adds to the task's numbers."""
        whole = self.result
        if self.first:
            whole.first_pass_green = green
            whole.gate_stage1_ms, whole.gate_stage2_ms = one.gate_stage1_ms, one.gate_stage2_ms
            whole.gate_types_ms = one.gate_types_ms
        whole.changed_files, whole.changed_lines = one.changed_files, one.changed_lines
        whole.new_tests_fail_on_base = one.new_tests_fail_on_base
        whole.protected_restored += one.protected_restored
        if one.extra.get("restored"):
            self.sections["Protected files restored"] = one.extra["restored"]
        if green:
            whole.check_output = one.check_output
            self.sections.update(one.extra.get("pr_sections") or {})

    async def before_push(self, repo: str, base: str, gated: RunResult) -> None:
        """The reviewers of a green change, in a clean clone that holds it."""
        assert self.place  # nosec B101 - for the type checker
        self.measured(gated, True)
        env, message = self.place.env, sandbox.build_message(self.task)
        with sandbox.lane_git_calls(self.place.git):
            diff = await sandbox.workspace_diff(repo, env, base)
            await self.tests_changed(repo, env, base)
        self.reviewed = []
        if self.review is not None:  # as the agents: only when a switch asks for it
            with _codex_distrusts(repo):
                verdict = await self.review.judge(diff, message, base, repo)
            if verdict.action == "revise":
                raise Revise(verdict.notes)
            if verdict.action == "escalate" and self.escalate:
                raise EscalationHandoff(verdict.reason, diff, verdict.notes)
            if verdict.action != "push":
                raise PoisonError(f"{verdict.reason}; not pushing. {verdict.notes[-1500:]}")
            self.reviewed.append("the swarm's own reviewers: no objection")
        await self.other_engine(diff, base, repo)

    async def other_engine(self, diff: str, base: str, repo: str) -> None:
        reviewer = crossreview.other(self.engine)
        if not reviewer:
            self.reviewed.append("no other engine: none is turned on (HOSTED_ENGINES)")
            return
        verdict, used = await crossreview.judge(reviewer, self.task, diff, base, repo, self.allow)
        await self.spend(used)
        if verdict.missing and crossreview.required():
            why = f"CODEX_REVIEW_REQUIRED=1, and there is no review: {verdict.missing}"
            if verdict.trouble is None:  # the next try would end as this one did
                raise PoisonError(f"{why}; not pushing")
            raise GivenBack(why, getattr(verdict.trouble, "lasting", False))
        if verdict.blocks and not self.objected:
            self.objected = True
            raise Revise(verdict.blocks)
        if verdict.blocks:
            title = engines.adapter(reviewer).TITLE
            raise PoisonError(
                f"{title}'s review still blocks after one revision; not pushing. {verdict.blocks}"
            )
        self.reviewed.append(verdict.said)

    async def tests_changed(self, repo: str, env: dict, base: str) -> None:
        if not (sandbox.protect_tests_on() and sandbox.tests_change_allowed(self.task)):
            return
        changed = await sandbox.touched_paths(repo, env, base)
        at_base = set(await sandbox._git_paths(["ls-tree", "-r", "--name-only", base], repo, env))
        tests = await sandbox._tests_paths(repo, env, base)
        self.sections["Existing tests changed"] = [
            p for p in changed if p in at_base and checks_profile.matches(p, tests)]  # fmt: skip

    async def reviewer_is_there(self) -> None:
        """With CODEX_REVIEW_REQUIRED=1 nothing is written that nobody could review: a run
        whose change waits for a reviewer is paid, and lost."""
        reviewer = crossreview.other(self.engine)
        if not reviewer or not crossreview.required():
            return
        assert self.place  # nosec B101 - for the type checker
        try:
            await crossreview.can_review(reviewer, self.task, self.place.repo, self.allow)
        except (Refused, Trouble) as err:
            title = engines.adapter(reviewer).TITLE
            why = f"CODEX_REVIEW_REQUIRED=1, and {title} cannot review now: {err}"
            raise GivenBack(why, getattr(err, "lasting", False)) from err

    async def written_by(self) -> str:
        paid = "with the sign-in of this machine's owner"
        if settings.auth(self.engine) == settings.KEY:
            async with session.database() as conn:
                cost, whole = await ledger.written_for(conn, self.task.task_id, self.engine)
            paid = f"by API key, ${cost:.2f}" + ("" if whole else " and runs of unknown cost")
        title = engines.adapter(self.engine).TITLE
        return f"{title}, model {self.model or 'of its own choice'}, {paid}"

    async def whole(self) -> RunResult:
        assert self.place  # nosec B101 - for the type checker
        await self.reviewer_is_there()
        message = await prompt_of(self.task, self.place)
        prompt, purpose = message, "write"
        while True:  # at most once round for each kind of reviewer
            try:
                await self.until_green(prompt, purpose)
                break
            except Revise as notes:
                log.warning("task %s: a reviewer objects; one revision", self.task.task_id)
                prompt, purpose = sandbox.revision_message(message, str(notes)), "repair"
        self.result.extra["pr_sections"] = {
            "Written by": [await self.written_by()],
            "Reviewed by": self.reviewed,
            **self.sections,
        }
        return self.result


async def run(task, secret: str, budget, review=None, escalate: bool = False) -> RunResult:
    """agent_worker.RUNNER of an engine lane: as sandbox.run_sandboxed_aider, a green
    result is pushed, everything else raises, and red never pushes."""
    work = Work(task.engine, task, secret, budget, review, escalate)
    if not work.result.branch.startswith("feature/"):
        raise PoisonError(f"refusing to push non-feature branch {work.result.branch!r}")
    if not engine_route.model_fits(task.engine, task.model):
        raise PoisonError(f"{task.engine} does not run the model {task.model}")
    if sealed_gate.mode() == "container":
        if why := await sealed_gate.ready(sandbox._run):  # before anything is spent on it
            raise GivenBack(f"the sealed gate is not ready: {why}")
    used = await session.used(task.task_id)
    work.allow, work.result.tokens_spent = work.allow.less(used), used.tokens
    os.makedirs(sandbox.SANDBOX_WORKDIR, exist_ok=True)
    name = f"task-{task.task_id[:8]}-eng-"
    workdir = os.path.realpath(tempfile.mkdtemp(prefix=name, dir=sandbox.SANDBOX_WORKDIR))
    try:
        async with _alive(workdir):
            work.place = await clones(task, secret, workdir, work.result.branch)
            return await work.whole()
    except PoisonError as err:
        work.result.blocked = work.result.blocked or isinstance(err, BlockedError)
        work.result.check_output = storable(work.result.check_output)
        err.result, err.args = work.result, (storable(str(err)),)
        if isinstance(err, EscalationHandoff):
            err.failing_diff, err.gate_output = map(storable, (err.failing_diff, err.gate_output))
        raise
    except (RuntimeError, FileNotFoundError) as err:  # git said no: as in the agents
        poison = PoisonError(storable(str(err).replace(secret, "***") if secret else str(err)))
        poison.result = work.result
        raise poison from err
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
