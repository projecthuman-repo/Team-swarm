# The ten small tasks, three times

Ten fixed small tasks (`eval/golden/`), one run each, every setting at its default, on
machines of the same kind: Ornith 9B Q4_K_M on 4 processors. Made from the `baseline.json` in
the three folders beside this file.

| Run | Commit | |
|---|---|---|
| 2026-12-22 | `6f06a25` | before 4.4 |
| 2026-12-30 | `b59679f` | 4.4.0, on a second machine (lane Q). Its row is marked `-dirty`: the engine left an empty file in the checkout during task 010 (D-114). For comparison only |
| 2026-12-30b | `51939f9` | 4.4.0, the same code. The run that counts for `make product-check` |

"cut off": one run of the engine took longer than the default limit of 1,800 s. `make start`
measures the model and sets a longer one on a machine like this; these runs did not use it.

| Task | Role | 2026-12-22 | min | 2026-12-30 | min | 2026-12-30b | min |
|---|---|---|---|---|---|---|---|
| 001_healthz_endpoint | backend | cut off | 38 | red after two repairs | 21 | red: nothing changed | 21 |
| 002_fix_off_by_one | backend | cut off | 30 | green after a repair | 49 | cut off | 50 |
| 003_lint_cleanup | backend | cut off | 30 | cut off | 30 | cut off | 30 |
| 004_frontend_status_page | frontend | green after a repair | 25 | green at the first try | 5 | green at the first try | 6 |
| 005_frontend_no_inline_styles | frontend | green at the first try | 8 | green at the first try | 6 | green at the first try | 11 |
| 006_review_sql_injection | review | red after two repairs | 17 | green at the first try | 6 | green at the first try | 6 |
| 007_review_swallowed_error | review | red after two repairs | 33 | green after a repair | 39 | green at the first try | 7 |
| 008_triage_vague_slowness | triage | declined as too vague | 26 | red after two repairs | 58 | declined as too vague | 25 |
| 009_triage_split_epic | triage | green at the first try | 25 | green at the first try | 24 | cut off | 30 |
| 010_backend_rate_limiter | backend | red after two repairs | 64 | green after a repair | 28 | green after a repair | 60 |
| **green at the first try** | | **2** |  | **4** |  | **4** |  |
| **green after a repair** | | **1** |  | **3** |  | **1** |  |
| **cut off** | | **3** |  | **1** |  | **3** |  |
| **all ten** | | | 295 | | 267 | | 246 |

## What this says, and what not

- Green in all three runs: 004, 005. In none: 001, 003, 008.
- 008 asks for something that cannot be done as it stands. Declining it is the right answer; it is not
  counted as green.
- The two runs of 4.4.0 have the same code, settings and model, and differ in five tasks. So
  a difference of this size between two runs says nothing about the code. The model samples its
  answers, and ten single runs cannot show whether 4.4.0 is better than what came before it
  ([the rules](../../../conventions/evaluation.md)). That takes the pack of 84 tasks with three
  runs of each (F8, F9), which was not run.
