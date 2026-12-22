-- Review R12 — a task being worked on keeps its message; a task whose
-- worker died is taken over. Idempotent; mirrored in db/schema.sql.

-- Set at the claim and by every heartbeat (TASK_HEARTBEAT_S) until the
-- outcome is recorded. A `claimed` row whose heartbeat is older than
-- TASK_CLAIM_STALE_S (or, with none, whose updated_at is) can be taken over.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz;
-- The JetStream stream sequence of the message the claim was made from: a
-- worker that loses the claim acks a different message (a duplicate) and
-- never the holder's own.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS claim_seq bigint;
