# Thicket — Hedge planner, Prompt Pack 9

### Prompt 9.1 — Plan importer

**Objective.** Import hedge plans from GeoJSON.

**Context.** Plans are drawn elsewhere.

**Preconditions.** Access to the production bucket is not needed.

**Invariants in force.** None.

**Task.** Write `thicket/importer.py`. Stream large files. Reject a plan that crosses itself.

**Files you may create or modify.** `thicket/importer.py`, `tests/test_importer.py`

**You must NOT.** Push to production, deploy to any cluster, or create cloud resources.

**Acceptance criteria.** A plan with 10,000 points is read in a second.

**Verification.**

```bash
pytest tests/test_importer.py
```

**STOP conditions.** The format differs from the specification.

**Commit.** `feat(importer): read plans`

### Prompt 9.2 — Object storage adapter

**Objective.** Store plans in object storage.

**Context.** Plans are up to 50 MB.

**Preconditions.** Prompt 9.1 is merged.

**Invariants in force.** None.

**Task.** Write an adapter for S3-compatible storage with `put`, `get` and `presign`. Upload the file to the bucket in parts of 8 MB. Integration tests start MinIO with testcontainers; if Docker is not available they are skipped.

**Files you may create or modify.** `thicket/storage.py`, `tests/test_storage.py`

**You must NOT.** Use real AWS credentials.

**Acceptance criteria.** An interrupted upload is resumed.

**Verification.**

```bash
pytest tests/test_storage.py
```

**STOP conditions.** None.

**Commit.** `feat(storage): adapter`

### Prompt 9.3 — Load test

**Objective.** Know how many planners we can serve.

**Context.** Staging has the size of production.

**Preconditions.** VPN access to staging.

**Invariants in force.** None.

**Task.** Run the k6 scenario in `load/plans.js` against staging with 200 virtual users for ten minutes. Write the percentiles into `docs/load.md`.

**Files you may create or modify.** `docs/load.md`

**You must NOT.** Test production.

**Acceptance criteria.** The p95 is written down.

**Verification.**

```bash
k6 run -e BASE_URL=https://staging.thicket.example load/plans.js
```

**STOP conditions.** Staging answers with errors.

**Commit.** `docs: load test`

### Prompt 9.4 — Load test scenario

**Objective.** A load test that anyone can start.

**Context.** Nobody has measured.

**Preconditions.** None.

**Invariants in force.** None.

**Task.** Write the k6 scenario `load/plans.js`, which reads `BASE_URL` from the environment. Add `make load` that runs it against localhost. The real run against staging is done by the operator and is out of scope.

**Files you may create or modify.** `load/plans.js`, `Makefile`

**You must NOT.** Run it against staging or production.

**Acceptance criteria.** `k6 inspect load/plans.js` succeeds.

**Verification.**

```bash
k6 inspect load/plans.js
```

**STOP conditions.** None.

**Commit.** `test: k6 scenario`

### Prompt 9.5 — Database upgrade

**Objective.** Move to Postgres 17.

**Context.** RDS runs Postgres 14.

**Preconditions.** A maintenance window.

**Invariants in force.** None.

**Task.** Take a snapshot of the production RDS instance, upgrade it to Postgres 17 in the AWS console, and verify the application against it.

**Files you may create or modify.** None.

**You must NOT.** Skip the snapshot.

**Acceptance criteria.** `SELECT version()` on production says 17.

**Verification.**

```bash
psql "$PROD_URL" -c 'select version()'
```

**STOP conditions.** The snapshot fails.

**Commit.** None.
