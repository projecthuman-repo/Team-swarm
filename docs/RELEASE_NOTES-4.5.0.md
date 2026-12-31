# Release notes 4.5.0

## What it does

You give the swarm a repository and describe a small change. A language model on your own
machine writes it. The repository's own checks judge it, in containers without internet.
What passes becomes a pull request in a git server on the same machine, is checked again
there on the result of the merge, and is merged into the branch `integration`. You fetch
that branch and take what you want. `main` is never touched.

```bash
make doctor
make start
make add-repo SRC=<a checkout, or an address>
make task TITLE="…" BODY=<file>
make status
make results
make stop
```

New in 4.5: a whole list of prompts instead of one task, several repositories at a time, new
commits from and pull requests to GitHub, models that fit your computer or run on another one,
and, for whoever wants them, helpers hosted elsewhere. The whole path: `docs/USER_GUIDE.md`.
Item by item: `CHANGELOG.md`.

## Proven and not proven

| What | State |
|---|---|
| Linux on x86-64, the model on the processor | proven here: doctor, start, two repositories of different stacks, tasks to their merge, a pack of three prompts, a second model as reviewer, stop and start. Each check with its result, commit and time is in `docs/loop/product-evidence.tsv` and the tables beside it |
| The model on another machine (`MODEL_SERVER=remote`) | proven with a second container as that machine, its model on a processor: two tasks merged, one of them with the connection cut for seven minutes while it was written. Not proven with a real second computer |
| A GitHub codespace | 4.4's code with repairs that are in 4.5.0 ran there, start to merged task. 4.5.0 itself has not run there yet |
| `MODEL_SERVER=container-nvidia`, an NVIDIA GPU, and the larger models | not proven: the configuration was rendered and compared, never started |
| `MODEL_SERVER=host`, the Ollama of the machine itself | run against an Ollama on a processor, never on a Mac's GPU: not proven there |
| `make cloud-model`: a codespace or a machine at a cloud | not proven: tried against stand-ins for `gh` and for a cloud's command line. The timer that stops the machine ran for real, on this one |
| GitHub: reading a private repository, `make sync`, `make publish`, `make github-issues` | not run against GitHub: tried with a git server that asks for a login and one that answers as GitHub's interface does |
| Hosted engines (Claude Code, Codex) and hosted routes | not run with the real tools, on a sign-in or a key, nor with a real provider. The prices in their tables were not held against a bill |
| The hosted fallback (`make escalation`) | off by default. With the repairs that are in 4.5.0 it ran once for real on 2026-12-30: a red task became a pull request for about 0.02 US dollars |
| Eight kinds of repositories (`docs/STACKS.md`) | their images were built and a good and a bad change, made by hand, judged; no model wrote on all of them |
| macOS, Windows under WSL 2 | not run |
| Podman | not run |
| Kubernetes (`deploy/k8s/`) | a single node, in a container, came up from nothing and merged a task whose model was a script; not proven on several nodes, with a GPU, or with a registry |
| The security scan of the running stack (`make strix`), ten tasks for each embedder | not run: about 24 and 11 hours on this processor |
| The measurement on 84 real tasks and the eleven comparisons (F8, F9) | not run: about 210 hours on this processor for the first part alone |

**How good the model is** was not measured again. The last numbers are 4.4.0's: of ten small tasks 4
and 4 passed at the first try in two runs, 1 and 3 after a repair ([release notes of
4.4.0](RELEASE_NOTES-4.4.0.md#the-models-first-numbers)).

## Upgrading from 4.4

1. Let the tasks under way end.
2. Take the new version **in the directory you have**.
3. ```bash
   make doctor
   make start
   ```

What happens then:

- **The database** gets migrations 016 to 028. `make start` adds them and keeps the rows.
- **The local Forgejo goes from 11 to 15** and takes its data along; a copy of what it had before is kept
  in the volume `deploy_forgejo-kept`. `FORGEJO_SERIES=11 make start` keeps the one you have.
- **The secret store forgets its content**, because its container is made anew, and each container has
  a token of its own from now on, in `deploy/.secrets/openbao/`. `make start` puts the git server's token
  back. Keys you stored yourself you enter again: `make hosted-key`, `make github-issues`, or the
  runbook, section 7. A script of yours that used the token `dev-root` takes the output of
  `./scripts/openbao_access.sh token root`.
- **Your copies of repositories** stay. One that was added under 4.4 has checks without `[canon]`: if it
  is built on something the canon avoids, a change that adds more of it is red until you allow it
  (`docs/STACKS.md`, "Changing it"), or `SWARM_CANON=0`.
- **With a graphics card** `make start` may choose a stronger model than before and download it:
  `MODEL_AUTO=0` keeps the default. A model you chose in `deploy/.env` stays.
- **Kubernetes:** `deploy/k8s/install.sh` gives a k3s that it installs the node ports 32766 and 32767
  alone; one that is there is left as it is.

From 4.1 or 4.3, read the [notes of 4.4.0](RELEASE_NOTES-4.4.0.md) first; the steps are the same.

## Switches that restore the earlier behaviour

In `deploy/.env`, then `make start`:

| New in 4.5 | Restore with |
|---|---|
| the git server refuses the bot every branch but `feature/*`, and every tag | `SWARM_BOT_BOUNDED=0` |
| the strongest model that fits is chosen | `MODEL_AUTO=0` |
| each further repository is served beside the others | `SWARM_REPOS_AT_ONCE=0`: adding one switches to it |
| the canon of the stack is read and checked | `SWARM_CANON=0` |
| the local Forgejo is 15 | `FORGEJO_SERIES=11` |
| every request of a task names the same context window | `MODEL_ONE_WINDOW=0` |
| aider edits only files of its clone | `AIDER_PATHS_INSIDE=0` |

Without a switch, because the old behaviour was a fault: the secret store's root token was the same
everywhere and every container had it; addresses in your shell led the swarm's data and passwords
elsewhere.

## Faults of 4.4.0 that are repaired

- **The bot could get work into `main` of the local copy**, through the git server's API: by itself, through
  the checker, or by turning a pull request to another branch. The notes of 4.4.0 say the server refuses it
  there; it refused only the push. Your own checkout and GitHub were never reached by it.
- `make start` could write the swarm's tables into a database of yours, named in your shell.
- Every agent's container could read the whole secret store.
- `make start` refused on a GitHub codespace, on a checkout made under `umask 077`, and with a git that
  signs every commit or has hooks of yours.
- The hosted fallback failed on nearly every answer, and with a blank key used the machine's own login.
- `make ingest` and `make escalation` always served the sample repository; the issue of a failed task was
  opened in the active repository instead of its own; a `tier:` label with a space stopped the relay.

## Known limits

- **The model is small.** It does small, clear tasks; many others end red. Red work is not
  merged, but green means that the checks passed, not that the change is good. Read it.
- **Code under test can fake its own result** inside its own process, for example by ending
  it with success before the tests ran. The agents' gate and the check of the pull request
  both have this limit.
- **An agent can keep the checker busy** or fill its queue. That delays other pull
  requests; it merges nothing.
- **Agents can read and write the swarm's database**, which holds the tasks and their texts, no key.
- **In the local git server** a branch that is not `feature/*` is deleted with `git push --delete`, and a tag
  is made and deleted with `git push`. The buttons on its pages are refused, for you too, because the
  server does not say there who asks. A merge that also deletes the branch is done and says it failed.
- **Do not let one of the swarm's pull requests merge by itself later** ("when checks succeed") with a
  squash or a rebase: an agent could turn it to `main` before. Without those two the server refuses it.
- On a processor one task is at the model at a time, and one task in a few takes an hour.
- A rented machine that somebody restarts has lost the timer that stops it.
- `make engine-lane` and `deploy/k8s/` serve one repository each.
- Submodules arrive as empty folders, files of git-lfs as pointers.
- The roles `review` and `triage` get the same work as the others: a task that changes no
  file ends red.
