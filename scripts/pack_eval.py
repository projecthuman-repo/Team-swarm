#!/usr/bin/env python3
"""Run a mined task pack and measure resolution (code-quality round Q10).

One configuration per process — the agent reads its settings at import —
called through `scripts/shadow_eval.py --pack <name>`:

    shadow_eval.py --pack <name> --label <A> [--runs 3] [--mirror <checkout>]
    shadow_eval.py --pack-report <A.jsonl> [<B.jsonl>]      the report; with B, paired

For each task and run: the task's base commit is put on the `integration`
branch (and on FORGEJO_BASE_BRANCH, and as HEAD) of a scratch bare
repository that holds only that commit's history (Q16); the same sandbox flow runs
(clone, engine, gate, repair, every Q2–Q8 step) with the push replaced by a
no-op delivery — pack runs never push — that grades the final workspace with
the held-out tests: `resolved` means every fail-to-pass and pass-to-pass file
passes. The engine never sees held_out/ or the reference change. Each run is
appended to eval/runs/<pack>/<label>.jsonl as it finishes; a run interrupted
mid-pack resumes from there; a run past its timeout is recorded as failed.
Statistics: agent/eval_stats.py.

As the worker does (Q16): CONTEXT_PACK=1 appends the context pack to the
task, LESSONS_FROM_OUTCOMES=1 writes a red-then-green run's lesson — both need
the database at DATABASE_URL, and the run stops when it is not reachable.
The lessons a side writes stay in that side: each run index (one pass through
the pack) has its own copy of the lessons table, and of the outbox, in schema
pack_eval_<results file>_r<run> — a later task of the same pass reads them, the
same task's next run and anything outside the side never do — dropped once the
side is complete (kept while it can resume). `--bases DIR` (a side in an
engine's image): DIR/<id>.git holds each task's base alone (write_bases).
EVAL_Q16=0 runs the pack as Q10–Q13 did.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "agent", "gen"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from agent import eval_stats  # noqa: E402

PACKS = os.path.join(ROOT, "eval", "packs")
RUNS = os.path.join(ROOT, "eval", "runs")
DATABASE_URL_DEFAULT = "postgres://postgres:dev@localhost:5432/swarm"  # the worker's


def q16_on() -> bool:
    """EVAL_Q16=0: the evaluation as Q10–Q13 ran it (D-081)."""
    return os.environ.get("EVAL_Q16", "1") != "0"


def needs_database() -> bool:
    """The settings a pack run applies through the database, as the worker does."""
    from agent import outcome_lessons

    return os.environ.get("CONTEXT_PACK", "") == "1" or outcome_lessons.enabled()


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or DATABASE_URL_DEFAULT


def database_reachable() -> bool:
    """One connection to DATABASE_URL, opened and closed."""
    import asyncio

    async def probe() -> None:
        import asyncpg

        conn = await asyncpg.connect(database_url(), timeout=5)
        await conn.close()

    try:
        asyncio.run(probe())
    except Exception:  # noqa: BLE001 - any failure means: not reachable from here
        return False
    return True


def indexed_signatures() -> int | None:
    """How many of a repository's signatures the context pack can draw on; None:
    the database does not say."""
    import asyncio

    async def count() -> int:
        import asyncpg

        conn = await asyncpg.connect(database_url(), timeout=5)
        try:
            return await conn.fetchval("SELECT count(*) FROM lessons WHERE tag = 'codex-index'")
        finally:
            await conn.close()

    try:
        return asyncio.run(count())
    except Exception:  # noqa: BLE001 - as database_reachable
        return None


async def open_database():
    import asyncpg

    try:
        return await asyncpg.create_pool(database_url(), min_size=1, max_size=2, timeout=5)
    except (OSError, asyncpg.PostgresError, TimeoutError) as err:
        raise SystemExit(
            f"CONTEXT_PACK=1 / LESSONS_FROM_OUTCOMES=1 need the database at DATABASE_URL: {err}"
        ) from err


class EvalScope:
    """The pool with a pass's own `lessons` and `outbox` first on the search
    path: what the worker reads and writes, kept out of the live tables (Q16)."""

    def __init__(self, pool, schema: str, path: str) -> None:
        self.pool, self.schema, self.path = pool, schema, path

    @contextlib.asynccontextmanager
    async def acquire(self):
        async with self.pool.acquire() as conn:
            await conn.execute(f"SET search_path TO {self.path}")
            try:
                yield conn
            finally:
                await conn.execute("RESET search_path")

    async def fetch(self, *args):
        async with self.acquire() as conn:
            return await conn.fetch(*args)

    async def fetchval(self, *args):
        async with self.acquire() as conn:
            return await conn.fetchval(*args)

    async def execute(self, *args):
        async with self.acquire() as conn:
            return await conn.execute(*args)


def scope_schema(out: str, run: int) -> str:
    digest = hashlib.sha256(os.path.abspath(out).encode()).hexdigest()[:16]
    return f"pack_eval_{digest}_r{run}"


async def eval_scope(pool, out: str, run: int, fresh: bool) -> EvalScope:
    """The scope of one pass: on first use (or `fresh`, no run of it recorded)
    a copy of the live lessons and an empty outbox; on resume, as it was left."""
    schema = scope_schema(out, run)
    async with pool.acquire() as conn:
        path = f'"{schema}", ' + await conn.fetchval("SHOW search_path")
        async with conn.transaction():
            if fresh:
                await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            if await conn.fetchval("SELECT to_regclass($1)", f'"{schema}".lessons') is None:
                cols = await conn.fetchval(
                    "SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) "
                    "FROM pg_attribute WHERE attrelid = 'lessons'::regclass AND attnum > 0 "
                    "AND NOT attisdropped AND attgenerated = ''"
                )
                await conn.execute(
                    f'CREATE SCHEMA IF NOT EXISTS "{schema}"; '
                    f'CREATE TABLE "{schema}".lessons (LIKE lessons INCLUDING ALL); '
                    f'CREATE TABLE "{schema}".outbox (LIKE outbox INCLUDING ALL)'
                )
                # our hex schema name and the catalog's quote_ident() columns
                copy = f'INSERT INTO "{schema}".lessons ({cols}) SELECT {cols} FROM lessons'  # nosec B608
                await conn.execute(copy)
    return EvalScope(pool, schema, path)


class MemoryBudget:
    """A budget with no Valkey: pack runs are self-contained."""

    def __init__(self) -> None:
        self.used = 0

    async def spend(self, n: int) -> None:
        self.used += n

    async def spent(self) -> int:
        return self.used


class MemoryRubric:
    """The one database call a ReviewGate makes (the rubric counter), in memory,
    so pre-push review can be part of a pack run (Q13)."""

    def __init__(self) -> None:
        self.misses: dict[str, int] = {}

    async def fetchval(self, sql: str, task_id, *args):
        key = str(task_id)
        self.misses[key] = self.misses.get(key, 0) + 1
        return self.misses[key]


def is_hard(inst: dict) -> bool:
    return "swarm-hard" in inst.get("labels", []) or "[swarm-hard]" in inst.get("title", "")


def results_path(pack: str, label: str) -> str:
    return os.path.join(RUNS, pack, f"{label}.jsonl")


def load_results(path: str) -> list[dict]:
    try:
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


async def grade(repo: str, env: dict, instance: dict) -> bool:
    """Every fail-to-pass and pass-to-pass file passes in the final workspace,
    the held-out copies in place. A held-out file past its timeout fails (Q16)."""
    from agent.sandbox import QUALITY_CHECK_TIMEOUT_S, _run

    held = os.path.join(instance["dir"], "held_out")
    for dirpath, _, names in os.walk(held):
        for name in names:
            src = os.path.join(dirpath, name)
            dest = os.path.join(repo, os.path.relpath(src, held))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(src, dest)
    for path in instance["fail_to_pass"] + instance["pass_to_pass"]:
        try:
            code, _ = await _run([*instance["tests_run"], path], repo, env,
                                 QUALITY_CHECK_TIMEOUT_S, check=False)  # fmt: skip
        except FileNotFoundError:
            return False
        except TimeoutError:
            if not q16_on():
                raise
            return False
        if code != 0:
            return False
    return True


async def run_pack(pack: str, label: str, runs: int = 3, mirror: str | None = None,
                   packs_dir: str = PACKS, out: str | None = None,
                   hard_only: bool = False, pool=None,
                   bases: str | None = None) -> list[dict]:  # fmt: skip
    from mine_pack import load_pack
    from swarm.v1 import task_pb2

    from agent import lessons, outcome_lessons, review_gate, sandbox
    from agent.sandbox import BlockedError, PoisonError

    instances = load_pack(os.path.join(packs_dir, pack))
    if hard_only:  # Q13: a comparison on the swarm-hard tasks only (candidates, Q14)
        instances = [i for i in instances if is_hard(i)]
    out = out or results_path(pack, label)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    done = {(r["task"], r["run"]) for r in load_results(out)}
    q16 = q16_on()
    own_pool = None
    pool = pool if q16 else None  # EVAL_Q16=0: as Q10, neither is applied
    if q16 and pool is None and needs_database():  # C22: what the worker reads them from
        pool = own_pool = await open_database()
    scratch = tempfile.mkdtemp(prefix="pack-eval-")
    remotes: dict[str, str] = {}
    saved_remote, saved_backend = sandbox._remote, lessons.BACKEND
    scopes: dict[int, EvalScope] = {}
    try:
        if pool is not None and outcome_lessons.enabled():  # what a side writes stays in it
            lessons.BACKEND = "pgvector"  # no qdrant/chroma mirror of a pass's lessons
            for run in range(runs):
                if any((i["id"], run) not in done for i in instances):
                    fresh = not any(r == run for _, r in done)
                    scopes[run] = await eval_scope(pool, out, run, fresh)
        for n, inst in enumerate(instances):
            source = (os.path.join(bases, f"{inst['id']}.git") if bases
                      else mirror or inst["repository"])  # fmt: skip
            if source not in remotes:  # one scratch bare clone per repository
                bare = os.path.join(scratch, f"remote-{len(remotes)}.git")
                subprocess.run(["git", "clone", "-q", "--bare", source, bare], check=True)
                remotes[source] = bare
            bare = remotes[source]
            if q16 and any((inst["id"], run) not in done for run in range(runs)):
                # C25: the engine's origin is a repository of the base alone
                bare = base_remote(os.path.join(scratch, f"task-{n}.git"))
            for run in range(runs):
                if (inst["id"], run) in done:
                    continue
                if q16:  # C24: every branch a clone may take is the base
                    put_base(remotes[source], bare, inst["base"])
                else:
                    subprocess.run(["git", "update-ref", "refs/heads/integration", inst["base"]],
                                   cwd=bare, check=True)  # fmt: skip
                sandbox._remote = lambda secret, bare=bare: f"file://{bare}"
                for again in (True, False):
                    record = await one_run(inst, run, task_pb2, review_gate, sandbox, BlockedError,
                                           PoisonError, pool=scopes.get(run, pool))  # fmt: skip
                    if not q16 or record.get("timed_out") or asked_a_model(record["tokens"]):
                        break
                    if not again:
                        raise SystemExit(NOBODY_WORKED.format(inst["id"], record.get("error", ""))
                                         + " The same command goes on from here.")  # fmt: skip
                with open(out, "a") as f:
                    f.write(json.dumps(record) + "\n")
        if pool is not None and outcome_lessons.enabled():
            for run in range(runs):  # the side is complete: no pass of it to resume
                await pool.execute(f'DROP SCHEMA IF EXISTS "{scope_schema(out, run)}" CASCADE')
    finally:
        sandbox._remote, lessons.BACKEND = saved_remote, saved_backend
        shutil.rmtree(scratch, ignore_errors=True)
        if own_pool is not None:
            await own_pool.close()
    return load_results(out)


def base_remote(path: str) -> str:
    """An empty bare repository whose HEAD names `integration` (Q16, C24/C25)."""
    subprocess.run(["git", "init", "-q", "--bare", path], check=True)
    subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/integration"], cwd=path,
                   check=True)  # fmt: skip
    return path


def write_bases(instances: list[dict], mirror: str | None, dest: str) -> None:
    """DEST/<id>.git for each task, holding its base's history alone: what a
    side in an engine's image is given instead of the mirror, so nothing in
    that container reaches a reference fix (Q16)."""
    with tempfile.TemporaryDirectory(prefix="pack-bases-") as scratch:
        clones: dict[str, str] = {}
        for inst in instances:
            source = mirror or inst["repository"]
            if source not in clones:
                clones[source] = os.path.join(scratch, f"{len(clones)}.git")
                subprocess.run(["git", "clone", "-q", "--bare", source, clones[source]],
                               check=True)  # fmt: skip
            remote = base_remote(os.path.join(dest, f"{inst['id']}.git"))
            put_base(clones[source], remote, inst["base"])


def put_base(source: str, remote: str, base: str) -> None:
    """The base commit, and only its history, on `integration` and on the
    pull requests' base branch (FORGEJO_BASE_BRANCH) of `remote`: whichever
    branch the sandbox clones — the base branch, or HEAD with SWARM_OPEN_PR=0 —
    is the base, and no later commit (the reference change) is reachable."""
    from agent import pull_requests

    branches = dict.fromkeys(["integration", pull_requests.base_branch()])
    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "push", "-q", "--no-verify",
                    "--force", remote, *(f"{base}:refs/heads/{b}" for b in branches)],
                   cwd=source, check=True)  # fmt: skip


NOBODY_WORKED = (
    "{}: the engine spent no tokens, twice: no model answered it, or it never started ({}). "
    "Stopped, and this run is not recorded: a green rate nobody worked for is no result."
)


ONLY_TIMEOUTS = (
    "all {} run(s) ended at the engine's time limit (TASK_TIMEOUT_S): the engine or its model "
    "hangs, or the limit is too short for this machine; that is no result."
)


def asked_a_model(tokens: int) -> bool:
    """Whether a run cost what any answer of a model costs (D-102). The sandbox
    counts 1 for an engine that reported none. A scripted or custom engine
    reports what it likes and is always taken at its word."""
    from agent import sandbox

    if sandbox.ENGINE_CMD or sandbox.ENGINE == "nano-claude-code":  # prints no count
        return True
    return tokens >= 100


async def one_run(inst, run, task_pb2, review_gate, sandbox, BlockedError, PoisonError,
                  pool=None) -> dict:  # fmt: skip
    from agent import candidates, outcome_lessons

    tid = str(uuid.uuid4())
    title = inst["title"] + (f"\n\n{inst['body']}" if inst.get("body") else "")
    task = task_pb2.Task(task_id=tid, role=inst.get("role", "backend"), title=title,
                         branch=f"feature/eval-{tid[:8]}", budget_tokens=200_000)  # fmt: skip
    labels = tuple(inst.get("labels", []))
    graded: dict = {}

    async def deliver(repo, env, base, result):
        graded["resolved"] = await grade(repo, env, inst)

    sandbox.TASK_LABELS.set(labels)
    token = sandbox.DELIVERY.set(deliver)
    hard = is_hard(inst)
    if pool is not None and os.environ.get("CONTEXT_PACK", "") == "1":
        from agent.context_pack import build_context

        # C22: as handle_task, after swarm-hard is decided (R11)
        task.title += await build_context(pool, task.title, task.role)
    review = None
    if review_gate.wanted(hard):  # pre-push review, when a flag asks for it (Q13)
        review = review_gate.ReviewGate(MemoryRubric(), tid, hard, False)
    start = time.monotonic()
    record = {"task": inst["id"], "run": run, "size": inst["reference"]["lines"],
              "role": inst.get("role", "backend"), "resolved": False, "green": False,
              "first_pass_green": False, "repair_cycles": 0, "no_change": False,
              "blocked": False, "restored": 0, "tokens": 0}  # fmt: skip
    try:
        flow = {"review": review} if review is not None else {}
        # Q14: candidates when SPECULATIVE_CANDIDATES > 1 on a swarm-hard task (compare 9)
        result = await candidates.run(task, "none", budget=MemoryBudget(), hard=hard, **flow)
        record.update(green=True, resolved=bool(graded.get("resolved")))
        if pool is not None and outcome_lessons.enabled():  # C22: as the worker does
            try:
                await outcome_lessons.from_run(pool, task, result, "pack-eval")
            except Exception as err:  # noqa: BLE001 - as the worker: never the run's outcome
                record["lesson_error"] = str(err)[:300]
    except BlockedError as err:
        result = err.result
        record.update(blocked=True)
    except PoisonError as err:
        result = err.result
        record.update(no_change=str(err).startswith(sandbox.NO_CHANGE), error=str(err)[:300])
    except TimeoutError as err:  # C26: the run fails, the pack goes on
        if not q16_on():
            raise
        result = None
        record.update(timed_out=True, error=f"timeout: {err}"[:300])
    finally:
        sandbox.DELIVERY.reset(token)
    if result is not None:
        record.update(first_pass_green=bool(result.first_pass_green),
                      repair_cycles=result.repair_cycles, restored=result.protected_restored,
                      tokens=result.tokens_spent)  # fmt: skip
    record["wall_s"] = round(time.monotonic() - start, 3)
    return record


def summary(results: list[dict]) -> dict:
    """Rates overall, by size tercile and by role."""
    sizes = {r["task"]: r["size"] for r in results}
    third = eval_stats.terciles(sizes)
    out = {"all": eval_stats.rates(results), "by_size": {}, "by_role": {}}
    for name in ("small", "medium", "large"):
        subset = [r for r in results if third[r["task"]] == name]
        if subset:
            out["by_size"][name] = eval_stats.rates(subset)
    for role in sorted({r["role"] for r in results}):
        out["by_role"][role] = eval_stats.rates([r for r in results if r["role"] == role])
    return out


def _pct(v) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def report(a_label: str, a: list[dict], b_label: str | None = None,
           b: list[dict] | None = None) -> tuple[str, eval_stats.Comparison | None]:  # fmt: skip
    """Markdown; with B, the paired comparison of the resolved rate (the deciding metric)."""
    cols = [(a_label, summary(a))] + ([(b_label, summary(b))] if b is not None else [])
    lines = ["# Pack evaluation", "", "| metric | " + " | ".join(f"`{c}`" for c, _ in cols) + " |",
             "|---|" + "---|" * len(cols)]  # fmt: skip
    rows = [
        ("resolved rate (deciding)", "resolved"),
        ("gate green rate", "green"),
        ("first-pass green", "first_pass_green"),
        ("green but unresolved", "green_but_unresolved"),
        ("no change", "no_change"),
        ("blocked", "blocked"),
    ]
    for title, key in rows:
        lines.append(f"| {title} | " + " | ".join(_pct(s["all"].get(key)) for _, s in cols) + " |")
    lines.append("| tokens per resolved task | " + " | ".join(
        "n/a" if s["all"].get("tokens_per_resolved") is None
        else f"{s['all']['tokens_per_resolved']:.0f}" for _, s in cols) + " |")  # fmt: skip
    lines.append("| runs | " + " | ".join(str(s["all"].get("runs", 0)) for _, s in cols) + " |")
    for group in ("by_size", "by_role"):
        header = " | ".join(f"`{c}`" for c, _ in cols)
        lines += ["", f"| resolved {group.replace('_', ' ')} | {header} |",
                  "|---|" + "---|" * len(cols)]  # fmt: skip
        keys = sorted({k for _, s in cols for k in s[group]},
                      key=lambda k: ("small", "medium", "large").index(k)
                      if k in ("small", "medium", "large") else 9)  # fmt: skip
        for k in keys:
            lines.append(f"| {k} | " + " | ".join(
                _pct(s[group].get(k, {}).get("resolved")) for _, s in cols) + " |")  # fmt: skip
    comparison = None
    if b is not None:
        comparison = eval_stats.paired(eval_stats.per_task(a), eval_stats.per_task(b))
        lines += ["", "## Paired comparison (resolved, B − A, by task)", "",
                  f"- tasks: {comparison.tasks}",
                  f"- mean difference: {comparison.mean:+.3f}",
                  f"- standard error: {comparison.se:.3f}",
                  f"- 95 % interval: [{comparison.low:+.3f}, {comparison.high:+.3f}]",
                  f"- **verdict: {comparison.verdict}**"
                  + (f" (about {comparison.tasks_needed} tasks would be needed to detect the "
                     "observed difference)" if comparison.tasks_needed else "")]  # fmt: skip
    return "\n".join(lines), comparison
