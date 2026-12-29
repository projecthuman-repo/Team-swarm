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
| `…-sandbox` | the checks' sandbox, on the same image | the same |
| `…-checker`, `…-runner` | judge, merge, one job at a time | `agent/ci_checker.py` and the registration (one repository's scope) stay what the product round proved; a checker that serves several would have to be told which by a caller it does not trust |

One worker instead of four: on the processor one task runs at a time anyway, and four idle
workers a repository cost memory. `SWARM_REPO_WORKERS` asks for more.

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
| `make sync` | yes, where `uv` is there | yes, where a swarm of this checkout runs and works on a repository that has a source |
| `make sync REPO=x` | no | of `x` |
| `make sync GROUPS=…` or `EXTRAS=…` | yes | no |

On a machine without a started swarm, which is where 4.4's documents use it, the plain
command is 4.4's to the letter.
