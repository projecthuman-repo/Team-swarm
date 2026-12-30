# Handoff — where the product round stands

Rewritten every turn, under 40 lines. The charter is `PRODUCT.md` (P0–P8); the
finish round before it is closed (`FINISH.md`), and `make finish-check` must still
end `FINISH-CHECK: OWNER 3`, rows F5, F8, F9, when P6 is recorded.

**Now:** the owner had the bot's token taken off every command line (D-113, 2026-12-30), so
every recording is done again on that commit: `docs/loop/logs/recall.sh` (ci-local, P1 to P5,
the suite, the short steps), then `rec4.sh`, the walkthrough. **Q13 is lane Q's** (D-112): do
not start it before P7 is recorded. Then the side-by-side report, `make start`, both checks,
P8. After P8: `docs/loop/lane-a/CHARTER.md`, branch `feature/phc-fit` from the closing commit.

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
