# Decisions of lane C

Numbered LC-1 on; lane A folds them into `docs/loop/DECISIONS.md`.

## LC-1 — C0: what the check asks

As the product round's: rows from artifacts, a recorded result counts only on the code it
ran on. Two differences. The evidence table is called `product-evidence.tsv` because
`scripts/finish_record.sh` gives a table of that name the strict idea of code (everything
but `docs/` and `eval/reports/`), and no shared file had to change for it. A proof on the
running swarm also outlives a change of the test modules `tests/test_*.py`, which no proof
uses (`tests/fake_engine.py` and the fixtures count: proofs mount them); it has a committed
log besides, which names the commit and ends in `PROOF: PASS`.

The first line of `HANDOFF.md` must be the check's last line, so row C7 compares it with
the line the other rows lead to. The owner's items are written out in `HANDOFF.md` itself.

## LC-2 — C1: where a repository's tasks run

**The first repository keeps the place of 4.4** — `FORGEJO_REPO` and `AGENT_IMAGE` in
`deploy/.env`, the four agents, the queues `swarm.tasks.<role>`, the services of the
profile `gates`. With one repository nothing else exists, so nothing else can behave
differently.

**Each further one gets containers of its own**, generated into
`deploy/.local/compose.repos.yaml` (git-ignored) and prefixed `repo-<key>-`:

| service | what | why its own |
|---|---|---|
| `…-agent` | one worker for the four roles, on the repository's target image | a task runs where its toolchain and its dependency caches are; an agent has no container socket to start another image with, and gets none |
| `…-gate-sandbox` | the checks' sandbox, on the same image | the same |
| `…-gate-checker`, `…-actions-runner` | judge, merge, one job at a time | `agent/ci_checker.py` and the registration (one repository's scope) stay what the product round proved; a checker that serves several would have to be told which by a caller it does not trust |

One worker instead of four: on the processor one task runs at a time anyway, and four idle
workers a repository cost memory. `SWARM_REPO_WORKERS` asks for more. It has one durable
consumer per tier, over its four roles: with one per role it would never come to a triage
task while backend tasks keep arriving.

**One that fails keeps nobody waiting.** A further repository whose image does not build, or
whose local check does not start, has no containers at all until the next `make start`: not
a worker on yesterday's agent code, and not pull requests that nobody judges. `make status`
and `make repos` say which and why.

**A known limit: one bot.** Every agent uses the one account `swarm-bot`, and OpenBao opens
for each of them with the development token of `deploy/compose.yaml`. In 4.4 that reached
every repository of this Forgejo too, but only one had a checker that merges. With several,
code of repository B that runs in B's agent could open a pull request in A, and A's checker
would merge it into A's `integration` once A's checks are green; never a change to what
defines the checks, and never into `main`: 4.4's rule for that branch refuses pushes and
says nothing of who may merge there, so the server now has a hook that refuses the bot both
(`deploy/forgejo/pre-receive-swarm-human.sh`). A bot account per repository would not close
the rest while the token of OpenBao is one for all. So: repositories whose code may not know of each
other do not belong on one swarm; `SWARM_REPOS_AT_ONCE=0` gives 4.4's reach back.

**The message says where it belongs.** `Task.repo` (16, `owner/name`) and `Task.queue`
(17, the key; empty for the first repository). The subject is
`swarm.tasks.repo.<key>.<role>[.<tier>]`, inside the stream that is there and disjoint from
every consumer that is there. A worker that meets a task of another repository ends it with
that reason: it never runs it on its own image.

Rejected: one dispatcher that starts containers (needs the container socket); routing in the
relay (the outbox's subject decides, nothing else); a table of repositories in Postgres (a
second truth beside the containers and `deploy/.local`, needed before Postgres is up).

## LC-3 — C1: the switch, and what adding means

`SWARM_REPOS_AT_ONCE=1` is the default; `0` is 4.4: one active repository, adding switches,
refused while tasks are under way. A tree without `scripts/repos_lib.sh` behaves the same
way, which is how the tests of 4.4 (`tests/test_p1_commands.py`, their tree is a fixed list
of scripts) go on testing the path of the switch, unedited.

The sample `swarm/sandbox-repo`, which `make start` makes, is displaced by the first
repository as in 4.4. Adding one that is there makes it the one the commands use.

## LC-4 — what 4.4 does that the post did not know

- `make ingest-container` reads the issues of `swarm/sandbox-repo` whatever repository is
  active: compose gives the ingest container no `FORGEJO_REPO`. Repaired in C1.
- A failed task's needs-human issue is opened in the active repository, whichever the
  task's is. Repaired in C1.
- 4.4 has a `make sync` already: `uv sync --frozen`, for who works on the swarm itself.

## LC-5 — C2: one `make sync`, both meanings

The post asks for `make sync [REPO=]`; the target exists (LC-4), and no command of 4.4 may
go. So `make sync` does what each asker means and nothing is taken away:

| said | the Python environment (4.4) | the source's new commits |
|---|---|---|
| `make sync` | yes; not where a swarm runs and no `.venv` is there | yes, where a swarm of this checkout runs and works on a repository that has a source |
| `make sync REPO=x` | no | of `x` |
| `make sync GROUPS=…` or `EXTRAS=…` | yes | no |

On a machine without a started swarm the plain command is 4.4's to the letter. The one
exception in the table is for somebody who uses the swarm and does not develop it: whoever
asks for new commits is not handed 1.2 GB of Python packages. It says so in a line, with
the switch that asks for them: `make sync GROUPS="agent dev"`.

## LC-6 — C1: how a job finds the checker of its repository

The workflow of a repository names `http://${GATE_CHECKER:-gate-checker}:8300`; the runner of
a further repository sets `GATE_CHECKER` for its jobs in its own configuration (`runner.envs`).
So one workflow text serves every repository, and nothing in it is anybody's to change: the
checker's own answer is what counts, and it reads one repository only. A workflow of 4.4 that
is already on `main` of the first repository goes on working as it stands; it is renewed only
where a repository becomes a further one.

## LC-7 — C1: what is not there, and what is refused

- `make add-repo` and `make remove-repo` ask first whether the images here know of several
  repositories. A 4.4 swarm that was updated and not started again would give the new
  repository's worker the first one's queue.
- `make remove-repo` of the first repository puts the sample in its place, so it refuses
  where a repository of the user's has the sample's name, and where the first place is only
  a shell's `FORGEJO_REPO`.
- The Kubernetes manifests (`deploy/k8s/`) serve one repository, as in 4.4.
- The optional engines (`mini-engine`, `codex-engine`) serve the first repository only; a
  further one runs the default engine.

## LC-8 — C1: who says which repository a command means

In this order: `REPO=` of the command line; the shell's `FORGEJO_REPO`; the one used last;
the first. The shell's name counts as the first repository's even where `deploy/.env` says
another, because in 4.4 somebody could run everything with it set; not where it is one of
the further ones, and not where `make remove-repo` took it out (it leaves a note in
`deploy/.local/removed/`; one that 4.4 only switched away from has none). `make start` gives
the first place to the first repository whichever of them the shell names. With
`SWARM_REPOS_AT_ONCE=0` the shell's name always wins, as in 4.4. What runs on the machine
itself (`inject`, `ingest`, `escalation`, `dlq`, `dlq-replay`) gets the same answer from
`mk/lane-c.mk`, which hands `REPO=` over by name: GNU make before 4.4 does not pass the
command line's variables to `$(shell)`, and a Mac has 3.81. Only `dlq` and `dlq-replay`
also name the repository `deploy/.env` has where the shell names another in its place: a
task of it can be given back, but nobody reads its issues, because no worker would do them.
