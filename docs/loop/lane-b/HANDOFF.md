LANE-B: OPEN 8

Resume here: `docs/loop/lane-b/CHARTER.md` is the post, `make lane-b-check` says what is left,
`JOURNAL.md` ends with the next step. Branch `feature/packs`; one commit per unit
(`lane-b(B<n>): …`), pushed after each.

How a unit is closed: tests, a reader with fresh context that tries to refute the change, commit,
push. A result is recorded on committed code:

    scripts/finish_record.sh docs/loop/lane-b/evidence.tsv "B0 tests" -- <command>

Traps of this machine are in `docs/loop/HANDOFF.md`.
