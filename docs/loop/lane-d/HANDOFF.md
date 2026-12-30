LANE-D: OPEN 7

# Lane D — handoff

The charter is `CHARTER.md`; the verdict is `make lane-d-check`, whose last line is the
first line here. The machine comes back with `make finish-up` (traps: `../HANDOFF.md`).

**Now:** D0, D1 (toolchains), D2 (services), D4 (the canon) and D5 (Forgejo 15) are committed.
Next: the running server moves to 15 and F4's and P2's proofs are recorded on it, with D2's
proof on a pull request; then D3 (the shapes, on the running swarm), D6 (Kubernetes), D7.

**For lane A, when it folds this in:** `scripts/help.sh` reads only the `Makefile`, so
`make help` does not show targets of `mk/*.mk`.
