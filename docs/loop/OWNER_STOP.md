# OWNER_STOP — what only the owner can do

The Lean & Precise loop, its review round (R1–R11), its closing round
(R12–R17) and its last fixes (R18–R22) stop here: v4.1 → v4.2.0. Everything
a dev session can prove is proven and recorded in [STATE.md](STATE.md). The
six steps below need your credentials or your runtime host. They are one
batch, **in this order — nothing is merged before it has run once**; none
asks for a decision. What you may want to look at afterwards is in "For
your information".

## 1. Confirm the Forgejo bot token

The token at OpenBao `secret/data/swarm/forgejo` must be valid for the bot
account (pushes `feature/*` only):

```bash
curl -s -H "X-Vault-Token: $OPENBAO_TOKEN" "$OPENBAO_ADDR/v1/secret/data/swarm/forgejo" \
  | jq -r '"Authorization: token " + .data.data.token' \
  | curl -s -o /dev/null -w '%{http_code}\n' -H @- "$FORGEJO_URL/api/v1/user"
# expect 200 (the token travels on stdin, never on a command line)
```

`make bootstrap` keeps a stored token; a fresh dev-mode OpenBao starts
empty and gets a placeholder (`REPLACE_WITH_FORGEJO_BOT_TOKEN`). Nothing in
the PR contains a secret.

## 2. Only if a v4.1 database exists: upgrade it

```bash
# 2a. check the embedding column — the old `make migrate` also applied the
#     optional bge-m3 switch, which resized it to 1024 and cleared it
psql "$DATABASE_URL" -c '\d lessons' | grep embedding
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
make migrate                                  # 002–013; never the optional bge-m3 switch; stops on the first error
make bootstrap                                # idempotent; keeps stored secrets; adds the `escalation` consumer;
                                              # brings every existing SWARM_TASKS consumer to the 90 s ack wait
                                              # with no backoff, in place (R12) — do this before starting the workers
make models                                   # the Ornith model and the embedding model (all-minilm)
python scripts/seed_knowledge.py --reembed    # stored vectors only match once they carry the current embedder
```

`--reembed` refuses to run when the embedder is unreachable and never
clears a vector. `make sla` then shows one embedder for all lessons.

Tasks ingested before migration 013 carry no stored payload: `make
dlq-replay TASK=<id>` refuses them (re-inject from the source);
`make dlq-replay SEQ=<n>` still works while the message is in `SWARM_TASKS`.

## 3. Run the integration checks on the runtime host — before the merge

On the Podman / GPU / spine host, in a checkout of `feature/lean-precise`
(the PR's branch, not yet merged):

```bash
# once — the two tools the dev session could not install or run:
#   syft    https://github.com/anchore/syft     (license gate: code directories, both npm locks, repository)
#   percli  https://github.com/perses/perses    (dashboard lint; v0.55.1, the pinned Perses)
uv sync --frozen --group agent --group dev --extra orchestration   # as `make ci-local` (R14)
export LITE_SMOKE_FORGEJO_TOKEN=<the Forgejo bot token of step 1>
make verify-integration
```

It runs every deferred check, never stops at the first failure, prints a
PASS / FAIL / SKIP table and the network mode this host needs, and exits
non-zero if any step failed.

**If any step prints FAIL:** paste the PASS / FAIL / SKIP table (and the
failing step's output) into the session that built this PR. It fixes the
step on `feature/lean-precise`; run `make verify-integration` again on the
updated branch, and only then go on to step 4.

When every step is PASS or an expected SKIP, commit what it produced, on
the branch:

```bash
git add docs/footprint-baseline.md      # paste the `make footprint` output as a new dated section
git add -f eval/last_report.md          # git-ignored since v4.1, hence -f
git add pyproject.toml uv.lock requirements*.txt   # only if the torch-cpu-lock step passed
git commit -m "lean(integration): record verify-integration results"
git push origin feature/lean-precise
```

The steps, in order:

| step | proves | needs |
|---|---|---|
| footprint | wheel table, image sizes, `system df`, SLA latency lines | container runtime |
| images within size targets | agent ≤ 850 MB, ingest ≤ 450 MB, relay ≤ 160 MB, headroom ≤ 760 MB | container runtime |
| Headroom proxy image starts | the built image answers `/health` with 200 | container runtime |
| `make torch-cpu-lock` | the torch extras resolve to CPU-only wheels (removes the NVIDIA wheels from the lock) | download.pytorch.org |
| license gate zone C, zone B | Python from pypi.org metadata (already green in the session; a `+cpu` torch from the step above is judged by its public version) plus syft over the code directories, `relay/package-lock.json`, `deploy/codex/package-lock.json` and the repository | syft, pypi.org |
| lite spine | host reaches 5432 / 4222 / 6379 / 8200; no outbound connection from the postgres container; one task reaches `done`. Runs the default network mode first and `HOSTPORTS=1` only if the ports are unreachable | Ollama models, Forgejo with a `swarm/sandbox-repo` the bot can push `feature/*` to, the token |
| real-Postgres tests | hybrid retrieval, embedder isolation, codex index, retention, SLA queries, the escalation hand-off and lane, migrations 011–013, the claim / heartbeat / takeover / lost claim, triage, replay, the `make graph` flow and its Postgres checkpoints — on the spine's pgvector image | spine up |
| queue scenarios (R12, R13, R20) | on a **throwaway** `nats:2.12` the script starts on 127.0.0.1:14222 (never the spine's NATS — the test recreates the `SWARM_*` streams): a task running three ack waits is delivered once; a killed holder's task is taken over within two ack waits; a transient failure is retried; five go to `SWARM_DLQ`; a holder stopped past the stale limit leaves no outcome once resumed; a terminated task raises `MSG_TERMINATED`, is not in `SWARM_DLQ`, and is triaged. Already green in the session on nats-server 2.12.15 | container runtime, the spine's Postgres |
| fastembed option | `embed('hello')` is a 384-vector in process | huggingface.co or a seeded cache |
| api embedder | `embed('hello')` is a 384-vector from the spine's Ollama | `all-minilm` pulled (the lite smoke does it) |
| embedder shadow-eval | ten-task golden pack per embedder; the api default and fastembed are at least as green as the v4.1 baseline; writes `eval/last_report.md` | all of the above + torch for the baseline run |
| observability smoke | every SLA gauge scraped, a task span in Jaeger, the Perses dashboard loaded | spine + swarm profile |
| `percli lint` | the Perses dashboard validates | percli |
| Codex lane image | `deploy/Containerfile.codex` builds from the two locks; the build runs `codex --version` and fails if a bundled bubblewrap or voice runtime is left in the image | container runtime, registry.npmjs.org |
| Codex egress audit | Codex completes a task on the internal network with no callout, with the swarm's model and the offline profile | the image above, the spine's Ollama (≥ 0.13.4) with the Ornith model |
| R13 triage on the spine | a task whose verify command is `false` ends `failed` with a reason, its `MSG_TERMINATED` advisory is published, and `make dlq` opens a `needs-human` issue for it on Forgejo 11 | the spine, the swarm profile (a backend worker), Forgejo, the token |
| Strix quick scan | Strix runs from the locked `security` group; a completed scan passes whatever it finds, and findings become lessons | Docker, `ghcr.io/usestrix/strix-sandbox:1.3.0`, the model gateway (`make litellm`) |
| sealed escalation gate (R15) | `escalation_lane.sh --sealed-check`: a patch whose test opens a socket and looks for a host process is red in the gate container; builds `swarm-agent:dev` when absent | container runtime, Forgejo, the token; the lane run as a non-root user |
| real escalation run | a staged hand-off goes through the lane: SDK call, patch, the gate **in its container**, `feature/*` branch, `PR_OPENED escalated=1` | **SKIP** unless `ROUTE_API_FALLBACK=1` and a Claude key is at OpenBao `secret/swarm/claude` (`api_key`); then the spine with the relay, Forgejo and a container runtime |

If the summary prints `host network mode: HOSTPORTS=1`, start the stack on
that host with `make up HOSTPORTS=1` / `make up-lite HOSTPORTS=1` from then on.

## 4. Merge the pull request

PR #3, `feature/lean-precise` → `main`, with a **merge commit** (GitHub:
"Create a merge commit" — not squash, not rebase). The history is one
commit per task (`lean(<task-id>): …`), each with its files and evidence,
and the tags of step 5 point into it.

## 5. Recreate and push the tags

The session's git proxy refuses tag pushes, so the tags exist only in the
session container. After the merge:

```bash
git fetch origin
git tag lean-phase-0 af5dcd3
git tag lean-phase-1 6ab3dfd
git tag lean-phase-2 22bd2ef
git tag lean-phase-3 056a89c
git tag lean-review-round dd3a611
git tag lean-closing-round a357273
git tag lean-last-fixes 52516a6
git push origin lean-phase-0 lean-phase-1 lean-phase-2 lean-phase-3 lean-review-round lean-closing-round lean-last-fixes
```

## 6. Forgejo runner allow-list and branch protection

- **Egress allow-list for the Forgejo Actions runner** (jobs `gates`,
  `proto-compat`, `strix`, and the image builds): `ghcr.io` (astral-sh/uv,
  the Strix sandbox image), `gcr.io` (distroless), `registry.npmjs.org`,
  `pypi.org` (packages and the license gate's metadata lookups),
  `files.pythonhosted.org`, `download.pytorch.org`, `github.com`
  (pre-commit hook repositories, the syft release), `raw.githubusercontent.com`
  (the syft installer the `gates` job fetches), and your registry mirror
  for `python:3.12-*` / `node:22-slim`.
- **Branch protection** on `integration` and `main`: required checks
  `gates` and `proto-compat`. The `security` workflow (Strix) is advisory
  and is not a required check; it prints its findings in the job log.
- GitHub shows no check runs on PR #3: CI is Forgejo Actions only, by
  canon. The same gates ran in the session with `make ci-local`.

---

## For your information

Nothing here blocks the six steps. These are decisions the loop took that
you can reverse, things it found and did not change, and things it could
not verify.

**The three v4.2 capabilities are wired, and off** (`conventions/escalation.md`)

| to turn on | what it needs |
|---|---|
| Escalation — `ROUTE_API_FALLBACK=1` for the agents, and `ROUTE_API_FALLBACK=1 make escalation` on a host | a Claude key at OpenBao `secret/swarm/claude` (`api_key`); issues labelled `swarm-hard`; `make migrate` and `make bootstrap` (step 2); a container runtime on the lane's host and a non-root lane user — the lane is host-run (the SDK is in no image), but its gate runs sealed in a container from the agent image (R15), and without a runtime the lane refuses to start |
| Rubric — `RUBRIC_ENABLED=1` | nothing else; one more model call per task |
| Codex as fourth reviewer — `CODEX_REVIEW=1` | a `codex` binary where the worker runs (the Codex lane image has it; the agent image does not, and reports that as a non-blocking ERROR) |

**Decided in the loop — reverse if you disagree**

| what | where | to reverse |
|---|---|---|
| The escalation lane's gate runs **sealed in a container** (no network, read-only, no capabilities, the clone its only mount); `ESCALATION_GATE=host` keeps the gate on the lane's host (each check in its own process group, a warning at start) | D-052, D-054 (a) | `ESCALATION_GATE=host` |
| `codex-engine` runs sealed (`swarm-internal` only); `CODEX_EGRESS=1 make codex-engine` is the controlled-egress lane for an audit that fails | D-053 | `CODEX_EGRESS=1` |
| The JetStream retry ladder (1 s … 10 m) is applied by the workers' nak delays; the consumers have a 90 s ack wait and no backoff; a running task beats every 20 s | D-049 | `TASK_ACK_WAIT_S`, `TASK_HEARTBEAT_S`, `TASK_CLAIM_STALE_S`, `TASK_RETRY_LADDER_S` |
| The compose agents have no pids or memory limit unless `AGENT_PIDS_LIMIT` / `AGENT_MEM_LIMIT` is set (`make up` then adds the override file); the sealed gate keeps 512 pids / 2g. A memory limit counts the agent's `/tmp` tmpfs pages, which may reach 4g | D-056 | set `AGENT_PIDS_LIMIT=512 AGENT_MEM_LIMIT=6g` (or any values) for `make up` |
| A worker whose claim was taken over cancels its step, kills the step's processes, and writes no outcome, event, ack, nak or term; it traces `claim-lost` | D-057 | — |
| Every `failed` task gets one `needs-human` issue from `make dlq` / the morning routine, whatever failed it | D-050 | — |
| With `RUBRIC_ENABLED=1` or `CODEX_REVIEW=1` a pre-push review step exists. A `swarm-hard` task then also gets the three verifier lenses, and a BLOCK or a lens ERROR stops the push. v4.2 had no point in the flow that consumed the verifier's verdict | D-044 (a) | — (off by default) |
| Issue labels are stored on the task row (`tasks.labels`); `swarm-hard` is the label or `[swarm-hard]` in the title | D-044 (b) | — |
| `AGENT_ENGINE=codex` runs Codex with its own sandbox off (`--sandbox danger-full-access`): that sandbox needs user namespaces the hardened containers do not give, and its default cannot edit files. The container is the boundary, as for aider | D-046 (b) | set `CODEX_EXEC_FLAGS` |
| Codex review runs `codex exec --output-schema` with the diff in the prompt, not `codex exec review`: the latter has no machine-readable result, so nothing in it can say PASS | D-046 (f) | — |
| The Codex lane image drops two LGPL components the upstream package bundles (bubblewrap, a voice runtime) | D-046 (h) | remove the `rm` line and the check in `deploy/Containerfile.codex`, and add an acknowledgement to `conventions/licensing.md` |
| The Strix lane is the upstream CLI (`make strix`); the compose service and the Kubernetes Job are gone. A completed scan is exit 0 whatever it finds; `STRIX_FAIL_ON` makes it blocking | D-043, D-045 (c) | — |
| The license gate accepts lock entries from PyPI and from PyTorch's CPU index only; anything else (git, URL, path, another registry) is exit 2 | D-045 (a), (b) | add the index to `ALTERNATE_INDEXES` in `.forgejo/scripts/license_gate.py` |
| `MIT-0` and `Zlib` joined the license allowlist, beyond the `MIT-CMU` and `CNRI-Python` you named. The headroom image's closure needs them (cffi 2.1.1, numpy 2.5.4) | D-036 | remove the two ids from `ALLOWED`; the gate then blocks the headroom image |
| Tier B gets `deploy/k8s/embeddings.yaml`, a small CPU Ollama serving `all-minilm`. Its one-time model pull needs `deploy/k8s/embeddings-model-pull.yaml` applied and deleted around it (the commands are in the manifest's header) | D-038, D-045 (h) | point `EMBEDDING_API_BASE` in the k8s agent manifests at another OpenAI-compatible embeddings server |
| Diff-size gate is reported, not enforced, for PRs into `main` (enforced on `integration`) | D-013 | `DIFF_SIZE_ENFORCE=1` in the workflow |

**Engines not evaluable (code-quality round Q12)**

| engine | why | what stays |
|---|---|---|
| OpenHands — `openhands-sdk` and `openhands-tools` 1.65.0 | the Zone C license gate refuses its closure: `func-timeout` 4.3.5 (LGPL, required by openhands-tools; no override row can clear it), `lmnr-claude-code-proxy` 0.2.0 (`LicenseRef-Proprietary`, via lmnr, required by openhands-sdk), and no license metadata for openhands-sdk, openhands-tools, agent-client-protocol, lupa, uritemplate | the `engine-openhands` group and its adapter (`agent/engines/openhands_run.py`, which ran here against a scripted model server); no image, no compose service. To evaluate it you would decide the licence question (rows in `conventions/licensing.md`), then add an `openhands` case to `deploy/Containerfile.engine` |

**Found, not changed**

- The triage pass can open a second issue for one failure if the process
  dies between Forgejo creating the issue and the database commit;
  Forgejo's API has no idempotency key, and a duplicate was preferred to a
  lost failure (D-050 (c)).

**Not verified — no way to check from the session**

- Nothing that needs a container runtime ran: image builds, both network
  modes, the smokes, **the sealed escalation gate** (R15 — its tests use a
  fake runtime that runs the real entry point; the real flags were read in
  Docker's and Podman's docs, not exercised, Podman's `--userns keep-id`
  included). `docker compose config` validated every file combination,
  `codex-engine` with and without the egress override included.
- The queue changes (R12, R13) ran against a real nats-server 2.12.15 built
  from source, with natscli 0.5.2 — not the `nats:2.12` image and not the
  bootstrap's `natsio/nats-box:0.20.2` fallback (natscli 0.5.1, whose
  `consumer edit --config` was read in its source).
- Forgejo 11's label API was read from a client generated from Forgejo's
  swagger (Codeberg and forgejo.org are refused by the session's network);
  the R13 smoke checks it on the pinned Forgejo.
- **Codex was never executed.** Flags, defaults, event shapes, config keys
  and exit codes were read from `openai/codex` at tag `rust-v0.167.0` and
  re-checked by a second reader. Open: whether Ollama lists the model
  exactly as `maxwell1500/ornith-9b:Q4_K_M`, whether it honours the review
  output schema (if not, the review is an ERROR, never a PASS), and
  whether anything else in Codex calls out — `make codex-audit` decides.
- The Codex platform package's contents were not listed (a binary
  download was declined). That it bundles bubblewrap and a voice runtime
  is from upstream's packaging scripts; the image build checks by file name.
- **The Claude Agent SDK was never called.** Option and message names were
  read from `claude-agent-sdk` 0.2.180. Its wheel bundles the Claude Code
  CLI, which is under Anthropic's Commercial Terms; it is in no image.
- Strix never scanned anything here. Its flags, exit codes and the sandbox
  image tag are from the installed strix-agent 1.7.0; the image itself was
  not pulled.
- `deploy/antidoom/compose.yaml` and the temporary Tier B egress policy
  were corrected by reading, not by running.
- The `HOSTPORTS=1` network options are not a firewall (D-039): the lite
  smoke proves the two properties that matter on the host it runs on.
- syft has never run against this tree. The Python verdict no longer
  depends on it; the two npm locks and the code directories do.
