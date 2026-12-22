# Handoff — where the finish loop stands

Rewritten every turn, under 40 lines. The charter is `FINISH.md`.

**Now:** F0 to F9 are done as far as this machine goes. What waits for the owner is
`OWNER_STOP.md`: F5's two long steps, F8, F9. One proof of F3 was not made here,
`F3 finish-up from empty`: it deletes every container, image and volume first, and
the session's permission check refused that without the owner's word. Recorded on
a new machine it needs no deleting (OWNER_STOP.md, step 2).

**The code is frozen** at the commit named in `verify-integration.tsv`. Any change
outside `docs/`, `eval/reports/` and `eval/packs/team-swarm` makes every recorded step
stale, the five-hour baseline (Q13) included. Known and left for that reason: the
help line of `make finish-up` in the Makefile still says "so far".

**How to run a step:** `docs/loop/logs/vi.sh '<regex>'` is this machine's wrapper
(git-ignored; rebuild it from D-093): `UV_PYTHON=3.12`, the venv first on PATH,
`LITE_SMOKE_FORGEJO_TOKEN` from `deploy/.secrets/swarm-bot.token`, the lengthened
limits, then `make verify-integration VI=./scripts/finish_step.sh` with `STEPS`.
Start it with `scripts/finish_job.sh start vi -- …`; the job outlives a restart of
the session. Commit first: a result on uncommitted code is never accepted.

**The verdict** is the last line on standard output:
`make finish-check 2>/dev/null`.

**Traps found:**
- After a restart of the session the proxy's port changes and the Docker daemon
  keeps the old one: stop `dockerd`, then `make finish-up`.
- Disk: about 70 GB in all. `docker builder prune -f` gives back the most.
- The lite smoke takes the full spine down on the way: `make finish-up` after it.
- The suites want pgvector: container `finish-test-pg` on port 55432, one
  database per shard (`swarm_a` to `swarm_d`), four pytest processes: 4 min.
- L2.3 adds the embeddings extra to `.venv`: `uv sync --frozen --group agent --group
  dev --extra orchestration` afterwards.
- A step that passes in seconds: read what it did (D-102).
- `make ci-local` wants the pinned `uv` 0.11.32 first on PATH; the one in `.venv`
  (0.13.7, from an extra) exports the lock differently.
