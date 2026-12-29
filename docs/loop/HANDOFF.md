# Handoff — where the product round stands

Rewritten every turn, under 40 lines. The charter is `PRODUCT.md` (P0–P8); the
finish round before it is closed (`FINISH.md`), and `make finish-check` must still
end `FINISH-CHECK: OWNER 3`, rows F5, F8, F9, when P6 is recorded.

**Now:** P1 to P5 and P7 are recorded on the last code (`9670a65`; only `docs/` and
`eval/reports/` changed since: keep it so, any other change makes every recording stale).
Of P6 the ten-task baseline is left: job `rec6`, started 2026-12-29 20:37 UTC, about five
hours. When it ends well: `eval/baseline.json` to `eval/reports/smoke/2026-12-29/`, the
side-by-side report, `make start`, both checks, then P8 (state, release notes, OWNER_STOP,
pull request #4's description, one notification). When the machine was restored in between:
start it again (`docs/loop/logs/rec6.sh`: Q13 through `finish_step.sh`, wrapped in
`finish_record.sh` as "P6 the ten-task baseline again").

**The verdict:** `make product-check 2>/dev/null`, last line.

**How to run a step of verify-integration:** `docs/loop/logs/vi.sh '<regex>'` is this
machine's wrapper (git-ignored; rebuild it from D-093), started with
`scripts/finish_job.sh start vi -- …`; the job outlives a restart of the session.

**Traps:**
- After a restart of the session the proxy's port changes and the Docker daemon
  keeps the old one: stop `dockerd`, then `make finish-up`.
- Disk: about 70 GB in all. `docker builder prune -f` gives back the most.
- The lite smoke takes the full spine down on the way: `make finish-up` after it.
- `make swarm` without `HOSTPORTS=1` recreates the spine here (Docker does not
  forward ports of internal networks), and OpenBao forgets everything.
- The suites want pgvector: container `finish-test-pg` on port 55432, one
  database per shard (`swarm_a` to `swarm_d`), four pytest processes: 4 min.
- L2.3 adds the embeddings extra to `.venv`: `uv sync --frozen --group agent --group
  dev --extra orchestration` afterwards.
- A step that passes in seconds: read what it did (D-102).
- `make ci-local` wants the pinned `uv` 0.11.32 first on PATH.
- Give real tasks to a sample that no proof has touched: the probes of
  `product_proofs.sh sealed` fail in an agent's container, where the network answers.
- A required status alone is no gate: the bot's token can post any status (P2).
