# Ledger of lane C

What was added, what was extended, and how each thing goes back to what it was. Nothing
of 4.4 is removed. Lane A folds it into `docs/loop/LEDGER.md`.

| what | how | row — and what restores it |
|---|---|---|
| `Makefile`: `-include mk/*.mk` as the last line | extended | C0 — every lane adds the same line |
| `mk/lane-c.mk`, `scripts/lane_c_check.sh`, `tests/test_lane_c_check.py`, `docs/loop/lane-c/` | generated (new) | C0 |
| `scripts/help.sh` lists the targets of `mk/*.mk` too | extended | C0 — the first seven lines are as they were |
| `make add-repo` adds beside the first repository, does not displace it | extended (new default) | C1 — `SWARM_REPOS_AT_ONCE=0` in `deploy/.env`: one active repository, adding switches, as 4.4 |
| `agent/repos.py`, `scripts/repos_lib.sh`, `scripts/repos.sh`, `tests/test_lane_c_repos.py`, `tests/test_lane_c_commands.py` | generated (new) | C1 |
| `make repos`, `make remove-repo NAME= [DATA=delete]` | generated (new) | C1 |
| the first place is kept: the four agents stay with the repository they were started for (`deploy/.local/first-repo`), whatever a later shell names; `make start` and `make swarm` give it away, and not while tasks wait for them; `make swarm`, `engines`, `codex-engine`, `chat` for another one are refused | generated (new), new default | C1 — `SWARM_REPOS_AT_ONCE=0`: the shell's `FORGEJO_REPO` wins at every command, as 4.4; with one repository there is one answer |
| `inject`, `ingest`, `dlq`, `dlq-replay`, `escalation` read `FORGEJO_OWNER` of `deploy/.env` | repaired | C1 |
| `task`, `status`, `results`, `inject`, `escalation`: `REPO=<name>`, default the one used last | extended | C1 — with one repository there is one answer, 4.4's; an `inject` before any was added names none, as 4.4 |
| `Task` message: `repo` = 16, `queue` = 17; `agent/gen/` generated again | extended | C1 — empty for the first repository, whose subjects stay `swarm.tasks.<role>` |
| `deploy/.local/compose.repos.yaml`: the containers of each further repository | generated (at run time, git-ignored) | C1 — with one repository it holds three variables of `chat-ingress` (`FORGEJO_OWNER`, `FORGEJO_REPO`, `SWARM_REPOS`) and no service; left out, as `deploy/.env` is, where `SWARM_DOTENV_IGNORE` names that (the suite) |
| another `FORGEJO_OWNER` than before (`deploy/.local/owner`) is refused by `make start`, `make swarm` and `make add-repo` while further repositories are served, or while tasks of the owner before wait | generated (new) | C1 — `SWARM_REPOS_AT_ONCE=0`: as 4.4 |
| `make add-repo` counts every task that waits for the four agents before it gives their place away, and starts Postgres alone to ask where nothing runs | extended | C1 — none waits: as 4.4 |
| `make results` knows a repository that came from an SSH address; `make forgejo-gates` by hand is for the first repository; the escalation lane works on that one's own image; `make task` opens no issue in a repository that nobody works for | repaired | C1 |
| `make status` does not name a failed task as waiting for a human whose repository `make remove-repo DATA=delete` took away | extended | C1 — none was: as 4.4 |
| `make status` counts and lists one repository's tasks when several are served, and says how many the others have | extended | C1 — with one repository as 4.4 |
| `make add-repo` waits only for the tasks of the repository it is asked for | extended | C1 — `SWARM_REPOS_AT_ONCE=0`: for those of the active one, and refused with the way out where the new one has tasks that only its own worker reads |
| the workflow `swarm-gates.yaml` of a new repository asks `${GATE_CHECKER:-gate-checker}` | extended | C1 — unset, the address is 4.4's |
| `ingest/forgejo_issue_sync.py` reads every served repository; `make ingest` and `make ingest-container` read the active one, not always `swarm/sandbox-repo` | extended, repaired | C1 — `SWARM_REPOS` unset: `FORGEJO_REPO` alone |
| a failed task's needs-human issue is opened in the task's own repository; where Forgejo has that no more, where 4.4 opened all of them | repaired | C1 |
| `make escalation` serves the active repository, on its image, not always `swarm/sandbox-repo` | repaired | C1 — `FORGEJO_REPO=sandbox-repo make escalation` |
| the morning's lessons are read from the issue in the task's own repository, and only where the issue names the task (`scripts/triage_lessons.py`) | repaired | C1 — a row without a repository: as 4.4 |
| the server refuses the bot a merge into `main`, not only a push (`deploy/forgejo/pre-receive-swarm-human.sh`, installed by `make forgejo-gates`, `make start`, `make add-repo`) | generated (new), repaired | C1 — a human's rights are as they were |
| `make dlq-replay` gives a task back to the repository its row names, and refuses one that is not served | extended | C1 — `SWARM_REPOS` unset: as 4.4 |
| `make add-repo` starts a running chat container anew when the first repository changes, as it does the engines | extended | C1 |
| `make start`: a further repository whose image or local check fails has no containers and is named by `status` and `repos`; the first one's failure ends the command as in 4.4 | generated (new) | C1 |
| `make add-repo` takes a copy that it made in this very run away again when no image can be made for it, so that the next run takes the mended commit | repaired | C1 — a copy that was there before stays: as 4.4 |
| `make add-repo`: when the target image does not start at all, it says so instead of calling the base red | repaired | C1 |
| `SWARM_REPOS_AT_ONCE`, `SWARM_REPO_WORKERS` (a user's), `SWARM_REPO_KEY`, `SWARM_REPOS` (set by the scripts) | generated (new) | C1 — `.env.example` |
| `make add-repo SRC=<address>` reads a private repository, by http(s) or SSH, with this machine's own git or `gh` login | extended | C2 — a public one is read without a login, as in 4.4 |
| `make sync` brings the source's new commits in where a swarm runs; `make sync REPO=` always, `make sync GROUPS=… EXTRAS=…` never | extended | C2 — `GROUPS="agent dev"`, no started swarm, or no `mk/lane-c.mk`: 4.4's `uv sync` |
| `scripts/source_lib.sh`, `scripts/sync.sh`, `scripts/forgejo_sync.py`, `tests/git_host.py`, `tests/test_lane_c_sync.py`, `tests/test_lane_c_gate.py` | generated (new) | C2 |
| the branches `sync/main`, `sync/integration`, `sync/image`, `sync/source` in a copy, `settle/…` that a human pushes there; the notes `deploy/.local/branch/`, `source-at/`, `image-of/`, `offered/` | generated (at run time) | C2 — the branches are gone when merged, the notes with `make remove-repo DATA=delete` |
| `scripts/target_build.sh`: `TARGET_BRANCH` and `TARGET_COMMIT`, the branch and the commit an image is made from, with the caches of `integration` beside | extended | C2 — unset: `integration`, as 4.4. Lane D owns the file |
| `agent/merged_lockfiles.py`; `prepare_dependencies(lockfiles=)`, `ci_sandbox` and `ci_checker`: the check of a pull request the bot did not open looks for the dependencies of the merge | generated, extended | C2 — the bot's own, and a first lockfile that no image has the cache of: as 4.4 |
| `deploy/forgejo/pre-receive-swarm-human.sh`: the bot may not push `sync/…` or `settle/…`, and the checker may not merge into `main` either | extended, repaired | C2 — a human's rights are as they were |
| `deploy/forgejo/reference-transaction-swarm-human.sh`: `main` and `integration` are not deleted or renamed away over the API, `sync/main` and `sync/integration` not before they are merged | generated (new), repaired | C2 — git's own housekeeping goes on; an administrator takes the file out of the repository's `hooks/` to do it by hand |
| `agent/ci_checker.py` looks again, after the check, into which branch the pull request goes | repaired | C2 — one that stays with `integration`: as 4.4 |
| every script that reads `scripts/product_lib.sh` drops the `GIT_…` that a hook or an alias of git's sets | repaired | C2 |
| `make add-repo` runs no hook of this machine's in its own clone | extended | C2 |
| the notes `deploy/.local/settled/` | generated (at run time) | C2 — `make remove-repo DATA=delete` |
| `scripts/plain_text.py`: titles that call nobody and close nothing | generated (new) | C2, C3 |
| `make publish [REPO=] [BRANCH=swarm/…] [UNPUSHED=yes]`; `scripts/publish.sh`, `scripts/swarm_publish.py`, `tests/test_lane_c_publish.py` | generated (new) | C3 |
| `make github-issues [OFF=1]`; `ingest/github_issues.py`, `ingest/as_shown.py`, `scripts/github_issues.sh`, `deploy/compose.github.yaml`, `tests/test_lane_c_github.py` | generated (new) | C4 — off until it is given a token |
| `tier:` labels with a space or a sign in them no longer stop the relay: they are not taken for a tier | repaired | C4 |
| the table `task_reports`: `db/migrations/020_task_reports.sql`, `db/schema.sql`, a row in `docs/RUNBOOK.md` | generated (new) | C4 |
| `ingest/forgejo_issue_sync.py`: an issue may bring its own `ext_id`, and then `ingest(issues, "<owner>/<name>")` is told whose it is | extended | C4 — Forgejo's have none: as 4.4 |
| `deploy/Containerfile.ingest` has `scripts/swarm_status.py` as well | extended | C4 |
| `GITHUB_HOST`, `GITHUB_POLL_S`, `GITHUB_PROXY`, `GITHUB_API_URL` (a user's), `GITHUB_HOMES` (set by the script) | generated (new) | C4 — `.env.example` |
| `make start`, `make status`, `make add-repo`, `make remove-repo` each ask `scripts/github_issues.sh` once | extended | C4 — silent while it is off |
| `make selftest [KEEP=1] [OFF=1]`; `scripts/selftest.sh`, `scripts/selftest_lib.sh`, `tests/test_lane_c_selftest.py` | generated (new) | C5 |
| `make start` ends the other image builds when one fails | repaired | C5 — a build that works: as 4.4 |
| the compose project `swarm-selftest`, the images `…:selftest`, the volume `swarm-selftest-lock`, `deploy/.local/selftest/` | generated (at run time) | C5 — taken away at the end of the run, however it ends; after `KEEP=1` by `OFF=1` or the next run |
| `make clean` leaves the volume `swarm-selftest-lock` alone, by which one self-test runs at a time | extended | C5 — there is none unless `make selftest` runs: as 4.4 |
| `make report`; `scripts/report.sh`, `deploy/.local/report.txt` | generated (new) | C5 |
| `make conformance [KIND=] [NAME=]`; `scripts/conformance.py`, `conventions/extensions.d/lane-c.toml` and `task-source.github.json`, `docs/EXTENDING.md`, `tests/test_lane_c_contracts.py`, `tests/test_lane_c_conformance.py` | generated (new) | C6 — reads and runs checks, changes nothing |

## For the lanes that merge this

**Lane A.**
- `docs/REPOSITORIES.md`, `docs/GITHUB.md` and `docs/EXTENDING.md` are new. In `docs/USER_GUIDE.md`
  the section on `make add-repo` still says "or a public URL" and that a repository takes the place
  of the one before; `README.md` line 26 says "or a public URL" too.
- `docs/TROUBLESHOOTING.md`, the row `cannot clone … without a credential`: that message is gone.
  Now it reads `cannot read … with this machine's own git or gh login`, with the reason git gave.
- `scripts/help.sh` and the last line of the `Makefile` are changes every lane may have made.
  `scripts/clean.sh` has one line of this lane's (the volume `swarm-selftest-lock`).
- Faults of 4.4 that are repaired here, for the release notes: `make ingest` and `make escalation`
  always served `swarm/sandbox-repo`; the issue of a failed task was opened in the active repository
  instead of its own; the bot could merge into `main` through Forgejo's API, by itself, through the
  checker, or by turning a pull request's base or renaming a branch; a `tier:` label with a space
  stopped the relay; commands on the machine itself did not read `FORGEJO_OWNER` of `deploy/.env`;
  a task's own pull request could pass as its triage issue.
- Seen in 4.4 and left alone: `scripts/images.sh models` says "as recorded" for a line of
  `deploy/models.lock` that has a space where the tab belongs (a verify step, not this lane's to
  edit); some scripts look containers up by a part of their name (`ps -qf name=postgres`:
  `forgejo_provision.sh`, `model_server.sh`, the smokes, the Makefile's `migrate`), which finds
  another project's as well; the copy that the self-test runs asks by compose's labels instead;
  `make doctor` prints "settings:" with nothing below it once `deploy/.env` has both of them.

**Lane B.** The opt-in engines and `deploy/k8s/` serve the first repository only. The sections of
`docs/EXTENDING.md` on engines, routes and providers say what 4.4 has; yours to complete.

**Lane D.** `scripts/target_build.sh` takes `TARGET_BRANCH` and `TARGET_COMMIT`, and a second tree beside
the first for the caches of `integration`. The checker looks for the dependencies of the merge's own
lockfiles (`agent/merged_lockfiles.py`). The sections of `docs/EXTENDING.md` on toolchains, services
and check stages say what 4.4 has; yours to complete.

**Lanes B and D.** `make conformance` refuses a file of `conventions/extensions.d/` with other
top-level keys or without an `[[extension]]`, an option after `make` in a `check`, and a word there
that is no make target.

**Lane G.** Nothing here has met the real GitHub. With a private test repository of yours, after
`make start` and `gh auth login`:
1. `make add-repo SRC=https://github.com/<owner>/<repository>`, then the same by its SSH address with
   another `NAME=`: both read it, and `grep -r <the token> deploy/` finds nothing.
2. A new commit there, then `make sync REPO=<name>`: it is on `main` and, after the check, on `integration`.
3. `make task REPO=<name> TITLE="…"` to its merge, then `make publish REPO=<name>`: a branch
   `swarm/integration` and one pull request there; its default branch is as it was.
4. `make github-issues` with the fine-grained token that `docs/GITHUB.md` describes, an issue there with the label `swarm-ready` and a role's
   label: it becomes a task within a minute or so, and one comment tells how it went, with the pull
   request's address. `make github-issues OFF=1` ends it, and the token is gone from OpenBao.
