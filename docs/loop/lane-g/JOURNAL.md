# Lane G — journal

One entry per unit, newest last. "Core hours" = 4 processors times the hours since
2026-12-30T02:14:07Z.

- 2026-12-30T02:28Z · G0 · the machine recorded (`STATE.md`); `make doctor` as it stood; Docker's and containerd's data moved to `/tmp`; the lane's files and check; seven defects found before or by the first start and fixed (F-1 to F-7), each read by reviewers with fresh context before its commit; twenty more written up for lane A · core hours 2.6 · 0 USD
- 2026-12-30T03:35Z · G1 · `WALKTHROUGH: PASS` on 8a4581d from an empty Docker (`walkthrough-4.4.log`): start 336 s with 6 GB of models, the first task merged on its first try after 1341 s, results, stop, start. Two runs before it failed: at Postgres, because this lane's Docker roots inherited `/tmp`'s ACL (`walkthrough-4.4-first.log`, corrected in `STATE.md`, no product defect), and at the schemas (F-8, fixed) · core hours 5.4 · 0 USD
- 2026-12-30T04:00Z · G2 · the real escalation: `PASS (16s, a6d1bdd)` (`escalation-4.4.log`): a staged hand-off, the answer of claude-opus-4-8, both sealed gates, `feature/dfdc0124-…` and pull request 1 in `swarm/sandbox-repo` on the local Forgejo (its check waits: the local check judges the active repository only, which was `swarm/numbers`). The run before it was refused by `git apply` (F-9, fixed). Cost as the SDK reports it: 0.0186 USD for this run, 0.0194 for the refused one, 0.0532 for three sampled answers, 0.09 in all. The key was in OpenBao for the seconds of each run only (read back: 404), `ROUTE_API_FALLBACK=1` was given to that one command only; every agent has 0 · core hours 7.1 · 0.09 USD
- 2026-12-30T04:09Z · G1 · `ci-local: all gates passed` on 601d143 in 621 s, syft's part included · core hours 7.7 · 0.09 USD
- 2026-12-30T04:09Z · decision · `origin/feature/code-quality` moved from 016533e to f9aa69a while part one ran. D-113 there changes how `agent/sandbox.py` clones and pushes (the bot's token in no command line) and calls every earlier recording stale. Part one is about 4.4 as that branch holds it, so it is merged here and the walkthrough, `ci-local` and the real escalation run again; `origin/feature/phc-fit` does not exist yet
- 2026-12-30T04:50Z · G1, G2 again · on 7949cff, 4.4 with D-113: `WALKTHROUGH: PASS` (2228 s in all; the task merged on its first try after 1738 s and four requests to the model) and the real escalation `PASS (18s, 7949cff)`, 0.0193 USD, the four agents stopped while the key was in the store. The rows of `evidence.tsv` and the two logs are these runs; the ones before are in the history (0785163, 601d143). Cost of G2 in all: 0.0194 + 0.0532 + 0.0186 + 0.0193 = 0.11 USD · core hours 10.4
- 2026-12-30T04:58Z · G3 · `ci-local: all gates passed` on cec4d7b in 611 s; part one handed over. `origin/feature/phc-fit` does not exist, so part two has not begun · core hours 11.1 of 16 · 0.11 USD of 40 · 0 `login` runs of 10

## Findings of part one

Each: what was seen here, and `fixed` (on `feature/codespace`, with its test) or `for lane A`.
The commit that fixes F-1 to F-7 is the one named `lane-g(G0)`.

**Fixed**

- **F-1 · `make start` could not run on a GitHub codespace.** Port 2222 is the codespace's own SSH server's, on every address; `make doctor` called it missing and advised to stop that program, and `make start` refused (`start-4.4-base.log`). The swarm never uses Forgejo's SSH. The port is now a setting, `FORGEJO_SSH_PORT`; where 2222 is taken `make start` writes the next free one to `deploy/.env`. `tests/test_lane_g_ports.py`
- **F-2 · Generated secrets were open to every user of the machine.** `/workspaces` in a codespace has a default ACL, under which `umask 077` does nothing: `deploy/.secrets/` came out as 777, passwords, tokens and `deploy/.env` as 666. The directory, `deploy/.env` and the gateway's key are closed by name. `tests/test_lane_g_secrets.py`
- **F-3 · Images took the checkout's file modes.** From a checkout made under umask 077, or below this codespace's `/tmp` (default ACL without `x` for others), the images' user 10001 cannot enter `/app/agent/gen`: no agent and no `make task`. The agent, Codex and ingest images set the modes themselves. `tests/test_lane_g_escalation.py`
- **F-4 · `commit.gpgsign` or `core.hooksPath` in the user's git configuration ended the first `make start`**, at the commit of the sample repository. `tests/test_lane_g_escalation.py`
- **F-5 · The escalation lane worked on `sandbox-repo` whatever repository was active**, because it read only `AGENT_IMAGE` from `deploy/.env`. `tests/test_lane_g_escalation.py`
- **F-6 · A blank Claude key was replaced by the machine's own Claude login without a word, and the cost of a run was thrown away.** The lane refuses a blank key, logs the model, where the key came from and the cost, and no longer hands the machine user's settings and this repository's `AGENTS.md` to the model. `tests/test_lane_g_escalation.py`
- **F-7 · `make ci-local` hung and failed in a terminal of VS Code.** `$BROWSER` leads to the editor there; aider, started by six tests, opens a page of its documentation and waits for a click until the test's 180 s are over. `scripts/ci_local.sh` gives the gates a browser that does nothing. `tests/test_lane_g_ci.py`
- **F-8 · Without `jq` on the machine `make start` failed at the schemas** when the checkout's directories are closed to others (umask 077, or below this `/tmp`): `scripts/jq.sh` mounts `proto/` into the agent image, whose user cannot enter it. It runs as root in there now, as `forgejo_gates.sh` does. Shown by the second run of the walkthrough. `tests/test_lane_g_jq.py`
- **F-9 · The first real answer of the escalation lane was refused: `corrupt patch at line 17`** (`escalation-4.4-first.log`). A model counts a hunk's lines by feel: three of three more answers to the same request had a wrong count (`escalation-4.4-answers.log`), so the lane would have failed nearly always. `git apply --recount` refuses all three as well, because the files are not separated by `diff --git`. `extract_patch` now writes the counts the hunks have, but only where every diff of the answer stands in a closed fence: two rounds of review showed that counting anew elsewhere turns an answer with a missing part, which git refuses, into one that applies. `tests/test_lane_g_escalation.py`

**For lane A** (found by reading and small experiments, no proof of this lane needs them; the first is the gravest)

- **A-1 · `make start` applies the swarm's schema to a stranger's database** when the user's shell has `DATABASE_URL` for a project of their own and `psql` is installed: `scripts/bootstrap.sh:15` and `:91` take the variable as it is. `NATS_URL`, `OPENBAO_ADDR`, `APICURIO_URL`, `FORGEJO_URL` likewise. `start.sh` should unset them, or the schema should always go through the container.
- **A-2 · `make doctor` measures the wrong disk where containerd runs by itself** (Docker 29 here): images go to containerd's root, `doctor` and `scripts/target_build.sh` look at Docker's `data-root` only. After moving only that one, doctor says `ok disk: 109 GB free` and the first start fills the small disk.
- **A-3 · While the Claude key is in OpenBao every agent can read it:** all hold the development root token (`deploy/compose.yaml:57`). Known: row A5b of `lane-a/STATE.md`. In this lane's first two runs of the step and its three samples the four agents ran beside it, idle, for under a minute in all; for the recorded run they were stopped.
- **A-4 · An interrupted escalation smoke shifts the next ones by one:** `main(once=True)` takes the first message of the queue, the earlier one, and the smoke then looks at its own task and fails.
- **A-5 · A refused patch of the escalation lane is paid for and thrown away:** the task's failure says `corrupt patch at line 17`, the model's answer is in no log and no table. (What was here before, the wrong hunk counts, a proof showed: F-9.)
- **A-6 · The sealed gate of the lane never gets `QUALITY_CHECK_TIMEOUT_S` and the other check settings:** `_LANE_GATE_ENV` filters them out before `agent/sealed_gate.py` looks for them.
- **A-7 · The escalation call has no limit of money or time.** The SDK has `max_budget_usd`. The default model `claude-opus-4-8` is active, but no longer a current one.
- **A-8 · "No password is asked for" (`make add-repo` of an address)** does not hold in a VS Code or codespace terminal: git still calls `GIT_ASKPASS`.
- **A-9 · With Podman installed beside a running Docker** every command takes Podman, which was never run; no document names `RUNTIME=`, and four scripts do not honour it.
- **A-10 · The developer targets `dlq-replay` and `target-image` call the `python` of the PATH,** not `.venv`'s: they fail after the documented `uv sync`.
- **A-11 · `lsof -i :<port>`, which doctor prints, shows an ordinary user nothing** for a program of root: `sudo lsof`.
- **A-12 · `make add-repo` of a checkout another user owns** says "not a git repository: git init", git's own message (`safe.directory`) is thrown away.
- **A-13 · A checkout made under umask 077 still stops Postgres at its first start:** `db/schema.sql` is 600 and mounted as a single file (`deploy/compose.yaml:186`), which the user `postgres` cannot read. The same with `deploy/model_forward.py` (`compose.ollama-host.yaml:23`, user 65534) where the machine's own Ollama is used. `chmod a+r` of the two before the first `make up` would do. By reading only, not run.
- **A-14 · `make finish-up` never chooses the SSH port;** on a codespace `make start` has to run once first (said in the runbook, step 5).

- **A-15 · The escalation prompt still carries this user's Claude memory** (`~/.claude/projects/<checkout>/memory/MEMORY.md`), and an `ANTHROPIC_AUTH_TOKEN` of the shell would be sent beside the leased key. Both end with two more names in the call's `env=`, but `tests/test_r11_flow.py` compares that dictionary exactly, and a lane does not edit an existing test.

- **A-16 · An agent run on the host from a VS Code terminal** (`make agent`) would hang on the same page as F-7; aider has `--no-show-model-warnings`.

- **A-17 · No document says how a codespace gets the disk it needs.** Doctor reports 18 GB free of 38 and stops there. What works is in `STATE.md`, "Docker's data on /tmp": both daemons move, and the new roots must not inherit `/tmp`'s default ACL.
- **A-18 · On a processor every request of a task starts with an empty prompt cache.** aider names a new `num_ctx` with each request (1.25 times the tokens + 8192, `aider/models.py:998`; 13056 and 12544 seen), and Ollama loads the model again for another size: 14 s, then the whole prompt, 4 to 6 minutes at 11 tokens a second. The three requests of the walkthrough's task were 22 minutes of its 22. One fixed `num_ctx` in the model settings would let the common beginning be reused; how much that saves was not measured.
- **A-19 · `README.md:55` and `docs/RELEASE_NOTES-4.4.0.md:38` say the hosted fallback was "never run".** It has run now, once refused and then through (`escalation-4.4.log`), and not without F-6 and F-9: without those two it does not work in 4.4.0.
- **A-20 · `make stop` leaves a traceback in every agent's log** (`asyncio.exceptions.CancelledError` in starlette's `lifespan`) though the worker stops as it should: it reads like a fault to whoever looks.

## Corrections of the post

Where the post was wrong about the code or the machine.

- "start [the Docker daemon] again with its data root on the temporary disk": not enough here. Docker 29 keeps its images in containerd, which runs as a process of its own with its own root (`/var/lib/containerd`); that one was moved too.

## Traps of `HANDOFF.md` and `HOST.md` that do not apply on this machine

- the proxy whose port changes, `FETCH_PROXY`, `FETCH_CA`, `FETCH_NETWORK`, `scripts/finish_proxy.py`: there is no proxy; all nine outside sources answer directly
- hosts that refuse this address or have to be allowed first (`HOST.md`, "Hosts"): none so far
- `scripts/finish_as_user.sh` for the step R15, whose gate refuses root: the user here is uid 1000
- a daemon that has to be started by `make finish-up`: the codespace starts one, on the small disk

Those that do apply: the model on the processor, the space the build cache takes, a step that
passes in seconds has to be read (D-102), the pinned `uv` 0.11.32 for `make ci-local`.
