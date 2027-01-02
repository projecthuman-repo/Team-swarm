# Troubleshooting

What you see, why, and what to do. Start with these two; most of what follows is what they
say:

```bash
make doctor      # the machine
make status      # the swarm; make status TASK=<id> for one task
```

What each command did is in `deploy/.local/logs/`. A command that fails names its file.

## `make doctor` and `make start`

| You see | Why | Do |
|---|---|---|
| `… is installed but does not answer` | the container runtime is not running, or your user may not use it | start Docker; on Linux `sudo usermod -aG docker $USER`, then log in again |
| `the swarm of another checkout uses this machine` | two directories of the swarm would share containers and data | go back to that directory, or remove its containers from there: `./scripts/services.sh down`, then `docker compose -f deploy/compose.yaml --profile '*' down`. The data stays |
| `ports in use by another program` | the swarm needs 3000, 2222, 4222, 5432, 6379, 8081, 8200, 8222, 8333 and 11434 on this machine | find it with `sudo lsof -i :<port>` and stop it. 2222 is only for git over SSH: where it is taken, `make start` takes the next free port by itself (`FORGEJO_SSH_PORT` in `deploy/.env`). For 11434 see the next row |
| `an Ollama runs on this machine, but containers cannot reach it` | on Linux it listens on the loopback only | stop it, or do what `make doctor` prints: let it listen on the address of the container bridge |
| `disk: … needed` | images and models are large | `make disk-usage` shows what containers take; `make clean` removes stopped containers and what nothing uses, of other projects too, and keeps the swarm's data |
| `memory: … needed` | the model on the processor needs 7 to 8 GB, the rest about 3 | on a Mac give Docker Desktop more (Settings, Resources), or run the model elsewhere: `MODEL_SERVER` |
| `outside sources that do not answer` | no internet, a firewall, or a proxy | behind a proxy: `make start FETCH_PROXY=…` ([user guide](USER_GUIDE.md#behind-a-proxy)) |
| `an NVIDIA GPU is here, but no container can use it` | the NVIDIA Container Toolkit is missing | install it, or go on without: the model then runs on the processor |
| `toomanyrequests` or `429` in a log | Docker Hub limits downloads without an account, for each address | wait an hour, or sign in with `docker login`, then `make start` again |
| a pull fails with `proxyconnect … connection refused` | the container runtime has a proxy setting of its own, with an old address | correct it there and restart the runtime. `FETCH_PROXY` does not reach it |
| `the image … does not build` | mostly a download that broke off | the end of the log is shown; `make start` again goes on where it stopped |
| `no model server answers` | the model server did not start, or with `MODEL_SERVER=host` your Ollama is not running | start your Ollama; else read `docker logs deploy-ollama-1` |
| `DIFFERENT MODEL` | the download is not the model that was proven here | it is used all the same; what the documents say of the model's work was not measured with it |
| `Podman and Docker are both here, and Podman is taken` | every command takes Podman where both are; the swarm was tried with Docker | `export RUNTIME=docker` in the shell you work in |
| `not used here, the swarm has its own: DATABASE_URL …` | your shell has the address of a project of yours; the swarm's data does not go there | nothing |
| `does not let the tunnel in` | the machine with the model has not got the swarm's key, or shows another host key than before | the line it prints goes into `~/.ssh/authorized_keys` there ([guide](MODELS.md#a-model-on-another-machine)) |
| the disk of a codespace is too small | most of the 32 or 64 GB are the codespace's own image | take a machine type with a larger disk when you make the codespace. `docker system df` shows what the swarm uses; `/tmp` there is a second disk, empty after every stop |
| `FETCH_PROXY has a user or a password in it` | it would show in process lists | use a proxy that asks for none |

## `make add-repo`

| You see | Why | Do |
|---|---|---|
| `cannot read … with this machine's own git or gh login` | the repository is private and this machine has no login that may read it, or the address is wrong; git's own reason stands beside it | `gh auth login`, or clone it yourself and give the path |
| `belongs to another user` | git reads a checkout of somebody else only when you allow it | the `git config` it prints, then again |
| `is a shallow clone` | its history is cut off | the `git fetch --unshallow` it prints, then again |
| `no checks were found` | no test and no linter in a form it knows; without checks everything would pass | write `.swarm/checks.toml` ([format](../conventions/checks-profile.md)), commit it, again |
| `task(s) on … have not ended` | a task runs on the repository that is active when an agent takes it | wait; `make status` shows them |
| `is a copy of something else` | another repository of the same name was added before | `make add-repo SRC=… NAME=<another name>` |
| `the copy stays as it is` | a copy does not follow your checkout | `make sync REPO=<name>` brings your new commits in |
| `the swarm starts from RED` | your checks fail on your code as it is, in the image that was built | read the lines below it. Repair and commit, or correct the profile, then add it under another `NAME=` |
| `RED`, and the output says a tool or a library is missing | the image has what your lock files name, and Debian's basics | name more under `[toolchain]` in the profile: `uv_groups`, `uv_extras`, `apt` |
| `RED`, `Permission denied` for a script of yours | `/tmp`, where the checks work, allows no programs of its own | `SANDBOX_TMPFS_SIZE=4g,exec` in `deploy/.env`, then `make start` |

## Tasks and pull requests

| You see | Why | Do |
|---|---|---|
| `has no label …` from `make task` | `LABELS` takes labels the repository has | make the label in Forgejo, or put `Bug:` or `[swarm-tests-change]` in the title |
| `tunnel … is down` in `make status` | the machine with the model does not answer; no task is taken and none is lost | start it, or `make start MODEL_SERVER=container` for the model here |
| `waits for the model` | one task at a time is at the model | nothing. It costs the task no time |
| a task is at work for an hour | on a processor the model writes some 3 tokens a second, and it thinks before it answers | wait, or give smaller tasks |
| `to be retried` | an attempt was given back: a time limit, a stop, a service that was away | nothing; the reason is on the next line |
| `red after 2 repair cycle(s)` | the model did not get it right | `make status TASK=<id>`, then a more precise task ([how](USER_GUIDE.md#writing-a-task-the-model-can-do)) |
| `no change produced` | the task named nothing the model could find | name files and behaviour |
| `test files that test nothing` | the model wrote a test file without a test | say in the task what the tests must check |
| `dependency change needs a rebuilt target image` | agents have no internet and cannot install anything | change the lock file yourself, add the repository under another `NAME=` |
| `no dependency cache for …` | a lock file changed on `integration` after the image was built | `make add-repo SRC=<the same as before>` builds the image again |
| `wall clock exceeded`, `gave up after 5 deliveries` | the time limits were reached | a smaller task; or raise `TASK_TIMEOUT_S` and `MAX_TASK_WALL_S` in `deploy/.env`, then `make start` |
| a pull request `red in …` | on the merge result the check failed, often because `integration` has moved on | read the review in Forgejo, give the task again |
| `green; a human merges it` | it is not the swarm's, or changes what defines the checks | merge it in Forgejo as `swarm-admin` |
| `waits for the check` and nothing moves | the local check is off or down | `make start`; with `SWARM_LOCAL_CI=0` a runner of yours must answer |
| `swarm-integration in … has commits of its own` | you committed to the branch, or it came from another copy before this version | `git branch -m swarm-integration mine`, then `make results` |
| `swarm-integration is checked out` | git does not move a branch you stand on | switch to another branch, then `make results` |

## After a stop, a restart or a crash

| You see | Why | Do |
|---|---|---|
| `not running: …` in `make status` | the machine or the runtime was restarted | `make start` |
| Forgejo refuses the agents, or a key you stored is gone | the secret store (OpenBao) keeps nothing over a restart | `make start` puts the swarm's own token back; enter other keys again ([runbook](RUNBOOK.md), section 7) |
| `deploy/.secrets/` was deleted | the passwords and tokens were there | `make start` makes new ones |

## For operators

These concern the targets behind the seven commands. Most need the developer tools
(`uv sync --frozen --group agent --group dev --extra orchestration`).

| You see | Why | Do |
|---|---|---|
| `localhost:5432` does not answer after `make up` | Docker, and Podman as root, do not forward ports of internal networks | `make up HOSTPORTS=1`, or `HOSTPORTS=1` in `deploy/.env` |
| the services were created again after `make swarm` | the mode changed: `HOSTPORTS`, `MODEL_SERVER` or another setting was given once and not the next time | keep settings in `deploy/.env`; then `make forgejo-provision` for the token OpenBao forgot |
| the full stack is down after the lite smoke | `make verify-integration` and the lite smoke take it down on the way | `make start` or `make finish-up` |
| a failed task should run again | it ended, nothing repeats it | `make dlq-replay TASK=<the whole id>`; tasks from before migration 013 cannot be replayed |
| Codex: `exceeds the available context size (4096)` | Ollama's window on a processor or a small GPU | `OLLAMA_CONTEXT_LENGTH=16384`; with `MODEL_SERVER=host`, where that Ollama is started |
| `truncating input prompt` in the log of `ollama`, or an answer about a long file that loses its thread | the prompt and its answer do not fit into `OLLAMA_CONTEXT_LENGTH`, the window every request names with `MODEL_ONE_WINDOW=1` | a larger `OLLAMA_CONTEXT_LENGTH` in `deploy/.env`, then `make start` (32768 takes about 0.5 GB more than 16384); or `MODEL_ONE_WINDOW=0` there: aider names a window for each request |
| the Strix scan ends without an answer | its first request has about 62,000 tokens, and the gateway gives up after 600 seconds | a GPU and `OLLAMA_CONTEXT_LENGTH=131072`; on a processor a scan takes a day or more |
| the model gateway answers 401 | it needs a key | `scripts/gateway_key.sh` prints it |
| agents end early when a memory limit is set | the workspace in `/tmp` counts against `AGENT_MEM_LIMIT` | a limit above `SANDBOX_TMPFS_SIZE` plus what the processes need |
| images look larger than their targets | Docker 29 counts compressed layers and their unpacked copy together | `make footprint` measures the files |
| Forgejo has not what you made on it | another version was chosen in `deploy/.env`, and each has its own data | choose the version you had: [STACKS.md](STACKS.md), "The local Forgejo" |
| `forgejo-series: no room to keep the data …` | the first start on another version keeps a whole copy of the data | make room on the disk, then `make start`; nothing was changed |
| a service cannot be pulled from Codeberg | Codeberg blocks some addresses | Forgejo's image comes from `data.forgejo.org`, its own mirror |
| a pull after `make finish-up` fails with `proxyconnect` | a daemon that target started keeps the proxy it was started with | stop that `dockerd`, then `make finish-up`. Images and volumes stay |
| `canon` is red: `… is not in this stack` | the change adds something `conventions/canon.toml` avoids and the repository's profile does not allow it; a profile made before release 4.5 allows nothing | if the repository is built on it, add `allow = ["…"]` under `[canon]` to its `.swarm/checks.toml` in a pull request of your own and merge it in Forgejo as `swarm-admin`: only an administrator can merge a change of `.swarm/`. Otherwise give the task again ([docs/STACKS.md](STACKS.md)) |
| a pull request has a green status and is not merged | anyone who may push can post a status; it alone is no gate | the checker's review decides: read it in Forgejo |
| `make ci-local` finds the lock file changed | another version of `uv` | `uv` 0.11.32 first on the PATH |
| tests miss packages after `make verify-integration` | one step adds the embeddings extra to `.venv` | the `uv sync` line above |
| a step passes in seconds where minutes were expected | it may have done nothing | read its output before you believe it |
| the escalation lane's gate refuses to start | it does not run as root | run it as an ordinary user |
| k3s: pods get no network after Istio is installed | k3s keeps its CNI files in places of its own | keep `global.platform=k3s` on Istio's charts (`deploy/k8s/install.sh`), and the versions fixed |
| k3s: a pod of the swarm finds no public name | it may not: the namespace has no way out, and a name would be one | [runbook, §14](RUNBOOK.md#14-kubernetes-tier-b): a policy of its own for the pod that needs one |
| k3s: every pod is `Evicted` | below 5 % of free disk k3s evicts, on a large disk with gigabytes left | make room; the node of `scripts/k8s_node.sh` counts 1 GiB instead |

Forgejo is GPL: call it over the network, never link it into something you ship. Numbers
from benchmarks give a direction; measure Ollama and vLLM on your own hardware before you
change. Both are from the runbook's [known gotchas](RUNBOOK.md#known-gotchas).
