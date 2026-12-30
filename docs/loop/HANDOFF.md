# Handoff — where the product round stands

Rewritten every turn, under 40 lines. The charter is `PRODUCT.md` (P0–P8); the
finish round before it is closed (`FINISH.md`), and `make finish-check` must still
end `FINISH-CHECK: OWNER 3`, rows F5, F8, F9, when P6 is recorded.

**Now:** P1 to P7 are recorded on the code of `b59679f` (D-113). The ten tasks (Q13) run here
since 2026-12-30 06:20 UTC as job `rec6` (`docs/loop/logs/rec6.sh`), about five hours, because
lane Q had pushed nothing (D-112): the first of the two to finish counts. Then: the report
into `eval/reports/smoke/<day>/`, the side-by-side report, the release notes' numbers,
`make start`, both checks, P8 (STATE, OWNER_STOP, pull request #4's description). After P8:
`docs/loop/lane-a/CHARTER.md`, branch `feature/phc-fit` from the closing commit.

**To lanes B and C:** where to store the hosted key and the GitHub token: `lane-a/HANDOFF.md`.

**To lane Q:** take the newest commit of `feature/code-quality` that holds D-113 and the limit in `scripts/forgejo_setup.sh`. A Q13 on
anything earlier, `91c921f`, `08e1695` and `1a99134` included, is stale: the agent's code changed.

**The verdict:** `make product-check 2>/dev/null`, last line.

**How to run a step of verify-integration:** `docs/loop/logs/vi.sh '<regex>'` is this
machine's wrapper (git-ignored; rebuild it from D-093), started with
`scripts/finish_job.sh start vi -- …`; the job outlives a restart of the session.

**Traps:**
- After a restart of the session the proxy's port changes and the Docker daemon keeps the old
  one: stop `dockerd`, then `make finish-up`; `FETCH_PROXY` stays 46480, the forwarder's.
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
