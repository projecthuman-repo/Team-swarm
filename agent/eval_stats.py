"""The statistics of a pack evaluation (code-quality round Q10).

Method: Miller, "Adding Error Bars to Evals: A Statistical Approach to
Language Model Evaluations" (arXiv 2411.00640). Each task is one
observation; its score is the mean over its runs (resolving the per-task
noise of repeated sampling). Two configurations are compared *paired by
task*: d_i = mean_B(task i) - mean_A(task i), over the tasks both ran.

    mean  = sum(d_i) / n
    SE    = sd(d) / sqrt(n)              sd with n - 1 (the sample standard deviation)
    95 %  = mean -/+ 1.96 * SE           the CLT interval the paper recommends

Verdict: ADOPT only when the interval's lower bound is above zero, REJECT
when its upper bound is below zero, otherwise NO DIFFERENCE DETECTED —
with the number of tasks a paired comparison would need to detect the
observed difference at 5 % significance and 80 % power,
n = ceil(((1.96 + 0.8416) * sd / |mean|)^2) (the paper's power analysis).
A point estimate never adopts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Z_95 = 1.959963984540054  # two-sided 95 %
Z_POWER_80 = 0.8416212335729143  # one-sided 80 % power

ADOPT, REJECT, NO_DIFFERENCE = "ADOPT", "REJECT", "NO DIFFERENCE DETECTED"


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def sample_sd(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def per_task(runs: list[dict], key: str = "resolved") -> dict[str, float]:
    """{task: mean of `key` over its runs} (booleans count as 0/1)."""
    out: dict[str, list[float]] = {}
    for r in runs:
        out.setdefault(r["task"], []).append(float(bool(r[key])))
    return {task: mean(vals) for task, vals in out.items()}


@dataclass
class Comparison:
    tasks: int
    mean: float
    se: float
    low: float
    high: float
    verdict: str
    tasks_needed: int | None  # NO DIFFERENCE only; None = no difference observed at all

    def row(self) -> str:
        needed = f"; ~{self.tasks_needed} tasks to detect it" if self.tasks_needed else ""
        return (f"{self.mean:+.3f} [{self.low:+.3f}, {self.high:+.3f}] over {self.tasks} "
                f"task(s): {self.verdict}{needed}")  # fmt: skip


def paired(a: dict[str, float], b: dict[str, float]) -> Comparison:
    """B minus A over the tasks both have."""
    common = sorted(set(a) & set(b))
    diffs = [b[t] - a[t] for t in common]
    n = len(diffs)
    m = mean(diffs)
    sd = sample_sd(diffs)
    se = sd / math.sqrt(n) if n else 0.0
    low, high = m - Z_95 * se, m + Z_95 * se
    if n >= 2 and low > 0:
        verdict = ADOPT
    elif n >= 2 and high < 0:
        verdict = REJECT
    else:
        verdict = NO_DIFFERENCE
    needed = None
    if verdict == NO_DIFFERENCE and m != 0:
        spread = sd if sd > 0 else abs(m)  # one task, or identical differences
        needed = math.ceil(((Z_95 + Z_POWER_80) * spread / abs(m)) ** 2)
    return Comparison(n, m, se, low, high, verdict, needed)


def terciles(sizes: dict[str, int]) -> dict[str, str]:
    """{task: small|medium|large} by the reference change's size (rank thirds)."""
    ordered = sorted(sizes, key=lambda t: (sizes[t], t))
    n = len(ordered)
    out = {}
    for i, task in enumerate(ordered):
        out[task] = ("small", "medium", "large")[min(3 * i // max(n, 1), 2)]
    return out


def rates(runs: list[dict]) -> dict[str, float | None]:
    """The run-level rates of one configuration."""
    n = len(runs)
    if not n:
        return {}
    resolved = [r for r in runs if r["resolved"]]
    green = [r for r in runs if r["green"]]
    tokens_resolved = sum(r["tokens"] for r in runs) / len(resolved) if resolved else None
    return {
        "runs": n,
        "resolved": len(resolved) / n,
        "green": len(green) / n,
        "first_pass_green": sum(1 for r in runs if r["first_pass_green"]) / n,
        # how often the gate passed a wrong change
        "green_but_unresolved": sum(1 for r in green if not r["resolved"]) / n,
        "no_change": sum(1 for r in runs if r["no_change"]) / n,
        "blocked": sum(1 for r in runs if r["blocked"]) / n,
        "restored_files": sum(r["restored"] for r in runs) / n,
        "tokens_per_resolved": tokens_resolved,
        "wall_s": sum(r["wall_s"] for r in runs) / n,
    }
