# B3, acceptance stage (named tests and gates): final report, replaces the first one

Worktree `/home/user/lanes/b3`, branch `wip/b3`, tip `3bee82b`. That is 8 wip commits on `7a16290`: 28 files, +3437/-28. The tree is clean and nothing was pushed.

## The six findings: all true, all fixed

I reproduced all six on the unchanged code with the reviewer's scripts before changing anything.

1. **Only the first command of each runner is used: fixed.** Every command of `[tests].run` and of the full stage that is a runner is now asked.
   - A named file goes to each command until one passes it. A bare name means every test of that name in all of them.
   - Same mistake elsewhere, also fixed: go with several modules; a pytest file of another part that cannot be imported stopped the command's own files (now `--continue-on-collection-errors`); a test file written during the reporter's own run counted.
   - Tests: `test_every_command_that_is_a_runner_is_asked`, `test_a_test_of_one_part_that_fails_is_red`, `test_vitest_and_jest_with_a_command_for_each_part`, `test_go_test_with_a_module_for_each_part`, `test_a_test_file_that_the_named_run_itself_writes_does_not_count`.
2. **A runner in another directory, or a conftest that changes it: fixed.** Files go to the runners and come back as whole paths.
   - Same mistake elsewhere, also fixed: unittest, `go -C` / `go test -C`, and `env -C` and `poetry -C`, which were not recognised.
   - Tests: `test_a_python_runner_in_another_directory` (4 cases), `test_a_conftest_that_changes_the_directory`, `test_node_test_in_another_directory`.
3. **Gate `coverage` or `ruff` "does not exist here": fixed.** `coverage` is now both a check and a starter; `uvx`, `uv tool run` and `pipx run` are starters.
   - Same mistake elsewhere, also fixed: `cargo clippy`, `yarn workspace`, `corepack`, `bash -e`, versions such as `ruff@latest`, and programs the refusal listed as present that did not resolve (`uv sync`, `python -c`, `node --test`).
   - Tests: `test_a_check_is_known_by_its_program_whatever_starts_it`, `test_every_program_that_is_said_to_be_there_is`.
4. **Agents and local check read gate names from different settings: fixed, but not the way the reviewer proposed.** Giving `QUALITY_CHECKS` and `SWARM_CHECKS_PROFILE` to gate-sandbox would let them remove checks from the 4.4 merge gate. Instead gate-checker gets them and sends them with the names, and the sandbox runs them in addition (decision 11).
   - Tests: `test_the_local_check_knows_the_agents_gate` (6 cases), `test_a_name_means_in_the_check_what_it_means_to_the_agents`, `test_the_settings_of_the_agents_gate_reach_the_local_check`, `test_the_settings_are_found_in_the_env_file`.
5. **A caller of `POST /accept` that goes away frees the lock: fixed.** The run is waited out under the lock.
   - Same mistake elsewhere, also fixed: 4.4's `GET /check/<n>` had it too. A caller that stops reading or sending is dropped after 60 s.
   - Tests: `test_a_caller_that_goes_away_does_not_free_the_sandbox` (accept and check), `test_a_caller_that_says_nothing_is_not_waited_for`.
6. **A pytest xfail that passes counts as passed: fixed.**
   - Same mistake elsewhere, also fixed: `test.failing.each` in jest 29.
   - Tests: `test_what_pytest_says_of_each_name`, `test_what_vitest_and_jest_say_of_each_name`.

**Do the tests fail without the fixes?** Yes.
- I ran the new tests on the old code in a scratch copy, with two missing names added there so the files could be collected. 72 cases failed.
- The caller-goes-away test at first passed on the old code: a fixture disables `time.sleep`, so it never waited. I corrected it, and both cases now fail there because the lock is released early.
- Some tests for findings 4 and 5 failed on the old code only through a missing attribute. For those I switched off six single behaviours in the new code, one at a time; each turned its test red.

No test of another row was edited. In B3's own switch test, the exact comparison of the compose service became two tests: one for the switch, one that compares all four values with the agents' in `deploy/compose.yaml`.

## Needs attention
- `tests/test_lane_b_packs_read.py::test_the_digest_changes_with_what_the_task_is_made_of` is red, and not because of B3. It calls `Prompt.digest()` with an argument that `agent/packs/model.py` does not take. It fails the same on an export of `7a16290`, and B3 touches neither file. It belongs to B1.
- **For B2:**
  - Set the label `swarm-tests-change` when a task names a test in an existing test file; otherwise the test guard puts the change back.
  - `acceptance.ask(names, since, say=print)` returns `{"green","stage","acceptance","commit"}` and raises `acceptance.Unavailable`.
- **For B5:** lanes that run on the host take `QUALITY_*`, `SWARM_CHECKS_PROFILE` and `SWARM_ACCEPTANCE` from their shell. `scripts/escalation_lane.sh` does not read them from `deploy/.env`. This is the existing 4.4 rule, now written in the convention.
- I recorded no evidence for `make lane-b-check`. At the first report it still listed B3 as open ("B3 tests: never run"); I have not run it since.

## Built
- **New:** `agent/acceptance.py`, `agent/named_gates.py`, `agent/commands.py`, `agent/ci_acceptance.py`, `agent/test_runners/` (pytest, unittest, vitest, jest, `node --test`, go test), `deploy/compose.acceptance.yaml`, `tests/test_lane_b_acceptance.py`, `tests/test_lane_b_acceptance_graph.py`, `tests/test_lane_b_runners.py`.
- **Extended with marked lines:** `agent/sandbox.py`, `agent/gate_entry.py`, `agent/sealed_gate.py`, `agent/ci_sandbox.py`, `agent/ci_checker.py`, `agent/escalation_worker.py`, `agent/orchestrator_langgraph.py`.
- **Extended without a mark:** `.env.example`, `deploy/agent-settings.toml` (`GATE_CHECKER_URL` under `[fixed]`), `mk/lane-b.mk`, `conventions/checks-profile.md`, `conventions/extensions.d/lane-b.toml` (six `test-runner` rows).

## Decisions
1. **Outcomes come from a reporter, never from words on the screen.** Each runner gets a reporter of ours, or its own machine-readable stream is read. A runner nobody knows gives no verdict, and that is red.
2. **What "passes" means.** The whole file of a named test runs; names without a file run the whole suite. If a name matches several tests, all must pass. Skipped, deselected and expected-failure tests are not passed, including an expected failure that passes. A file passes with at least one passing test and none failing; the ones left out are counted.
3. **The named file must be git's and stay as it was.** Git calls and digests are made before the change's code runs, and compared again after the reporters' own runs.
4. **Gate names come from the base commit.** Order: stage, command, program. A missing gate is red unless listed in `allow_missing_gates`. What `sh -c "…"` runs is not looked into.
5. **Every command that is a runner judges.** `[tests].run` first, then the full stage's checks. One command that passes a named file is enough; otherwise all reports are read together, the best outcome per test. `pytest -q` is assumed only when there is none.
6. **What no change can satisfy fails before the engine runs.** This covers a gate that does not exist and a test no known runner can judge.
7. **The sealed gate gets the names on stdin** (`--accept`, the line after the nonce). Green without answers is red. Without names, command line and result are unchanged.
8. **The local check trusts the database, not the pull request.** It looks at bot pull requests from `feature/<task id>`, also once the branch is gone. A mismatch, or a database silent for 120 s, is "not checked". Pull requests by persons or without a pack are judged as before.
9. **`POST /accept` judges today's tip of `integration` with today's profile.** The base is the tree at `since` with the tip's profile. It uses the same lock as `/check`; the body is bounded and validated.
10. **`make graph` does not split a task that is held to names.**
11. **A name means the same in the local check and in the agents' gate, by adding and never by removing.** gate-checker is handed `SWARM_CHECKS_PROFILE`, `QUALITY_FAST_CHECK` and `QUALITY_CHECKS`, and sends them with the names. For a pull request held to names, the sandbox runs its 4.4 checks plus those only the agents' gate has; names and runners are looked up in both. The compose override is added only when one of the four variables is set.
12. **The checker waits a run out when its caller has gone.** The sandbox works on regardless, so freeing the lock would make the next check red for no reason of its own.

## Ledger rows
- `gate after the repository's checks | extended — SWARM_ACCEPTANCE=0 | agent/sandbox.py, agent/acceptance.py`
- `sealed gate protocol | extended, unchanged without names — SWARM_ACCEPTANCE=0 | agent/sealed_gate.py, agent/gate_entry.py`
- `local check of pull requests | extended — SWARM_ACCEPTANCE=0 in deploy/.env, then make start | agent/ci_checker.py, agent/ci_sandbox.py, agent/ci_acceptance.py, deploy/compose.acceptance.yaml`
- `agents' QUALITY_* checks in the local check, for changes held to names | extended — SWARM_ACCEPTANCE=0 | agent/acceptance.py, agent/ci_acceptance.py, deploy/compose.acceptance.yaml, mk/lane-b.mk`
- `/check when its caller goes away: the run is waited out under the lock | extended — no switch | agent/ci_checker.py`
- `POST /accept on gate-checker | generated (new) — SWARM_ACCEPTANCE=0 answers 503 | agent/ci_acceptance.py`
- `pull request sections of the escalation lane | extended: passed on when there are any, also "Test files whose tests the runner could not count" — no switch | agent/escalation_worker.py`
- `make graph's split of swarm-hard tasks | kept, except for tasks held to names — SWARM_ACCEPTANCE=0 | agent/orchestrator_langgraph.py`
- `test runners | generated (new) — not used with SWARM_ACCEPTANCE=0 | agent/test_runners/`

## Corrections and tool facts
- `gate-checker` has its own environment list in `deploy/compose.yaml`, hence the override. It needs no `DATABASE_URL`.
- Once a branch is gone the API gives `head.ref` as `refs/pull/<n>/head`; `head.label` keeps the name (read in Gitea 1.22's source; Forgejo's own was not reachable).
- jest before 30 does not report `test.failing` or `test.failing.each`; the call is looked for in the test's file by its title.
- `go`'s `-C dir` must be the first flag (`go help build`).

## Verified this round
- **Whole suite, once, on `3bee82b`**, 3 processes, with Postgres, vitest 4.1.12, jest 29.7.0 and go: **1822 passed, 25 skipped, 1 failed** (the B1 test above). The skips need an engine home, NATS, strix, headroom or fastembed, or B7's docs.
- **The row's files plus `test_lane_b_check`, `test_p2_gates`, `test_docs_consistency`, `test_containerfiles`, `test_r15_sealed_gate`**, with vitest 1.6.1, 2.1.9, 3.2.7, 4.1.12, 5.1.2 and jest 29.7.0, 30.5.2: **379 passed, 2 skipped** (B7's docs).
- pytest 7.0.1, and pytest 9.2.0 in the xdist environment: the outcome table and the several-commands case agree.
- The reviewer's scripts for all six findings, run again: the reported failures are gone.
- `ruff check` and `ruff format --check` on agent, ingest, scripts, tests: clean. mypy: 14 files, no issues. `bandit -q -ll`: exit 0. `scripts/agent_settings.py --check`: exit 0.
- `docker compose config` with a `QUALITY_CHECKS` in `deploy/.env`: agent-backend and gate-checker get the same four values, gate-sandbox only its timeout.
- One warning remains, "Event loop is closed", shown at `test_p2_gates.py::test_the_services_are_sealed_like_the_agents`. I did not trace it.

## Verified in the first round only, not repeated
- The sealed gate in a real container: green, red, and unchanged without names.
- `/accept` through two real containers: green, red, "not checked", and 503 when off.
- unittest on Python 3.13, `node --test` on Node 24, and pytest with rerunfailures.

## Not verified
- **This round's changes in real containers.** The additional agents' checks and the caller that leaves were tested in process, over real sockets. The agents' checks ran through the real sandbox code; the caller that leaves was tested against a stand-in sandbox.
- The swarm's own agent image: its build is blocked here (`pkg-containers.githubusercontent.com`). The first round's container proofs used a scratch `python:3.12` image.
- The compose services and Forgejo live, and a live model repairing from the red text.
- `uv run --directory` was run with the reviewer's script only; the suite uses `env -C` for the same case.
- vitest and jest are skipped in an ordinary test run, because `JS_RUNNERS` is not set by default.

## Limits
- A reused open pull request keeps its old body.
- Agents share the database's credentials.
- A bot pull request from a branch that is not `feature/<task id>` is judged without names.
