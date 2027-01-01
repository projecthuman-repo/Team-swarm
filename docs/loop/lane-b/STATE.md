# Lane B — state

Branch `feature/packs`, from `origin/feature/code-quality` (`1a99134`, 4.4.0). This table is for
reading: `make lane-b-check` decides every row from artifacts.

| id | row | status | evidence |
|---|---|---|---|
| B0 | Orient, and the lane's check | DONE, `902471b` | `scripts/lane_b_check.sh`, `tests/test_lane_b_check.py`; its result is recorded on the commit |
| B1 | Packs are read exactly | DONE on `836f343` | `tests/test_lane_b_packs_{read,exact,registry,good,again}.py` |
| B2 | Packs are run | DONE on `836f343`, both live proofs | `tests/test_lane_b_packs_run.py`, `test_lane_b_contract.py`, `docs/loop/lane-b/proofs/` |
| B3 | Acceptance is checked | DONE on `836f343` | `tests/test_lane_b_acceptance.py`, `_acceptance_graph.py`, `_runners.py` |
| B4 | Packs are written | DONE on `836f343`; the recorded draft of the local model did not pass and says why, two trials before it passed | `tests/test_lane_b_packs_write.py`, `docs/loop/lane-b/proofs/plan.md`, `draft-by-the-local-model.md` |
| B5 | Engine lanes | DONE on `836f343`; **not verified:** a real run, which is lane G's | `tests/test_lane_b_engine*.py`, `docs/HOSTED_ENGINES.md`, `docs/loop/lane-b/proofs/images.sh` (Claude Code is in no image; Codex only in 4.4's own `swarm-codex`) |
| B6 | The model gateway | DONE on `836f343`, the local route live; **not verified:** a real provider | `tests/test_lane_b_gateway.py`, `test_lane_b_gateway_real.py` |
| B7 | Close | DONE | `docs/PACKS.md`, `docs/HOSTED_ENGINES.md`; `make ci-local` and the suite with Postgres in `evidence.tsv` |

## Second round: every pack the owner has already written

Branch `feature/packs-real`, from `origin/feature/phc-fit` (`889b436`, 4.5.0). The post is `CHARTER-2.md`.

| id | row | status | evidence |
|---|---|---|---|
| B8 | Find the prompts, all of them and nothing else | DONE | `tests/test_lane_b_packs_real.py`, `test_lane_b_packs_outline.py`, `tests/fixtures/packs/written/` |
| B9 | The header as it is written | DONE | `tests/test_lane_b_packs_header.py` |
| B10 | IDs | DONE | `tests/test_lane_b_packs_known.py`, `test_lane_b_packs_run_real.py` |
| B11 | The older layouts run | in work, on `feature/packs-real-wip` only | no live run yet |
| B12 | A verdict for each prompt | in work | |
| B13 | PDFs | in work | |
| B14 | Close | open | |

### What is left, in this order (written down at the pause of 2027-01-01, 23:53 UTC)

Nothing of B11 to B14 is on `feature/packs-real` yet: its tip is B10, `666cb74`.

**B11**, what its second reader found and is not repaired yet:
- a check that the text orders outside the acceptance ("When you are done, run `pytest` and `mypy x`", "Before you
  push: …", "Every prompt ends with …", a step "Run `mypy x`") is not taken; where it only names one, nothing is
- below Verification or with "prints", "gives", "finds": a tool of the repository's own with options, `X=1 ./a.sh`,
  `grep` typed out; "`grep …` finds nothing" has to run as `! grep …`
- names that are no required test: `TestClient`; "rename `a` to `b`" means only `b`; "the `test_db` database"
- options of pytest whose plugin the image does not have (`--cov`, `-n`, `--timeout`): left out where they only
  report, a note that names the plugin for `--cov-fail-under`
- `git diff --exit-code main`: the agents' clone holds only `integration`, so a note
- files: below a lead only its first paragraph or list; "and the import in `a.vue`"; "Everything else stays as it is"
- stops: "If X, stop, …", "If something …, stop and write …"; not "the controller must stop and report it"
- then the reader's cases as fixtures, a third reader, the tests with Postgres, commit, push, and the live run
  `scripts/lane_b_proofs.sh older`

**B12**, the two verdicts of the owner's reviewer and what its second reader found:
- "Human approval queue" and "Attach the device model and OS version to the crash report" are `ready` on this tree,
  and no test holds them yet. "Human review" and "Manual checks" still go to a person when the text tells the agent
  to build them: the text has to decide, not the title
- work out of reach in natural wording is mostly missed (15 of 92 sentences found, 1 of 28 prompts in 13 packs), and
  30 of 92 sentences about code are taken for it: judge by what is acted on, not by a closed list of verbs
- `FROM=3` on a first start passes a prompt 3 that needs a person without a word; `REPO=` turns off the verdict on
  every other repository a prompt names

**B13**: a reader with fresh context, and the new part of `scripts/pack.sh` under bash 3.2.

**B14**: the documents in step with the repairs, `make ci-local`, the suite with Postgres, all rows recorded on the
last code, `HANDOFF.md`.
