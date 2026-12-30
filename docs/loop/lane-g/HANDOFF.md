LANE-G: OPEN 9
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

Commits, seconds and cost: `evidence.tsv`.

## For lane A

1. **Merge this lane's fixes into 4.5.0, better into 4.4.0:** F-1 to F-9 in `JOURNAL.md`.
   Without F-1 `make start` refuses on every GitHub codespace; without F-9 the hosted fallback
   fails on nearly every answer; F-2 closes generated secrets that were open to all users of
   the machine. `git diff f9aa69a feature/codespace -- . ':(exclude)docs/loop'` is all of it.
2. **A-1 to A-20 in `JOURNAL.md`,** not fixed here. First A-1: `make start` can write the
   swarm's tables into a database of the user's own.
3. `README.md:55` and `docs/RELEASE_NOTES-4.4.0.md:38` still say "never run" (A-19).

## Not proven in part one

- A second try or a repair by the local model: each walkthrough's task was merged at once.
- The local check on the escalation's pull request: it judges the active repository only, and
  the step works in the sample repository.
- A-13, and what A-18 would save: read, not run.

## Spent

11.1 core hours of the 16 of part one, 0.11 USD of the owner's API credit (as the SDK reports
it), no `login` run. What is left for part two: 48 core hours, 39.89 USD, 10 `login` runs.
