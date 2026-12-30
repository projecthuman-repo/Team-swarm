# Evaluation — how a default changes

The swarm's model-dependent defaults (engine, edit format, architect mode,
context pack, candidates, reviewer model, lessons) change **only on
evidence**: a paired comparison on a mined task pack whose verdict is
`ADOPT`. A default changes only on `ADOPT`, one commit per `ADOPT`, with
the comparison's report and its row in `eval/reports/DECISIONS.md`.
`REJECT` and `NO DIFFERENCE DETECTED` change nothing. Defects, and
settings the model's maker documents, are not comparisons: they change by
default and keep a switch that restores the old behaviour. A fallback after
a proven no-op is not a default either: when a repair has left the tree as it
was, repeating it the same way is the defect, so the next attempt differs
(`REPAIR_NOOP_FALLBACK`); every first attempt, every repair after one that
changed something, and the edit format they use change only on `ADOPT`.

## The pieces

| piece | what it is |
|---|---|
| a task pack | `eval/packs/<name>/` — tasks mined from a repository's history with held-out tests (`make mine-pack`, Q9; `eval/packs/README.md`) |
| the smoke pack | `eval/golden/` — ten fixed tasks; a smoke test of the flow, not a basis for a decision |
| a run | one task under one configuration: resolved (every held-out test passes), gate green, green but unresolved, no change, blocked, tokens, wall time (`scripts/pack_eval.py`, Q10) |
| a configuration | today's defaults plus a set of settings (`K=V,…`); each runs in its own process, since the agent reads its settings at import |
| the review pack | `eval/review/` — seeded defects and clean changes for the reviewers' catch and false-block rates (`make review-eval`, Q11) |

## The commands

    make mine-pack TARGET=<checkout> PACK=<name> MAX=100
    make baseline PACK=<name> [RUNS=3]
    make compare PACK=<name> A="K=V,…" B="K=V,…" [NAME=<report>] [RUNS=3]
    make compare-all PACK=<name> [RUNS=3] [DRY_RUN=1]

- **`baseline`** (the owner's host, where the models are served) records
  the environment the numbers belong to — the capacity probe, each model's
  `ollama show` (template, parameters, quantization) or the vLLM service's
  arguments, every engine's version, the settings in force — in
  `eval/reports/<pack>/environment.json`, then runs the pack under today's
  defaults. Those runs are side A of every comparison: they run once.
  `PACK=smoke` runs the smoke pack's own runner (one run); `make
  verify-integration` does that.
- **`compare`** runs one paired comparison: side A and side B, each in its
  own process — an engine with its own image (Codex's lane, the sealed
  `swarm-engine-mini`) inside that image on the spine's internal network —
  then the comparison. It writes `eval/reports/<pack>/<name>.md` and one
  row in `eval/reports/DECISIONS.md`: date, pack, comparison, A, B,
  tasks, difference, interval, verdict — a rerun replaces that row. A side
  in an engine's image gets this shell's agent settings, `DATABASE_URL` as
  the internal network reaches it, and each task's base alone, written from
  the pack's repository (or `MIRROR=`) — never the mirror itself, which
  holds the reference fixes. Build these images on the pack's target image
  first (`make eval-images`): the pack's tests need its tools on both sides.
- **`compare-all`** runs the comparisons below in order, printing a time
  estimate from the baseline's wall time first and before each one. It is
  resumable twice over: a side's runs are appended as they finish and a
  rerun skips the finished ones; a comparison whose report exists is done.
  `DRY_RUN=1` lists the comparisons with their settings and runs nothing.

## The comparisons, in order

| # | A | B |
|---|---|---|
| 1 | the maker's sampling (Q2) | aider's fallback: `SWARM_MODEL_SETTINGS=0` |
| 2 | guidance on | `SWARM_GUIDANCE_FILES=` (off) |
| 3 | test protection and fail-to-pass on | `PROTECT_TESTS=0, REPRO_ENFORCE=0` |
| 4 | the editor edits whole files | `AIDER_EDITOR_EDIT_FORMAT=editor-diff` (aider's own option; with architect mode the editor does the editing) |
| 5 | architect mode | `SWARM_ARCHITECT=0` |
| 6 | context pack off | `CONTEXT_PACK=1` (needs the database) |
| 7 | aider | each other evaluable engine: `AGENT_ENGINE=codex`, `AGENT_ENGINE=mini-swe-agent` (OpenHands is not evaluable: the license gate refuses its closure) |
| 8 | the default model | each tier and precision the capacity probe says the host serves (`AIDER_MODEL=…`); the maker's own GGUF against the community tag where both exist (`EVAL_MAKER_MODEL`) |
| 9 | one candidate | `SPECULATIVE_CANDIDATES=3`, on the pack's `swarm-hard` tasks only (Q14) |
| 10 | lessons from outcomes off, context pack on | `CONTEXT_PACK=1, LESSONS_FROM_OUTCOMES=1` (Q15: lessons reach an engine only through the context pack; needs the database) |
| 11 | reviewers | by catch rate on the review pack: the author's model vs another family (`EVAL_REVIEW_MODEL`; `make models REVIEW_MODEL=<tag>` pulls it); and by resolved and green-but-unresolved with pre-push review on: none vs the author's model (`RUBRIC_ENABLED=1`), the author's model vs another family |

A comparison that cannot run on this host is listed with the reason
(no other tier served, no second reviewer model named, an engine that is
not evaluable, no database for 6 and 10) and skipped. A pack run applies
`CONTEXT_PACK` and `LESSONS_FROM_OUTCOMES` as the worker does, starts every
run from the task's base on a remote that holds nothing later, and records
a run past its timeout as failed. The lessons a side writes stay in that
side: each pass through the pack (one run index) has its own copy of the
lessons and outbox tables, so a later task of the pass reads them and
nothing else does — not the same task's next run, not another side, not
the live tables, the SLA queries or the worker. `EVAL_Q16=0` restores the Q10–Q13
behaviour (D-081).

## Reading a verdict

The statistics are Miller's, "Adding Error Bars to Evals" (arXiv
2411.00640), as `agent/eval_stats.py` implements them. Each task is one
observation: its resolved rate over its runs (`RUNS`, default 3). The
comparison is **paired by task**: d = B − A over the tasks both ran; its
mean, the standard error sd(d)/√n, and the 95 % interval mean ± 1.96·SE.

- **ADOPT** — the interval's lower bound is above zero: B resolves more.
- **REJECT** — the upper bound is below zero: B resolves fewer.
- **NO DIFFERENCE DETECTED** — the interval contains zero. The report
  gives the number of tasks a comparison would need to detect the observed
  difference at 80 % power, n = ⌈((1.96 + 0.84)·sd / |mean|)²⌉ — a reason
  to mine a larger pack, never to adopt.

The resolved rate decides. Green-but-unresolved (the gate passed a wrong
change), no-change, blocked and tokens per resolved task are reported
beside it, by size tercile of the reference change and by role, to explain
a verdict, not to overturn one. A point estimate never adopts; neither
does a comparison of fewer than two tasks.

A reviewer comparison (11a) is decided by three things together: **ADOPT**
only when catch on seeded cases is ADOPT, pass on clean cases is not
REJECT and B's reviewer never errored; **REJECT** when either is REJECT or
B errored; otherwise NO DIFFERENCE DETECTED. The row's difference and
interval are the catch rate's; its verdict cell names the three parts.

## Applying an ADOPT

Paste `eval/reports/DECISIONS.md` into the session (`docs/loop/OWNER_STOP.md`, section 2).
Each `ADOPT` row becomes one commit that changes that default and its
documentation, citing the row and its report; the previous value stays a
named switch.
