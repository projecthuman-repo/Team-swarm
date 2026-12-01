#!/usr/bin/env python3
"""Run a mined task pack and measure resolution (code-quality round Q10).

One configuration per process — the agent reads its settings at import —
called through `scripts/shadow_eval.py --pack <name>`:

    shadow_eval.py --pack <name> --label <A> [--runs 3] [--mirror <checkout>]
    shadow_eval.py --pack-report <A.jsonl> [<B.jsonl>]      the report; with B, paired

For each task and run: the task's base commit is put on the `integration`
branch of a scratch bare clone of the mirror; the same sandbox flow runs
(clone, engine, gate, repair, every Q2–Q8 step) with the push replaced by a
no-op delivery — pack runs never push — that grades the final workspace with
the held-out tests: `resolved` means every fail-to-pass and pass-to-pass file
passes. The engine never sees held_out/ or the reference change. Each run is
appended to eval/runs/<pack>/<label>.jsonl as it finishes; a run interrupted
mid-pack resumes from there. Statistics: agent/eval_stats.py.
"""

from __future__ import annotations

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
    the held-out copies in place."""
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
        if code != 0:
            return False
    return True


async def run_pack(pack: str, label: str, runs: int = 3, mirror: str | None = None,
                   packs_dir: str = PACKS, out: str | None = None,
                   hard_only: bool = False) -> list[dict]:  # fmt: skip
    from mine_pack import load_pack
    from swarm.v1 import task_pb2

    from agent import review_gate, sandbox
    from agent.sandbox import BlockedError, PoisonError

    instances = load_pack(os.path.join(packs_dir, pack))
    if hard_only:  # Q13: a comparison on the swarm-hard tasks only (candidates, Q14)
        instances = [i for i in instances if is_hard(i)]
    out = out or results_path(pack, label)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    done = {(r["task"], r["run"]) for r in load_results(out)}
    scratch = tempfile.mkdtemp(prefix="pack-eval-")
    remotes: dict[str, str] = {}
    saved_remote = sandbox._remote
    try:
        for inst in instances:
            source = mirror or inst["repository"]
            if source not in remotes:  # one scratch bare clone per repository
                bare = os.path.join(scratch, f"remote-{len(remotes)}.git")
                subprocess.run(["git", "clone", "-q", "--bare", source, bare], check=True)
                remotes[source] = bare
            bare = remotes[source]
            for run in range(runs):
                if (inst["id"], run) in done:
                    continue
                subprocess.run(["git", "update-ref", "refs/heads/integration", inst["base"]],
                               cwd=bare, check=True)  # fmt: skip
                sandbox._remote = lambda secret, bare=bare: f"file://{bare}"
                record = await one_run(inst, run, task_pb2, review_gate, sandbox,
                                       BlockedError, PoisonError)  # fmt: skip
                with open(out, "a") as f:
                    f.write(json.dumps(record) + "\n")
    finally:
        sandbox._remote = saved_remote
        shutil.rmtree(scratch, ignore_errors=True)
    return load_results(out)


async def one_run(inst, run, task_pb2, review_gate, sandbox, BlockedError, PoisonError) -> dict:
    from agent import candidates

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
    except BlockedError as err:
        result = err.result
        record.update(blocked=True)
    except PoisonError as err:
        result = err.result
        record.update(no_change=str(err).startswith(sandbox.NO_CHANGE), error=str(err)[:300])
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
