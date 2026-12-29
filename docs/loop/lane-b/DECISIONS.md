# Lane B — decisions

Newest last. `LB-<n>`; lane A folds them into `docs/loop/DECISIONS.md`.

## LB-1 — the lane's check is the product check's shape, with its own tables

`scripts/lane_b_check.sh` sources `scripts/finish_lib.sh` as the two checks before it do: a row is
closed by files, recorded results and git, never by `STATE.md`. Its tables live in
`docs/loop/lane-b/` (`evidence.tsv`, `blocked.tsv`, `OWNER_STOP.md`), so no other lane's check reads
or changes them. Code is what the product round calls code (D-104 b), so a change under `eval/packs`
makes a result stale too. Only the four live proofs may wait for the owner, each under a key of its
own: one that never ran on a block that kept it from running, one that failed on a file with three
written attempts. A test, a gate or a document that is missing is always work here. The first line of
`HANDOFF.md` is part of row B7: `scripts/lane_b_check.sh --handoff` writes the line that is due once
what is here is committed and pushed, so one commit is enough.

## LB-2 — `make help` reads the included files too

Every lane's targets live in `mk/*.mk`, and `scripts/help.sh` read the `Makefile` alone, so none of
them would have been listed. It now reads both. The tests that look for documented targets still read
only the `Makefile` (they may not be edited), so `README.md` and `docs/RUNBOOK.md` cannot name a
lane's target until lane A decides how; `docs/PACKS.md` and `docs/HOSTED_ENGINES.md` are not read by
those tests, and a test of this lane checks their targets instead.

## LB-3 — `ENGINE` and `PACK` keep their meaning for the older targets

The `Makefile` already sets `ENGINE ?= mini` and `PACK ?= …` for the evaluation. The lane's targets
therefore will take these two only when they were typed (`$(origin …)`), so `make pack FILE=x` without
`ENGINE=` never means `mini`.
