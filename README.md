# Team-swarm — Overnight Agent Swarm v4.5.0 "Elevation+" on "Lean & Precise"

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
make add-repo SRC=<a checkout, or an address>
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

A model that does not fit your computer can run on a rented machine for a few hours, within limits you
set: `make cloud-model` ([docs/CLOUD.md](docs/CLOUD.md)). It is off, and it was tried against stand-ins,
not at a real cloud.

## More than one task

All of this is off or unused until you ask for it.

| | command | guide |
|---|---|---|
| a list of prompts, one pull request after the other | `make pack FILE=…` | [packs](docs/PACKS.md) |
| several repositories at the same time | `make add-repo` again, `make repos` | [repositories](docs/REPOSITORIES.md) |
| a private repository on GitHub, new commits in, merged work out, issues as tasks | `make sync`, `make publish`, `make github-issues` | [GitHub](docs/GITHUB.md) |
| another model, or another one for the review | `make models`, `make model-use` | [models](docs/MODELS.md) |
| the Claude Code or Codex you have installed, or a provider's model, as a helper; not run with the real ones | `make engine-lane` | [hosted engines](docs/HOSTED_ENGINES.md) |
| what your stack is checked with and against | `.swarm/checks.toml`, `conventions/canon.toml` | [stacks](docs/STACKS.md) |
| a piece of your own | `make conformance` | [extending](docs/EXTENDING.md) |

## What is proven and what is not

| | |
|---|---|
| Linux on x86-64, the model on the processor | proven here; each check with its commit is in [product-evidence.tsv](docs/loop/product-evidence.tsv) |
| A GitHub codespace | 4.4's code with the repairs of 4.5.0 ran there; 4.5.0 itself not yet |
| An NVIDIA GPU, a Mac's GPU | not proven, see above |
| Windows under WSL 2, macOS | not run |
| Podman | not run |
| GitHub itself | not run: tried against stand-ins that answer as it does |
| Hosted engines and routes | off, and not run with the real tools or a real key. The hosted model as a last resort ran once for real |
| How good the work is, measured on a large set of tasks | not run |

The default model is small. Of ten small tasks, run once with 4.4.0 (2026-12-30), 4 passed
the checks at the first try and 1 after a repair; 3 were cut off by a time limit that `make
start` sets longer on a slow machine, 1 stayed red, 1 was declined as too vague. They were not
run again with 4.5.0. A small, clear task takes 5 to 25 minutes on 4 processors, now and then
much longer. Work that stays red is never merged.

## Where to read on

- [User guide](docs/USER_GUIDE.md) — the whole path, writing tasks, proxies, removal
- [Troubleshooting](docs/TROUBLESHOOTING.md) — what you see, why, what to do
- [Release notes 4.5.0](docs/RELEASE_NOTES-4.5.0.md) — proven and not, upgrading, limits
- [Models](docs/MODELS.md), [cloud](docs/CLOUD.md), [packs](docs/PACKS.md),
  [repositories](docs/REPOSITORIES.md), [GitHub](docs/GITHUB.md), [stacks](docs/STACKS.md),
  [engines of others](docs/HOSTED_ENGINES.md), [extending](docs/EXTENDING.md) — one guide each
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
| working on the swarm itself | `make sync`, then `source .venv/bin/activate` in every shell: the targets below take that Python; `make hooks`, `make lock`, `make ci-local`; the relay on the host: `(cd relay && npm install)`, then `make relay` |
| the checks that need a container runtime | `make verify-integration` |
| disk | `make disk-usage`, `make clean`, `make footprint`; image size targets: agent ≤ 850 MB, ingest ≤ 450 MB, relay ≤ 160 MB, headroom ≤ 760 MB |
| published ports | they bind to `127.0.0.1`; `SWARM_BIND_ADDR` names another address |
| the Codex engine | `make codex-audit`, then `make codex-engine`; when the audit fails, `CODEX_EGRESS=1 make codex-engine` |
| the hosted fallback, off by default | `make escalation` ([conventions/escalation.md](conventions/escalation.md)) |
| bge-m3 embeddings | `db/migrations/optional/001_bge_m3_embeddings.sql`, applied by hand |
| the evaluation as it was before its fixes | `EVAL_Q16=0` |
