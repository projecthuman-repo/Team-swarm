# OWNER_STOP — what only the owner can do

The finish round (F0–F10) stops here. It brought the whole system up on a
machine without a GPU, ran it on real tasks, and fixed what only a real
runtime shows. What is proven, and how, is in [STATE.md](STATE.md); `make
finish-check` decides it again at any time and ends with
`FINISH-CHECK: OWNER <n>`: the rows below that carry a row's name (F5, F8,
F9) are those `<n>`. None asks for a decision. Do them **in this order**.

The code-quality round's notes (the switches that restore each earlier
behaviour, engines not evaluable, what was found and not changed) are in this
file's history: `git show c738766:docs/loop/OWNER_STOP.md`.

## 1. Merge the two pull requests

First #3 (`feature/lean-precise` → `main`), then #4 (`feature/code-quality`
→ `main`), **each with a merge commit** — not squash, not rebase: the history
is one commit per task, the tags point into it, and the task pack names its
commits. GitHub shows no checks on either: CI is Forgejo Actions only, by
canon; the same gates ran here with `make ci-local`.

Then the tags, which this session's git proxy may refuse:

```bash
git fetch origin
git tag lean-phase-0 af5dcd3;  git tag lean-phase-1 6ab3dfd;  git tag lean-phase-2 22bd2ef
git tag lean-phase-3 056a89c;  git tag lean-review-round dd3a611
git tag lean-closing-round a357273;  git tag lean-last-fixes 52516a6
git tag quality-phase-a f6d6c09;  git tag quality-phase-b a3a25cc
git tag quality-phase-c f0ade37;  git tag quality-phase-d d1f86a1
git tag quality-fixes 047b6e7;  git tag quality-close c738766
git tag finish-close @FINISH_CLOSE@
git push origin --tags
```

## 2. The measurement, on a machine with a GPU (F8, F9)

Everything is prepared: the pack (`eval/packs/team-swarm`, 84 tasks mined from
this repository's history) and the plan ([compare-all-plan.md](compare-all-plan.md)).
On this machine's processor it would take weeks — baseline estimate: 210 h.

**Bring the machine up** (a checkout of `main` once merged, else of
`feature/code-quality`; Docker or Podman with compose, `uv`, `jq`, `git`):

```bash
uv sync --frozen --group agent --group dev --extra orchestration
cat >> deploy/.env <<'EOF'
MODEL_SERVER=container-nvidia
OLLAMA_CONTEXT_LENGTH=131072
EOF
scripts/finish_record.sh docs/loop/finish-evidence.tsv "F3 finish-up from empty" -- make finish-up
make finish-check     # says what is proven on this machine
```

`make finish-up` brings up the daemon, the tools, the images, the spine, Forgejo
and the models, and may be repeated. Recorded like this on a machine that had
none of it, it is also the one proof of F3 that the building session did not
make: there it needed every container, image and volume deleted first.

`MODEL_SERVER=container-nvidia` needs the NVIDIA Container Toolkit; on a Mac,
or where Ollama already runs on the machine itself, use `MODEL_SERVER=host` and
set `OLLAMA_CONTEXT_LENGTH` where that Ollama is started. 131072 is what the
security scan in step 3 needs; 16384 is enough for everything else, on a
smaller GPU.

**F8, the baseline** — overnight, resumable (the same command again):

```bash
make baseline PACK=team-swarm            # three runs per task
git add eval/reports/team-swarm && git commit -m "finish(F8): the baseline"
```

**F9, the eleven comparisons** — after the baseline, in the plan's order, also
resumable. Two of them need a second model:

```bash
make models REVIEW_MODEL=<a model of another family, by its Ollama tag>
export EVAL_REVIEW_MODEL=<the same tag>
export EVAL_MAKER_MODEL=<the maker's own GGUF tag, where it exists>
make compare-all PACK=team-swarm DRY_RUN=1    # the plan again, now with a time estimate
make compare-all PACK=team-swarm
```

It runs all of them in order: 1 sampling, 2 guidance, 3 protection,
4 edit-format, 5 architect, 6 context-pack, 7a codex, 7b mini-swe-agent
(7c OpenHands is not evaluable: its licences), 8 the models and precisions the
machine can serve, 9 candidates, 10 lessons, 11a–c the reviewers. One alone:
`make compare PACK=team-swarm B="K=V,…"` with the settings the plan shows.

**The rule:** in `eval/reports/DECISIONS.md` each `ADOPT` becomes one commit
that changes that one default (`finish(F9): adopt <setting>`), with its row as
the evidence; `REJECT` and `NO DIFFERENCE DETECTED` change nothing. Paste the
file into a session of this repository and it does that.

## 3. What was built here and could not be run here

- **The two GPU modes of the model server.** `MODEL_SERVER=container-nvidia` was
  rendered and compared, never started; `MODEL_SERVER=host` ran against a real
  Ollama on this processor, not on a Mac's GPU. Step 2 is their first run.
- **F5, two steps of `make verify-integration`** that would take more than eight
  hours on this processor. On the machine of step 2:

  *L2.3/L3.3/R4 shadow-eval, full ten-task golden pack per embedder: api default and fastembed first-pass green rate >= the v4.1 baseline*
  — thirty real tasks, estimated at 11 h here:

  ```bash
  STEPS='^L2.3/L3.3/R4 shadow-eval' make verify-integration VI=./scripts/finish_step.sh
  git add -f eval/last_report.md docs/loop/verify-integration.tsv
  ```

  *R7 v4.2 Strix quick scan from the locked security group (needs Docker + the model gateway)*
  — its first request alone has 61,981 tokens, 26 minutes of reading per
  agent here; estimated at 24 h or more. It needs the window of step 2:

  ```bash
  make litellm        # the gateway; it generates its key in deploy/.secrets/
  STEPS='^R7 v4.2 Strix' make verify-integration VI=./scripts/finish_step.sh
  ```

  Commit the table afterwards. `make verify-integration` runs all steps.
- **The hosted fallback** stays off (INV-027): the real escalation run is the
  one step that reports SKIP.

## 4. The Forgejo Actions runner, and branch protection

- **Egress allow-list for the runner** (jobs `gates`, `proto-compat`, `strix`,
  the image builds): `ghcr.io`, `pkg-containers.githubusercontent.com`,
  `gcr.io`, `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org`,
  `download.pytorch.org`, `deb.debian.org`, `github.com`,
  `raw.githubusercontent.com`, and your registry mirror for `python:3.12-*`
  and `node:22-slim`. The advisory `strix` job also needs the secret
  `LLM_API_KEY`: the model gateway's key (`scripts/gateway_key.sh` prints it).
- **Branch protection** on `integration` and `main`: required checks `gates`
  and `proto-compat` (`security` stays advisory). The local Forgejo of `make
  finish-up` has this for `swarm/sandbox-repo` already.

## 5. For each further repository

```bash
make profile-init TARGET=<checkout>      # review .swarm/checks.toml, commit it there
make target-image TARGET=<checkout>      # prints the tag for AGENT_IMAGE in deploy/.env
make mine-pack TARGET=<checkout> PACK=<name> MAX=100
make baseline PACK=<name>                # then: make compare-all PACK=<name>
```

Set `FORGEJO_OWNER`, `FORGEJO_REPO` and `AGENT_IMAGE` for the agents, and require
status checks on that repository's `integration`: the swarm arms auto-merge only
where checks are required. A repository whose tests need more than its default
dependency groups names it under `[toolchain]` (`uv_groups`, `uv_extras`, `apt`).

---

## For your information

- **Found, not changed: repairs are often lost.** Asked to repair, Ornith tends
  to show the file twice, before and after, and aider's edit format `whole`
  applies the first, so the repair changes nothing (D-100). Comparison 4 of
  step 2 (`editor-diff`) measures the alternative: read it first.
- **Found, not changed: a test that tests nothing.** In the first real task the
  model's new test became a copy of the source file while it repaired something
  else, and the gate stayed green: that is caught for bug fixes only
  (`REPRO_ENFORCE`).
- **The first numbers of the model.** Ten small tasks under today's defaults: 2 green
  at the first try, 1 after a repair, 3 cut off by the 30-minute limit this
  processor is too slow for, 3 red after two repairs, 1 declined as too vague
  (HOST.md). The flow around the model held in every one.
- **Found, not changed:** what the engine itself commits is authored "Your Name",
  aider's placeholder where git has no identity; what the swarm commits is the
  bot's. Cosmetic, and the pull request is the bot's in either case.
- A Strix scan of the default target copies the whole checkout into its
  sandbox, `deploy/.secrets/` included. Point `STRIX_TARGET` at a clean clone.
- A checkout in which `relay/node_modules` was installed by hand fails the
  licence gate (zone C); remove the folder, the image build does not need it.
- Codeberg blocks this cloud machine's address. Forgejo's image came from its
  own mirror, `data.forgejo.org`, as Forgejo's documentation says.
- The Ollama server asks `ollama.com` for model recommendations and its cloud
  catalogue now and then; nothing depends on the answer, and agents cannot reach
  it. `OLLAMA_NO_CLOUD=1` in that service's environment switches it off.
- Changed defaults of this round and their switches: `LEDGER.md`, rows F1–F7.
