# OWNER_STOP — what only the owner can do

The product round (P0–P8) stops here: version 4.4.0 is on `feature/code-quality`. What is
proven, and how, is in [product-evidence.tsv](product-evidence.tsv) and in the table of the
[release notes](../RELEASE_NOTES-4.4.0.md). `make product-check` ended `READY` and `make
finish-check` `OWNER 3` when the round was closed: [close-4.4.0.txt](close-4.4.0.txt). The commit
after that changes only `README.md`, which the checks count as code, so on it they call the
recordings stale (D-115). That is expected.

## 1. Three taps on GitHub, in this order

They work on a tablet, in the browser, signed in as the owner of the repository.

1. **Pull request #3.** Open it, scroll down to the merge button. If the button does not say
   "Create a merge commit", tap the arrow beside it and choose **Create a merge commit**.
   Tap it, then **Confirm merge**. Not "Squash", not "Rebase": the history names its commits.
2. **Pull request #4.** The same way: **Create a merge commit**, **Confirm merge**.
3. **The release.** On the repository's front page tap **Releases**, then **Draft a new release**.
   - *Choose a tag*: type `v4.4.0`, tap **Create new tag: v4.4.0 on publish**.
   - *Target*: `main`.
   - *Title*: `4.4.0`.
   - *Description*: the text of
     [`docs/RELEASE_NOTES-4.4.0.md`](https://github.com/projecthuman-repo/Team-swarm/blob/feature/code-quality/docs/RELEASE_NOTES-4.4.0.md)
     (open it, tap the copy sign above the text, paste).
   - Tap **Publish release**.

GitHub shows no checks on either pull request: the project's checks are Forgejo Actions only,
and the same gates ran here with `make ci-local`. Nothing else is needed for the release.

*Later, from a computer, if you want them:* the tags of the earlier rounds, which this session
could not push:

```bash
git fetch origin
git tag lean-phase-0 af5dcd3;  git tag lean-phase-1 6ab3dfd;  git tag lean-phase-2 22bd2ef
git tag lean-phase-3 056a89c;  git tag lean-review-round dd3a611
git tag lean-closing-round a357273;  git tag lean-last-fixes 52516a6
git tag quality-phase-a f6d6c09;  git tag quality-phase-b a3a25cc
git tag quality-phase-c f0ade37;  git tag quality-phase-d d1f86a1
git tag quality-fixes 047b6e7;  git tag quality-close c738766
git tag finish-close 6da35a8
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
source .venv/bin/activate   # in every new shell: the measurement uses this python and this aider
cat >> deploy/.env <<'EOF'
MODEL_SERVER=container-nvidia
OLLAMA_CONTEXT_LENGTH=131072
EOF
make finish-up        # daemon, tools, images, spine, Forgejo, models; may be repeated
make finish-check     # says what is proven on this machine (rows F5, F8 and F9 wait for this step)
```

From an empty Docker it took 6 minutes here, downloads included. Row F6 is open on a new
machine as well, until `make target-image TARGET=.` built an image there and `AGENT_IMAGE` in
`deploy/.env` names it; the measurement does not need it.

`MODEL_SERVER=container-nvidia` needs the NVIDIA Container Toolkit; where Ollama
already runs on the machine itself, use `MODEL_SERVER=host` and set `OLLAMA_CONTEXT_LENGTH` where that Ollama is started. 131072 is what the
security scan in step 3 needs; 16384 is enough for everything else, on a
smaller GPU. `make finish-up` runs on Linux only: on a Mac it stops at syft and percli.

**F8, the baseline** — overnight, resumable (the same command again):

```bash
make baseline PACK=team-swarm            # three runs per task
git add eval/reports/team-swarm && git commit -m "finish(F8): the baseline"
```

**F9, the eleven comparisons** — after the baseline, in the plan's order, also
resumable. Three of them need further models; leave out the lines your GPU or the models'
makers do not allow:

```bash
make models REVIEW_MODEL=<a model of another family, by its Ollama tag>
export EVAL_REVIEW_MODEL=<the same tag>
./scripts/model_server.sh ollama pull <the maker's own GGUF tag, where it exists>
export EVAL_MAKER_MODEL=ollama/<that tag>     # here with the prefix ollama/
make models-bf16      # with 22 GB of free GPU memory or more: comparison 8 runs this model then
make models-35b       # with 24 GB or more: and this one
make target-image TARGET=. TARGET_IMAGE=swarm-target-team-swarm:dev
make eval-images AGENT_IMAGE=swarm-target-team-swarm:dev     # what comparisons 7a and 7b run in
export AGENT_IMAGE=swarm-target-team-swarm:dev
git worktree add --detach /tmp/pack-base 4beff86    # before the pack's tasks: no fix is in it
make index-repo REPO=/tmp/pack-base                    # what comparison 6 draws on
make compare-all PACK=team-swarm DRY_RUN=1    # the plan again, now with a time estimate
make compare-all PACK=team-swarm
```

A comparison that cannot run says why in the plan and is left out; one that fails is named at
the end, and the same command comes back to it. It runs all of them in order: 1 sampling, 2 guidance, 3 protection,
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
- **Everything the release notes call not proven**: macOS, Windows under WSL 2, Podman,
  Kubernetes, the model gateway at its new fixed version.
- **The hosted fallback** stays off (INV-027): the real escalation run is the one step that
  reports SKIP here. Lane G ran it with the real key on 2026-12-30, on 4.4 with its repairs
  F-6 and F-9: done, 0.11 US dollars in all (`docs/loop/lane-g/` on `feature/codespace`).

## 4. A Forgejo other people use

On this machine `make start` brings a runner, the branch rules and the checks. A shared
Forgejo needs its own:

- **A runner** for this repository's own workflow (`.forgejo/workflows/ci.yaml`, label
  `docker`), and its egress allow-list: `ghcr.io`, `pkg-containers.githubusercontent.com`,
  `gcr.io`, `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org`,
  `download.pytorch.org`, `deb.debian.org`, `github.com`, `raw.githubusercontent.com`, and your
  mirror for the images of `deploy/images.lock`. The advisory `strix` job also needs the secret
  `LLM_API_KEY`: the model gateway's key (`scripts/gateway_key.sh` prints it).
- **Branch protection** on `integration` and `main`. A job reports as
  `<workflow> / <job> (<event>)`: require `* / gates (*)`, not `gates` (D-107). Forgejo 11's
  support ended in July 2026; the next long-term version is 15, not tried here.
- **A token for each service.** In this development setup every agent holds the secret store's
  root token, and code it runs could disturb the database or the queue. It cannot merge anything
  (D-107); on a machine others use, give each service its own.

## 4a. Known in 4.4.0, fixed in 4.5.0

Nothing to do for the release. The [release notes](../RELEASE_NOTES-4.4.0.md) say what helps
until then. Found by lane G on a GitHub codespace (F-, A-) or here (D-).

- `make start` refuses on a GitHub codespace: port 2222 is taken there (F-1).
- `make start` stops at a user's signed-commit or hooks setting (F-4).
- A checkout made under umask 077 does not start (F-3, F-8, A-13).
- The hosted fallback fails on nearly every answer (F-9).
- A blank key makes the hosted fallback use the machine's own Claude login (F-6).
- `make start` takes `DATABASE_URL` and the other addresses from the user's shell, and can write
  its tables into a database of the user's own (A-1).
- In a folder with a default ACL the generated secrets are open to the machine's other users (F-2).
- The server does not bound the bot's token to `feature/*`: other branches and tags are open to
  it, by git and by the API (D-113).
- On Tier A every agent container holds the secret store's root token: until 4.5.0 put no hosted
  model's key and no GitHub token there (D-113).
- The engine may name a file outside its clone: the edit is lost, on a host an empty file is
  left (D-114).

## 5. For each further repository

`make add-repo SRC=…` does what working on it needs. To measure on it, in the shell of step 2 (the images and the index of comparisons 6 and 7
are a repository's own):

```bash
make mine-pack TARGET=<checkout> PACK=<name> MAX=100
make target-image TARGET=<checkout> TARGET_IMAGE=swarm-target-<name>:dev
export AGENT_IMAGE=swarm-target-<name>:dev && make eval-images
make index-repo REPO=<a worktree of a commit before the pack's tasks>
make baseline PACK=<name>                # then: make compare-all PACK=<name>
```

---

## For your information

- **What the finish round found and did not change is done** (P3, D-108): repairs that changed
  nothing, tests that test nothing, the engine's placeholder name, the model server's calls to
  `ollama.com`, a Strix scan that saw `deploy/.secrets/`, `relay/node_modules` and the licence
  gate.
- **The runner's licence** is GPL-3.0-or-later, not MIT as the round's text said. It runs as an
  isolated service and is copied into nothing.
- Comparison 4 of step 2 (`editor-diff`) was thought to cure the lost repairs; on the recorded
  case it does not (D-108).
- Changed defaults and their switches: `LEDGER.md`, rows F1–F7 and P0–P5.
