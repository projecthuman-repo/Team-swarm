LANE-D: OPEN 8

# Lane D — handoff

The charter is `CHARTER.md`; the verdict is `make lane-d-check`, whose last line is the
first line here. The machine comes back with `make finish-up` (traps: `../HANDOFF.md`).

**Now:** D0 and D4 (the canon) are committed; D1 (toolchains), D2 (services) and D5 (Forgejo)
are written and in review.

**For lane A, when it folds this in:** `scripts/help.sh` reads only the `Makefile`, so
`make help` does not show targets of `mk/*.mk`.
