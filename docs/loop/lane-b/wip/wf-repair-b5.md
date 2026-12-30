# B5, the engine lanes for Claude Code and Codex: final report (replaces the first one)

Worktree `/home/user/lanes/b5`, branch `wip/b5`, commit `f3b6ad4` on top of `9af7e1f`. Nothing is pushed.

All 11 findings are true, and so is the open point about GNU Make 3.81. Each is fixed, with a test that fails without the fix.

**Three limits before anything else**
- No run was ever made with a real login, a real model or a real bill. The real tools (Claude Code 2.1.358, Codex 0.167.0) only talked to a stand-in API on this machine.
- macOS, Podman and bash 3.2 were never tried. GNU Make 3.81 was only read in its source.
- The live stand of the first report (both real tools, NATS, Valkey, OpenBao, Postgres, relay, sealed gate) ran on the code **before** these fixes and was not repeated as a whole. What was repeated is under "Verified".

## The findings, one line each

1. AGENTS.md that is a link: **fixed.** The file is read out of the base commit, and only when it is a regular file there (`flow.rules_of`). Test: `test_guidance_that_is_a_link_is_not_followed`.
2. SWARM_BLOCKED.md that is a link, and NULs: **fixed.** A link is no note. NULs are dropped from the note, and from every failure text of the lane (`sandbox.blocked_reason`, `flow.storable`). Tests: `test_a_reason_that_is_a_link_is_not_followed`, `test_a_text_the_database_cannot_hold_still_ends_the_task`.
3. SIGHUP or SIGKILL of the lane: **fixed.** SIGHUP ends the lane as Ctrl-C does; under nohup it goes on. A small guard process ends the tool when its lane is gone. Tests: `test_a_closed_terminal_ends_the_lane`, `test_a_tool_does_not_outlive_a_lane_that_is_killed`, `test_the_guard_knows_nothing_and_goes_with_the_tool`.
4. Limits start again at each give-back: **fixed.** They are counted from `hosted_runs` over all runs of the task, killed ones included. Tests: `test_the_limits_go_on_where_the_task_was_given_back`, `test_a_task_with_nothing_left_starts_no_engine`, `test_a_run_notes_what_it_uses_while_it_goes_on`.
5. A required review that can never come: **fixed.** Only trouble that can pass gives the task back; everything else fails it with the reason. The reviewer is looked at before anything is written. Tests: `test_a_change_nobody_can_review_fails_when_a_review_is_required`, `test_nothing_is_written_while_the_required_reviewer_is_away`, `test_a_required_reviewer_whose_sign_in_ran_out`.
6. `CLAUDE_CODE_OAUTH_TOKEN` refused: **fixed**, also for Codex's `CODEX_ACCESS_TOKEN` and for `CLAUDE_CONFIG_DIR`. Tests: `test_a_login_made_for_scripts`, `test_no_login_is_near_a_run_that_is_paid_by_key`, `test_the_owners_second_account`.
7. Bot token on git's command line: **fixed**, also in the 4.4 escalation lane. It is now only in the environment of git's clone and push. Test: `test_the_bots_token_is_on_no_command_line`, for both lanes, with real git against an HTTP server that demands the sign-in.
8. A killed lane's task is lost: **fixed** in `find_lost` and in `make status`. Tests: `test_a_task_of_a_lane_that_was_killed_is_queued_again`, `test_status_says_what_waits_and_why`, `test_a_killed_lanes_task_is_done` (real NATS).
9. Empty key in OpenBao: **fixed**; an empty Forgejo token is refused too. Tests: `test_a_key_that_is_empty_is_no_key`, `test_a_lane_that_can_work_says_how`.
10. `HOSTED_MAX_*=0`: **fixed.** It is refused at the lane's start (at least 1 turn, 0.01 minutes, 1 token). Test: `test_a_setting_nobody_can_work_with`.
11. Lane whose row was removed: **fixed.** Each beat writes the whole row again. Test: `test_a_lane_that_was_taken_for_dead_shows_itself_again`.
- **Open point, Make 3.81: true.** After `override` it reads only one more word (read.c 1041–1059). So `target: override export X := …` is taken for a broken pattern rule and stops every target. `mk/lane-b.mk` no longer uses that form. Test: `test_make_of_a_mac_reads_the_lanes_file`.

**Two expectations of my own tests held the bugs in place and were changed.** No test from outside this row was touched.
- `test_a_reviewer_without_a_verdict_is_named`: two of its three cases now end `failed`, not `given-back`.
- `test_status_says_what_waits_and_why`: two tasks of a dead lane are now shown, where it expected nothing.

## What is built

- **`agent/hosted/`**
  - Tools: `adapter.py`, `claude.py`, `codex.py`, `engines.py`, `settings.py`, `errors.py`
  - Running them: `drive.py`, `guard.py` (new), `probe.py`, `standin.py`, `session.py` (`run(...) -> Answer`, also for B4)
  - Money and limits: `ledger.py`, `prices.py`, `prices.toml`
  - The lane: `flow.py`, `crossreview.py`, `lane.py`, `status.py`
- **Scripts:** `scripts/engine_lane.sh`, `scripts/hosted_key.sh`
- **Tests:** `tests/hosted_tools.py`, `tests/test_lane_b_engine_tools.py`, `tests/test_lane_b_engines.py`, `tests/test_lane_b_engines_nats.py`, `tests/test_lane_b_engine_commands.py`
- **Changed files**
  - `agent/sandbox.py`: `run_escalated_patch` options, `RedPatch`, `lane_git_setup`, `lane_remote`, `blocked_reason`
  - `agent/agent_worker.py`: `RUNNER`, `put_back`, `stop_on_sigterm(*more)`
  - `ingest/engine_route.py`: `counts_anew`
  - `scripts/`: `dlq_triage.py`, `bootstrap_jetstream.sh`, `task.sh`, `product_lib.sh`, `forgejo_admin.py`
  - `deploy/compose.yaml`, `mk/lane-b.mk`, `.env.example`, `conventions/extensions.d/lane-b.toml`
  - `db/migrations/018_hosted_runs.sql`, `db/schema.sql`, `docs/RUNBOOK.md` §2, `tests/test_lane_b_contract.py` (lists extended)

## Decisions (for DECISIONS.md)

**The lane is an agent worker with its own engine step.** Claim, heartbeat, pull request, row and events are `agent_worker.py`'s; only `RUNNER` differs. One paid run per task (`SPECULATIVE_CANDIDATES=1`), and time is counted as worked time (`MODEL_TURNS=1`).

**The sandbox is tried, not assumed.** At each start the real tool runs against a local stand-in and tries to read, write, reach the network and find the key and the login token. `HOSTED_SANDBOX=off` skips both the proof and the sandbox.

**The engine's clone is never trusted.** The patch is read with the lane's own git directory and index. Gate, review and push each get a fresh clone. The push starts from the commit the change was made on. The repository's AGENTS.md is read from the commit, never from a checkout, and no link is followed.

**The other engine reviews before the push.** It is a read-only session with the prompt, form and P0/P1 rule of the existing Codex review. There is one round of repair; a second objection fails the task. A missing verdict is named in the pull request and blocks nothing, unless `CODEX_REVIEW_REQUIRED=1`.

**A required review never costs a second writing run in vain.**
- With `CODEX_REVIEW_REQUIRED=1` the lane does not start while the reviewer cannot review.
- The reviewer is looked at before each writing run. One that was away the last time is first asked a tiny question.
- Trouble gives the task back. A change too long to review, a limit, no money left for the task, or an answer without a verdict fails it with the reason.
- With only one engine turned on there is no other engine to ask, so no such review is required.

**Trouble gives the task back.** The row goes to `pending` with `last_error`, and a new outbox row carries the original bytes. The lane waits 1, 5, 15, then 30 minutes. A used-up total budget ends the lane with exit 1.

**A task without a message is queued again.** This happens at start and hourly, now also for a `claimed` row whose lane beats no more.

**Money is reserved first.** An advisory lock is held, and a task starts only when all of `HOSTED_TASK_USD` is free. An unknown cost keeps the whole reservation.

**The limits belong to the task, not to the run.** 200 turns, 60 minutes and 1,500,000 tokens (without cached input) hold over all its runs, repairs, reviews and give-backs. What a run has used is noted every 10 seconds, so a killed run counts, short of its last seconds. A person's replay (`make dlq-replay`) gives turns, minutes and tokens again (`hosted_runs.counts=false`, in the replay's own transaction). It does not give the money again.

**No tool outlives its lane.** Beside every run stands a small process in a session of its own that holds one end of a pipe. When the lane is gone, it asks the tool to end and then kills it. It is given no environment, key or task. The tool gets its prompt only after the guard knows it.

**A closed terminal ends the lane; nohup keeps it.** SIGHUP is handled like SIGTERM unless it was already ignored at the start.

**A login may be a token.** `CLAUDE_CODE_OAUTH_TOKEN` and `CODEX_ACCESS_TOKEN` are passed to the tool in login mode only, denied to its commands, and blacked out in what it says. An empty key is no key: the tool would otherwise use its owner's login.

**The bot's token is in no command line of the lanes on the host.** git gets it as an HTTP header by way of its environment, in the clone and the push alone. That covers the escalation lane as well.

**The swarm's own Codex reviewer gets no tools in this lane.** It runs on the owner's machine there, and its sandbox would let it read everything.

**`engine:` labels are made only for engines that are turned on.** `tests/test_p2_gates.py` pins the default list.

## Ledger rows

| item | kept / extended / generated (new) — switch that restores | where |
|---|---|---|
| Engine lanes | generated (new) — off unless `HOSTED_ENGINES` names one | `agent/hosted/`, `make engine-lane` |
| API key mode | generated (new) — off: `HOSTED_BUDGET_USD=0`, `HOSTED_TASK_USD=0` | `ledger.py`, `prices.toml` |
| `make hosted-key` | generated (new) — runs only when typed | `scripts/hosted_key.sh` |
| Review by the other engine | generated (new) — name only one engine | `crossreview.py` |
| Sandbox proof | generated (new) — `HOSTED_SANDBOX=off` | `probe.py` |
| Guard of a run | generated (new) — no switch, part of every hosted run | `guard.py`, `drive.py` |
| `run_escalated_patch` | extended — its defaults leave the escalation lane's result as it was | `agent/sandbox.py` |
| Escalation lane: token | extended — no switch; same clone and push, token no longer in arguments | `sandbox.lane_remote` |
| `SWARM_BLOCKED.md` (all engines) | extended — no switch; a link is no note, NULs are dropped | `sandbox.blocked_reason` |
| Worker loop | extended — `RUNNER=None` is the old way | `agent/agent_worker.py` |
| Replay (`make dlq-replay`) | extended — nothing changes for a task without hosted runs | `scripts/dlq_triage.py` |
| Two JetStream consumers | generated (new) — no switch, idle without tasks | `scripts/bootstrap_jetstream.sh` |
| `engine:` labels | extended — `HOSTED_ENGINES` empty makes none | `scripts/forgejo_admin.py` |
| Routing of `swarm-hard` | extended — `SWARM_HARD_ENGINE` empty | `task.sh`, `mk/lane-b.mk`, `compose.yaml` |

## Corrections of the charter and of tool facts

- `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` must not be used. On Linux it resets the permission mode, and a command then read and wrote outside the clone. `sandbox.credentials` is used instead.
- "Neither tool is in an image" is true of Claude Code only. 4.4 already ships the Codex CLI (Apache-2.0) in `deploy/Containerfile.codex` and `deploy/codex/`.
- **Codex: money and limits.** It reports tokens, not dollars, and has no usable money or turn limit; the lane stops it, and the cost of a stopped run is unknown. Prices are LiteLLM 1.115.1's, standard tier, read 2026-12-29. Key mode refuses a model without a price, so `HOSTED_MODEL_CODEX` must be set.
- Codex reads `CODEX_ACCESS_TOKEN` before `auth.json`, and refuses a `CODEX_HOME` that does not exist.
- Claude may pass `--max-budget-usd` by one answer (0.03 became 0.0303). Turns and tokens are looked at once a second and can overshoot.
- Claude's sandbox on Linux fails with a long `SANDBOX_WORKDIR` (40 characters worked, 47 did not).
- **What holds the tools.** Claude: `--restricted`, and its shell in bubblewrap with socat, or in Seatbelt on a Mac; its docs say "Bash sandboxing isn't a security boundary." Managed settings of an organisation still load, and a run in which they start an MCP server is ended. Codex: its own permission profile, with the clone `untrusted`; plain `-s workspace-write` can read everything and is not used.
- A task given back by a stopped lane reaches the next lane only after the ack wait, about 90 seconds.
- **Quotes on headless use, Claude:**
  - "Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription"
  - "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK"
  - on `CLAUDE_CODE_OAUTH_TOKEN`: "Use this for CI pipelines and scripts where browser login isn't available"
- **Codex:** its SDK README says "Existing Codex authentication is reused automatically." The page on non-interactive use was refused by the network rules here, so there is no direct quote for a headless ChatGPT login.

## Verified, and how

**On the code as committed**
- **Whole suite once**, 3 processes, `REQUIRE_POSTGRES=1`: 1747 passed, 1 failed, 31 skipped. The failure is `tests/test_lane_b_packs_read.py::test_the_digest_changes_with_what_the_task_is_made_of`, which also failed on the base `7a16290` in the first round.
- **Skips:** 12 want a NATS server (7 of them this row's), 11 the engine environments, 4 headroom or strix environments, 2 `fastembed`, and 2 docs of B7.
- **The row's NATS tests** on a real `nats:2.12.15`: 6 passed.
- **Lint and types:** `ruff check` and `ruff format --check` on agent, ingest, scripts and tests: clean. `mypy --ignore-missing-imports --follow-imports=silent agent/hosted`: no issues in 18 files. `bandit -ll` on `agent/hosted` and `agent/sandbox.py`: no finding. No shell script changed in this round.
- **The tests fail without the fixes.** 29 single fixes were taken out one at a time in a copy, and the named tests noticed every one. Two needed a better test first (the NUL in a red output, the NUL in the note). The five old `override export` lines match the pattern the Make test forbids.
- **Real tools, no-network container:** `python -m agent.hosted.probe claude` and `codex`: writing and reading sessions held, with a key and a login token given to the tool.

**During the work, before the last small edits**
- **The reviewer's own experiments:** before the fixes they showed the holes, afterwards none did. `HOSTED_MAX_TURNS=0` now stops the lane's check.
- **A lane as its own process** on real NATS, Valkey and Postgres with a stand-in tool: SIGTERM, SIGHUP and SIGKILL, and login and key mode for the last two. The tool was gone 3 seconds later; in each case whose output I read, the next lane finished the task. I did not read the output of the last case (SIGKILL in key mode).
- **Real Claude Code after SIGKILL of what drives it:** before the fix, 27 more paid answers in 30 seconds and still running. Now none in 60 seconds, for Claude and for Codex.
- **Real tools with a login token:** both signed in with it, and the token never reached the model.

## Not verified

- A real login, model, price or invoice.
- macOS, Podman, bash 3.2; Make 3.81 itself.
- The lane against a real Forgejo: the token's header was tried with git's own HTTP server only.
- `make start`, `task`, `add-repo` and `status` on a running stack.
- The gate with a pack's named tests and gates (B3).
- While building, the real `claude` once sent this session's own placeholder token to my stand-in on 127.0.0.1, nowhere else.

## For the lead

**Merging into int** (dry run of `f3b6ad4` with `bacc447`): conflicts in `agent/hosted/flow.py`, `agent/sandbox.py`, `docs/RUNBOOK.md` and `mk/lane-b.mk`.
- **Bot token:** int already has `sandbox.signed_in` for finding 7. My `lane_remote` does the same and also covers the escalation lane, which int left as it was; it sends the Basic sign-in git sent before. If you take mine, `test_the_bots_token_is_in_no_command` needs its expected header key and value changed. If you keep yours, drop its `if source:`, or my test's escalation case fails.
- **`mk/lane-b.mk`:** keep int's block, but it still expands ENGINE. `make engine-lane ENGINE='$(shell touch …)'` ran the command in int; I tried it with a scratch file. Add `override ENGINE := $(ENGINE_GIVEN)`. PACK and ANYWAY look the same; I did not try them.
- **`018_hosted_runs.sql` was changed in place** (`seen_at`, `counts`). A database that already ran the old 018 needs both columns added.

**Evidence names for `make lane-b-check`**
- `B5 tests`: `pytest tests/test_lane_b_engine*.py`
- `B5 no image contains either tool`: `pytest tests/test_lane_b_engine_commands.py -k image`

**B3:** no `accept` of my own; names go through `run_escalated_patch`, and the hook is `before_push(repo, base, result)`.

**`make verify-integration`:** `tests/test_lane_b_engines_nats.py` can be added to `scripts/r12_queue_scenarios.sh`. I did not edit that verify step.

**B7, `docs/HOSTED_ENGINES.md` should say**
- run `make start` after turning an engine on (labels);
- store the key again after OpenBao restarts;
- `claude setup-token` and `CLAUDE_CODE_OAUTH_TOKEN` go in the shell, never in `deploy/.env`;
- use nohup for a lane that must outlive its terminal;
- a replay gives turns, minutes and tokens again, but not money.

**4.4's own, seen and not changed**
- `run_sandboxed_aider` still puts the token in git's arguments, inside the agents' containers.
- A NUL in a 4.4 agent's failure text can leave its row `claimed` (`agent_worker.emit`); read in the code, not reproduced.
- The lane writes no outcome lessons (`LESSONS_FROM_OUTCOMES` is off by default).
