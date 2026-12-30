LANE-C: OPEN 8

# Handoff of lane C

Rewritten every turn, under 60 lines. The post is `CHARTER.md`; the verdict is
`make lane-c-check 2>/dev/null`, whose last line is the first of this file.

**Now:** the code and tests of C0 and C1 are committed, each read by reviewers with fresh
context; the design is in `DECISIONS.md` (LC-2 to LC-8). C2 is next. Any change of the code makes a recorded result stale, so the results are
recorded once, on the last commit: until then every row reads open.

**Waits for the network:** six hosts are refused in this session (`STATE.md`). Code and
tests that need no running swarm come first, then one request for the hosts, then the proofs.

**Resume:** `git checkout feature/repos`; `UV_PYTHON=3.12 uv sync --frozen --group agent
--group dev --extra orchestration`; then the row the last line of `JOURNAL.md` names.

**Not verified:**
- anything on a running swarm in this round
- the run against the real GitHub: lane M's
