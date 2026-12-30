# Hosted engines and hosted routes

The swarm writes and reviews code with the model on this machine. That is the default and stays so
(INV-027). This page is about the two ways to use a hosted model beside it. Both are off until the
machine's owner turns them on, and both have a limit that starts at zero:

| | what it is | paid by | off until |
|---|---|---|---|
| **an engine lane** | the Claude Code or the Codex you installed, working on tasks of the swarm | your plan (`login`) or an API key (`key`) | `HOSTED_ENGINES` names it, and `make engine-lane` runs |
| **a hosted route** | a provider's model behind the swarm's gateway, for the swarm's own agents and reviewers | an API key | `HOSTED_ROUTE_CAPS` gives it a cap, and its key is stored |

A lane uses the tool you installed and signed in to; its maker's terms are between you and them. Claude
Code is in no image of the swarm. The Codex CLI (Apache-2.0) is in the image of 4.4's optional Codex
review, `deploy/Containerfile.codex`; a lane does not use that one.

## What leaves the machine

- **Engine lane:** the task's text, with the text of a pack's prompt and its rules, and whatever the
  engine reads of the repository. It can read all of the clone.
- **`tier:api` tasks:** the task's text, the repository's guidance and the files the engine reads.
- **`REVIEW_ROUTE`:** the task's text and the whole change.
- **`make pack-write` with a hosted engine or route:** the plan and what is told of the repository; an
  engine reads the checkout as well.

It goes to the maker of the model and to nobody else. What the maker keeps is in its own terms: the
`anthropic` route's model, for one, keeps what is sent to it for 30 days (`deploy/litellm/routes.toml`
names the model for an organisation with zero data retention). Do not turn a hosted engine on for a
repository whose content may not leave the machine.

## An engine lane

```bash
echo 'HOSTED_ENGINES=claude' >> deploy/.env   # or codex, or claude,codex
make start                                    # makes the label engine:claude in your repository
make engine-lane ENGINE=claude                # in a terminal of its own; Ctrl-C ends it
```

Closing the terminal ends the lane, and no engine outlives its lane, however that ends. For a lane that has
to go on without its terminal: `nohup make engine-lane ENGINE=claude &`.

It runs on this machine, never in a container, and needs `uv`, the running swarm (`make start`) and the
tool itself. At its start it looks at everything a task will need, and says what is missing: the
switch, the tool and its version, that you are signed in, that the tool's sandbox holds here, the
sealed gate, the swarm's own token.

**Which tasks it takes.** Those that ask for this engine, and no others:

| how | where |
|---|---|
| the label `engine:claude` or `engine:codex` | on the issue, before it becomes a task |
| `engine: claude` in a pack's header or a prompt, or `make pack … ENGINE=claude` | [`PACKS.md`](PACKS.md) |
| `SWARM_HARD_ENGINE=claude` in `deploy/.env` | every `swarm-hard` issue that names no engine; otherwise they go where they went before |

Only these count. A wish in a prompt's sentences, "this must run locally" for one, is not read as a setting:
where a pack's header names a hosted engine, write `Engine: local` right under the heading of the prompt that
has to stay on this machine. **`ENGINE=` typed at `make pack` wins over that line too:** do not type a hosted
engine for a pack that holds such a prompt. `make pack-check` prints the engine of every prompt.

A task that asks for an engine whose lane does not run waits. `make status` says for which engine it
waits, and why.

**What a task goes through.** The engine works in a fresh clone that has no remote and no token. What it
leaves in the files is taken out as a patch and goes the way every change goes: the protected files are
put back, the checks run in the sealed container without network, the tests and gates a pack names are
judged, the reviewers you have switched on read it. Red goes back to the engine, three times at most.
Only a green change is pushed, as `feature/<task>`, and gets a pull request into `integration`, which the
local check judges once more. The engine itself pushes nothing.

**What holds the engine in the clone** is the tool's own sandbox, with settings the lane gives it: its
commands read the clone and the system, write the clone, and have no network. Nothing of the
repository's or your own configuration of the tool is loaded. The lane does not take the tool's word for
it: at every start it runs the installed tool against a stand-in on this machine that tells it to read
outside, write outside and reach the network, and starts only when each of these fails.

- On Linux both tools need `bubblewrap`, Claude Code `socat` as well, and a kernel that lets a user make
  namespaces. On macOS the sandbox is part of the system.
- `HOSTED_READ_PATHS=~/.rustup:~/.cargo` lets commands read directories beside the clone, for a
  toolchain in your home directory. Your whole home cannot be named.
- `HOSTED_SANDBOX=off` starts the engine without that proof **and without the sandbox**: its commands may
  then read, change and send away whatever you can. Only for a machine that has nothing else on it.

**With both engines on, each reviews what the other wrote,** before the push. A finding of priority 0 or
1 goes back to the writer once, and blocks if it stands. A reviewer that cannot answer is named in the
pull request and blocks nothing, unless `CODEX_REVIEW_REQUIRED=1`: then nothing is written while the reviewer
is away, and a change it can never judge, one that is too long for example, ends red with the reason.

**When the engine cannot work** — a rate limit of your plan, no network, a sign-in that ran out — the task
goes back as it was, with none of its attempts used, and the lane waits before the next one: 1, 5, 15,
then 30 minutes. A lane that is stopped in the middle gives its task back as well.

### Paid by your plan, or by a key

`login`, the default, uses the tool as you signed it in, within your plan's limits. A tool that is signed
in with an API key is refused there, because no budget here would limit it. On a machine without a browser,
the token the tool's maker gives for scripts is a sign-in too: `CLAUDE_CODE_OAUTH_TOKEN` (from `claude
setup-token`) or `CODEX_ACCESS_TOKEN`, set in the shell that starts the lane and never in `deploy/.env`. The
engine's own commands do not see it.

`key` uses an API key from OpenBao. The key is never on a command line, and the engine's commands do not
see it:

```bash
make hosted-key PROVIDER=anthropic        # asks for the key and does not show it
make hosted-key PROVIDER=openai FILE=key  # or from the first line of a file
```

```
HOSTED_AUTH_CLAUDE=key        # HOSTED_AUTH_CODEX for the other
HOSTED_BUDGET_USD=20          # what all runs together may ever cost; 0, the default: nothing runs
HOSTED_TASK_USD=2             # what one task may cost, with its repairs and its review; 0: nothing runs
```

Before a run starts, the most it may cost is set aside, so two lanes cannot spend the same dollar. A run
whose cost nobody learns counts with all of that. `make status` shows what is spent. Claude Code reports
its own cost; Codex reports tokens, and the lane counts them at the prices in `agent/hosted/prices.toml`:
compare those with the maker's list before you raise a budget. The development OpenBao forgets every
secret when it restarts; store the key again then.

### Limits, in both modes

| setting | default | for one task, its repairs and its review together |
|---|---|---|
| `HOSTED_MAX_TURNS` | 200 | answers of the model |
| `HOSTED_MAX_MINUTES` | 60 | minutes of work |
| `HOSTED_MAX_TOKENS` | 1500000 | tokens read, without those from the cache, and written |

`HOSTED_MODEL_CLAUDE` and `HOSTED_MODEL_CODEX` name the model for tasks that name none; empty is the
tool's own choice. A task that reaches a limit ends red and says which. The limits hold over all of a task's
runs, also when it was given back in between. `make dlq-replay` gives it turns, minutes and tokens again, but
no money.

The escalation lane of 4.4 (`make escalation`) works as before and does not depend on any of this.

## Hosted routes of the gateway

`make litellm` starts the model gateway with the local route only, and `make litellm-smoke` asks it for an
answer. Hosted routes are data: `deploy/litellm/routes.toml` holds them in the order they are tried, each
with its provider, model and prices. To turn one on:

```bash
make hosted-key PROVIDER=anthropic
echo 'HOSTED_ROUTE_CAPS=anthropic=5' >> deploy/.env   # US dollars, in all, not per month
make litellm-routes                                   # says for every route: on, or off and why
```

- A route without a cap or without a key is off. A cap that cannot be read turns every route off.
- The most a request can cost is set aside before it is sent; what it did cost takes its place. A full
  route is passed over and the next one tried, and when none is left the answer says what each one said.
- Only a clear refusal is free. A call that failed otherwise — a server error, a lost connection, an answer
  nobody can read — counts with the most it could have cost, because it may be billed: up to about $0.71
  each on the `anthropic` route. A provider with a bad day can use up a cap that way.
- Raise a cap by changing the number and running `make litellm-routes` again. What was spent stays
  counted. `make litellm` turns all hosted routes off.
- The prices are what the cap is counted with. Compare them with the provider's list first.

**What uses them:**

- `make api-tier` starts one agent for each role, for tasks labelled `tier:api`, and makes the label:
  `make task TITLE="…" LABELS=tier:api`. They have no way out but the gateway and never see a provider's
  key. They work on the [first repository](REPOSITORIES.md); a
  task with this label is refused for a further one. `make api-tier-stop` ends them.
- `REVIEW_ROUTE=swarm-review` in `deploy/.env` says who reads a change, not whether anybody does: the
  review is switched on with `RUBRIC_ENABLED=1` (every task) or `CODEX_REVIEW=1` (`swarm-hard` tasks). No
  answer — off, capped, refused — is an error that blocks: it never falls back to another model unasked. A
  review waits up to two minutes for room that other calls hold under the cap.

Kubernetes stays local-only.

## Limits to know

- In the development setup every agent holds OpenBao's root token and could read a stored key. It has no
  way out of the swarm's network to use it.
- With hosted routes on, the gateway's container knows the address of the swarm's database, where the
  spending is counted.
- What a hosted engine writes is judged by the same gates as everything else. It is no more trusted.

## Not verified

- **No real session with Claude Code or Codex has taken a task, and no real provider has been called.**
  The lanes were tried with the real tools against stand-ins for their makers' services on this machine,
  and with stand-in tools; the routes with the real gateway image against stand-in providers. The real runs
  are made in a GitHub codespace, on the branch `feature/codespace` (lane G of this round).
- `login` with a real plan: its limits, and how the tools say that they are reached.
- The prices in `agent/hosted/prices.toml` and `deploy/litellm/routes.toml` against a real bill.
- macOS and Podman: the settings for the tools' sandbox on a Mac come from their documentation and source.
- `make engine-lane` with a real Forgejo, and the api agents in their own image.
