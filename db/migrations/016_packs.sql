-- Lane B (PHC-fit round), row B2: prompt packs, one prompt = one task = one pull request
-- (docs/PACKS.md, agent/packs). Idempotent; mirrored in db/schema.sql.
CREATE TABLE IF NOT EXISTS packs (
  pack_id     bigserial PRIMARY KEY,
  repo        text NOT NULL,                      -- owner/name on the local Forgejo
  name        text NOT NULL,
  program     text NOT NULL DEFAULT '',           -- packs of one program run one after the other
  number      int,                                -- its place in the program
  title       text NOT NULL DEFAULT '',
  path        text NOT NULL DEFAULT '',           -- the file as it was given
  text        text NOT NULL,                      -- its content: what is read again for every release
  engine      text NOT NULL DEFAULT '',           -- ENGINE= and MODEL= as typed; '' = the file's
  model       text NOT NULL DEFAULT '',
  status      text NOT NULL DEFAULT 'waiting',    -- waiting|running|red|held|gate|passed
  until       int,                                -- TO=: the position of the last prompt to release
  base_sha    text,                               -- integration when its first prompt was released
  reason      text,                               -- why it is red, or what it waits for
  issue       int,                                -- the needs-human issue of a red prompt or the STOP gate
  checklist   jsonb NOT NULL DEFAULT '[]',        -- [{"text","line","state","said"}]
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (repo, name)
);
CREATE TABLE IF NOT EXISTS pack_prompts (
  pack_id     bigint NOT NULL REFERENCES packs(pack_id) ON DELETE CASCADE,
  position    int  NOT NULL,                      -- 1, 2, …: the order of release
  number      text NOT NULL,                      -- as the pack numbers it
  title       text NOT NULL,
  digest      text NOT NULL,                      -- of its title and text: a prompt is known by it
  role        text NOT NULL,
  engine      text NOT NULL DEFAULT '',           -- claude|codex; '' = the agents' own
  model       text NOT NULL DEFAULT '',
  status      text NOT NULL DEFAULT 'waiting',    -- waiting|released|merged|red|skipped
  tries       int NOT NULL DEFAULT 0,             -- how often it was released; each time a new issue and task
  sent        text NOT NULL DEFAULT '',           -- the digest of what the task carries
  issue       int,
  task_id     uuid REFERENCES tasks(task_id),
  pr_number   int,
  merged_sha  text,
  reason      text,
  released_at timestamptz,
  merged_at   timestamptz,
  PRIMARY KEY (pack_id, position)
);
CREATE INDEX IF NOT EXISTS pack_prompts_task_idx ON pack_prompts (task_id);
