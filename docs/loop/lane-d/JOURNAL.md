# Lane D — journal

Append-only, one line per turn: time · row · what was done · evidence · next.
- 2026-12-29T23:08Z · D0 · runtime restored with `make finish-up` (the first try stopped at a host the network refused: `pkg-containers.githubusercontent.com`; allowed since), the lane's files and `make lane-d-check` written, a second reader found 17 defects in it (three ways to READY without the proof among them), all repaired and held by tests · `make lane-d-check`: OPEN 8 · next: record `D0 tests`, D1
- 2026-12-30T00:56Z · D4 · `conventions/canon.toml` with ten decisions, the gate's stage `canon` and the model's guidance; four readings by a second reader found 30 ways past it or into a hang (YAML aliases, dotted TOML keys, Dockerfile quoting, moves between files), all repaired and held by 236 tests, 13,769 real manifests read without an exception · the older suites on this commit's tree alone: 1660 passed, 23 skipped (they want a database or a registry) · next: record D4, D1
