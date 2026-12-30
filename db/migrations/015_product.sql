-- Product round P1: what `make task` and `make status` need of a task.
-- Idempotent; mirrored in db/schema.sql.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS repo text,  -- the Forgejo repository its issue is in (owner/name)
  ADD COLUMN IF NOT EXISTS last_error text,            -- why the last attempt was given back
  ADD COLUMN IF NOT EXISTS gate_output text;           -- the end of the gate's output, last attempt
