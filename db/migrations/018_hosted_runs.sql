-- Lane B (PHC-fit round), row B5: every run of a hosted engine, and what it cost. In
-- `key` mode a run is written down with the most it may cost before it starts, so that
-- two lanes together cannot pass HOSTED_BUDGET_USD. Idempotent; mirrored in db/schema.sql.
CREATE TABLE IF NOT EXISTS hosted_runs (
  run_id       bigserial PRIMARY KEY,
  engine       text NOT NULL,                      -- claude|codex
  mode         text NOT NULL,                      -- login|key
  purpose      text NOT NULL,                      -- write|repair|review|pack
  task_id      uuid,                               -- NULL: no task's (pack-write)
  model        text NOT NULL DEFAULT '',
  reserved_usd numeric(12,6) NOT NULL DEFAULT 0,   -- held while it runs; key mode
  cost_usd     numeric(12,6),                      -- as the tool reports it; NULL: still running, or lost
  tokens_in    bigint,
  tokens_out   bigint,
  turns        int,
  outcome      text,                               -- ok|failed|stopped: <limit>
  started_at   timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz
);
CREATE INDEX IF NOT EXISTS hosted_runs_task_idx ON hosted_runs (task_id);
