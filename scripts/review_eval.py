#!/usr/bin/env python3
"""Reviewer catch rate (code-quality round Q11).

Runs one reviewer configuration over the review pack (`eval/review/cases/`):
twenty-plus small changes that each carry one seeded defect of a named
class, and ten-plus clean changes, in Python and TypeScript. Reports the
catch rate on the seeded changes and the false-block rate on the clean
ones, by class and by language; with two result files, Q10's paired
comparison by case (agent/eval_stats.py).

    review_eval.py [--reviewer lenses[,rubric][,codex]] [--runs 3] [--label L]
    review_eval.py --report A.jsonl [B.jsonl]
    review_eval.py --list

A reviewer sees what the pre-push review step gives it (agent/review_gate.py):
the task spec and the diff — never the case's check or its stated defect.
`lenses` is the independent verifier's three lenses (agent/verifier.py),
`rubric` its rubric grader (a MISS blocks), `codex` the Codex reviewer
(agent/codex_review.py) on a scratch repository holding the change. Their
findings are aggregated as the gate does: any BLOCK blocks, an ERROR blocks
(fail-closed), Codex's ERROR only with CODEX_REVIEW_REQUIRED=1.

The dimension is the reviewer's model: VERIFIER_MODEL and VERIFIER_API_BASE
(read at import, so one configuration per process; `make models
REVIEW_MODEL=<tag>` pulls a second one). Results append to
eval/runs/review/<label>.jsonl as each case finishes; a rerun of the same
configuration (reviewers and model) resumes, another one is refused (Q16).
The default label is VERIFIER_MODEL (or `default`), with `+<reviewers>`
when they are not `lenses`. An unreachable rubric grader is an ERROR, as
an unreachable lens is (it blocks, fail-closed, and is counted).
EVAL_Q16=0 restores the Q11 behaviour (D-081).
"""

from __future__ import annotations

import argparse
import difflib
import os
import subprocess
import sys
import tempfile
import time
import tomllib

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from agent import eval_stats  # noqa: E402

CASES = os.path.join(ROOT, "eval", "review", "cases")
RUNS = os.path.join(ROOT, "eval", "runs", "review")
REVIEWERS = ("lenses", "rubric", "codex")
CLEAN = "clean"


def q16_on() -> bool:
    """EVAL_Q16=0: the review evaluation as Q11 ran it (D-081)."""
    return os.environ.get("EVAL_Q16", "1") != "0"


def reviewed_after(case: dict) -> str:
    """The file after the change under review: the correct change, with the
    seeded line in place of the correct one for a seeded case."""
    defect = case.get("defect")
    if not defect:
        return case["after"]
    lines = case["after"].splitlines(keepends=True)
    i = defect["line"] - 1
    if lines[i].rstrip("\n") != defect["correct"]:
        raise ValueError(f"{case['id']}: line {defect['line']} is not the stated correct line")
    lines[i] = defect["seeded"] + "\n"
    return "".join(lines)


def unified_diff(path: str, before: str, after: str) -> str:
    body = difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True), f"a/{path}", f"b/{path}"
    )
    return f"diff --git a/{path} b/{path}\n" + "".join(body)


def load_cases(directory: str = CASES) -> list[dict]:
    cases = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".toml"):
            continue
        with open(os.path.join(directory, name), "rb") as f:
            case = tomllib.load(f)
        if case["id"] != name[: -len(".toml")]:
            raise ValueError(f"{name}: id {case['id']!r} does not match the file name")
        case["reviewed"] = reviewed_after(case)
        case["diff"] = unified_diff(case["path"], case["before"], case["reviewed"])
        cases.append(case)
    return cases


def bundle(case: dict) -> str:
    """What the review step gives a reviewer (ReviewGate.judge's bundle)."""
    return f"# Task spec\n{case['spec']}\n\n# Diff under review\n{case['diff']}"


def _codex_findings(case: dict) -> list[dict]:
    """The Codex reviewer on a scratch repository: the base committed, the
    change in the working tree — what it reviews in the worker."""
    from agent import codex_review

    git = ["git", "-c", "user.name=review-eval", "-c", "user.email=review-eval@localhost"]
    with tempfile.TemporaryDirectory(prefix="review-eval-") as repo:
        path = os.path.join(repo, case["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(case["before"])
        for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
            subprocess.run(git + cmd, cwd=repo, check=True, capture_output=True)
        with open(path, "w") as f:
            f.write(case["reviewed"])
        return codex_review.review("HEAD", repo)


def judge(case: dict, reviewers: list[str]) -> dict:
    """{blocked, errors, findings} for one case under one configuration."""
    from agent import review_gate, verifier

    text = bundle(case)
    findings: list[dict] = []
    if "lenses" in reviewers:
        findings += verifier.verify(text)["findings"]
    if "rubric" in reviewers:
        rubric = verifier.grade_rubric(text)
        verdict = "BLOCK" if rubric["verdict"] == "MISS" else "PASS"
        if rubric.get("error") and q16_on():  # C27: a grader that did not answer
            verdict = "ERROR"
        findings.append({"lens": "rubric", "verdict": verdict, "notes": rubric["notes"]})
    if "codex" in reviewers:
        findings += _codex_findings(case)
    advisory = () if review_gate.CODEX_REVIEW_REQUIRED else ("codex",)
    result = verifier.aggregate(findings, advisory_errors=advisory)
    return {
        "blocked": result["verdict"] != "PASS",
        "errors": sum(1 for f in findings if f["verdict"] == "ERROR"),
        "findings": {f["lens"]: f["verdict"] for f in findings},
    }


def results_path(label: str) -> str:
    return os.path.join(RUNS, f"{label}.jsonl")


def load_results(path: str) -> list[dict]:
    import json

    try:
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def run_eval(
    reviewers: list[str], label: str, runs: int = 3, cases_dir: str = CASES, out: str | None = None
) -> list[dict]:
    import json

    from agent import verifier

    unknown = set(reviewers) - set(REVIEWERS)
    if unknown or not reviewers:
        raise ValueError(f"reviewers must be some of {', '.join(REVIEWERS)}: {reviewers}")
    out = out or results_path(label)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    existing = load_results(out)
    if q16_on():  # C28: a file holds one configuration's results
        mine = (",".join(reviewers), verifier.MODEL)
        other = sorted({(r.get("reviewers"), r.get("model")) for r in existing} - {mine})
        if other:
            raise SystemExit(
                f"{out} holds results of another reviewer configuration "
                f"({', '.join(f'{r} on {m}' for r, m in other)}), not {mine[0]} on {mine[1]}: "
                "give this one its own --label"
            )
    done = {(r["case"], r["run"]) for r in existing}
    for case in load_cases(cases_dir):
        for run in range(runs):
            if (case["id"], run) in done:
                continue
            start = time.monotonic()
            verdict = judge(case, reviewers)
            seeded = case["class"] != CLEAN
            record = {
                "case": case["id"],
                "run": run,
                "language": case["language"],
                "class": case["class"],
                "expected": case["expected"],
                "blocked": verdict["blocked"],
                "correct": verdict["blocked"] == seeded,
                "errors": verdict["errors"],
                "findings": verdict["findings"],
                "reviewers": ",".join(reviewers),
                "model": verifier.MODEL,
                "api_base": verifier.OPENAI_BASE,
                "wall_s": round(time.monotonic() - start, 3),
            }
            with open(out, "a") as f:
                f.write(json.dumps(record) + "\n")
    return load_results(out)


def _rate(rows: list[dict], key: str) -> float | None:
    return sum(1 for r in rows if r[key]) / len(rows) if rows else None


def summary(results: list[dict]) -> dict:
    seeded = [r for r in results if r["class"] != CLEAN]
    clean = [r for r in results if r["class"] == CLEAN]
    out = {
        "catch": _rate(seeded, "blocked"),
        "false_block": _rate(clean, "blocked"),
        "error_runs": sum(1 for r in results if r["errors"]) / len(results) if results else None,
        "runs": len(results),
        "by_class": {},
        "by_language": {},
    }
    for cls in sorted({r["class"] for r in seeded}):
        out["by_class"][cls] = _rate([r for r in seeded if r["class"] == cls], "blocked")
    for lang in sorted({r["language"] for r in results}):
        out["by_language"][lang] = {
            "catch": _rate([r for r in seeded if r["language"] == lang], "blocked"),
            "false_block": _rate([r for r in clean if r["language"] == lang], "blocked"),
        }
    return out


def _pct(v) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def paired(a: list[dict], b: list[dict], seeded: bool) -> eval_stats.Comparison:
    """B − A by case, on the seeded cases (caught) or the clean ones (passed)."""

    def subset(rows):
        return [r for r in rows if (r["class"] != CLEAN) == seeded]

    return eval_stats.paired(
        eval_stats.per_task(_by_case(subset(a)), "correct"),
        eval_stats.per_task(_by_case(subset(b)), "correct"),
    )


def verdict(a: list[dict], b: list[dict]) -> str:
    """A reviewer comparison's verdict (Q16, C23): ADOPT only when B catches
    more seeded defects, passes no fewer clean changes and never errored;
    REJECT when it catches fewer, passes fewer, or its reviewer errored;
    otherwise NO DIFFERENCE DETECTED. The parts follow in brackets."""
    caught, passed = paired(a, b, seeded=True), paired(a, b, seeded=False)
    errors = sum(1 for r in b if r["errors"])
    if errors or eval_stats.REJECT in (caught.verdict, passed.verdict):
        final = eval_stats.REJECT
    elif caught.verdict == eval_stats.ADOPT:
        final = eval_stats.ADOPT
    else:
        final = eval_stats.NO_DIFFERENCE
    return (
        f"{final} (catch on seeded: {caught.verdict}; pass on clean: {passed.verdict}; "
        f"B runs with a reviewer ERROR: {errors})"
    )


def _by_case(rows: list[dict]) -> list[dict]:
    return [dict(r, task=r["case"]) for r in rows]


def report(
    a_label: str, a: list[dict], b_label: str | None = None, b: list[dict] | None = None
) -> str:
    cols = [(a_label, summary(a))] + ([(b_label, summary(b))] if b is not None else [])
    head = " | ".join(f"`{c}`" for c, _ in cols)
    sep = "|---|" + "---|" * len(cols)
    lines = ["# Reviewer catch rate", "", f"| metric | {head} |", sep]
    for title, key in (
        ("catch rate (seeded)", "catch"),
        ("false-block rate (clean)", "false_block"),
        ("runs with a reviewer ERROR", "error_runs"),
    ):
        lines.append(f"| {title} | " + " | ".join(_pct(s[key]) for _, s in cols) + " |")
    lines.append("| runs | " + " | ".join(str(s["runs"]) for _, s in cols) + " |")
    lines += ["", f"| catch by class | {head} |", sep]
    for cls in sorted({k for _, s in cols for k in s["by_class"]}):
        lines.append(
            f"| {cls} | " + " | ".join(_pct(s["by_class"].get(cls)) for _, s in cols) + " |"
        )
    lines += ["", f"| by language (catch / false block) | {head} |", sep]
    for lang in sorted({k for _, s in cols for k in s["by_language"]}):
        cells = [s["by_language"].get(lang, {}) for _, s in cols]
        lines.append(
            f"| {lang} | "
            + " | ".join(f"{_pct(c.get('catch'))} / {_pct(c.get('false_block'))}" for c in cells)
            + " |"
        )
    if b is not None:
        lines += ["", "## Paired comparison (B − A, by case)", ""]
        for title, seeded in (("catch on seeded cases", True), ("pass on clean cases", False)):
            lines.append(f"- {title}: {paired(a, b, seeded).row()}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument(
        "--reviewer",
        default="lenses",
        help="comma-separated: lenses, rubric, codex (default lenses)",
    )
    p.add_argument("--runs", type=int, default=3, help="runs per case (default 3)")
    p.add_argument("--label", help="the configuration's label (default: VERIFIER_MODEL)")
    p.add_argument("--cases", default=CASES, help="the review pack (default eval/review/cases)")
    p.add_argument(
        "--report",
        nargs="+",
        metavar="RESULTS.jsonl",
        help="the report of one result file, or the paired comparison of two",
    )
    p.add_argument("--list", action="store_true", help="list the pack and exit")
    args = p.parse_args(argv)
    if args.list:
        for case in load_cases(args.cases):
            print(f"{case['id']:28} {case['language']:11} {case['class']:20} {case['expected']}")
        return 0
    if args.report:
        labels = [os.path.splitext(os.path.basename(f))[0] for f in args.report]
        runs = [load_results(f) for f in args.report]
        extra = (labels[1], runs[1]) if len(runs) > 1 else ()
        print(report(labels[0], runs[0], *extra))
        return 0
    reviewers = [r.strip() for r in args.reviewer.split(",") if r.strip()]
    label = args.label or os.environ.get("VERIFIER_MODEL") or "default"
    if not args.label and q16_on() and reviewers != ["lenses"]:  # C28: its own file
        label += "+" + "+".join(reviewers)
    label = label.replace("/", "_").replace(":", "_")
    results = run_eval(reviewers, label, args.runs, args.cases)
    print(report(label, results))
    print(f"\nresults: {results_path(label)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
