-- Lane B (PHC-fit round), row B5: every run of a hosted engine, and what it cost. In
-- `key` mode a run is written down with the most it may cost before it starts, so that
-- two lanes together cannot pass HOSTED_BUDGET_USD. Idempotent; mirrored in db/schema.sql.
CREATE TABLE IF NOT EXISTS hosted_runs (
  run_id       bigserial PRIMARY KEY,
  engine       text NOT NULL,                      -- claude|codex
  mode         text NOT NULL,                      -- login|key
  purpose      text NOT NULL,                      -- write|repair|review|pack
  task_id      uuid,                               -- a pack-write has one of its own, not in tasks
  model        text NOT NULL DEFAULT '',
  reserved_usd numeric(12,6) NOT NULL DEFAULT 0,   -- held while it runs; key mode
  cost_usd     numeric(12,6),                      -- as the tool reports it; NULL: still running, or lost
  tokens_in    bigint,
  tokens_out   bigint,
  turns        int,
  outcome      text,                               -- ok|failed|stopped: <limit>|stopped with its lane
  started_at   timestamptz NOT NULL DEFAULT now(),
  seen_at      timestamptz,                        -- when tokens and turns were noted while it ran
  finished_at  timestamptz,
  counts       boolean NOT NULL DEFAULT true       -- false: a person queued its task again after it
);
CREATE INDEX IF NOT EXISTS hosted_runs_task_idx ON hosted_runs (task_id);
-- The engine lanes that run (`make engine-lane`), for `make status`: a lane writes its row
-- every few seconds and removes it when it is stopped.
CREATE TABLE IF NOT EXISTS hosted_lanes (
  lane_id    text PRIMARY KEY,                    -- the claimed_by of its tasks
  engine     text NOT NULL,                       -- claude|codex
  mode       text NOT NULL,                       -- login|key
  waiting    text,                                -- why it takes no task now; NULL: it does
  started_at timestamptz NOT NULL DEFAULT now(),
  beat_at    timestamptz NOT NULL DEFAULT now()
);
