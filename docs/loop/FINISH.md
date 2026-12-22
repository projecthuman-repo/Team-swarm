# Finish loop — the charter (F0–F10)

<!-- Sections 1–8 of the finish-loop post, unchanged. Later turns work from this file. -->

### 1. Definition of done

`make finish-check` decides, not your judgment and not `STATE.md`. Its last line is `FINISH-CHECK: COMPLETE` when every row is closed, or `FINISH-CHECK: OWNER <n>` when nothing is left that this session can do and `<n>` rows wait for the owner, each with its exact action in `docs/loop/OWNER_STOP.md`. **In this session the expected ending is `OWNER`:** the measurement rows F8 and F9 need a GPU, and a cloud VM has none. Everything else is yours to close.

### 2. Standing rules

- **Hard rules of the swarm stay intact:** agents have no egress; the outbox is the only JetStream publisher; claims are compare-and-set; the bot pushes only `feature/*`; auto-merge targets `integration` only; secrets come from OpenBao; the license gate is fail-closed for what ships; a red gate never pushes. PHC canon: Forgejo Actions only; three-zone licensing; INV-027 — self-hosted inference, the hosted fallback stays off.
- **A failing check is fixed in the code or recorded as failing — never by weakening it.** Do not edit, skip, delete, loosen or re-order a test, a gate, a verify step or `finish_check.sh` to obtain a pass. Do not swap in a smaller model, a smaller pack or fewer runs to make a step pass. The only step of `make verify-integration` that may report SKIP is the real escalation run (hosted fallback, off by INV-027).
- **Nothing is dropped.** No make target, variable, service, file, test or documented behaviour disappears. A fix that changes a default keeps the old behaviour behind a named switch and a LEDGER row.
- **Nothing made for this VM leaks into the product.** What the VM needs (its proxy, its certificate, its paths) enters through documented, optional inputs whose default is "none"; no cloud path, proxy address or certificate is hard-coded, and no certificate ends in a runtime image unless asked for.
- **This VM is yours and it is temporary.** Root, system packages and services are fine here. It pauses when idle and can be rebuilt empty: see §5.
- **Secrets** (the Forgejo admin password, the bot token) are throwaway, generated at each bring-up, kept in a git-ignored file under `deploy/.secrets/` and in OpenBao, and never appear in a command line, a log, the journal, a commit or this conversation.
- **Git.** Work on `feature/code-quality` only; one commit per unit, `finish(F<n>): <imperative summary>`, evidence in the body; push after every commit. Never push `main` or `feature/lean-precise`, never rewrite history.
- **Look things up.** Every flag, API field, image tag and version comes from the tool's own documentation or source at the pinned version. Where this text is wrong about the code, a tool or this VM, they win: record the correction in `docs/loop/DECISIONS.md` and do what the row is for.
- **Maker and checker.** Every code change is read, before it is committed, by a subagent with fresh context that is given only the diff, the failing evidence and the row's acceptance, and is asked to refute it. What it confirms is fixed first. `make ci-local` and the `REQUIRE_POSTGRES=1` suite are green at every commit that touches code.

### 3. One turn

1. **Orient.** If this charter is not in context, read `docs/loop/FINISH.md`; then `docs/loop/HANDOFF.md` and the last 30 lines of `docs/loop/JOURNAL.md`.
2. **Restore.** If `docker info` fails, the VM was restored or rebuilt: run `make finish-up` (§5).
3. **Pick.** Run `make finish-check`; take the first open row whose prerequisites hold.
4. **Act** on one unit of it — one failing step, one script, one job. Small and checkable.
5. **Verify** with the row's own check, run now, its output in the conversation.
6. **Record.** Append one line to `JOURNAL.md` (time, row, what was done, the evidence, what is next); rewrite `HANDOFF.md` (under 40 lines: where things stand, the next unit, traps found); update the row in `STATE.md`; commit; push.
7. **Check.** Run `make finish-check` and show its output and the turn number. End the turn.

Keep the context small: send command output to a file under `docs/loop/logs/` (git-ignored) and read it with `tail` or `grep`; give log digging to a subagent and keep only its conclusion.

### 4. When to stop pushing on something

- Three attempts on one failing check, each a different fix. After the third, mark the row blocked with its evidence and take another row.
- A command repeated with the same result is not a new attempt: the second identical result means change the approach, the third means stop.
- Two turns in a row without a row moving forward: switch rows; if no other row is workable, the remaining rows become owner rows and the loop ends.
- **Disk.** About 30 GB. Before every pull or build, check free space (the artifact plus 5 GB). When short, remove images and volumes that no remaining step needs, then retry; still short is an owner row.
- **Speed.** The model runs on this VM's processors. F3 measures it once; every step that calls the model gets an estimate from that. Time allowances that exist as variables (`LITE_SMOKE_TIMEOUT_S`, `TASK_TIMEOUT_S`, a client's request timeout) are lengthened to fit — on the command or in `deploy/.env`, never in a default — and what a step asserts stays as it is. A step estimated above `FINISH_STEP_MAX_HOURS` (default 8) is not started: it becomes an owner row with the estimate and the exact command.

### 5. A VM that pauses and can come back empty

- **Bring-up is one command.** `make finish-up` restores the runtime from nothing and is safe to repeat: the Docker daemon, the images, the spine, the provisioned Forgejo, the models. It grows with F3 and F4.
- **Nothing of value exists only here.** Every result — a step's table row, a report, a pack, a fix — is committed and pushed in the turn that produced it. Images, volumes, models and secrets are rebuilt, never relied on.
- **Stay active while work runs.** One long job at a time, started through `scripts/finish_job.sh start <name> -- <command>`: detached, one lock, a pid file, a log, a status line with a heartbeat. Wait for it in the foreground with `scripts/finish_job.sh wait`, which blocks for at most nine minutes and prints one line; repeat while the job is healthy, at most ten waits a turn, then record and end the turn. No heartbeat for 30 minutes: diagnose, and restart the same command once. After a restore, a job that was running is gone: start it again.

### 6. State on disk

| file | holds |
|---|---|
| `docs/loop/FINISH.md` | sections 1–8 of this post, unchanged — the charter every later turn works from |
| `docs/loop/STATE.md` | a new table "Finish round (F0–F10)" beside the earlier rounds |
| `docs/loop/JOURNAL.md` | append-only, one line per turn |
| `docs/loop/HANDOFF.md` | the current position, rewritten every turn |
| `docs/loop/HOST.md` | what this VM is and what it measured (F0, F3); no secret |
| `docs/loop/verify-integration.tsv` | one row per step: result, the commit it ran on, how long it took |
| `docs/loop/DECISIONS.md`, `LEDGER.md` | continued from the earlier rounds |
| `docs/loop/OWNER_STOP.md` | rewritten at the end to what is truly left for the owner |

### 7. Facts (the tree checked on `c738766`, 2026-12-21)

**This VM** (Claude Code's documentation for cloud sessions, read 2026-12-21, and this environment's own report):

- About 4 vCPUs, 16 GB of RAM, 30 GB of disk; no GPU. `docker`, `dockerd` and `docker compose` are installed; the daemon is not running until you start it.
- All outbound traffic goes through the session's proxy, which re-terminates TLS with its own certificate; `~/.ccr/README.md` in this VM says how each tool gets through. A process inside a container cannot reach that proxy and does not trust its certificate, so an image build that installs packages, and a container that must fetch something, need the proxy and the certificate handed to them.
- Which hosts are reachable is a setting of this session's environment: "Limited" network access with a default list (GitHub, PyPI, npm, Docker Hub, gcr.io, ghcr.io, public.ecr.aws and others) plus an "Allowed domains" list the owner controls. This environment refused `registry.ollama.ai` (the models) and `codeberg.org` (the Forgejo image) on 2026-12-21. A change to the list reaches a running session within about a minute.
- After a few minutes without activity the VM pauses with its files saved; a paused VM can later be reclaimed. Then the conversation comes back, and everything that existed only on the VM does not: running commands, images, volumes, unpushed commits.
- A foreground command may run for at most ten minutes.

**The tree:**

- `make ci-local` gives 1014 passed, 19 skipped; the `REQUIRE_POSTGRES=1` suite 1010 passed, 23 skipped; the six queue scenarios pass on a real NATS server; the 46 engine tests pass against the real mini-swe-agent and OpenHands installs. All 58 rows of the earlier rounds are closed, 25 of them with a check deferred to `make verify-integration` (23 steps, `scripts/vi_step.sh`; exit 77 is SKIP; the table goes where `VI_LOG` points).
- No container has been built or run and no real model has been called. Forgejo 11's pull-request API has only run against the suite's fake server; syft and percli have never run on this tree.
- No Containerfile and no compose file takes a proxy or an extra certificate today.
- **The default model server is given no GPU.** In `deploy/compose.yaml` only `vllm` (and `deploy/antidoom`) reserve one; the `ollama` service does not, so as written it computes on the processor on every machine, including one that has a GPU. Ollama's own Docker page: an NVIDIA card needs the NVIDIA Container Toolkit and the GPU passed to the container; on macOS no container can use the GPU, and Ollama's advice there is to run it on the host beside the container runtime. The three model targets and `scripts/lite_smoke.sh` reach the model server by `exec` into its container; `make models`, `models-35b` and `models-bf16` use `exec -it`, which needs a terminal.
- `agent/capacity.py` measures NVIDIA memory only (nvidia-ml-py) and reports `cpu-only` + `api` for anything else — and for any probe run inside a container that has no GPU. `WORKER_TIERS` defaults to `default`; `auto` takes the probe's answer.
- `scripts/lite_smoke.sh` needs `LITE_SMOKE_FORGEJO_TOKEN` and a repository `swarm/sandbox-repo` that the bot can push `feature/*` to; its time limit and model are `LITE_SMOKE_TIMEOUT_S` (1800) and `LITE_SMOKE_MODEL`; a task's limit is `TASK_TIMEOUT_S` (1800). `scripts/forgejo_setup.sh` needs an admin token and an existing repository. Nothing creates the admin, the organisation, the repository, the bot or its token, and the compose `forgejo` service starts un-installed.
- `make mine-pack` must run where the target's dependencies are installed (a target image, or its own virtualenv). `eval/packs/` holds no pack. `make baseline` records the environment and is side A of every comparison; `make compare-all` runs the eleven comparisons in order, is resumable, and prints an estimate first (`conventions/evaluation.md`). OpenHands is not evaluable (the license gate refuses its closure).
- `main` is still v4.1. Pull requests #3 (`feature/lean-precise`) and #4 (`feature/code-quality`, which contains #3) are open and merge cleanly. The tags listed in `OWNER_STOP.md` step 6 were never pushed.

### 8. Rows

**F0 · Preflight.** Write `docs/loop/HOST.md`: processors, memory, free disk; the Docker daemon started and a container actually run; an internal network on which a peer answers and a public address does not; whether `git push --dry-run` to `feature/code-quality` is accepted. Then the network: work out from the tree which outside hosts the remaining rows need — image registries, the model registry and wherever it stores its files, the embedding option's model files, release downloads — and try each needed fetch once. Gather every refused host (the proxy names them at the end of a command's output) and ask once: propose one change to this session's environment, "Limited" network access with those hosts added to "Allowed domains", so the owner accepts it on a card; print the same list. *Fails the preflight:* the daemon cannot start, or no container can run. *Accept:* `HOST.md` committed; the last line is one of the three in the opening.

**F1 · The finish check.** `scripts/finish_check.sh` and `make finish-check`. It decides each row F0–F10 from artifacts — files, logs, reports, git, a live probe — never from what `STATE.md` says: for example each step's row in `verify-integration.tsv` against the commit it ran on (a row is stale once code outside `docs/` and `eval/reports/` has changed since), the model server's answer to a one-token generation, the pack's validated instances. It prints one line per row (`ok`, `open` or `owner`, with the reason), re-probes every owner row so a block that no longer holds reopens — a host the owner has since allowed, for one — and ends with exactly one of `FINISH-CHECK: COMPLETE`, `FINISH-CHECK: OWNER <n>`, `FINISH-CHECK: OPEN <n>`; exit 0 only for COMPLETE. With it: `scripts/finish_job.sh` and `make finish-up` (§5; for now it starts the daemon), the `STATE.md` table, the new files of §6, `docs/loop/logs/` and `deploy/.secrets/` git-ignored. *Accept:* tests drive `finish_check.sh` over fixture directories to each of the three endings and `finish_job.sh` through start, a second start refused, status, wait, a stale heartbeat; the checker subagent has read the scripts; `make finish-check` prints `OPEN` here.

**F2 · Tools.** Pinned and checksum-verified from each project's own releases: `syft`, `percli` 0.55.1 (the pinned Perses). `uv sync --frozen --group agent --group dev --extra orchestration`. *Accept:* each prints its version; `make ci-local` passes.

**F3 · Images, the model server and the model.** Three things.

- *Builds behind a proxy.* Every image the tree builds can take an optional proxy and an optional extra certificate bundle as documented build inputs (default: none), and a container that must fetch at run time — the model pull — can be given the same for that one command. With them, every image builds in this VM. Agents keep no egress.
- *The GPU the product never passes.* One documented setting chooses where the model server runs — suggested `MODEL_SERVER`: `container` (today's behaviour, and the default), `container-nvidia` (an override file beside the existing `deploy/compose.*.yaml` gives the `ollama` service the GPU), `host` (the model server runs on the machine itself, as on a Mac; a forwarder takes the name `ollama` on `swarm-internal` and passes that one port and nothing else). `make ollama`, the three model targets and `scripts/lite_smoke.sh` work in every mode and without a terminal. Tests render the compose configuration for each mode. This VM runs `container`; the other two cannot be run here and `OWNER_STOP.md` says so.
- *The model, measured.* Bring the spine up as `make verify-integration` expects it; pull the default Ornith model and the embedding model; one generation through the swarm's own settings; then measure: tokens per second for a prompt and for output, written to `HOST.md` with an estimate for every later step that calls the model.

*Accept:* the model server lists both models; `embed('hello')` returns a 384-vector through the spine; the generation carries the reasoning block and the maker's sampling values were accepted; from an agent container the model answers at `http://ollama:11434` and a public address does not; with every new input unset, the rendered compose configuration and the images' contents are what they were; `make finish-up` restores all of it from an empty daemon; LEDGER rows.

**F4 · Forgejo, provisioned by one script.** `scripts/forgejo_provision.sh` and `make forgejo-provision`, idempotent, called by `make finish-up`: the local Forgejo installed without the web installer; an admin; the organisation `swarm`; `sandbox-repo`, seeded with a small Python project whose tests pass; the bot account with write access; its token in OpenBao at `secret/data/swarm/forgejo`; then `scripts/forgejo_setup.sh`. Tokens travel on stdin or in a header file. *Accept:* run twice, the second run changes nothing; the two probes of `OWNER_STOP.md` step 1 give 200 and `"push": true`; a push by the bot to `main` is refused and to `feature/x` accepted.

**F5 · `make verify-integration`, step by step.** Order: the steps that call no model first; then the steps that call it, shortest estimate first. After each step, its row goes into `docs/loop/verify-integration.tsv` and is pushed. For every FAIL: read the step's log, find the cause, write the failing test where one can exist, fix, have the fix refuted, commit, rerun that step, then the rules of §4. Collect the fixes of a pass before rerunning steps that call the model, so each of those runs as few times as possible. *Accept:* every step has a row that is not stale; each is PASS, or SKIP for the real escalation run, or an owner row under the speed rule of §4 with its estimate; the files the target produces (`docs/footprint-baseline.md`, `eval/reports/smoke/`, `eval/last_report.md`) are committed.

**F6 · The first target is this repository.** Its checks profile is already in the tree. `make target-image TARGET=.`; set `AGENT_IMAGE` to the printed tag in `deploy/.env`. *Accept:* inside that image, with no network, this repository's fast, types and full stages pass on the unchanged tree.

**F7 · A task pack from this repository's history.** `make mine-pack TARGET=. PACK=team-swarm MAX=100`, as a job; it calls no model. *Accept:* the validated count and the reasons in `rejected.jsonl` are in the journal; the pack is committed and pushed; if fewer than 30 instances validate, `HANDOFF.md` says so.

**F8 · The baseline — prepared here, run on a GPU.** `make baseline PACK=team-swarm`, three runs per task. From F3's measurement and the pack's size, write the estimate for this VM. Do not start it here unless it fits §4's limit, and do not shrink the pack or the runs. *Accept:* an owner row with the exact command, the estimate here, and what a GPU machine needs before running it (the `MODEL_SERVER` mode, `make finish-up`).

**F9 · The eleven comparisons — prepared here, run on a GPU.** `make compare-all PACK=team-swarm DRY_RUN=1` runs here: commit its plan and its estimates. The real runs wait for the baseline. *Accept:* the dry-run plan committed; an owner row with the exact commands for all eleven, in order, including `EVAL_REVIEW_MODEL` and `EVAL_MAKER_MODEL`, and the rule that each `ADOPT` becomes one commit that changes that default.

**F10 · Close.** On the final tree: `make ci-local`, the `REQUIRE_POSTGRES=1` suite, and every stale row of `verify-integration.tsv` rerun; README and RUNBOOK say how a machine is brought up (`MODEL_SERVER`, the build inputs, `make forgejo-provision`, `make finish-up`, `make finish-check`); `STATE.md` closed; LEDGER and DECISIONS current. Create the tags of `OWNER_STOP.md` step 6 plus `finish-close` and push them if the remote accepts. Rewrite `OWNER_STOP.md` to what is left, in this order: merge pull request #3, then #4, each with a merge commit; the measurement (F8, F9) on a machine with a GPU, with its commands; what was built but could not be run here (the two GPU modes of the model server, any step left under the speed rule); the Forgejo Actions runner's allow-list and branch protection; the same four commands for any further repository. Update pull request #4's description if `gh` can, otherwise leave the text in `docs/loop/PR_BODY.md`. Send one notification if a notification tool is available. *Accept:* `make finish-check` ends with `OWNER <n>`, and each of the `<n>` is in `OWNER_STOP.md`.
