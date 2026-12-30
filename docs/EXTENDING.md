# Extending the swarm

How to add a piece without lowering the bar. Every kind below is **data plus one small
adapter**: a table or a file that says what is there, and one short program where the
swarm meets the new thing. Then it is registered, and `make conformance` holds it to what
its kind has to keep.

## The rules for all of them

- **Off as shipped.** A piece does nothing until somebody turns it on: a compose profile, a
  setting, a token. With it off, every command does what it did before.
- **A default changes only on evidence.** Which engine, model, route, stage of review or number
  of candidates the swarm uses by itself is decided by [`conventions/evaluation.md`](../conventions/evaluation.md):
  a paired comparison (`make compare`) whose verdict is `ADOPT`, one commit each. Adding a piece
  makes it available, never the default.
- **Sealed where it must be.** What runs commands that a model wrote runs on `swarm-internal`
  and nothing else. What needs a way out runs beside the agents, not in one, and holds no agent.
- **Secrets are leased** from OpenBao (`secret/data/swarm/<name>`, `agent/openbao.py`) or are the
  login that a tool on this machine has already. None is in an image, a compose file, a log or
  on a command line.
- **It refuses loudly.** Without what it needs, a piece ends with an error and one sentence that
  says what is missing. It does not go on with less.
- **One publisher.** Work enters the stream through a row in `outbox`, in the same transaction as
  the task's. Nothing else publishes.
- **Its licence** is judged by the zone it is in ([`conventions/licensing.md`](../conventions/licensing.md)).

### Registering it

One table in your file of `conventions/extensions.d/`, one file for each group that adds pieces:

```toml
[[extension]]
kind = "task-source"                    # what it is one more of
name = "gitlab"                         # no other piece of that kind is called so
entry = "ingest/gitlab_issues.py"       # where it lives: <file>, or <file>#<a part of it>
check = "tests/test_gitlab_issues.py"   # its own check
```

`check` is a file of tests, `<file>::<test>`, either with words for pytest behind it
(`… -k 'refused or token'`), or a command of this repository: `make <target>`, or a script.

    make conformance                               every registered piece
    make conformance KIND=task-source NAME=gitlab  this one

For each piece it runs what its kind requires, then its own check. It ends with an error when one
of them is red, when a check ran nothing, or when a secret is in the output of one. It also compares
the defaults that decide what the model writes with the shipped ones. It needs the development
environment (`make sync GROUPS="agent dev"`) and, for a source of tasks, a Postgres at `DATABASE_URL`.

Three kinds have requirements of their own there, in `tests/test_lane_c_contracts.py`: a source
of tasks, a place results go, a service. A piece of any other kind is run by its own check. To
require something of every piece of a further kind, write its tests beside those and name them in
`CONTRACTS` (`scripts/conformance.py`).

## An engine

`kind = "engine"` · example: `mini-swe-agent`, `agent/engines/__init__.py`

What turns a task's message into changed files.

- **Try one first without any code:** `AGENT_ENGINE_CMD="tool --flag {message}"`. It gets the
  message and the task's clone as its working directory, and no guidance.
- **The data:** its pinned package in a dependency group of its own in `pyproject.toml`
  (`engine-<name>`, in conflict with the others), and its branch in `deploy/Containerfile.engine`.
- **The adapter**, in `agent/engines/`: `command` (the invocation), `setup` (the guidance, the step
  and time limits from the task's budget, the model under the agent's own endpoint), `tokens` (how
  many it used, read from what it leaves behind).
- **It has to keep:** an engine that runs the model's commands is in `SEALED` and refuses to start
  outside its image (`check_host`). It gets no secret on its command line, asks no address outside,
  and stops by itself before `TASK_TIMEOUT_S`.
- **Its check:** the invocation against a scripted model on loopback, as
  `make verify-integration` does it for this one (`scripts/engine_image_smoke.sh`).

## A model

`kind = "model"` · example: `ornith-9b`, `deploy/models.lock`

- **The data:** the tag that Ollama pulls and its digest, a line in `deploy/models.lock`
  (`make images-update` writes it from what is there). `AIDER_MODEL=ollama/<tag>` in
  `deploy/.env` uses it, `VERIFIER_MODEL` for the reviewers alone.
- **The adapter:** the sampling that its maker recommends, in `model_settings` (`agent/sandbox.py`),
  and its size in `TIER_VRAM_MB` (`agent/capacity.py`) when a machine should offer it by itself.
- **It has to keep:** the model server asks nobody while it answers; the pulled digest is the
  recorded one (`make images-verify`).
- **To make it the default:** `make baseline`, then
  `make compare PACK=<name> B="AIDER_MODEL=ollama/<tag>"`.

## A model route

`kind = "model-route"` · example: `swarm-local`, `deploy/litellm/config.yaml`

A name that agents ask the gateway for (`make litellm`), and where it leads.

- **The data:** an entry of `model_list` in `deploy/litellm/config.yaml`: `model_name`, the model,
  its address and its key, both read from the gateway's environment.
- **The adapter:** `deploy/litellm/entrypoint.sh`, which writes the fallbacks at the start.
- **It has to keep:** the local routes stand first, and a route that leads outside is no fallback
  unless `ROUTE_API_FALLBACK=1` says so. With that off, a local failure goes back to the queue.
  Agents never hold the outside key: they have the gateway's own.

## A cloud provider

`kind = "cloud-provider"` · example: `claude`, `agent/escalation_claude.py`

A company whose server runs the model. Self-hosted inference stays the default (INV-027).

- **The data:** the name of its secret in OpenBao (`ESCALATION_SECRET_NAME`) and of its model
  (`ESCALATION_MODEL`).
- **The adapter:** one coroutine, `escalate(spec, failing_diff, check_output) -> patch`, called by
  `agent/escalation_worker.py`. It returns text; it applies nothing.
- **It has to keep:** it runs on the lane outside the agents (`make escalation`), only with
  `ROUTE_API_FALLBACK=1`. The key is leased for the call and goes to the provider's own process,
  not into this one's environment. Whatever goes wrong becomes `EscalationUnavailable`, and the
  task stays on the local path. What comes back passes the same gate as an agent's work.

## A toolchain tool

`kind = "toolchain-tool"` · example: `node`, `scripts/target_image.py`

What a repository's checks need beside Python: it goes into that repository's image.

- **A Debian package needs no code:** `[toolchain] apt = ["jq"]` in the repository's
  `.swarm/checks.toml` ([`conventions/checks-profile.md`](../conventions/checks-profile.md)).
- **The data:** the key it has in `[toolchain]`, and the image or archive it comes from, with
  its digest, in `deploy/images.lock`.
- **The adapter:** the key in `SUPPORTED` and its build argument in `scripts/target_image.py`, and a
  stage of `deploy/Containerfile.target` that copies the tool alone.
- **It has to keep:** a key or version it does not know ends the build with a sentence. The
  repository's dependencies are fetched when the image is built, from its lockfile; the agent
  fetches nothing. A repository without the key gets the image it had.

## A service

`kind = "swarm-service"` · example: `github-issues`, `deploy/compose.github.yaml`

A container beside the swarm's own.

- **The data:** a compose file of its own, `deploy/compose.<name>.yaml`, with one service in a
  profile; its image with the digest that is in `deploy/images.lock`, or built here.
- **The adapter:** what adds the file to the compose commands while the service is on, and only
  then (`COMPOSE += -f …` in a file of `mk/`).
- **It has to keep**, and `make conformance` reads it from the file:
  - it has a profile, and changes no service of `deploy/compose.yaml`;
  - one that holds an agent (`AGENT_ROLE`, an agent's image) is on `swarm-internal` alone; none is on
    this machine's own network or holds the container runtime's socket;
  - `cap_drop: [ALL]`, `no-new-privileges`, no `privileged`; its ports are on `127.0.0.1`
    (`${SWARM_BIND_ADDR:-127.0.0.1}`);
  - no key, token or password in its environment, not from the shell either: it leases them;
  - its image is built here with `pull_policy: never`, or named with a locked digest.

## A source of tasks

`kind = "task-source"` · example: `github`, `ingest/github_issues.py`

- **The data:** three settings that begin with the piece's name in capitals:
  `<NAME>_API_URL`, the server; `<NAME>_HOMES`, pairs of `<owner/name in the swarm>=<name there>`;
  and any of its own. Its token is at `secret/data/swarm/<name>`.
- **The adapter:** a module in `ingest/`. It turns what it finds into the shape that
  `ingest.forgejo_issue_sync.ingest` takes: `number`, `title`, `body`, `labels` and an `ext_id` that no
  other source has (`<name>:<home>#<number>`). `ingest` does the rest: the role's label, `tier:`,
  `swarm-hard`, the task and its outbox row in one transaction, once for each `ext_id`.
  `python -m ingest.<file> once` makes one pass and ends. It writes the result back where the
  work came from, and notes it in `task_reports`.
- **It has to keep**, and `make conformance` tries it against a server and an OpenBao of its own:
  - it refuses an agent's container (`AGENT_ROLE` is set) before it asks anybody;
  - without its token it asks nobody and says which secret is missing;
  - OpenBao without an answer, or a home that refuses, is an error;
  - its token is in no address and no line that it prints, not even when the server repeats it;
  - it does not talk to NATS;
  - nothing of it is on in `.env.example` or started by itself in `deploy/compose.yaml`.

## A place results go

`kind = "result-place"` · example: `publish`, `scripts/publish.sh`

- **The data:** where a repository comes from, which `make add-repo` noted; `home_of` and `web_of`
  (`scripts/source_lib.sh`) read it.
- **The adapter:** a script, `REPO=<name> ./scripts/<name>.sh`, which takes `integration` from the
  swarm's copy (`clone_copy`) and brings it there with this machine's own login (`own_git`).
- **It has to keep**, and `make conformance` tries it against a git server behind a login:
  - it adds a branch that begins with `swarm/` and moves, forces or deletes no other;
  - a branch with somebody else's commits, or one that has become the default, is left alone
    and that is an error;
  - it merges nothing: a human does;
  - without a login, or without a started swarm, it is an error;
  - the login is on no command line and in no line that it prints.

## A check stage

`kind = "check-stage"` · example: `types`, `agent/checks_profile.py`

What a change passes before it is pushed, and again as a pull request.

- **Another command needs no code:** it is a `[[fast]]`, `[[types]]` or `[[full]]` table in the
  repository's `.swarm/checks.toml`.
- **The data:** a table of that file with a name of its own; `agent/checks_profile.py` reads it, and
  refuses what it does not know.
- **The adapter:** a function that gets the repository, the environment and the changed files and
  returns green or red with its output, called from one line in the gate of `agent/sandbox.py`. The
  sealed gate and the check of a pull request use the same one.
- **It has to keep:** it is read from the base commit, so no change can relax what judges it. A tool
  that is missing is red, never skipped. Red never pushes. A repository that says nothing about it is
  judged as before.
