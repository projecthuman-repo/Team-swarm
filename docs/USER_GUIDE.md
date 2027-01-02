# User guide

From nothing to merged work, command by command. Everything runs on your own machine:
the model, the git server, the agents. Nothing of your code leaves it.

You need a container runtime with compose (Docker, or Podman), `git`, `make`, `bash`
and `curl`; about 38 GB of free disk the first time (19 GB with an Ollama of your own);
12 GB of memory for containers when the model runs on the processor, 8 GB when it runs
on a GPU or in an Ollama of your own. What has been run where is in the
[release notes](RELEASE_NOTES-4.5.0.md).

## The whole path

<!-- walkthrough -->
```bash
make doctor
make start
make add-repo SRC=../numbers
make task TITLE="Add evenness.py with a function is_even and its tests" BODY=../task.md
make status
make results
make stop
make start
make status
```
<!-- /walkthrough -->

`../numbers` stands for your repository and `../task.md` for a text file you write (see
"Writing a task the model can do"). A task takes 10 to 25 minutes or more: repeat `make
status` until it is `merged`, then `make results`. `scripts/walkthrough.sh` runs exactly
these lines with a sample repository and checks what they did.

## Command by command

### `make doctor`

Looks at the machine and changes nothing. One line per check: `ok`, `warn` or `missing`,
and under the last two the command that repairs it:

```
ok       compose 5.7.1
missing  disk: 12 GB free, about 38 needed
         -> free some: make disk-usage shows what containers take, make clean removes what nothing uses
```

At the end it says where the model can run, which model sizes fit, and the settings it
would choose. It ends with an error only when something needed is missing.

### `make start`

Runs `doctor`, then brings everything up: images, database, queue, secret store, the
local git server (Forgejo), the model, the runner that checks pull requests, the four
agents. The first time it downloads about 11 GB. It then measures how fast the model
is here and, on a slow machine, sets time limits that fit. It ends by showing `status`.

It is safe to repeat: a second run changes nothing. What it decides goes into
`deploy/.env` in lines that end in `# make start`; a value you wrote there stays and wins.

Forgejo is at <http://localhost:3000>, user `swarm-admin`, password in
`deploy/.secrets/swarm-admin.password`. What each step printed is in `deploy/.local/logs/`.

### `make add-repo SRC=<a checkout, or an address> [NAME=]`

Copies the repository into the local Forgejo, for the swarm to work on.
Your checkout is only read. It takes the last commit of what you have checked out;
uncommitted changes stay with you, and it says so. An address may be that of a private
repository: this machine's own `git` or `gh` login reads it, and no password is asked for
or stored ([GitHub](GITHUB.md)).

Two files appear on the copy's branch `integration`, not in your checkout:

- **`.swarm/checks.toml`** — what must pass before work is accepted: linters, type
  checks, tests. If your repository has one, yours is used; if not, one is proposed from
  `pyproject.toml` or `package.json` and printed. Read it. The format is in
  [conventions/checks-profile.md](../conventions/checks-profile.md). With no test and no
  linter to be found, `add-repo` stops and asks you to write it.
- **`.forgejo/workflows/swarm-gates.yaml`** — the check of a pull request, made from the
  first file. A repository that has a `gates` job of its own keeps that one, and
  `add-repo` says which runner it needs.

It then builds an image with your repository's toolchain and dependencies (from
`uv.lock`, `requirements.txt` or the Node lock files; Python 3.12 and Node are supported),
runs your checks once and says plainly **GREEN** or **RED**, and where. From red every
task will be red: repair it first, commit, and add the repository again under another
`NAME=`.

Each repository you add is served beside those that are there, with an image and a check of
its own; the first one takes the sample's place. `make repos` lists them, `REPO=` in the other
commands names one ([several repositories](REPOSITORIES.md)). A copy stays as it was made until
`make sync` brings your new commits in.

### `make task TITLE="…" [BODY=<file>] [ROLE=backend] [LABELS="…"]`

Opens an issue in the local Forgejo and hands it to the swarm. It prints the task's id,
the issue's address and how to watch. You can also write issues in Forgejo yourself: the
labels `swarm-ready` and `role:backend` make one a task at the next `make task` or
`make ingest-container`.

`ROLE` is `backend` or `frontend`. `review` and `triage` exist, but their agents get the
same work as the others: a task that changes no file ends red.

In `LABELS`, `bug` asks that a new test fails before the change and passes after it, and
`swarm-tests-change` allows existing tests to be changed. A title that begins with `Bug:`
does what the first label does. Any other label must exist in Forgejo already.

### `make status [TASK=<id>]`

One screen: what runs, the model and its speed, the active repository, the tasks, the
open pull requests with the state of their check, and what waits for you. With `TASK=`
(the first characters of the id will do) one task with the last words of its checks.

| a task is | meaning |
|---|---|
| queued | waits for an agent |
| waits for the model | an agent has it; another task is at the model. Waiting costs none of its time |
| at work | being written or checked |
| to be retried | an attempt was given back (a time limit, a stop); it goes on by itself |
| in review | its pull request is open: being checked, red, or waiting for you; see `pull requests open` |
| merged | in `integration` |
| closed | its pull request was closed in Forgejo without a merge |
| done | finished on another repository than the active one, or without a pull request |
| escalated | handed to the hosted fallback, which is off by default |
| red | ended without a pull request; the reason is on the next line |
| declined | the model said why it cannot do it as written |

### `make results`

Lists what was merged into `integration` and brings that branch into your checkout as
`swarm-integration`: the one thing the swarm ever writes there. No other branch is made or
moved, nothing is checked out, nothing is pushed. If you have committed to
`swarm-integration` or have it checked out, it stops and says so. After `add-repo` under a
new `NAME=` the branch follows the new copy.

```bash
git diff HEAD...swarm-integration     # look
git merge swarm-integration           # take
```

The two files of `add-repo` are on that branch too. For a repository given as a URL it
prints the two git commands instead.

The swarm never touches `main`, in Forgejo either: bringing work there is your decision.

### `make stop`

Stops everything and keeps the data: tasks, repositories, models. A task at work starts
again after `make start`, and so does a check that was cut off.

## Writing a task the model can do

The default is a small model (9 billion parameters). What it does well is small and
clear; what it is not told, it makes up. From the runs recorded so far:

- **Name the files and the function**, with the signature: "Add `evenness.py` with
  `is_even(n: int) -> bool`".
- **Say what the tests must check**, with values: "test it for 0, 1, 2 and -3".
- **End with "Change nothing else."**
- **One thing at a time.** Two small tasks end better than one middling one.
- A title alone ("improve the page", "smoke test") sends it wandering until its time is up.
- Text above 8,000 characters is shortened before the model sees it.

On a processor a small task takes 10 to 25 minutes; tasks take turns, so three take
three times as long.

## What happens to a task

1. An agent takes it, in a container without internet, on a fresh copy of `integration`.
2. The model writes. Its work is committed as the bot.
3. The gate: your checks, plus the swarm's own rules — existing tests may not be changed,
   those that passed must still pass, new tests must test something. Red is given back to
   the model with the output, twice at most. Red work is never pushed.
4. Green becomes a pull request into `integration`.
5. Forgejo's runner has it checked again, on the result of the merge, in another
   container without network or secrets. The check is the one on `integration`: a pull
   request cannot bring its own.
6. Green, the checker approves it and has Forgejo merge it.

A change to `.swarm/`, `.forgejo/`, `.github/` or `.gitea/` is never merged by itself: it
changes what defines the checks. Forgejo refuses it from the agents. Open that pull request
yourself and merge it in Forgejo as `swarm-admin`.

`SWARM_LOCAL_CI=0` in `deploy/.env` switches the local check off (`make start` afterwards):
pull requests then wait for the status `gates` from a runner you provide.

## When a task is red

`make status TASK=<id>` shows the reason and the last output of the checks.

| the reason begins with | what to do |
|---|---|
| `red after 2 repair cycle(s)` | the model did not get it right. Read the output, write the task more precisely, give it again |
| `no change produced` | the task asked for nothing it could find; name files and behaviour |
| `blocked:` | the model's own explanation; answer it in a new task |
| `reason=snowball … wall clock exceeded`, `gave up after 5 deliveries` | too slow or too big: make it smaller. The words after `the last:` say what stopped it |
| `dependency change needs a rebuilt target image` | an agent cannot install packages. Change the lock file yourself, and add the repository again under another `NAME=` |
| `pr-not-opened` | Forgejo did not answer: `make start`, then give it again, or `make dlq-replay TASK=<the whole id>` (developer tools) |

A red pull request stays open in Forgejo with the output of its check as a review.

## Where the model runs

`make doctor` finds it by test; `MODEL_SERVER` in `deploy/.env` decides it for good.

| `MODEL_SERVER` | the model runs | for |
|---|---|---|
| `container` | on the processor, in a container | any machine; slow |
| `container-nvidia` | on an NVIDIA GPU, in a container | Linux, or Windows with WSL 2, with the NVIDIA Container Toolkit |
| `remote` | on another machine that you reach by SSH ([how](MODELS.md#a-model-on-another-machine)) | a graphics card that is not in this machine |
| `host` | in the Ollama installed on the machine | a Mac, whose GPU no container can use; start Ollama before `make start` |

After changing it, `make start` measures again and writes new time limits where they are needed.

**Which model runs** depends on the graphics memory: `make start` takes the strongest one that
fits, `make models` lists them all against your machine, and `make model-use NAME=` takes another.
[Models that fit your computer](MODELS.md) has the rest.

By default the model server asks nobody for anything; `OLLAMA_NO_CLOUD=0` allows Ollama
its own requests to `ollama.com`.

## Behind a proxy

Give the proxy to `make start` once; it is remembered in `deploy/.env`:

```bash
make start FETCH_PROXY=http://proxy.example:3128
```

`make doctor` takes it the same way.

`FETCH_CA=/absolute/path.pem` names a certificate bundle, for a proxy that opens TLS;
`FETCH_NETWORK=host` is for one that listens on this machine only. They serve the
building of images and the pulling of models. The container runtime pulls images itself
and has its own proxy setting. No service and no agent is given the proxy.

Asked for from outside: Docker Hub, `ghcr.io`, `gcr.io`, `data.forgejo.org` (images),
`deb.debian.org`, `pypi.org` and `files.pythonhosted.org`, `registry.npmjs.org` (packages),
`registry.ollama.ai` (models). A firewall must also allow where some of these send on to, which
`make doctor` does not test: `pkg-containers.githubusercontent.com` (ghcr.io),
`production.cloudfront.docker.com` (Docker Hub), and hosts under `r2.cloudflarestorage.com`
(models).

## A hosted model as a last resort

Off. For tasks with `[swarm-hard]` in the title that stay red, a separate worker on the host can
ask a hosted model for a repair. It needs a key of yours in the secret store and
`ROUTE_API_FALLBACK=1`; your code then leaves the machine. One call may cost
`ESCALATION_MAX_USD=1` US dollar at most and take `ESCALATION_CALL_TIMEOUT_S=900` seconds. No agent's
container can read the key. See "Claude escalation" in the [runbook](RUNBOOK.md); for the Claude
Code or Codex you installed, and for a provider's model with a cap, see
[hosted engines](HOSTED_ENGINES.md).

## Beyond one task

- [Packs](PACKS.md): a file of prompts, one pull request after the other.
- [GitHub](GITHUB.md): new commits in, merged work out as a pull request, issues as tasks.
- [Models](MODELS.md) and [a machine in the cloud](CLOUD.md) for a bigger one.
- [Stacks](STACKS.md): what your repository is checked with, beside and against.
- [Extending](EXTENDING.md): a piece of your own.

## Removing everything

```bash
./scripts/services.sh down                                           # databases the checks used
make stop
docker compose -f deploy/compose.yaml --profile '*' down --volumes   # tasks, repositories, models
docker volume ls -q | grep '^deploy_' | xargs docker volume rm         # of further repositories, if any
docker network rm swarm-host                                         # if there is one
docker image prune --all                                             # every unused image
docker builder prune --all                                           # the build cache, of other projects too
```

Then delete this directory. In your own checkouts only the branch `swarm-integration` is
left: `git branch -D swarm-integration`.

More: [troubleshooting](TROUBLESHOOTING.md) · [what is proven](RELEASE_NOTES-4.5.0.md) ·
[for operators](RUNBOOK.md).
