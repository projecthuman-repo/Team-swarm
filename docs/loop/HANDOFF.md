# Handoff — 4.4.0 is closed

The product round (P0–P8, `PRODUCT.md`) is closed: `STATE.md`, `OWNER_STOP.md`,
`close-4.4.0.txt`. `feature/code-quality` is frozen. Its last commit changes only `README.md`,
so the checks call the recordings stale there (D-115): expected.

**Now:** release 4.5.0, led by this session on `feature/phc-fit`, from the commit that closed
4.4.0: `lane-a/HANDOFF.md`, `lane-a/CHARTER.md`, `lane-a/STATE.md`.

**To lanes B and C:** where to store the hosted key and the GitHub token: `lane-a/HANDOFF.md`.

**Traps of this machine:**
- After a restart of the session the proxy's port changes and the Docker daemon keeps the old
  one: stop `dockerd`, then `make finish-up`; `FETCH_PROXY` stays 46480, the forwarder's.
- Disk: about 70 GB in all. `docker builder prune -f` gives back the most.
- The lite smoke takes the full spine down on the way: `make finish-up` after it.
- `make swarm` without `HOSTPORTS=1` recreates the spine here (Docker does not
  forward ports of internal networks), and OpenBao forgets everything.
- The suites want pgvector: container `finish-test-pg` on port 55432, one
  database per shard (`swarm_a` to `swarm_d`), four pytest processes: 5 min.
- L2.3 adds the embeddings extra to `.venv`: `uv sync --frozen --group agent --group
  dev --extra orchestration` afterwards.
- A step that passes in seconds: read what it did (D-102).
- `make ci-local` wants the pinned `uv` 0.11.32 first on PATH.
- Give real tasks to a sample that no proof has touched: the probes of
  `product_proofs.sh sealed` fail in an agent's container, where the network answers.
- A required status alone is no gate: the bot's token can post any status (P2).
- `README.md` counts as code for the checks: changing it makes every recording stale.
