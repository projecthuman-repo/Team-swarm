LANE-C: OPEN 8

# Handoff of lane C

Rewritten every turn, under 60 lines. The post is `CHARTER.md`; the verdict is
`make lane-c-check 2>/dev/null`, whose last line is the first of this file.

**Now:** code, tests and guides of C1 to C6 are written and read once by reviewers with fresh
context; their findings are repaired, and the repairs are being read (`DECISIONS.md` LC-2 to
LC-13). The working tree is pushed about once an hour to `feature/repos-wip`. Next: the
commits, one for each row, then the live proofs (`scripts/lane_c_proofs.sh`), then the
results, all recorded on the last commit, because any change of the code makes one stale.

**The network** has every host that the rows need since 2026-12-30 (`STATE.md`).

**Resume:** `git checkout feature/repos`; `UV_PYTHON=3.12 uv sync --frozen --group agent
--group dev --extra orchestration`; then the row the last line of `JOURNAL.md` names.

**Not verified:**
- anything on a running swarm in this round
- the run against the real GitHub: lane G's
