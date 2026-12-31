# Lane A — decisions

Folded into `docs/loop/DECISIONS.md` at A5.

## LA-1 — What the two checks ask (A0, 2026-12-30)

- A recorded result counts while nothing outside `docs/` and `eval/reports/` has changed, as in
  the product round; `finish_record.sh` now calls the same things code for this lane's table.
  Results are therefore recorded once, on the last code. Until then rows read open.
- A4 takes lane G's "part one of two" for ready: its second part needs this release (READY).
  Lane G stands in for lane M (the owner, 2026-12-30).
- The owner's rows A5a to A5d are rows like the others.
- `make release-check` asks each check's last line and its exit code. `make product-check` holds
  4.4.0 to its version and its page for the owner; when A5 raises the version and A7 rewrites
  that page, its row P5 and P8 have to ask for what the tree then is. That is a change of what
  the round deliberately changes, not of what a row demands.
- Read by a subagent with fresh context: three faults (a dirty recording not marked, an empty
  READY file enough for A6, `OWNER 2, and 6 rows open` taken for ready) and five gaps, all
  fixed; every row's every demand is taken away once in the tests.

## LA-2 — The lanes that are ready are merged before A1 is built (2026-12-30)

G (part one), C and D say they are ready, and all of them changed `scripts/start.sh`,
`agent/sandbox.py`, `scripts/product_lib.sh`, which A1 has to change as well. They are merged
now, G first by the owner's word, and A1 to A3 are built on the joined code. Lane B follows when
it is ready.

- *G:* `docs/loop/walkthrough.log` stays 4.4.0's.
- *C:* `make add-repo` keeps lane C's several repositories and 4.4's guard: where the first
  repository is replaced, a check of its pull requests under way ends first (D-111). The second
  swarm of `make selftest` shifts Forgejo's SSH port too, which lane G made a setting; the test
  that counted ten ports in `doctor.sh` counts nine and asks for the moved range.

## LA-3 — 4.4.0: the bot's token can merge into `main` (2026-12-30)

Lane C found it, and it was tried here on Forgejo 11.0.16 as 4.4.0's own `make start` had set it
up: the bot opened a pull request from `feature/…` into `main` of the local copy and merged it
with one call of the API (HTTP 200). `main` is protected against pushes only: no list of who may
merge, no required check. So 4.4.0's release notes and D-113 are wrong where they say that the
server refuses the bot at `main`; a direct push is refused, a merge is not. The swarm's own code
never does this; the user's checkout and GitHub are not reached. Lane C's change closes it
(`scripts/forgejo_gates.sh`, the two hooks in `deploy/forgejo/`); A5a proves it on what 4.5.0 ships.

## LA-4 — Lane D's services with lane C's several repositories (2026-12-30)

Lane D wrote `CHECK_SERVICES` for one active repository; lane C serves several. The services
are lent to one run at a time, whoever's it is, so the repositories share them:

- `deploy/.local/services/<repository>` holds what each profile names. `CHECK_SERVICES` in
  `deploy/.env` is the list of all that are served, worked out anew at every change
  (`services_settle`, called by `repos_compose`). A line the user wrote themselves is added to
  it and never lost; what `make add-repo` of 4.4's successor wrote for one repository becomes
  that repository's list.
- Each repository's containers get the sockets of its own profile and no others: a further one's
  in `compose.repos.yaml`, the first one's in `deploy/.local/compose.first.yaml`. So a second
  repository with a service does not make the first one's sandbox anew, which would lose a check
  under way there.
- A service that does not run stops the repository that names it. For the others it is a warning.
- `make sync` that brings another list gives it to the containers. A further repository's agents
  also get lane G's one window.
- Lane D's canon is red for a link with a manifest's name that leads out of a folder that can be
  read; lane C's test of lockfiles does not ask the canon.

Read twice by a subagent with fresh context: nine must-fix and minor faults in the first
version, five in the corrections (one of them: `make escalation` would have ended without a
word), all fixed, each with a test in `tests/test_lane_a_join.py`.

## LA-5 — Lane B's packs and engines with lane C's several repositories (2026-12-30)

Lane B was written for one active repository, and the charter asks that a pack may name any
registered one. So:

- One pack runner looks after every repository that is served (`SWARM_REPOS`). `make pack REPO=`
  takes a pack to any of them, `make pack-continue` finds it wherever it is, and its tasks go to the
  queue of their repository's own worker.
- An engine's tasks for a further repository have a queue of their own,
  `swarm.tasks.repo.<key>.engine.<engine>`, and `make engine-lane ENGINE= REPO=` runs a lane for it,
  on that repository's image and with its services. Without `REPO=` a lane is the first one's,
  whichever repository was used last: it runs for hours. `make status` says whose lane is missing
  (migration 028, `hosted_lanes.repo`).
- The agents of the api tier work on the first repository alone. `make task … LABELS=tier:api` for a
  further one is refused, because nobody would take it.
- One way to give git the bot's token: `git_auth` (D-113). It takes a user's name now, and then the
  token goes as a login, which is what lane B's lanes send.
- `add-repo` stops the pack runner before it counts the tasks under way, as lane B had it.

Tests of lanes B and C that changed, each because the join moved what it names: the fields and the
migrations of lane B's contract, where the count of tasks stands (`scripts/repos_lib.sh`), the
stand-in for the sandbox (it takes lane C's `human_head`), lane D's Containerfile in the list of the
sealed Codex, and lane C's count of field numbers, which is of `Task` alone now.

## LA-6 — Models that fit the computer (2026-12-30)

- **The order is by size.** `strength` in the catalogue goes by parameters, then precision. Only the
  default has done the swarm's tasks; the guide and the catalogue say so. `make model-qualify` measures.
- **On the processor the default stays,** whatever the memory: each step up is slower still, and this
  VM needs 10 to 25 minutes for a small task with the default.
- **What a model needs** is a sum over its own file's header: weights, the window's share, the state of
  recurrent layers, working memory, and 1 GiB that the server keeps free. The catalogue's numbers are
  that sum for the real files; `make model-add` reads the first 64 KiB of any other from its registry.
  The sum was not compared with a real card: there is none here.
- **`make start` chooses once** and writes the choice down, also when it is the default. Otherwise the
  second start would choose again, with a card that the first one's model fills.
- **Where a card's memory is held by the model server itself** it counts as free (`/api/ps`); what
  another program holds does not.
- **A Mac** takes no bf16 model by itself: whether its chip computes in it was not tried.
- **The review role** gets its server written down with its model, because the writer's may be vLLM or
  the api tier's gateway. No review is switched on by it: `make model-use` says how.
- **An entry without an edit format** reaches aider as `aider/extra_params`: a full entry would take
  away what aider knows of that model.
- `make models` keeps pulling, as in 4.4, and prints the list first.
- The post asks for "the reviewer models the tree already documents": those are `gpt-oss:20b` and
  `qwen2.5-coder:7b`, for the review role only.

A reader found four must-fix faults and twelve smaller ones in the first version (among them: vLLM's
model name pulled from Ollama, a second start that changed the model, the keys of a vision tower read as
the text's). All fixed, each with a test.

## LA-7 — A model server on another machine (2026-12-30)

- The tunnel is the service `ollama` itself: an SSH client in an image of its own, with
  `deploy/model_forward.py` in front. It runs as nobody, read-only, without a capability; the key
  comes in through a volume, as the runner's secret does, because a mounted file of the user's
  could not be read by it.
- `ssh -N -L 127.0.0.1:…:127.0.0.1:<port>`: both ends on a loopback. The other machine's first host
  key is remembered (`accept-new`), another one is refused.
- A key that `make start` made is of use for two things there, by the line it prints: the one port,
  and a fixed command that shows cards, memory and processors. `make doctor` runs that command.
- **Tasks wait.** While the tunnel is down a request is held for `MODEL_HOLD_S`; no agent takes a task
  (`MODEL_WAIT=1`); an engine run that ended while the server was away is not judged, and its task goes
  back without an attempt counted. Without this aider ends in peace after its retries, has changed
  nothing, and the task is red.
- The tunnel is set up before `make doctor` measures, so the choice of the model is made once, for
  that machine.
- vLLM: the name must be one that the server lists, or `make start` says which it lists.
- **What the other machine says is a stranger's text.** Only digits go into arithmetic (bash runs what
  stands in a subscript there), and only printable characters to a terminal. A reader showed that the
  first version ran a command from a card's name.
- The printed line also has `permitlisten`: `port-forwarding` alone gives back `ssh -R`.
- A task that is given back counts neither the try nor its time; before, enough outages would have ended
  it with "wall clock exceeded". A run that its limit ended after a minute or more of outage is given back
  too. Two looks, fifteen seconds apart, before anything is thrown away.

A reader found four must-fix faults, nine others and eight nits; all fixed but these: `make start` with a
far account whose `sh` is missing, and OpenSSH older than 7.8 there.
