LANE-C: READY

# Handoff of lane C

The post is `CHARTER.md`; the verdict is `make lane-c-check 2>/dev/null`, whose last line is the
first of this file. It decides from the results in `product-evidence.tsv` and the logs in
`proofs/`, and they count only for the code they ran on: any later change of code makes them stale,
also a merge into another branch, where the lane that merges records its own.

**Now:** closed. C1 to C6 have one commit a row, and C1, C3, C4 and C6 small repairs after it: from
holding the guides against the code, and from reading what the first recorded proofs printed. What
changed the code was read by a reader with fresh context before its commit; three single lines took
up what that reader had proposed, and were tested but not read again (`scripts/plain_text.py`, the
marks `@-` and `~~`; `scripts/publish.sh`, `&amp;` on the terminal).

**To record it again**, on a started swarm (`make start`), one after the other:
- `scripts/lane_c_proofs.sh record private-address sync publish one-repository two-repositories
  selftest report`: about an hour and a half on 4 processors without a GPU. `scripts/lane_c_proofs.sh
  clear` takes the four repositories out that it makes.
- the tests, with a Postgres and a NATS of their own, and `make ci-local`, by `scripts/finish_record.sh
  docs/loop/lane-c/product-evidence.tsv "<name>" -- <command>`; the names stand in
  `scripts/lane_c_check.sh`. Not while `make ci-local` writes the lock exports anew (its first
  minute): what ends then is recorded as `-dirty` and does not count.

**Resume:** `git checkout feature/repos`; `UV_PYTHON=3.12 uv sync --frozen --group agent
--group dev --extra orchestration`; `make finish-up` where the machine came back empty, `make start`.
A cloud session's clone follows `main` alone, and the check then finds no pushed commit: `git config
--add remote.origin.fetch '+refs/heads/feature/repos:refs/remotes/origin/feature/repos'`, `git fetch`.

**For the other lanes:** the last section of `LEDGER.md` says what lanes A, B, D and G need to know,
with the steps for the real GitHub.

**Not verified:**
- the run against the real GitHub: lane G's, with the steps in `LEDGER.md`. Everything about GitHub ran
  against stand-ins on this machine: a git server that asks for a login, and one that answers as
  GitHub's API does, in the tests and in one trial from an issue to its comment
- a Mac: all scripts parse under bash 3.2.57, which was built here for that; none has run on a Mac
- Podman: everything here ran with Docker
- a graphics card: the model ran on the processor
