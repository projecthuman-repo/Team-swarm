# Lane C — state

The rows are those of `CHARTER.md`; whether one is closed is decided by `make lane-c-check`,
never by this table. Branch `feature/repos`, from `origin/feature/code-quality` at `1a99134`.

| row | what | state | where |
|---|---|---|---|
| C0 | the check, the loop's files | code and tests committed, not recorded | `scripts/lane_c_check.sh`, `mk/lane-c.mk` |
| C1 | several repositories at once | code, tests and the repairs after the last readers | `agent/repos.py`, `scripts/repos_lib.sh`; DECISIONS LC-2 to LC-4, LC-6 to LC-8 |
| C2 | GitHub, in | code and tests | `scripts/source_lib.sh`, `scripts/sync.sh`, `scripts/forgejo_sync.py`; LC-5, LC-9 |
| C3 | GitHub, out | code and tests | `scripts/publish.sh`, `scripts/swarm_publish.py`; LC-10 |
| C4 | issues and results on GitHub | code and tests | `ingest/github_issues.py`, `ingest/as_shown.py`, `scripts/github_issues.sh`; LC-11 |
| C5 | proof from any machine | code and tests | `scripts/selftest.sh`, `scripts/selftest_lib.sh`, `scripts/report.sh`; LC-12 |
| C6 | extending | code and tests | `scripts/conformance.py`, `docs/EXTENDING.md`, `conventions/extensions.d/`; LC-13 |
| C7 | close | open: the live proofs, the evidence on the last commit | `scripts/lane_c_proofs.sh` |

## Machine

4 processors, 15 GB of memory, 61 GB of disk free, no GPU, Docker client 29.10.2 without a
running daemon. uv 0.11.32 with Python 3.12 (`UV_PYTHON=3.12`); no shellcheck, no syft.
The suite on the untouched code, without Postgres: 1,151 passed, 296 skipped (539 s).
The hosts that this session needs were tested on 2026-12-30: `data.forgejo.org`,
`registry.ollama.ai` with its file host, `deb.debian.org`, `pkg-containers.githubusercontent.com` answer;
`code.forgejo.org` was refused, and the owner allowed it the same night. `codeberg.org` answers 429 to
this address; nothing here needs it.
