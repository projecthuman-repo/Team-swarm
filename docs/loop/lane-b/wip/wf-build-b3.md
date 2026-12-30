# Row B3 (named tests and gates): built, tested, committed

Worktree `/home/user/lanes/b3`, branch `wip/b3`, tip `460ecc4`, tree clean, nothing pushed. There are 7 wip commits on top of `7a16290`: 28 files, +2758/-27.

**Needs your attention**
- `tests/test_lane_b_packs_read.py::test_the_digest_changes_with_what_the_task_is_made_of` is red, and not because of B3. It calls `x.digest(a)`, while `Prompt.digest()` in `agent/packs/model.py` takes no argument. It fails the same way on an export of `7a16290`. I left it alone; it belongs to B1.
- B2 should give a task the label `swarm-tests-change` when it names a test in an existing test file. Otherwise the test guard puts the change back and the named test can never appear. The red text says so, but nothing sets the label.
- B2 can call `acceptance.ask(names, since, say=print) -> {"green","stage","acceptance","commit"}`. It raises `acceptance.Unavailable`.
- `make lane-b-check` still lists B3 as open, "B3 tests: never run". I recorded no evidence there.

## Built
New in `/home/user/lanes/b3`:
- `agent/acceptance.py`: the stage (`prepare`, `hopeless`, `judge`, `after_gate`), the pull request section, the client `ask()`.
- `agent/named_gates.py`, `agent/commands.py`: what a gate name means; what `uv run`, `python -m`, `npx`, `npm run`, `make` and the like start.
- `agent/test_runners/`: the table `RUNNERS` (pytest, unittest, vitest, jest, node --test, go test) and one reporter for each.
- `agent/ci_acceptance.py`: the local check's part: names from the database, the verdict, `POST /accept`.
- `deploy/compose.acceptance.yaml`: the switch for `gate-checker`, added by `mk/lane-b.mk` only when `SWARM_ACCEPTANCE` is set.
- Tests: `tests/test_lane_b_acceptance.py`, `tests/test_lane_b_acceptance_graph.py`, `tests/test_lane_b_runners.py`.

Extended, with lines marked `# lane B: B3`:
- `agent/sandbox.py` (worker loop and escalation lane), `agent/gate_entry.py`, `agent/sealed_gate.py`, `agent/ci_sandbox.py`, `agent/ci_checker.py`, `agent/escalation_worker.py`, `agent/orchestrator_langgraph.py`.

Extended, unmarked:
- `.env.example`, `deploy/agent-settings.toml` (`GATE_CHECKER_URL` under `[fixed]`), `mk/lane-b.mk`, `conventions/checks-profile.md` (new section), `conventions/extensions.d/lane-b.toml` (six `test-runner` rows).

## Decisions (for DECISIONS.md)
1. **Outcomes come from our own reporter, never from words on the screen.** Each reporter is copied to a fresh directory outside the repository and writes one JSON form. A runner that is not in the table gives no verdict, and no verdict is red with a sentence saying so.
2. **A named test's whole file runs, not the one test.** Names without a file run the whole suite. If a name means several tests, all must pass. Skipped, deselected and expected-failure are not passed. A file passes with at least one passing test and no failing one; the tests left out are counted in the result.
3. **The named file must be git's and stay as it was.** Git calls and file digests are taken before the change's code runs. A file that git does not track, or that changed while the checks ran, is red.
4. **Gate names are read from the base commit.** Order: a stage that has checks, then the command as written, then the program behind its starter, whatever the case. An empty stage "does not exist here". That is red unless it is in `allow_missing_gates`.
5. **Which runner judges.** `[tests].run`, then the full stage's checks. `pytest -q` is assumed only when `[tests].run` is absent and no full check is a known runner.
6. **What no change can satisfy fails before the engine runs.** A gate that does not exist, or a test no known runner can judge, fails the task with a sentence naming it.
7. **The sealed gate gets the names on stdin** (`--accept`, second line after the nonce). A green result that does not answer every name is red, so an old image cannot pass. Without names, the command line and the result are as before.
8. **The local check trusts the database, not the pull request.** It applies to the bot's pull requests from `feature/<task id>`, also when the branch is gone (the API's `label` keeps its name). A repository or branch mismatch is "not checked". So is a database that is silent for 120 s. Pull requests by persons and tasks without a pack are judged as before.
9. **`POST /accept` judges today's tip with today's profile.** Its base is the tree at `since` carrying the tip's profile, so the fast stage sees the files changed since then. It uses the same lock as the pull request check, and its body is bounded and validated.
10. **`make graph` does not split a task that is held to names.** Subtasks carry no pack, so the names would have been lost.

## Ledger rows
- `gate after the repository's checks | extended — SWARM_ACCEPTANCE=0 | agent/sandbox.py, agent/acceptance.py`
- `sealed gate protocol | extended, unchanged without names — SWARM_ACCEPTANCE=0 | agent/sealed_gate.py, agent/gate_entry.py`
- `local check of pull requests | extended — SWARM_ACCEPTANCE=0 in deploy/.env, then make start | agent/ci_checker.py, agent/ci_sandbox.py, agent/ci_acceptance.py, deploy/compose.acceptance.yaml`
- `POST /accept on gate-checker | generated (new) — SWARM_ACCEPTANCE=0 answers 503 | agent/ci_acceptance.py`
- `pull request sections of the escalation lane | extended: now passed when there are any, also "Test files whose tests the runner could not count" — no switch | agent/escalation_worker.py`
- `make graph's split of swarm-hard tasks | kept, except for tasks held to names — SWARM_ACCEPTANCE=0 | agent/orchestrator_langgraph.py`
- `test runners | generated (new) — not used with SWARM_ACCEPTANCE=0 | agent/test_runners/`

## Corrections and tool facts
- `gate-checker` has an environment list of its own without `SWARM_ACCEPTANCE`, hence the override. It needs no `DATABASE_URL`: the default address is on its network.
- The API sets `head.ref` to `refs/pull/<n>/head` once the branch is gone; `head.label` keeps the name. Read in Gitea 1.22's source. Forgejo's own source was not reachable from here.
- jest before 30 does not report `test.failing`; the call is looked for in the test's file.

## Verified
- **Whole suite once**, three processes, with Postgres (tree of `fce646f`): 1717 passed, 26 skipped, 1 failed (the B1 test above).
- **After that only tests changed.** At `460ecc4` I re-ran the three B3 test files plus `test_lane_b_check`, `test_p2_gates`, `test_docs_consistency` and `test_containerfiles`, with `JS_RUNNERS` set: 243 passed, 2 skipped (docs of B7).
- **End to end with the scripted engine:** a change that passes the repository's checks but lacks a named test is not pushed, goes to repair, and is pushed once the test is written. The body lists the results.
- **Real tools:** pytest 7.0.1 and 9.2.0 (xdist, rerunfailures), unittest on Python 3.12 and 3.13, vitest 1.6.1, 2.1.9, 3.2.7, 4.1.12 and 5.1.2, jest 29.7.0 and 30.5.2, `node --test` on Node 22 and 24, go 1.27.5.
- **Sealed gate in a real container:** green with a named test that is there, red with one that is not, unchanged without names.
- **`/accept` through two real containers** (no network for the sandbox, read-only, all capabilities dropped): green, red on a missing test, "not checked" for an unknown commit, 503 with the switch off.
- **Static checks:** `ruff check` and `ruff format --check` clean; mypy clean on 14 files; `bandit -q -ll` exit 0; `agent_settings.py --check` exit 0.

## Not verified
- **The swarm's own agent image.** Its build failed because `pkg-containers.githubusercontent.com` is blocked here. Both container proofs used a scratch `python:3.12` image with `agent/` copied in and unpinned packages.
- **The compose services and Forgejo.** The two containers were started by hand with flags modelled on `deploy/compose.yaml`, reading a bare repository over `file://`. In the container run no pull request was judged and no database was read; the tests cover both, with a Forgejo double.
- **A live model** repairing from the red text.
- **vitest and jest in an ordinary test run:** those tests skip unless `JS_RUNNERS` points at installed copies.

## Limits
- An open pull request that is reused keeps its old body.
- Agents share the database's credentials, so the task's payload is only as trustworthy as it is today.
- A bot's pull request from a branch that is not `feature/<task id>` is judged without names.

My scratch containers and the image `b3-proof:local` are removed. The pulled `python` base images and Docker's build cache are still there.
