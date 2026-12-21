# Handoff — where the finish loop stands

Rewritten every turn, under 40 lines. The charter is `FINISH.md`.

**Now:** F0 and F1 are done. No image of this repository has been built yet.

**Next unit:** F2 — syft and percli 0.55.1 from their GitHub releases,
checksums verified, into `~/.local/bin`, installed by `make finish-up`; then
`scripts/finish_record.sh docs/loop/finish-evidence.tsv "F2 ci-local" -- make ci-local`
as a job (`scripts/finish_job.sh`), about 14 minutes. For a quick answer before
a commit, run the test files in four parallel pytest processes, each with its
own database and TMPDIR: under 4 minutes.

**Network:** the owner allowed the five hosts of `HOST.md`; all answer. A host
that is refused later goes into `blocked.tsv`
(`F3:model<tab>host<tab>name<tab>reason`) with its action in `OWNER_STOP.md`.

**How the check works:** `make finish-check` prints its verdict last on
standard output; make adds its own "Error 1" on standard error, so run
`make finish-check 2>/dev/null`. Results count only when recorded with
`scripts/finish_record.sh <table> <name> -- <command>` on committed code. The
names it expects are in `scripts/finish_check.sh` (`proved "…"`).

**Traps found:**
- Codeberg answered 429 for `forgejo:11` on 2026-12-21: wait, ask again once,
  before looking for another source.
- Docker Hub answers 429 (100 pulls an hour, shared address). Pull from
  `mirror.gcr.io/<image>` (`library/` for official ones). F3 should give the
  daemon that mirror through an optional input, never a default.
- The daemon takes the proxy from its environment. A container cannot use
  that proxy: it listens on the VM's loopback.
- Local Postgres 16 has no pgvector. The suites use a container:
  `docker run -d --name finish-test-pg --label finish-loop=tests -e
  POSTGRES_PASSWORD=dev -p 127.0.0.1:55432:5432
  mirror.gcr.io/pgvector/pgvector:pg16`, a database per shard, and
  `DATABASE_URL=postgres://postgres:dev@localhost:55432/<db>`.
- `scripts/forgejo_setup.sh` puts the admin token on curl's command line; the
  charter forbids that. Fix it in F4.
