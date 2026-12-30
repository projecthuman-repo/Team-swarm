LANE-D: OPEN 7

# Lane D — handoff

The charter is `CHARTER.md`; the verdict is `make lane-d-check`, whose last line is the
first line here. The machine comes back with `make finish-up` (traps: `../HANDOFF.md`).

**Now:** D0 to D5 are committed; D3's eight shapes are proved without a server. Next: each on
the running swarm (`scripts/finish_record.sh docs/loop/lane-d/evidence.tsv "D3 <shape>" --
./scripts/lane_d_shapes.sh <shape>`), D6 (Kubernetes), D7.

**For lane A, when it folds this in:** `scripts/help.sh` reads only the `Makefile`, so
`make help` does not show targets of `mk/*.mk`.
