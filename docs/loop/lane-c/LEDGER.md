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
| `make add-repo`: when the target image does not start at all, it says so instead of calling the base red | repaired | C1 |
| `SWARM_REPOS_AT_ONCE`, `SWARM_REPO_WORKERS` (a user's), `SWARM_REPO_KEY`, `SWARM_REPOS` (set by the scripts) | generated (new) | C1 — `.env.example` |
