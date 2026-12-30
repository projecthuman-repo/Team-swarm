LANE-D: OPEN 7

# Lane D — handoff

The charter is `CHARTER.md`; the verdict is `make lane-d-check`, whose last line is the
first line here. The machine comes back with `make finish-up` (traps: `../HANDOFF.md`).

**Now:** D0 to D5 are committed and were proved, each on its commit; a later commit makes
those rows stale, so all are recorded again on the last one. Next: D6 (Kubernetes), D7.

**For lane A, when it folds this in:**

- `docs/USER_GUIDE.md`, "Removing everything": `./scripts/services.sh down` comes first, and the
  volumes `deploy_check-*` and `deploy_forgejo-kept` belong to what is removed.
- Release note: a repository added under 4.4 has a profile without `[canon]`. Built on something the
  canon avoids, it is red when a change adds more of it, until its owner allows it
  (`docs/STACKS.md`, "Changing it"). `SWARM_CANON=0` turns the canon off.
- Release note: the local Forgejo is 15; `FORGEJO_SERIES=11 make start` is the one of before.
- `make help` shows the targets of every `mk/*.mk`.
