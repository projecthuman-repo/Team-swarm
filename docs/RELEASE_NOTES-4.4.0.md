# Release notes 4.4.0

## What it does

You give the swarm a repository and describe a small change. A language model on your own
machine writes it. The repository's own checks judge it, in containers without internet.
What passes becomes a pull request in a git server on the same machine, is checked again
there on the result of the merge, and is merged into the branch `integration`. You fetch
that branch and take what you want. `main` is never touched.

Seven commands do all of it, and the machine needs only a container runtime with compose
(with Docker also buildx), `git`, `make`, `bash` and `curl`:

```bash
make doctor
make start
make add-repo SRC=<a checkout, or a public URL>
make task TITLE="…" BODY=<file>
make status
make results
make stop
```

The whole path, step by step: `docs/USER_GUIDE.md`. What is new since 4.3, item by item:
`CHANGELOG.md`.

## Proven and not proven

| What | State |
|---|---|
| Linux on x86-64, the model on the processor | proven here, but for the two steps in the next row. Each check with its result, commit and time is in `docs/loop/product-evidence.tsv` and, beside it, `finish-evidence.tsv` (the suites) and `verify-integration.tsv` |
| The security scan of the running stack (`make strix`) and ten tasks for each embedder | not run: about 24 and 11 hours on this processor |
| `MODEL_SERVER=container-nvidia`, an NVIDIA GPU | not proven: the configuration was rendered and compared, never started |
| `MODEL_SERVER=host`, the Ollama of the machine itself | run against an Ollama on a processor, never on a Mac's GPU: not proven there |
| macOS | not run. The command scripts' tests also ran under bash 3.2, the version a Mac has, and GNU Make 3.81 parsed the Makefile |
| Windows under WSL 2 | not run |
| Podman | not run |
| The hosted fallback | off by default. Run for real once it had two repairs that 4.4.0 does not have, on a second Linux machine on 2026-12-30: a task that had failed here was repaired by Claude, passed the sealed gate and became a pull request, for about 0.02 US dollars. As 4.4.0 ships it, it fails on nearly every answer: see below |
| The measurement on 84 real tasks and the eleven comparisons (F8, F9) | not run: about 210 hours on this processor for the first part alone |
| Kubernetes (`deploy/k8s/`) | not run here |
| The model gateway (`make litellm`) at its fixed version v1.115.1 | not run; an earlier image was |

## The model's first numbers

Ten small tasks, one run each, Ornith 9B at 4 bits on 4 processors, about 40 tokens read and 3
written a second, every setting at its default. Once before 4.4 and twice with 4.4.0's code, on
two machines of the same kind.

| Result | 2026-12-22, before | 2026-12-30, 4.4.0 | 2026-12-30, 4.4.0, second machine |
|---|---|---|---|
| passed the checks at the first try | 2 | 4 | 4 |
| passed after a repair | 1 | 1 | 3 |
| cut off by the limit of 30 minutes for one run of the model | 3 | 3 | 1 |
| red after two repairs | 3 | 1 | 2 |
| declined by the swarm as too vague | 1 | 1 | 0 |
| hours in all | 4.9 | 4.1 | 4.4 |

The two runs of 4.4.0 have the same code and still differ in five of the ten tasks. So the
table says how it went on those days, not how good the model is, nor that 4.4.0 is better than
what came before. `make start` sets a longer limit than 30 minutes on a machine like this; these runs
did not use it. The numbers behind the table: `eval/reports/smoke/side-by-side.md`.

## Upgrading from 4.1 or 4.3

`main` was at 4.1 before this release; 4.2 and 4.3 were never released. The steps are the
same from each. From 4.1 the upgrade was not run. What else changes from there: published
ports bind to `127.0.0.1` (`SWARM_BIND_ADDR` names another address), and stored lessons are
found by their text only until `python scripts/seed_knowledge.py --reembed` (developer
tools). The changelog has the rest.

1. Let the tasks under way end.
2. Take the new version **in the directory you have**. Two directories cannot run side by
   side: they would use the same containers and data, and `make start` refuses that.
3. ```bash
   make doctor
   make start
   ```

What happens then:

- **The database** gets the columns that are new: from 4.3 migration 015, from 4.1 006 to 015.
  `make start` adds them and keeps the rows; if you bring the parts up yourself, run
  `make migrate`.
- **Services are created again**, because their images are now fixed by digest. Their data
  stays: tasks, repositories, models.
- **The secret store forgets its content** whenever its container is created again or
  restarted. `make start` puts the git server's token back. Other keys you stored (chat
  bots, a hosted model) you must enter again; the runbook, section 7, has the command.
- **A task of the old version that can no longer end**, because a stop lost its message, is
  closed as red by a `make start` that finds the queue empty.
- **A git server you set up by hand** stays: `make start` works in the account or
  organisation it finds, and gives `swarm-bot` a new password and token.
- **`deploy/.env`** keeps your lines. `make start` adds its own, marked `# make start`.
- **An `AGENT_IMAGE` you built yourself** carries the old agent code. After `make start`,
  which builds the new base, build it again under the same tag with
  `make target-image TARGET=<checkout>`, then run `make start` once more: the containers
  take it. By itself `make start` renews only the images `add-repo` made.
- **The model gateway** (`make litellm`) needs a key now. One is generated in
  `deploy/.secrets/`; `LITELLM_MASTER_KEY` names your own.

`make start` is for the local git server. Agents you run on the host with `make agent` take
`FORGEJO_URL` as before.

## Switches that restore the earlier behaviour

In `deploy/.env`, then `make start`:

| New in 4.4 | Restore with |
|---|---|
| pull requests are checked and merged on this machine | `SWARM_LOCAL_CI=0`: they wait for the status `gates` of a runner you provide |
| tasks take turns at the model (`make start` writes `MODEL_TURNS=1`) | `MODEL_TURNS=0` |
| the repair after one that changed nothing goes another way | `REPAIR_NOOP_FALLBACK=0` |
| a test file without a test makes the gate red | `TESTS_MUST_COLLECT=0` |
| what the engine commits itself carries the bot's name | `SWARM_ENGINE_IDENTITY=0` |
| the model server asks `ollama.com` for nothing | `OLLAMA_NO_CLOUD=0` |
| a security scan gets a clean copy of the committed tree | `make strix STRIX_TARGET=./` |

Without a switch, because the old value could not run or is what the change removes: images
are fixed instead of floating (except Node versions other than 22 in a target image, and
three Helm charts: Istio, NATS, OpenSearch), the schema registry has its own database, the gateway has a
key.

## Known in 4.4.0, fixed in 4.5.0

Found when 4.4.0 was already being recorded, most of them on a second machine. What helps until
then stands with each.

**Starting**

- **On a GitHub codespace `make start` refuses.** The codespace itself uses port 2222, and in
  4.4.0 the port cannot be chosen. Nothing helps but 4.5.0.
- **Your git's settings can stop the first `make start`.** If you sign every commit
  (`commit.gpgsign`) or have hooks of your own for all repositories (`core.hooksPath`), it ends
  where it makes the sample repository. Switch the setting off for that one start
  (`git config --global commit.gpgsign false`; `git config --global --unset core.hooksPath`,
  after noting its value), and on again afterwards.
- **A checkout only you can read does not start.** That is what `git clone` makes when the
  shell's `umask` is 077. Run `umask 022`, then clone again.
- **`make start` takes addresses from your shell.** If `DATABASE_URL` is set there for a
  project of your own and `psql` is installed, the swarm's tables are written into **that
  database**. `NATS_URL`, `OPENBAO_ADDR`, `APICURIO_URL` and `FORGEJO_URL` are taken the same
  way. Before `make start`:
  `unset DATABASE_URL NATS_URL OPENBAO_ADDR APICURIO_URL FORGEJO_URL`.

**The hosted fallback** (off unless you turn it on)

- **It fails on nearly every answer.** The hosted model miscounts the lines of its patch, and
  the patch is refused; the answer is paid for all the same.
- **A blank key does not stop it.** It then uses the Claude login of the machine, if there is
  one, without a word. Leave the fallback off in 4.4.0.

**Secrets**

- **In a folder that hands its own permissions down** (a default ACL, as on a codespace), the
  passwords and tokens in `deploy/.secrets/` can be read by other users of the machine.
  `chmod -R go= deploy/.secrets deploy/.env` closes them.
- **The git server does not hold the swarm's bot to its own branches.** The swarm's program
  pushes only `feature/…`. The server itself refuses the bot at `main`, at `integration` and
  at the files that define the checks, and nowhere else: whoever has the bot's token can
  make, change and delete other branches in the local copies, and make tags. Your own
  checkout and GitHub are not reached by it.
- **Every agent's container can read the whole secret store.** On one machine, the setup
  `make start` makes, each agent holds the store's master key. The model's program and the
  code it writes run in that container, so they could read whatever is stored there: the
  bot's token, and the keys of chat bots or of a hosted model if you stored any. They have no
  way to the internet, but could write what they read into a change. Store no key there whose
  loss would harm you.
- **The model sometimes names a file outside its copy of the repository.** That edit is lost.
  With agents run outside containers (`make agent`) an empty file may be left beside the
  swarm's own files.

## Known limits

- **The model is small.** It does small, clear tasks; many others end red. Red work is not
  merged, but green means that the checks passed, not that the change is good. Read it.
- **Code under test can fake its own result** inside its own process, for example by ending
  it with success before the tests ran. The agents' gate and the check of the pull request
  both have this limit.
- **An agent can keep the checker busy** or fill its queue. That delays other pull
  requests; it merges nothing.
- One repository is active at a time, and on a processor one task is at the model at a time.
- The copy of a repository does not follow your checkout. New commits of yours reach the
  swarm when you add the repository again under another `NAME=`.
- `make add-repo` builds images for Python 3.12 and Node. Submodules arrive as empty folders,
  files of git-lfs as pointers.
- The roles `review` and `triage` get the same work as the others: a task that changes no
  file ends red.
- The local git server is Forgejo 11.0.16, the version that was proven. Its series is no
  longer supported by its makers since July 2026. It listens on this machine only.
