-- Lane B (PHC-fit round), rows B2 and B5: the engine a task is routed to and the model
-- it is asked for. Idempotent; mirrored in db/schema.sql.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS engine text NOT NULL DEFAULT '',  -- claude|codex; '' = the agents' own
  ADD COLUMN IF NOT EXISTS model text NOT NULL DEFAULT '';                   -- '' = the engine's default
