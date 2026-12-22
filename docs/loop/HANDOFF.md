# Handoff — where the finish loop stands

Rewritten every turn, under 40 lines. The charter is `FINISH.md`.

**Now:** F0, F1, F2 and F4 are closed. F3 lacks one proof, `F3 finish-up from
empty`. F5 is under way: the model-free steps pass; the first steps that call
the model are running.

**Next units:** 1. the model steps one at a time, shortest first (estimates in
`HOST.md`); 2. fix what they find, together; 3. on the final code, record all
23 steps; 4. F6, F7, then the owner rows F8 and F9, then F10.

**How to run a step:** `docs/loop/logs/vi.sh '<regex>'` is this machine's
wrapper (git-ignored; rebuild it from D-093): it sets `UV_PYTHON=3.12`, the
venv first on PATH, `LITE_SMOKE_FORGEJO_TOKEN` from
`deploy/.secrets/swarm-bot.token`, the lengthened limits, and calls
`make verify-integration VI=./scripts/finish_step.sh` with `STEPS`. Start it
with `scripts/finish_job.sh start vi -- …`. Commit first: a result on
uncommitted code is marked `-dirty` and never accepted.

**The verdict** is the last line on standard output:
`make finish-check 2>/dev/null`.

**Traps found:**
- After a restore: `make finish-up` (two minutes with the images on disk).
- Disk: about 70 GB in all. `docker builder prune -f` gives back the most; the
  proof `unchanged` needs 8 GB free.
- Docker needs `HOSTPORTS=1` here; the lite smoke finds that out itself and
  takes the full spine down on the way (`make finish-up` after it).
- Never edit code while a step is being recorded; docs are free.
- The suites want pgvector: container `finish-test-pg` on port 55432, one
  database per shard (`swarm_a` to `swarm_d`), four pytest processes: 4 min.
- Codeberg blocks this address; the image comes from `data.forgejo.org`.
