# Context-management policy (v4.1 T6.4)

Rationale: **context rot** — model reliability degrades as input grows,
even well inside a 256K window. Every mechanism below exists to keep
working context small and grounded.

| Need | Mechanism |
|---|---|
| Shrink tool/JSON traffic | Headroom compaction (proxy sidecar, `HEADROOM_ENABLED=1`) |
| Remember durable facts | structured note-taking via `lessons` (tagged; see T0.2). Hybrid search: full-text plus dense vectors from the inference server's `/v1/embeddings` (`EMBEDDING_BACKEND=api`, the default; fastembed and sentence-transformers are in-process options). A lesson is dense-matched only against vectors written by the same embedder; everything else is still found by text |
| Hand off to a sub-agent / verifier | Valkey hand-off store, compressed in flight by the Headroom proxy (`agent/shared_context.py` → `handoff:<task_id>`, TTL `MAX_TASK_WALL_S`) — diff + spec only, never the author conversation |
| Hand off large artifacts | SeaweedFS + `spec_ref` (store the blob, pass the reference) |
| Repo knowledge | bounded retrieval pack (`agent/context_pack.py`): files + signatures under a hard cap (`CONTEXT_PACK_TOKENS`); similar-snippet retrieval is banned (degrades results up to 15%) |

aider-specific caps:

- the repo map: aider chooses its size itself, 1024 to 4096 tokens by the
  model's window. `AIDER_MAP_TOKENS` (`.env.example`) changes it for an agent
  run on the host; the containers do not get it. The map is a directory, not
  a copy of the code.
- `CONTEXT_PACK_TOKENS=2000` — retrieval pack hard cap.

If a task seems to need more context than the caps allow, that is a
decomposition signal (see orchestration.md), not a reason to raise caps.
