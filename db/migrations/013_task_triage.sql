-- Review R13 — every task that ends `failed` reaches morning triage,
-- labelled, exactly once. Idempotent; mirrored in db/schema.sql.

-- Why the task failed: the `detail` of the FAILED event (poison, snowball,
-- the escalation lane), or `max-deliveries after <n>` from the DLQ advisory.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS failure_reason text;
-- Set with triage_issue when the `needs-human` issue for this failure is
-- open; a replay clears it, so a task that fails again is triaged again.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS triaged_at timestamptz;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS triage_issue int;
-- The serialized Task as it was published (deadline_unix, parent_task_id,
-- verify_cmd and tier exist only there): `make dlq-replay TASK=<id>`.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS payload bytea;

CREATE INDEX IF NOT EXISTS tasks_untriaged_idx ON tasks (updated_at)
  WHERE status = 'failed' AND triaged_at IS NULL;
