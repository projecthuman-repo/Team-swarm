# HOST — the machine of the finish loop

A Claude Code cloud VM: temporary, paused when idle, possibly rebuilt empty.
Lines of the form `- name: value` are read by `make finish-check`; "ok" means
the thing was done on this machine, not assumed. No secrets here.

## This machine (F0, 2026-12-21)

- processors: 4 (Intel Xeon 2.10 GHz; AVX-512 and AMX), no GPU
- memory: 15 GiB, no swap
- free disk: 59 GB of the 252 GB `df` shows (the charter expects about 30 GB usable; `df` can mislead here)
- docker daemon: ok — 29.9.3, overlayfs, cgroup v1, Compose 5.7.1; not running until `make finish-up`
- container run: ok — `python:3.12-slim` ran Python 3.12.16
- internal network: ok — on an `--internal` network a peer answered on port 8000; 1.1.1.1:443 and a GitHub address gave "Network is unreachable"
- push: ok — `git push --dry-run origin feature/code-quality` accepted

## The model on this machine (F3, 2026-12-22)

Ollama 0.40.25 in the compose service (`MODEL_SERVER=container`), Ornith 9B
Q4_K_M, nothing else running. Ollama computes on the processor; the "GPU"
share `ollama ps` shows is its name for a repacked buffer.

- prompt tokens per second: 40 (1000 tokens)
- output tokens per second: 3.2 (60 tokens; 3.0 over a 300-token answer)

The model thinks before it answers: "What is 2 + 2?" took 298 output tokens
and 130 seconds. The estimate for one engine run (aider: an architect and an
editor call) is 5,000 prompt tokens each and 4,000 output tokens together:
about 25 minutes. **Measured since (F5):** 19 minutes for one engine run, 25
minutes for a whole small task with one repair. From it:

| step that calls the model | engine runs | estimate here |
|---|---|---|
| L1.5 lite smoke | 1 (3 with two repairs) | 0.5 h (measured) |
| R13 triage (`verify_cmd false`) | 3 | 1 h |
| L3.2 observability | none | 20 s (measured) |
| R7 Codex audit | 1 | 1-5 min (measured) |
| Q13 smoke baseline, ten tasks | 10-30 | 5 h (measured; below) |
| L2.3/L3.3/R4 shadow-eval, ten tasks for three embedders | 30 or more | at least 11 h: 30 tasks of 22 min |
| R7 Strix quick scan | an agent loop, many calls | 24 h or more (below) |

**The smoke baseline**, measured on 2026-12-22 (17,730 s, code `6f06a25`, every
setting at its default): **2 of 10 tasks green at the first try**, one more
after a repair. Three were cut off at the default limit of 30 minutes for one engine
run (`TASK_TIMEOUT_S`), which this processor is too slow for; three stayed red after two
repairs; one the swarm itself declined as too vague (`SWARM_BLOCKED.md`). On a
GPU the time limit will not decide; the rest is the model's.

**The baseline** (F8). The pack has 84 tasks and each is run three times: 252
runs. A run takes about 22 minutes of the model and one or two passes of the
gate, which for this pack is the repository's whole suite, 8 to 15 minutes.

- baseline estimate: 210 h on this machine (252 runs of about 50 minutes)

**The Strix scan**, tried on 2026-12-22: its first request has 61,981 tokens.
That needs a window of about 128,000 tokens (`OLLAMA_CONTEXT_LENGTH=131072`)
and, at 40 tokens a second, 26 minutes before the first answer — for the
first agent and for each one it starts, and again whenever two of them take
turns on the one model slot. Twenty such readings are already 8.7 hours; the
scan may take up to 500 turns, each a few minutes of output besides. The
gateway also gives up on a request after 600 seconds.

## Hosts

Each registry was asked once for a manifest and the first kilobyte of a
layer, from the VM through its proxy. The five hosts at the end were then
added to the environment on the owner's approval (2026-12-21) and asked again.

| host | needed for | result |
|---|---|---|
| `registry-1.docker.io`, `production.cloudfront.docker.com` | most images | reachable, but Docker Hub allows 100 anonymous pulls an hour per address and this address is shared: **429 on 2026-12-21** |
| `mirror.gcr.io` | the same images, Google's public Docker Hub cache | reachable; served pgvector, nats, ollama, openbao, perses, node |
| `gcr.io` | the relay's base image | reachable |
| `ghcr.io` | uv (every Python image), LiteLLM and the Strix sandbox (the Strix step) | reachable |
| `pkg-containers.githubusercontent.com` | the layers of every ghcr.io image | refused, **allowed since**: served a uv layer |
| `codeberg.org` | the Forgejo image (F4, F5) | allowed since, but **Codeberg itself blocks this address** ("Your IP address has been blocked by Codeberg") |
| `data.forgejo.org` | Forgejo's own mirror, which its documentation names for this case | allowed on the owner's approval (2026-12-22): served `forgejo:11` (11.0.16) |
| `registry.ollama.ai` | the Ornith (5.6 GB) and all-minilm (46 MB) models (F3, F5) | refused, **allowed since**: both manifests served |
| `dd20bb891979d25aebc8bec07b2b3bbc.r2.cloudflarestorage.com` | where registry.ollama.ai redirects for the model files | **allowed since**: served both models' files |
| `deb.debian.org` | `git` in the agent and Codex images (apt) | **allowed since**: 200 |
| `huggingface.co` and its storage hosts, `download.pytorch.org` | the fastembed model, the CPU torch wheels | not asked; already in the settings |
| `github.com` release files, `pypi.org`, `registry.npmjs.org` | syft, percli, packages | not asked; the documentation's default list has them |

`openaipublic.blob.core.windows.net` (a tokenizer file one of the gates asks
for) is refused too; the gate passes without it, so it is not on the list.

"Not asked": the one command that would have asked them, together with a
probe from inside a container without the proxy, was refused by the session's
permission check and was not repeated. The steps that need them will tell.

The hosts added under "Allowed domains":

```
pkg-containers.githubusercontent.com
codeberg.org
registry.ollama.ai
dd20bb891979d25aebc8bec07b2b3bbc.r2.cloudflarestorage.com
deb.debian.org
data.forgejo.org
```
