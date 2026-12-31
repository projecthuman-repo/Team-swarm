# Changelog

The numbers in brackets (D-105) are the entries of
[docs/loop/DECISIONS.md](docs/loop/DECISIONS.md), which say why. Every changed file is in
[docs/loop/LEDGER.md](docs/loop/LEDGER.md). 4.1.1, 4.2.0 and 4.3.0 were steps on a branch:
after 4.1 the next release was 4.4.0. Entries like LA-9 are of
4.5.0's four lanes; the same two files end with where they stand.

## 4.5.0 — January 2027

Upgrading, limits and what is proven: [release notes](docs/RELEASE_NOTES-4.5.0.md).

**For users**

- Packs: `make pack FILE=…` turns a file of prompts into one pull request after the other, held to
  the tests each prompt names; `make pack-check`, `pack-status`, `pack-continue`, and a pack drafted
  from a plan with `make pack-write` ([guide](docs/PACKS.md)).
- Several repositories at the same time, each with its image, its checks and its tasks: `make repos`,
  `make remove-repo`, `REPO=` ([guide](docs/REPOSITORIES.md)).
- GitHub: a private repository is read with this machine's own login, `make sync` brings new commits
  in, `make publish` brings the merged work out as a pull request, `make github-issues` takes issues
  as tasks ([guide](docs/GITHUB.md)).
- Models that fit the computer: `make start` takes the strongest one a graphics card or a Mac holds;
  `make models`, `model-add`, `model-use`, `model-qualify`; one model for each role
  ([guide](docs/MODELS.md)).
- The model on another machine, by an SSH tunnel: `MODEL_SERVER=remote`. While it is away tasks wait.
- A machine in the cloud for a bigger model, within limits you set: `make cloud-model`
  ([guide](docs/CLOUD.md)).
- Hosted engines and routes, off by default: the Claude Code or Codex you installed in a lane of its
  own, a provider's model behind the gateway with a cap ([guide](docs/HOSTED_ENGINES.md)).
- A repository's stack: more languages and services beside the checks, a canon of what is built on,
  read by the model and checked by the gate ([guide](docs/STACKS.md)). `make report` sums up.
- `make conformance` holds a piece of your own to the rules ([guide](docs/EXTENDING.md)).

**Security**

- The local Forgejo refuses the bot every branch but `feature/*` and every tag, by git and by its API:
  `SWARM_BOT_BOUNDED=0` as before (LA-9).
- Each container reads its own secrets and no others; no agent and no engine holds the secret store's
  root token, which is random now and not a constant (LA-12).
- `make start` and the other commands take no address and no token of a service from your shell (LA-11).
- aider edits no file outside its clone, and the model is told: `AIDER_PATHS_INSIDE=0` (LA-10).
- The bot could merge into `main` of the local copy through Forgejo's API. It cannot any more.

**Changed**

- The local Forgejo is 15: `FORGEJO_SERIES=11` keeps the one of before.
- Codespaces: another SSH port where 2222 is taken, one context window for a task
  (`MODEL_ONE_WINDOW`), secrets closed under a default ACL.
- One call of the hosted fallback has a limit of money and of time, its patches apply, and a refused
  answer is in the log.
- `deploy/k8s/install.sh` brings a single node up from nothing.

**Repaired**

- A checkout made under `umask 077` starts; so does one whose git signs every commit or has hooks.
- `make doctor` measures containerd's disk where that is another one than Docker's.
- `make ingest` and `make escalation` serve the active repository, not always the sample.
- `make models-bf16` pulls a model that exists.
- A worker that stops leaves no traceback; an interrupted smoke of the fallback does not shift the next.
- Every script honours `RUNTIME=docker`; developer targets use `.venv`'s Python.

## 4.4.0 — December 2026

Upgrading, limits and what is proven: [release notes](docs/RELEASE_NOTES-4.4.0.md).

**For users**

- Seven commands: `make doctor`, `start`, `add-repo`, `task`, `status`, `results`, `stop`;
  `make help` shows them first. The machine needs a container runtime with compose, `git`,
  `make`, `bash` and `curl`; the rest runs in the product's images (D-105).
- Tasks of all four roles take turns at the model, waiting costs them no time, and every
  task ends with a result or a reason: `MODEL_TURNS`. `make start` measures the model and
  sets time limits that fit (D-106).
- Pull requests are checked and merged on this machine, by Forgejo's runner, a checker and
  a sandbox without network: `SWARM_LOCAL_CI=0` switches it off (D-107).
- A user guide, troubleshooting, release notes, this changelog. The README's older content
  moved to [docs/REFERENCE.md](docs/REFERENCE.md).

**Changed**

- Every image is fixed to a version and recorded with its digest in `deploy/images.lock`,
  the models in `deploy/models.lock`: `make images-check`, `images-verify`, `images-update`.
  Except Node versions other than 22 in a target image, and three Helm charts (Istio, NATS,
  OpenSearch).
- After a repair that changed nothing the next one says so, and aider skips a listing equal
  to its file: `REPAIR_NOOP_FALLBACK=0` restores (D-100).
- A test file from which pytest or unittest collects nothing makes the gate red:
  `TESTS_MUST_COLLECT=0` restores.
- The engine's own commits carry the bot's name: `SWARM_ENGINE_IDENTITY=0` restores.
- The model server asks `ollama.com` for nothing: `OLLAMA_NO_CLOUD=0` restores.
- A Strix scan gets a clean copy of the committed tree, never `deploy/.secrets/`:
  `STRIX_TARGET=./` restores.
- The licence gate leaves out a `node_modules` that `npm install` made and git does not
  track.
- A task's key names its repository, so issue 1 of a second repository is a new task
  (D-105). Migration `015_product.sql`.
- Forgejo's image comes from its own mirror, `data.forgejo.org`; the same digest.

**Added for operators**

- `make finish-up`: a machine from nothing, developer tools included; `make finish-check`
  and `make product-check` say from recorded results what is proven (D-085, D-104).
- `FETCH_PROXY`, `FETCH_CA`, `FETCH_NETWORK` for a machine behind a proxy (D-088).
- `MODEL_SERVER`: `container`, `container-nvidia` or `host` (D-089);
  `OLLAMA_CONTEXT_LENGTH` (D-096).
- `make forgejo-provision`: the local Forgejo with its accounts and rules (D-090).
- `uv_groups`, `uv_extras` and `apt` under `[toolchain]` of a checks profile (D-098).

**Fixed, found by the first real containers and tasks**

- The schema registry never started: Apicurio 3.3.1 with a database of its own (D-091).
- The agent container could not start; a stopped worker gives its task back at once; the
  relay reconnects to NATS without end; auto-merge was never armed (D-095).
- Codex had never run on this model server (D-096). The model gateway did not start without
  a key: one is generated (D-097).
- An evaluation in which no task reached the model counted as passed (D-102).

**Fixed, found by reading 4.4.0 before its release (D-111)**

- `make start` on a database of 4.1 adds every new column, builds the indexes again when
  the C library changed, and ends tasks whose message is gone.
- A check of a pull request that a stop cut off is taken up by the next start, and
  `make add-repo` does not switch while a pull request is being checked.
- `make add-repo` ended without a word on Docker Desktop; `make start` failed where the
  shell has a proxy for `http`; both stood in the way of a git server set up by hand.
- `make start` never fills a repository of yours with the sample when Forgejo's data is
  gone; `make results` follows a second copy of the same checkout.
- `make ingest-container` reads the active repository; `make chat` reads `CHAT_SOURCES`,
  `TELEGRAM_ALLOWED_CHATS` and the channel ids from `deploy/.env`.
- `make compare-all` goes on past a side that fails, and leaves out what would measure
  nothing; Codex and mini-swe-agent are compared on the pack's target image:
  `make eval-images`.

**Security (D-113)**

- The bot's token no longer stands in the address git is given, so it is in no command line
  and in no clone's `.git/config`. Three scripts that gave curl a token as an argument, and
  four instructions that told people to, do not any more. The machine's git has to be 2.31
  or later for the escalation lane, the morning script and an agent run outside a container
  (`make agent`).
- A failed poll of Telegram no longer writes the bot's token to the log.

## 4.3.0 — 2026-12-01, the code-quality round

- One list of agent settings, `deploy/agent-settings.toml`, generates the others (D-061).
- The swarm's guidance and the maker's sampling reach the engine (D-062).
- The engine's work is committed; an unchanged tree is red and never pushed (D-063).
- A green task becomes a pull request into `integration`, armed to merge (D-064).
- A repository declares its checks in `.swarm/checks.toml` (D-065).
- Existing tests and the gate's configuration are read-only to the agent (D-066).
- A bug fix's new test must fail before the fix; `SWARM_BLOCKED.md` ends an impossible task
  (D-067).
- Target images with a repository's toolchain and dependencies (D-068).
- Task packs mined from history (D-069), repeated and paired measurement (D-070), the
  reviewers' catch rate (D-071), `make baseline`, `compare`, `compare-all` (D-073).
- mini-swe-agent as a sealed engine; OpenHands is kept and not evaluable, its licences do
  not pass the gate (D-072).
- Off by default: several candidates for one task (D-074), lessons from outcomes (D-075).
- 51 findings of the closing review fixed (D-076 to D-084). The switches that restore each
  earlier behaviour are in the
  [options matrix](docs/REFERENCE.md#every-documented-option-is-executable).

## 4.2.0 "Elevation+" — November 2026

- Codex as engine and second reviewer, the Claude escalation lane, the Strix security scan,
  Antidoom; all of them opt-in (D-041, D-043, D-044, D-046).
- The Headroom proxy is built from the lock (D-035); the licence gate reads the publishers'
  metadata (D-036, D-042).
- A gate tool that is missing is red; `QUALITY_ALLOW_MISSING_TOOLS=1` only lets a worker
  start without it, its tasks stay red (D-037).
- Embeddings come from the model server by default; stored ones must be made again when
  upgrading (D-038).
- Ports bind to `127.0.0.1`; `SWARM_BIND_ADDR=0.0.0.0` restores; `HOSTPORTS=1` for runtimes
  that do not forward ports of internal networks (D-039).
- A dead worker's task is taken over (D-049); a worker that lost its claim writes nothing
  (D-057).
- Every failed task reaches triage once, with a label (D-050).
- `make graph` runs the same flow as `make agent` (D-051); its checkpoints install from the
  lock (D-055).
- The escalation lane's gate (D-052) and the Codex engine (D-053) run sealed;
  `CODEX_EGRESS=1` restores the latter's internet access.
- Optional process and memory limits for the agents (D-056).

## 4.1.1 "Lean & Precise" — November 2026

- `pyproject.toml` and `uv.lock` are the source of truth, `requirements*.txt` are generated
  (D-009 to D-014).
- Multi-stage images; Headroom left the agent image (D-006, D-017, D-018).
- `make up-lite`, `make clean`, `make disk-usage` (D-020).
- A gate in two stages (D-022); hybrid search of the lessons (D-023); embeddings without
  torch (D-024); a signature index for six languages (D-025).
- Published outbox rows are pruned (D-026).
- The licence gate with three zones (D-027, D-033, D-034).
- Jaeger, Prometheus and Perses beside OpenSearch and Langfuse (D-029).
- Ten golden tasks, two or more for each role (D-031).

## 4.1 "Elevation" — 2026-07-11

- Headroom compression; a gate that must be green before a push, with a repair loop; an
  independent verifier; a planner that splits tasks and checks the parts.
- Capacity tiers, routing through LiteLLM, retries with growing waits, replay of failed
  tasks, an SLA dashboard, a shadow evaluation before any default changes.
