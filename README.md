# Team-swarm — Overnight Agent Swarm v4.4.0 "Elevation+" on "Lean & Precise"

You describe a small change in a few sentences. A language model on your own machine
writes it, your repository's own checks judge it, and what passes is merged into the
branch `integration` of a copy of your repository. You read that branch and take what
you want. Your code stays on the machine; your checkout gets one new branch and
nothing else; `main` is yours alone.

## What the machine needs

- Docker with compose 2.24 or newer and buildx; `git`, `make`, `bash`, `curl` 7.76 or
  newer. The scripts also know Podman, but it was not run.
- About 38 GB of free disk for the first start, of which some 11 GB are downloaded.
- Memory for containers: 12 GB when the model runs on the processor, else 8 GB.

`make doctor` checks all of this, says what is missing and how to get it, and changes
nothing.

## The seven commands

```bash
git clone <this repository> && cd Team-swarm

make doctor      # what this machine has and what is missing
make start       # everything up from nothing; safe to repeat
make add-repo SRC=<a checkout, or a public URL>
make task TITLE="…" BODY=<file>
make status      # tasks, pull requests, what needs you
make results     # the merged work, as a branch in your own checkout
make stop        # everything down, the data kept
```

The [user guide](docs/USER_GUIDE.md) goes through them one by one and says how to write
a task the model can do.

## Where the model runs

`make start` takes what `make doctor` finds; `MODEL_SERVER` in `deploy/.env` decides it
for good.

| `MODEL_SERVER` | the model runs | so far |
|---|---|---|
| `container` | on the processor, in a container | run here; about 3 tokens a second on 4 processors |
| `container-nvidia` | on an NVIDIA GPU, in a container | configuration rendered, never started |
| `remote` | on another machine, by SSH ([docs/MODELS.md](docs/MODELS.md)) | run against a second container with Ollama on a processor |
| `host` | in the Ollama installed on the machine, for a Mac | run against an Ollama on a processor, never on a Mac's GPU |

## What is proven and what is not

| | |
|---|---|
| Linux on x86-64, the model on the processor | proven here; each check with its commit is in [product-evidence.tsv](docs/loop/product-evidence.tsv) |
| An NVIDIA GPU, a Mac's GPU | not proven, see above |
| Windows under WSL 2, macOS | not run |
| Podman | not run |
| A hosted model as a last resort | off. Run for real once, with repairs that come in 4.5.0; as 4.4.0 ships it, it does not work |
| How good the work is, measured on a large set of tasks | not run |

The default model is small. Of ten small tasks, run once with 4.4.0 (2026-12-30), 4 passed
the checks at the first try and 1 after a repair; 3 were cut off by a time limit that `make
start` sets longer on a slow machine, 1 stayed red, 1 was declined as too vague. A small,
clear task takes 5 to 25 minutes on 4 processors. Work that stays red is never merged.

## Known in 4.4.0, fixed in 4.5.0

- `make start` refuses on a GitHub codespace (its port 2222 is taken there), and stops at
  a git setting that signs every commit or runs hooks of your own.
- A checkout made under `umask 077` does not start.
- `make start` takes `DATABASE_URL` and other addresses from your shell: with one of your own
  project's set there, the swarm's tables land in that database. Unset it first.
- The hosted fallback does not work: it fails on nearly every answer, and with a blank key it uses
  the machine's own Claude login. Leave it off.
- The model sometimes names a file outside its copy of the repository; that edit is lost.
- The bot's token opens more branches than its own, and every agent can read the secret store.

What helps until then: [release notes](docs/RELEASE_NOTES-4.4.0.md#known-in-440-fixed-in-450).

## Where to read on

- [User guide](docs/USER_GUIDE.md) — the whole path, writing tasks, proxies, removal
- [Troubleshooting](docs/TROUBLESHOOTING.md) — what you see, why, what to do
- [Release notes 4.4.0](docs/RELEASE_NOTES-4.4.0.md) — proven and not, upgrading, limits
- [Changelog](CHANGELOG.md) — version by version
- [Runbook](docs/RUNBOOK.md) and [reference](docs/REFERENCE.md) — for operators

## For developers and operators

`make help` lists every target. The [reference](docs/REFERENCE.md) has what stood here
before 4.4: the architecture, the hard rules, the
[options matrix](docs/REFERENCE.md#every-documented-option-is-executable) with the switch
for each option, the sections of the earlier versions, Tier B and the qualification
gates.

| For | Use |
|---|---|
| a whole machine with the developer tools | `make finish-up`; what is proven on it: `make finish-check`, `make product-check` |
| the parts one by one | `make up`, `make bootstrap`, `make models`, `make forgejo-provision`, `make swarm`; the smallest spine: `make up-lite` |
| working on the swarm itself | `make sync`, `make hooks`, `make lock`, `make ci-local`; the relay on the host: `(cd relay && npm install)`, then `make relay` |
| the checks that need a container runtime | `make verify-integration` |
| disk | `make disk-usage`, `make clean`, `make footprint`; image size targets: agent ≤ 850 MB, ingest ≤ 450 MB, relay ≤ 160 MB, headroom ≤ 760 MB |
| published ports | they bind to `127.0.0.1`; `SWARM_BIND_ADDR` names another address |
| the Codex engine | `make codex-audit`, then `make codex-engine`; when the audit fails, `CODEX_EGRESS=1 make codex-engine` |
| the hosted fallback, off by default | `make escalation` ([conventions/escalation.md](conventions/escalation.md)) |
| bge-m3 embeddings | `db/migrations/optional/001_bge_m3_embeddings.sql`, applied by hand |
| the evaluation as it was before its fixes | `EVAL_Q16=0` |
