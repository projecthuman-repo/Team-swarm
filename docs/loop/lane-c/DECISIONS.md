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
of scripts) go on testing the path of the switch, unedited. Where a new repository would take the
first place, all tasks that wait for the four agents are counted, with the switch at `0` too:
their queues are the same whoever has the place.

**One owner.** The four agents, the bot's rights and the protected branches are of one account's
or organisation's repositories. So a further repository under another `FORGEJO_OWNER` than the
first one's is refused; who the first one's is, is noted with the place
(`deploy/.local/owner`), because a shell may name another at the next command.

The sample `swarm/sandbox-repo`, which `make start` makes, is displaced by the first
repository as in 4.4. Adding one that is there makes it the one the commands use.

## LC-4 — what 4.4 does that the post did not know

- `make ingest-container` reads the issues of `swarm/sandbox-repo` whatever repository is
  active: compose gives the ingest container no `FORGEJO_REPO`. Repaired in C1.
- A failed task's needs-human issue is opened in the active repository, whichever the
  task's is. Repaired in C1.
- 4.4 has a `make sync` already: `uv sync --frozen`, for who works on the swarm itself.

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
  a shell's `FORGEJO_REPO`. A further one that `deploy/.env` names already, to be the first after
  the next `make start`, goes with that line: it names again whose the agents are.
- The Kubernetes manifests (`deploy/k8s/`) serve one repository, as in 4.4.
- The optional engines (`mini-engine`, `codex-engine`) serve the first repository only; a
  further one runs the default engine.

## LC-8 — C1: who says which repository a command means

In this order: `REPO=` of the command line; the shell's `FORGEJO_REPO`; the one used last;
the first. `REPO=` and `FORGEJO_REPO=` both on one command line are refused. What runs on the
machine itself (`inject`, `ingest`, `escalation`, `dlq`, `dlq-replay`) gets the same answer
from `mk/lane-c.mk`, which hands `REPO=` over by name: GNU make before 4.4 does not pass the
command line's variables to `$(shell)`, and a Mac has 3.81. Only `dlq` and `dlq-replay` also
name the repository `deploy/.env` has where the shell names another in its place: a task of
it can be given back, but nobody reads its issues, because no worker would do them.

**Which one is the first** is whose the four agents are, and that is noted when they are
started (`deploy/.local/first-repo`). In 4.4 every command asked `FORGEJO_REPO` anew; with a
queue for each repository, another word in the shell at the next command would have moved
the tasks of one to the agents of another. The first place goes, by `make start` or `make
swarm`, to the shell's name, else to `deploy/.env`'s, else to the sample. The shell's does not
count where it is a further one, differs only by case, or was taken out by `make remove-repo`
(which leaves a note in `deploy/.local/removed/`). It is not given away while tasks wait for the
agents: the command says how many, and how to go on. To count them the database has to run, so
it is started alone where nothing does, and asked until it answers; no answer, or one that is no
number, is no zero. Where the place would go to one that was served beside others, its own waiting
tasks hold that up as well, by whichever way it is done. The name in `deploy/.env` is read as the
registry spells it.
**One owner holds for all that are served.** With further ones, `make start`, `make swarm` and
`make add-repo` refuse another `FORGEJO_OWNER` and print the command that works; with one alone it
changes hands as in 4.4, but not while tasks of the first owner's wait. `make swarm` for a further one is
refused, and so are `engines`, `codex-engine` and `chat` for any but the first. With
`SWARM_REPOS_AT_ONCE=0` there is no first place, and the shell's name always wins, as in 4.4.
