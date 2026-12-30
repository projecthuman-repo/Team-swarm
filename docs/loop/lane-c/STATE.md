# Lane C — state

The rows are those of `CHARTER.md`; whether one is closed is decided by `make lane-c-check`,
never by this table. Branch `feature/repos`, from `origin/feature/code-quality` at `1a99134`.

| row | what | state | where |
|---|---|---|---|
| C0 | the check, the loop's files | committed | `scripts/lane_c_check.sh`, `mk/lane-c.mk`; LC-1 |
| C1 | several repositories at once | committed | `agent/repos.py`, `scripts/repos_lib.sh`, `scripts/repos.sh`; DECISIONS LC-2 to LC-4, LC-6 to LC-8 |
| C2 | GitHub, in | committed | `scripts/source_lib.sh`, `scripts/sync.sh`, `scripts/forgejo_sync.py`; LC-5, LC-9 |
| C3 | GitHub, out | committed | `scripts/publish.sh`, `scripts/swarm_publish.py`; LC-10 |
| C4 | issues and results on GitHub | committed | `ingest/github_issues.py`, `ingest/as_shown.py`, `scripts/github_issues.sh`; LC-11 |
| C5 | proof from any machine | committed | `scripts/selftest.sh`, `scripts/selftest_lib.sh`, `scripts/report.sh`; LC-12 |
| C6 | extending | committed | `scripts/conformance.py`, `docs/EXTENDING.md`, `conventions/extensions.d/`; LC-13 |
| C7 | close | the guides are written; the evidence is recorded on the last commit | `docs/REPOSITORIES.md`, `docs/GITHUB.md`, `scripts/lane_c_proofs.sh`, `product-evidence.tsv` |

## Trials on the swarm that ran here, 2026-12-30, before the results that count

Every live proof passed once on code that was not committed yet, or not the last: the two
repositories twice. Besides them, an issue on a server that stood in for GitHub (this machine's
own, not GitHub): labelled `swarm-ready` and `role:backend`, it was a task within seconds, the
model solved it, the local check merged it, and one comment went back, "A pull request is open",
then changed to "Merged". A wrong token was refused before. The token stood in
`deploy/.secrets/github.token` and in no container's settings, and `OFF=1` took it away.

## Machine

4 processors, 15 GB of memory, 61 GB of disk free, no GPU, Docker client 29.10.2 without a
running daemon. uv 0.11.32 with Python 3.12 (`UV_PYTHON=3.12`); no shellcheck, no syft.
The suite on the untouched code, without Postgres: 1,151 passed, 296 skipped (539 s).
The hosts that this session needs were tested on 2026-12-30: `data.forgejo.org`,
`registry.ollama.ai` with its file host, `deb.debian.org`, `pkg-containers.githubusercontent.com` answer;
`code.forgejo.org` was refused, and the owner allowed it the same night. `codeberg.org` answers 429 to
this address; nothing here needs it.
