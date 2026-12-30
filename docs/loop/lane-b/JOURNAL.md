# Lane B — journal

Append-only: `<UTC> · row · what was done · evidence · next`.

- 2026-12-29T22:45:35Z · B0 · the untouched tree (`1a99134`) measured first: the whole suite with Postgres in four processes, one database each: 1,424 passed, 23 skipped, none failed; the first of the four was still running when the lane's first files were written into the same tree, so its 317 are not strictly the untouched tree's · next: the lane's files and check
- 2026-12-29T22:45:35Z · B0 · charter copied byte for byte; `scripts/lane_b_check.sh`, `make lane-b-check` in `mk/lane-b.mk`, `-include mk/*.mk` at the end of the Makefile, `make help` lists included targets, the registry `conventions/extensions.d/lane-b.toml` · `tests/test_lane_b_check.py` · next: B1, the parser
- 2026-12-29T22:58:00Z · B0 · a reader with fresh context refuted the first version in seven points (a lint error, `--handoff` that called a dirty tree ready, `eval/packs` not code, blocks that covered proofs nobody ran, a test LB-2 claimed and nobody wrote, the script in the images, three untrue sentences here); all seven fixed, each with a test where one can hold it · `tests/test_lane_b_check.py` · next: B1
