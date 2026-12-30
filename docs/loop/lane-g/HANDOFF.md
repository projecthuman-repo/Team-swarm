LANE-G: OPEN 7
part one of two

# Handoff of lane G

The post is `CHARTER.md`; the first line above is the last line of `make lane-g-check`. Open
are the rows of part two only (G4 to G10): they need release 4.5.0.

**Resume:** when `origin/feature/phc-fit` holds `docs/loop/phc-fit/READY`, the owner pastes the
post again. Then: this file, `make lane-g-check`, and G4. If the codespace was stopped, Docker
is empty again: "Docker's data on /tmp" in `STATE.md`, then `make start`.

## Proven in part one, on 4.4 as `feature/code-quality` held it at f9aa69a, with this lane's fixes

| row | what | evidence |
|---|---|---|
| G0 | `make doctor` on the untouched machine: too small a disk, port 2222 taken | `doctor-4.4-before.log`, `start-4.4-base.log` |
| G1 | from a `git archive` and an empty Docker, by the guide's commands only: the first task merged by the local check, shown by `make results`; stop, start | `walkthrough-4.4.log` |
| G1 | `make ci-local`, syft's part included | `ci-local-4.4.log` |
| G2 | the real escalation: hand-off, Claude's repair, the sealed gate, `feature/*` on the local Forgejo | `escalation-4.4.log` |
| G3b | F-10: the walkthrough's task merged after 22 min 38 s instead of 29 min 2 s; no load of the model during it instead of five | `context-4.4.log`, `walkthrough-4.4-f10.log`, `ci-local-4.4-f10.log` |

Commits, seconds and cost: `evidence.tsv`.

## For lane A

F-10 pushed at 51c5f75a92f48edbbe5d47a5d73847aa06f10621

1. **Merge this lane's fixes into 4.5.0:** F-1 to F-10 in `JOURNAL.md`; release 4.4.0 closes
   without them. F-10 is what makes a local task faster (`context-4.4.log`); one gap of it is
   open, `make shadow-eval` with the switch off: three lines of the `Makefile`, in the journal.
   Without F-1 `make start` refuses on every GitHub codespace; without F-9 the hosted fallback
   fails on nearly every answer; F-2 closes generated secrets that were open to all users of
   the machine. `git diff f9aa69a feature/codespace -- . ':(exclude)docs/loop'` is all of it.
2. **A-1 to A-20 in `JOURNAL.md`,** for 4.5.0 too; not fixed here, except A-18, which is F-10.
   First A-1: `make start` can write the swarm's tables into a database of the user's own.
3. `README.md:55` and `docs/RELEASE_NOTES-4.4.0.md:38` still say "never run" (A-19).

## Not proven in part one

- A second try or a repair by the local model: each walkthrough's task was merged at once.
- The local check on the escalation's pull request: it judges the active repository only, and
  the step works in the sample repository.
- A-13: read, not run.
- F-10 on a GPU, and with a prompt that does not fit into the window in a real task.

## Spent

11.1 core hours of the 16 of part one, 0.11 USD of the owner's API credit (as the SDK reports
it), no `login` run. G3b took 7.3 core hours of part two's 48. What is left for part two: 40.7
core hours, 39.89 USD, 10 `login` runs.
