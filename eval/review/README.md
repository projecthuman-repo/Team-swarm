# The review pack (code-quality round Q11)

Small synthetic changes for measuring the reviewers — the independent
verifier's three lenses, its rubric grader, and the Codex reviewer — by
**catch rate** (seeded changes blocked) and **false-block rate** (clean
changes blocked).

- 20 **seeded** cases: each a correct change with one defect of a named
  class put in at a stated place (`[defect]`: the line of the changed file,
  the correct text, the seeded text). Expected finding: `BLOCK`.
- 10 **clean** cases: correct changes. Expected finding: `PASS`. Each is the
  correct version of a seeded case (`twin`), so the pair differs only in the
  defect.
- Python (12 seeded, 6 clean) and TypeScript (8 seeded, 4 clean).

Classes: off-by-one, inverted-condition, boundary-comparison, wrong-operator,
wrong-variable, missing-null-check, swallowed-exception, mutable-default,
missing-await, loose-equality, missing-anchor (validation), sql-injection,
code-injection, html-injection, path-traversal, hardcoded-secret.

## A case

`cases/<id>.toml`: `id`, `language`, `class` (`clean` for a clean case),
`expected`, `spec` (the task text), `path` (the changed file), `before`,
`after` (the correct change), `check`, and for a seeded case `[defect]`
(`line`, `correct`, `seeded`). The change under review is `before` →
`after` with the seeded line in place of the correct one.

A reviewer sees exactly what the pre-push review step gives it: the spec and
the unified diff — never the check or the stated defect.

`check` is the case's proof, run by `tests/test_q11_review_eval.py`: it
passes on the correct change and fails on the seeded one (Python with this
interpreter, TypeScript with Node's type stripping, Node ≥ 22.18); that test
also proves the seeded text is at the stated line, is the only difference
from the correct change, and is in the diff a reviewer reads; and that each
clean case's check passes.

## Running

    make review-eval REVIEWER=lenses RUNS=3            # one configuration
    VERIFIER_MODEL=<tag> make review-eval LABEL=<tag>  # another reviewer model
    make review-eval REPORT="eval/runs/review/A.jsonl eval/runs/review/B.jsonl"

`REVIEWER` is any of `lenses`, `rubric`, `codex`, comma-separated; findings
are aggregated as the gate does (any BLOCK blocks; an ERROR blocks; Codex's
ERROR only with `CODEX_REVIEW_REQUIRED=1`). The dimension is
`VERIFIER_MODEL` / `VERIFIER_API_BASE`; `make models REVIEW_MODEL=<tag>`
pulls a second model. Results go to `eval/runs/review/<label>.jsonl`
(local, resumable; the default label is `VERIFIER_MODEL` or `default`, plus
`+<reviewers>` when they are not `lenses`, and a file holds one
configuration — another one is refused); the paired comparison is Q10's
(`agent/eval_stats.py`), by case, separately for catch on seeded cases and
pass on clean ones. An unreachable rubric grader is an ERROR, as an
unreachable lens is. In `make compare` (11a) B is adopted only when it
catches more, passes no fewer clean changes and never errored (Q16).
