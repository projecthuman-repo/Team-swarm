# B5, the engine lanes for Claude Code and Codex: built, tested and committed

Branch `wip/b5` in `/home/user/lanes/b5`: 11 commits, `e369f98` to `9af7e1f`, tree clean, nothing pushed.

Two limits to know first:
- **No run with a real login or a real model was made.** Both real tools ran only against a stand-in for the makers' APIs on this VM.
- **macOS was never tried.** Its settings come from the documentation.

## 1. What I built

**`agent/hosted/`**

| File | What it does |
|---|---|
| `adapter.py`, `claude.py`, `codex.py` | One adapter per tool: flags, settings, event stream |
| `engines.py`, `settings.py`, `errors.py` | Installed, version, credential mode; the `HOSTED_*` settings |
| `drive.py` | One run: started, read, held to its limits, ended with everything it started |
| `probe.py`, `standin.py` | At lane start the real tool tries to break out, against a local stand-in API |
| `ledger.py`, `prices.py`, `prices.toml` | Money and Codex prices |
| `session.py` | `run(...) -> Answer`, for B4 and the cross-review |
| `crossreview.py`, `flow.py`, `lane.py`, `status.py` | The other engine's review; one task; the lane; the `make status` lines |

**Other new files**
- `scripts/engine_lane.sh` and `scripts/hosted_key.sh`.
- Tests: `tests/hosted_tools.py`, `tests/test_lane_b_engine_tools.py`, `test_lane_b_engines.py`, `test_lane_b_engines_nats.py`, `test_lane_b_engine_commands.py`.

**Changed files**
- `agent/sandbox.py`: `run_escalated_patch` gets optional `label`, `source` and `before_push`; new `RedPatch` and `lane_git_setup`.
- `agent/agent_worker.py`: `RUNNER`, and one line for a task that is given back.
- `scripts/bootstrap_jetstream.sh`, `scripts/task.sh`, `scripts/product_lib.sh` (`admin()`), `scripts/forgejo_admin.py`, `deploy/compose.yaml` (`SWARM_HARD_ENGINE` for chat-ingress).
- `mk/lane-b.mk`, `.env.example`, `conventions/extensions.d/lane-b.toml` (two `hosted-engine` tables).
- `db/migrations/018_hosted_runs.sql` and `db/schema.sql` (table `hosted_lanes`), `docs/RUNBOOK.md` §2, `tests/test_lane_b_contract.py` (lists extended).

## 2. Decisions, for DECISIONS.md

**The lane is an agent worker with its own engine step.** Claim, heartbeat, retry, lost claim, pull request and row columns are `agent_worker.py`'s. Only the runner differs (`agent_worker.RUNNER`). It sets `SPECULATIVE_CANDIDATES=1`, so one task is one paid run.

**The sandbox is tried, not assumed.** At each start the real tool runs with a task's settings against a local stand-in API and tries to:
- read the owner's files, write outside the clone, use the network;
- see the API key, reach the container runtime;
- start the repository's hooks and MCP servers.

If anything gets through, the lane refuses to start. `HOSTED_SANDBOX=off` skips the proof and the sandbox, and the lane says so.

**The engine's clone is never trusted.** The change is read as a patch with the lane's own git directory and index, so no hook, filter or setting from the engine's clone runs on the host. Gate, review and push each use a fresh clone. The push starts from the commit the change was made on.

**The other engine reviews before the push.** It gets a read-only session in a clean clone, with the existing Codex review's prompt, schema and P0/P1 rule.
- One round of repair; a second objection fails the task.
- A reviewer without a verdict is named in the pull request and does not block, unless `CODEX_REVIEW_REQUIRED=1`.

**Trouble gives the task back.** Rate limit, overload, network, expired login or missing OpenBao key: the row returns to `pending` with `last_error`, and a new outbox row carries the original message bytes. The lane waits 1, 5, 15, then 30 minutes. A used-up total budget ends the lane with exit 1.

**A task without a message is queued again.** At start and every hour the lane compares `pending` rows with the outbox and the stream, and adds an outbox row where nothing is on its way.

**Money is reserved first.**
- One transaction under an advisory lock holds the most a run may cost.
- A new task starts only when all of `HOSTED_TASK_USD` is free.
- An unknown cost keeps the whole reservation. After a killed Codex run the next try can therefore fail with `HOSTED_TASK_USD`; the message explains this.

**Limits are per task, over all its runs and its review.** Defaults: 200 turns, 60 minutes, 1,500,000 tokens without cached input.

**The `engine:` labels are made only for engines that are turned on.** `make start` and `make add-repo` make them. An existing test (`tests/test_p2_gates.py`) pins the default label list, so they sit behind `HOSTED_ENGINES`.

## 3. Ledger rows

| Item | State; switch that restores | Where |
|---|---|---|
| Engine lanes | generated (new); off unless `HOSTED_ENGINES` names one | `agent/hosted/`, `make engine-lane` |
| API key mode | generated (new); off: `HOSTED_BUDGET_USD=0`, `HOSTED_TASK_USD=0` | `ledger.py`, `prices.toml` |
| `make hosted-key` | generated (new); runs only when typed | `scripts/hosted_key.sh` |
| Review by the other engine | generated (new); name only one engine | `crossreview.py` |
| Sandbox proof | generated (new); `HOSTED_SANDBOX=off` | `probe.py` |
| `run_escalated_patch` | extended; defaults leave the escalation lane as it was | `agent/sandbox.py` |
| Worker loop | extended; `RUNNER=None` is the old way | `agent/agent_worker.py` |
| Two JetStream consumers | generated (new); no switch, idle without tasks | `scripts/bootstrap_jetstream.sh` |
| `engine:` labels | extended; `HOSTED_ENGINES` empty makes none | `scripts/forgejo_admin.py` |
| Routing of `swarm-hard` | extended; `SWARM_HARD_ENGINE` empty | `task.sh`, `lane-b.mk`, `compose.yaml` |
| Escalation lane | kept | unchanged |

## 4. What is enforced by what

**Claude Code 2.1.358**
- `--restricted` confines the file tools and keeps out the settings, hooks, plugins, MCP servers and CLAUDE.md of repository and user.
- An organization's managed settings still load. A run in which they start an MCP server is ended.
- Shell commands run in the tool's sandbox: bubblewrap and socat on Linux, Seatbelt on macOS. The docs warn: "Bash sandboxing isn't a security boundary."

**Codex 0.167.0**
- Commands and patches run under a permission profile of the lane's own.
- The clone is marked `untrusted`, so its `.codex/config.toml` is not loaded.
- Plain `-s workspace-write` is not used: it can read everything.
- `.git` is read-only, so Codex cannot commit.

**API key**
- It was in the environment of the tool and of helper processes the tool starts itself (`lsb_release`, `git`, the shell around its sandbox).
- It was in no argv, and no command the model asked for could see it.

## 5. Corrections

**Of the brief and charter**
- `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` must not be used. On Linux it sets the permission mode back to `default`, and a command then read and wrote outside the clone. `sandbox.credentials` is used instead.
- "Neither tool is in an image" is true of Claude Code only. 4.4 already ships Codex CLI (Apache-2.0) in its sealed engine image: `deploy/Containerfile.codex` and `deploy/codex/`. The new test proves nothing goes beyond that.
- Codex reports tokens, not dollars. Prices come from LiteLLM 1.115.1's price file, standard tier, read 2026-12-29. Key mode refuses a model without a price, so `HOSTED_MODEL_CODEX` must be set.

**Tool facts**
- Claude Code may pass `--max-budget-usd` by one answer (0.03 became 0.0303).
- Codex has no money or turn limit the lane could use. The lane stops it, and the cost of a stopped run is unknown.
- Turns and tokens are checked once a second, so a run can overshoot.
- On Linux, Claude Code's sandbox fails with a long `SANDBOX_WORKDIR`: 40 characters worked, 47 did not. The refusal says so.

**Inherited from 4.4, not changed**
- The Forgejo bot token is an argument of `git` during clone and push, so other users of the machine can see it in `ps`. Your rule says secrets never travel on a command line.
- A task given back by a stopped lane reaches the next lane only after the ack wait of about 90 s.

**Quotes on headless use with a login**
- **Claude:** "OAuth authentication … is designed to support ordinary use of Claude Code and other native Anthropic applications".
- **Claude:** "Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription".
- **Claude:** "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK".
- **Claude,** on `CLAUDE_CODE_OAUTH_TOKEN`: "Use this for CI pipelines and scripts where browser login isn't available".
- **Codex,** `sdk/python/README.md`: "Existing Codex authentication is reused automatically."
- **Codex:** the page on non-interactive use was refused by the network allowlist, so I have no direct quote for headless use with a ChatGPT login.

## 6. Verified, and how

**Suites**
- Whole suite in 3 processes: 1694 passed, 5 failed, 29 skipped.
  - Three failures were a bound in my own test, too tight under load. One was the label list. Both are fixed.
  - The fifth is not mine: `tests/test_lane_b_packs_read.py::test_the_digest_changes_with_what_the_task_is_made_of` also fails on the base commit `7a16290`.
- After those fixes I reran 35 files (p1, p2, p3, q16, r11, r15, f*, contract, check, engines): 786 passed, 12 skipped. The whole suite was not run again.
- `tests/test_lane_b_engines_nats.py` on a real `nats:2.12.15`: 4 passed. It needs `NATS_TEST_URL` and is skipped otherwise.
- Clean: `ruff check`, `ruff format --check`, `mypy agent/hosted`, `bandit -ll agent/hosted`, and `shellcheck` on my two scripts.

**Live stand on this VM**
- **Real:** both tools, NATS, Valkey, OpenBao, Postgres, the relay, `make ingest`, `make hosted-key`, `make engine-lane` as uid 1000, and the sealed gate in a container.
- **Stand-ins:** the makers' APIs and Forgejo, whose registry is blocked here.
- **Gate image:** `Containerfile.agent` on a `python:3.12.16-bookworm` base without `jq`, because Debian's servers are blocked.

What was seen there:
- **Claude lane:** red, repaired, reviewed by Codex, pushed, pull request armed.
- **Codex lane:** Claude objected, one revision, pushed, pull request armed.
- **Rate limit (429):** given back, waited one minute, claimed again.
- **SIGTERM mid-run:** the tool and its commands were gone, the row was `pending`, the cost was recorded, and the next lane finished the task.
- **Secrets:** the API keys and the bot token were in no database dump, log, repository or request body.

It also found defects that in-process tests had missed, now fixed: the lane could not start as its own process, and a stopped lane used up the task's allowance.

**Probe and limits with the real tools**
- Both probes hold.
- Both refuse under Docker's default seccomp profile, where no namespaces are possible.
- With a fake login, only the login was used, not a key from the shell.

## 7. Not verified

- A real login, a real model, real prices or a real invoice.
- macOS, Podman, and bash 3.2 (the scripts are written for it, not run on it).
- A real Forgejo with the lane.
- `make start`, `make task`, `make add-repo` and `make status` with these changes on a running stack.
- The gate with a pack's named tests and gates. That enforcement is B3's; here the names only reach the engine's prompt.

While I built the adapter, the real `claude` on this VM once sent this session's ambient placeholder token to my stand-in. It went to 127.0.0.1 only.

## 8. For you

- **Evidence names** `make lane-b-check` waits for: `B5 tests` (`pytest tests/test_lane_b_engine*.py`) and `B5 no image contains either tool` (`pytest tests/test_lane_b_engine_commands.py -k image`).
- **B3 merge:** I pass no `accept` of my own; the lane gets a pack's names through `run_escalated_patch`. The hook is now `before_push(repo, base, result)`.
- **`make verify-integration`:** add `tests/test_lane_b_engines_nats.py` to `scripts/r12_queue_scenarios.sh` if you want it there. I did not edit a verify step.
- **B7:** `docs/HOSTED_ENGINES.md` should tell owners to run `make start` after turning an engine on (it makes the labels), and to store the key again after OpenBao restarts.
- **Outcome lessons:** the lane writes none (`LESSONS_FROM_OUTCOMES`, off by default).
