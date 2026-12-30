# Lane C — state

The rows are those of `CHARTER.md`; whether one is closed is decided by `make lane-c-check`,
never by this table. Branch `feature/repos`, from `origin/feature/code-quality` at `1a99134`.

| row | what | state | where |
|---|---|---|---|
| C0 | the check, the loop's files | code and tests committed, not recorded | `scripts/lane_c_check.sh`, `mk/lane-c.mk` |
| C1 | several repositories at once | code and tests committed; the two live proofs wait for the network | `agent/repos.py`, `scripts/repos_lib.sh`; DECISIONS LC-2 to LC-4, LC-6 to LC-8 |
| C2 | GitHub, in | being written | DECISIONS LC-5 |
| C3 | GitHub, out | open | |
| C4 | issues and results on GitHub | open | |
| C5 | proof from any machine | open | |
| C6 | extending | open | |
| C7 | close | open | |

## Machine

4 processors, 15 GB of memory, 61 GB of disk free, no GPU, Docker client 29.10.2 without a
running daemon. uv 0.11.32 with Python 3.12 (`UV_PYTHON=3.12`); no shellcheck, no syft.
The suite on the untouched code, without Postgres: 1,151 passed, 296 skipped (539 s).
Refused by this session's network: `data.forgejo.org`, `registry.ollama.ai`,
`deb.debian.org`, `pkg-containers.githubusercontent.com`, `codeberg.org`, `code.forgejo.org`: Forgejo, the
models and the image builds need them, so every proof on a running swarm waits for them.
