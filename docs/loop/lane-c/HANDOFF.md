LANE-C: OPEN 8

# Handoff of lane C

Rewritten every turn, under 60 lines. The post is `CHARTER.md`; the verdict is
`make lane-c-check 2>/dev/null`, whose last line is the first of this file.

**Now:** C1 to C6 are committed and pushed, one commit a row, each read by readers with fresh
context before it. Next: the live proofs (`scripts/lane_c_proofs.sh record <name>…`) and the tests,
recorded on the last commit, because any change of the code makes a result stale.

**The network** has every host that the rows need since 2026-12-30 (`STATE.md`).

**Resume:** `git checkout feature/repos`; `UV_PYTHON=3.12 uv sync --frozen --group agent
--group dev --extra orchestration`; `make finish-up` where the machine came back empty, `make
start`; then the row the last line of `JOURNAL.md` names.

**For the other lanes:** the last section of `LEDGER.md` says what lanes A, B, D and G need to know,
with the steps for the real GitHub.

**Not verified:**
- the run against the real GitHub: lane G's, with the steps in `LEDGER.md`
- a Mac: all scripts parse under bash 3.2.57, which was built here for that; none has run on a Mac
- Podman: everything here ran with Docker
