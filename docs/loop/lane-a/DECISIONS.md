# Lane A — decisions

Folded into `docs/loop/DECISIONS.md` at A5.

## LA-1 — What the two checks ask (A0, 2026-12-30)

- A recorded result counts while nothing outside `docs/` and `eval/reports/` has changed, as in
  the product round; `finish_record.sh` now calls the same things code for this lane's table.
  Results are therefore recorded once, on the last code. Until then rows read open.
- A4 takes lane G's "part one of two" for ready: its second part needs this release (READY).
  Lane G stands in for lane M (the owner, 2026-12-30).
- The owner's rows A5a to A5d are rows like the others.
- `make release-check` asks each check's last line and its exit code. `make product-check` holds
  4.4.0 to its version and its page for the owner; when A5 raises the version and A7 rewrites
  that page, its row P5 and P8 have to ask for what the tree then is. That is a change of what
  the round deliberately changes, not of what a row demands.
- Read by a subagent with fresh context: three faults (a dirty recording not marked, an empty
  READY file enough for A6, `OWNER 2, and 6 rows open` taken for ready) and five gaps, all
  fixed; every row's every demand is taken away once in the tests.
