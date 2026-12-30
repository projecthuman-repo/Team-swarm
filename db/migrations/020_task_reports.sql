-- Lane C, C4: what was written of a task at a place outside the swarm (the comment on its
-- GitHub issue: ingest/github_issues.py), so that it is written once and changed later.
-- Idempotent; mirrored in db/schema.sql.
CREATE TABLE IF NOT EXISTS task_reports (
  task_id uuid NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
  place   text NOT NULL,                  -- github
  ref     text,                           -- its id there (a comment's)
  said    text NOT NULL,                  -- the words written last
  seen    timestamptz,                    -- the task's updated_at they were written of
  settled boolean NOT NULL DEFAULT false, -- nothing but the task's row can change them
  tries   integer NOT NULL DEFAULT 0,     -- how often that place has refused them
  again   timestamptz,                    -- and when to ask it next
  PRIMARY KEY (task_id, place)
);
