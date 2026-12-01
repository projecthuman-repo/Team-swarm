# OWNER_STOP — what only the owner can do

The code-quality round (Q0–Q16) stops here: v4.2.0 → v4.3.0, on
`feature/code-quality`, which contains PR #3 (`feature/lean-precise`).
Everything a dev session can prove is proven and recorded in
[STATE.md](STATE.md). The six steps below need your credentials, your
runtime host or your target repositories. They are one batch, **in this
order**; none asks for a decision. What you may want to look at afterwards
is in "For your information". The earlier rounds' notes are in this file's
history (`git show fb32d6a:docs/loop/OWNER_STOP.md`).

## 1. Confirm the Forgejo bot token — and that it may open and merge pull requests

The token at OpenBao `secret/data/swarm/forgejo` must be valid for the bot
account, which pushes `feature/*` only, and — new in this round — opens one
pull request per green task and arms it to merge into `integration` when
its checks pass:

```bash
TOKEN_HEADER() { curl -s -H "X-Vault-Token: $OPENBAO_TOKEN" \
  "$OPENBAO_ADDR/v1/secret/data/swarm/forgejo" | jq -r '"Authorization: token " + .data.data.token'; }
TOKEN_HEADER | curl -s -o /dev/null -w '%{http_code}\n' -H @- "$FORGEJO_URL/api/v1/user"
# expect 200 (the token travels on stdin, never on a command line)
TOKEN_HEADER | curl -s -H @- "$FORGEJO_URL/api/v1/repos/$FORGEJO_OWNER/$FORGEJO_REPO" | jq .permissions
# expect "push": true — Forgejo lets a user with write access open pull
# requests and use "merge when checks succeed" on a branch that requires checks
```

If the bot cannot merge into `integration`, the pull requests are opened
and not armed, and each says why in its body (`SWARM_AUTO_MERGE=0` turns
the arming off on purpose). Nothing in the pull request contains a secret.

## 2. Only if a v4.1 database exists: upgrade it

```bash
psql "$DATABASE_URL" -c '\d lessons' | grep embedding   # vector(384) unless you run bge-m3
```

If it shows `vector(1024)` and you do not run bge-m3 (`EMBEDDING_DIM=1024`),
switch back first:

```sql
DROP INDEX IF EXISTS lessons_embedding_idx;
ALTER TABLE lessons ALTER COLUMN embedding TYPE vector(384) USING NULL;
CREATE INDEX lessons_embedding_idx ON lessons USING hnsw (embedding vector_cosine_ops);
```

Then, in this order:

```bash
make migrate         # 002–014; 014_code_quality.sql is this round's one migration (the
                     # change's size, the pull request number, the types-stage timing,
                     # restored protected files, fail-to-pass, blocked); stops on the first error
make bootstrap       # idempotent; keeps stored secrets; brings the SWARM_TASKS consumers
                     # to the 90 s ack wait with no backoff, in place — before the workers
make models          # the Ornith model and the embedding model (all-minilm)
python scripts/seed_knowledge.py --reembed   # stored vectors only match with the current embedder
```

A database already at v4.2 (PR #3) needs only `make migrate` (014).

## 3. On the runtime host: `make verify-integration`

On the Podman / GPU / spine host, in a checkout of **`feature/code-quality`**:

```bash
# once — the two tools the dev session could not install or run:
#   syft    https://github.com/anchore/syft     (license gate: code directories, npm locks, repository)
#   percli  https://github.com/perses/perses    (dashboard lint; v0.55.1, the pinned Perses)
uv sync --frozen --group agent --group dev --extra orchestration   # as `make ci-local`
export LITE_SMOKE_FORGEJO_TOKEN=<the Forgejo bot token of step 1>
make verify-integration
```

It runs every deferred check, never stops at the first failure, prints a
PASS / FAIL / SKIP table and the network mode this host needs, and exits
non-zero if any step failed. **If any step prints FAIL, paste the table
(and the failing step's output) into the session that built this branch.**
It fixes the step on `feature/code-quality`; run `make verify-integration`
again on the updated branch before going on.

This round's steps (the earlier rounds' steps are unchanged and listed by
the target itself):

| step | proves | needs |
|---|---|---|
| Q4 lite smoke asserts the pull request | the smoke task's branch becomes one pull request into `integration`, armed | the lite spine, Forgejo 11, the token |
| Q8 target image for the TypeScript fixture | `make target-image` builds for `tests/fixtures/ts-target`; inside it, with `--network none`, a scripted task passes fast, types (`tsc --noEmit`) and full (`node --test`) | container runtime, registry.npmjs.org (build only) |
| Q12 engine image | `make engine-image ENGINE=mini` builds; inside it (`--network none`, read-only) the swarm's mini-swe-agent invocation completes a task against a scripted model; `ENGINE=openhands` refuses to build | container runtime, pypi.org (build only) |
| Q13 smoke-pack baseline | `make baseline PACK=smoke RUNS=1`: the environment record and the smoke pack under today's defaults | the spine and the models |

When every step is PASS or an expected SKIP, commit what it produced
(`docs/footprint-baseline.md`, `eval/reports/smoke/`, `git add -f
eval/last_report.md`), on the branch.

## 4. For each repository the swarm will write code for

```bash
make profile-init TARGET=<checkout>          # review the proposed .swarm/checks.toml
# commit .swarm/checks.toml to that repository's integration branch
make target-image TARGET=<checkout>          # prints the tag
# set, for the agents (deploy/.env; Kubernetes: the ConfigMap and install.sh):
#   FORGEJO_OWNER=<owner>  FORGEJO_REPO=<repo>  AGENT_IMAGE=<the printed tag>
```

Then require status checks on that repository's `integration` branch
(branch protection, "Enable status check", the profile's CI job names): the
swarm arms auto-merge only where checks are required. Rebuild the target
image whenever a lockfile changes.

## 5. Mine a pack, take the baseline, run the comparisons

Overnight runs on the runtime host, each resumable (rerun the same command):

```bash
make mine-pack TARGET=<checkout> PACK=<name> MAX=100   # aim for 50+ valid tasks (eval/packs/<name>)
make baseline PACK=<name>                              # 3 runs per task
make compare-all PACK=<name> DRY_RUN=1                 # the eleven comparisons and the estimate
EVAL_REVIEW_MODEL=<tag> make compare-all PACK=<name>   # make models REVIEW_MODEL=<tag> first
```

**Paste `eval/reports/DECISIONS.md` into this session.** It applies each
`ADOPT` as one commit changing that default, with the report row as the
evidence; `REJECT` and `NO DIFFERENCE DETECTED` change nothing
(`conventions/evaluation.md`).

## 6. Merge, tag, protect

1. Merge PR #3 (`feature/lean-precise` → `main`), then this pull request
   (`feature/code-quality` → `main`), **each with a merge commit** (not
   squash, not rebase): the history is one commit per task, and the tags
   point into it.
2. Recreate and push the tags — the session's git proxy refuses tag pushes:

   ```bash
   git fetch origin
   git tag lean-phase-0 af5dcd3;  git tag lean-phase-1 6ab3dfd;  git tag lean-phase-2 22bd2ef
   git tag lean-phase-3 056a89c;  git tag lean-review-round dd3a611
   git tag lean-closing-round a357273;  git tag lean-last-fixes 52516a6
   git tag quality-phase-a f6d6c09;  git tag quality-phase-b a3a25cc
   git tag quality-phase-c f0ade37;  git tag quality-phase-d d1f86a1
   git tag quality-fixes 047b6e7
   git tag quality-close origin/feature/code-quality   # the branch's head as merged
   git push origin --tags
   ```

3. **Egress allow-list for the Forgejo Actions runner** (jobs `gates`,
   `proto-compat`, `strix`, and the image builds): `ghcr.io`, `gcr.io`,
   `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org`,
   `download.pytorch.org`, `github.com`, `raw.githubusercontent.com`, and
   your registry mirror for `python:3.12-*` / `node:22-slim`.
4. **Branch protection** on `integration` and `main`: required checks
   `gates` and `proto-compat` (`security` stays advisory). GitHub shows no
   check runs on the pull requests: CI is Forgejo Actions only, by canon;
   the same gates ran in the session with `make ci-local`.

---

## For your information

Nothing here blocks the six steps.

### Decided here — and reversible

Every behaviour this round changed has a switch that restores the one
before; with all of them at the restoring value, the scripted-engine flow is
exactly `feature/lean-precise`'s (`tests/test_q16_equivalence.py` runs both
trees and compares the outcome, the prompts and the pushed branch).

| what | default now | restores the flow before |
|---|---|---|
| guidance files and the target's `AGENTS.md` given to every engine (Q2) | on | `SWARM_GUIDANCE_FILES=` (empty) |
| the model maker's sampling for Ornith (Q2) | on | `SWARM_MODEL_SETTINGS=0` |
| the engine's uncommitted work is committed (Q3) | on | `SWARM_COMMIT_WORK=0` |
| an unchanged tree is red, never pushed (Q3) | on | `ALLOW_EMPTY_CHANGE=1` |
| a green task opens one pull request (Q4) | on | `SWARM_OPEN_PR=0` |
| it is armed to merge into `integration` when checks are required (Q4) | on | `SWARM_AUTO_MERGE=0` |
| the base the clone starts from and the pull request targets (Q4) | `integration` | `FORGEJO_BASE_BRANCH` |
| the repository's checks profile (Q5) | only where `.swarm/checks.toml` exists | remove the file |
| existing tests and the gate's configuration are read-only (Q6) | on | `PROTECT_TESTS=0`; per task, the `swarm-tests-change` label |
| a bug fix's new test must fail on the base (Q7) | on | `REPRO_ENFORCE=0` |
| `SWARM_BLOCKED.md` ends a task for a human (Q7) | on | `BLOCKED_EXIT=0` |
| the agents run a target image (Q8) | off | `AGENT_IMAGE` unset |
| aider's architect mode (Q13, a comparison's dimension) | on, as before | `SWARM_ARCHITECT=0` turns it off |
| mini-swe-agent / OpenHands refuse to run outside the sealed image (Q12) | on | `ENGINE_ON_HOST=1` |
| candidates for swarm-hard tasks (Q14) | off (1) | — |
| lessons from outcomes (Q15) | off | — |
| the branch of a task is pushed with `--force`, replacing a redelivered task's own branch (Q4) | on | `SWARM_PUSH_FORCE=0` |
| a failed run's metrics and the round's columns are written (Q3) | on | `SWARM_ROUND_METRICS=0` |
| `.swarm/checks.toml` drives the gate where it exists (Q5) | on | `SWARM_CHECKS_PROFILE=0` |
| a target image's dependency rules: only a dependency change fails a task, the root venv first (Q8, Q16) | on | `SWARM_DEPS_Q16=0` |
| the node version of a profile is a range's first major (Q8, Q16) | on | `TARGET_NODE_Q16=0` |
| the miner's Q16 corrections (test modules only, the target's dependencies, `origin/integration`, a rerun replaces the pack) | on | `MINE_PACK_Q16=0` |
| pack runs' Q16 corrections (context pack and lessons applied, base-only remote, a timeout recorded) | on | `EVAL_Q16=0` |
| mini-swe-agent / OpenHands stop themselves before the sandbox's kill (Q12, Q16) | 120 s margin | `ENGINE_TIME_MARGIN_S=0` |
| `AGENTS.md` rule 7 names `SWARM_BLOCKED.md`, rule 8 protects tests (Q6, Q7) | new wording | with `BLOCKED_EXIT=0` / `PROTECT_TESTS=0` the engine is given a copy with R21's rule 7 / without rule 8 (D-077) |
| when the engine itself commits the swarm's `AGENTS.override.md`, the run's commits are squashed into one bot commit with the task's title (Codex's own messages are lost then) | with guidance on | `SWARM_GUIDANCE_FILES=` |

**The target image's licence.** A target image (`make target-image`)
carries the target repository's own dependencies under their own licences,
next to the agent image (Zone C) and the `node` binary (MIT; never npm). It
is built on your host for that repository's checks, is not distributed, and
is in no image map of the license gate; whoever builds one takes on that
repository's dependency licences, as by running its tests
(`conventions/licensing.md`, "Target images").

**Engines not evaluable.**

| engine | why | what stays |
|---|---|---|
| OpenHands — `openhands-sdk` and `openhands-tools` 1.65.0 | the Zone C license gate refuses its closure: `func-timeout` 4.3.5 (LGPL, required by openhands-tools; no override row can clear it), `lmnr-claude-code-proxy` 0.2.0 (`LicenseRef-Proprietary`, via lmnr, required by openhands-sdk), and no license metadata for openhands-sdk, openhands-tools, agent-client-protocol, lupa, uritemplate. (Its `openhands` CLI has no headless mode, so the adapter drives the SDK.) | the `engine-openhands` group and its adapter (`agent/engines/openhands_run.py`), which ran here against a scripted model server; no image, no compose service. To evaluate it you would decide the licence question (rows in `conventions/licensing.md`), then add an `openhands` case to `deploy/Containerfile.engine` |

### Found, and not changed

- `uv export` lists h2, hpack and hyperframe (MIT) in the generated pip
  add-on `requirements-orchestration.txt` since the engine groups were
  locked — an artefact of the conflict markers; `uv sync` of the same
  selection installs none of them, and no image or CI environment changed
  (D-072 (e)). The plain developer `uv sync` moves filelock 3.32.7 → 4.3.2.
- A pack side killed after a run wrote its outcome lesson but before the run
  was recorded reads that lesson when the rerun repeats the task (D-081).
- The guidance bound's warning still names the 32 KiB bound when the room
  left after the target's `AGENTS.md` is the real limit (a log line only).
- Four switches of the fix round carry the round's name (`SWARM_DEPS_Q16`,
  `TARGET_NODE_Q16`, `MINE_PACK_Q16`, `EVAL_Q16`); each is documented in
  `.env.example`.
- Carried from R13: the triage pass can open a second issue for one failure
  if the process dies between Forgejo creating the issue and the database
  commit (no idempotency key in Forgejo's API; a duplicate beats a lost
  failure).

### Not verified here — no way to check from the session

- **No container was built or run**: the target image, the engine image,
  their smokes, the smoke-pack baseline (step 3). `docker compose config`
  rendered every compose file and profile, including `engines`
  (`mini-engine` on `swarm-internal` only).
- **No real model was called.** Every flow ran with the scripted engine;
  mini-swe-agent 2.4.6 and the OpenHands SDK 1.65.0 ran their real code
  against a scripted chat-completions server. Whether Ornith follows the
  guidance, the sampling and each engine's tool format is what step 5
  measures.
- **Forgejo 11's pull-request API** ran against the fake server in
  `tests/swarm_fixtures.py`, checked against the pyforgejo 2.0.7 client
  generated from Forgejo's swagger; the lite smoke (step 3) checks it on the
  pinned Forgejo.
- **Ollama's `/api/show`** (the baseline's model record) was read from
  Ollama's API documentation; an unreachable or changed endpoint is
  recorded as an error in `environment.json`, never fatal.
- The maker's own GGUF tag for Ornith could not be confirmed from here;
  comparison 8 runs it only with `EVAL_MAKER_MODEL` set.
- syft has never run against this tree; the Python verdict of the license
  gate (every image's closure, the engine image's included) ran here.
