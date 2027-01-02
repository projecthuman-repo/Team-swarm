-- Overnight Agent Swarm v4.0 — canonical Postgres schema.
-- Postgres is the source of truth: tasks, the transactional outbox
-- (the ONLY publish path into JetStream), and writable vector memory.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS tasks (
  task_id       uuid PRIMARY KEY,
  role          text NOT NULL,
  status        text NOT NULL DEFAULT 'pending',  -- pending|claimed|done|failed|escalated (R11: waiting for the escalation lane)
  attempt       int  NOT NULL DEFAULT 0,
  budget_tokens bigint NOT NULL,
  claimed_by    text,
  ext_id        text UNIQUE,                      -- source dedupe key (e.g. forgejo:swarm/app#123)
  title         text,
  spec_ref      text,
  branch        text,
  first_pass_green boolean,                       -- v4.1 T2.1 north-star metric
  repair_cycles int NOT NULL DEFAULT 0,           -- grounded repair loop count
  gate_stage1_ms int,                             -- L2.1 fast lint (first pass)
  gate_stage2_ms int,                             -- L2.1 full checks + verify_cmd
  tokens_spent  bigint,                           -- L3.2 engine tokens (SLA gauge)
  labels        text[] NOT NULL DEFAULT '{}',     -- R11: issue labels as ingested (swarm-hard)
  rubric_misses int NOT NULL DEFAULT 0,           -- R11 (T7.8): 1 = one forced revision, 2 = escalate / needs-human
  escalated_at  timestamptz,                      -- R11 (T7.7): handed to the escalation lane; never cleared
  heartbeat_at  timestamptz,                      -- R12: last heartbeat of the worker holding the claim
  claim_seq     bigint,                           -- R12: stream sequence of the message the claim was made from
  failure_reason text,                            -- R13: why it failed (FAILED detail, or max-deliveries)
  triaged_at    timestamptz,                      -- R13: its needs-human issue is open
  triage_issue  int,                              -- R13: that issue's number
  payload       bytea,                            -- R13: the serialized Task as published
  changed_files int,                              -- Q3: files the change touches against its base
  changed_lines int,                              -- Q3: lines added + removed against its base
  pr_number     int,                              -- Q4: the pull request of the pushed branch
  gate_types_ms int,                              -- Q5: the checks profile's types stage (first pass)
  protected_restored int NOT NULL DEFAULT 0,      -- Q6: protected files restored from the base
  new_tests_fail_on_base boolean,                 -- Q7: the change's new tests fail on the base
  blocked       boolean NOT NULL DEFAULT false,   -- Q7: the engine wrote SWARM_BLOCKED.md
  repo          text,                             -- P1: the Forgejo repository its issue is in (owner/name)
  last_error    text,                             -- P1: why the last attempt was given back
  gate_output   text,                             -- P1: the end of the gate's output, last attempt
  engine        text NOT NULL DEFAULT '',         -- lane B: claude|codex, an engine lane's task; '' = the agents' own
  model         text NOT NULL DEFAULT '',         -- lane B: the model that engine is asked for
  created_at    timestamptz NOT NULL DEFAULT now(), -- SLA tracking (runbook §17)
  updated_at    timestamptz NOT NULL DEFAULT now()
);

-- A database of 4.1 has `tasks` already: `make start` re-applies this file and runs
-- no migration (mirrors 006_gate_timing, 009_task_tokens, 011_escalation).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS gate_stage1_ms int,
  ADD COLUMN IF NOT EXISTS gate_stage2_ms int,
  ADD COLUMN IF NOT EXISTS tokens_spent bigint,
  ADD COLUMN IF NOT EXISTS labels text[] NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS rubric_misses int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS escalated_at timestamptz;
-- Review R12 (mirrors 012_task_heartbeat.sql): keeps a re-applied schema.sql
-- safe on a database created before R12.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz,
  ADD COLUMN IF NOT EXISTS claim_seq bigint;
-- Review R13 (mirrors 013_task_triage.sql).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS failure_reason text,
  ADD COLUMN IF NOT EXISTS triaged_at timestamptz,
  ADD COLUMN IF NOT EXISTS triage_issue int,
  ADD COLUMN IF NOT EXISTS payload bytea;
CREATE INDEX IF NOT EXISTS tasks_untriaged_idx ON tasks (updated_at)
  WHERE status = 'failed' AND triaged_at IS NULL;
-- Code-quality round (mirrors 014_code_quality.sql).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS changed_files int,
  ADD COLUMN IF NOT EXISTS changed_lines int,
  ADD COLUMN IF NOT EXISTS pr_number int,
  ADD COLUMN IF NOT EXISTS gate_types_ms int,
  ADD COLUMN IF NOT EXISTS protected_restored int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS new_tests_fail_on_base boolean,
  ADD COLUMN IF NOT EXISTS blocked boolean NOT NULL DEFAULT false;
-- Product round (mirrors 015_product.sql).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS repo text,
  ADD COLUMN IF NOT EXISTS last_error text,
  ADD COLUMN IF NOT EXISTS gate_output text;
-- PHC-fit round, lane B (mirrors 017_task_engine.sql).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS engine text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS model text NOT NULL DEFAULT '';
-- Prompt packs (mirrors 016_packs.sql).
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
-- Runs of the hosted engines (mirrors 018_hosted_runs.sql).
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
-- The hosted routes of the model gateway (mirrors 019_hosted_routes.sql).
CREATE TABLE IF NOT EXISTS hosted_routes (
  name        text PRIMARY KEY,                   -- as deploy/litellm/routes.toml names it
  live        boolean NOT NULL DEFAULT false,     -- on at the gateway's last start with routes
  reason      text NOT NULL DEFAULT '',           -- why it is off
  cap_usd     numeric(12,6) NOT NULL DEFAULT 0,   -- as the gateway started; what holds is its own copy
  used_usd    numeric(12,6) NOT NULL DEFAULT 0,   -- settled and held together, never set back
  started_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS hosted_route_calls (
  id           bigserial PRIMARY KEY,
  route        text NOT NULL REFERENCES hosted_routes(name),
  state        text NOT NULL DEFAULT 'held',      -- held|settled|released; a lost call stays held
  reserved_usd numeric(12,6) NOT NULL,            -- the most it could cost
  cost_usd     numeric(12,6),                     -- what it cost at most, from the provider's usage
  tokens_in    bigint,
  tokens_out   bigint,
  created_at   timestamptz NOT NULL DEFAULT now(),
  ended_at     timestamptz
);
CREATE INDEX IF NOT EXISTS hosted_route_calls_held_idx ON hosted_route_calls (route)
  WHERE state = 'held';
-- The engine lanes that run (`make engine-lane`), for `make status`: a lane writes its row
-- every few seconds and removes it when it is stopped.
CREATE TABLE IF NOT EXISTS hosted_lanes (
  lane_id    text PRIMARY KEY,                    -- the claimed_by of its tasks
  engine     text NOT NULL,                       -- claude|codex
  mode       text NOT NULL,                       -- login|key
  waiting    text,                                -- why it takes no task now; NULL: it does
  started_at timestamptz NOT NULL DEFAULT now(),
  beat_at    timestamptz NOT NULL DEFAULT now(),
  repo       text NOT NULL DEFAULT ''             -- owner/name it works for (028)
);

CREATE TABLE IF NOT EXISTS outbox (
  id           bigserial PRIMARY KEY,
  subject      text  NOT NULL,
  msg_id       text  NOT NULL UNIQUE, -- -> Nats-Msg-Id header; UNIQUE = v4.1 T5.1
  payload      bytea NOT NULL,        -- serialized Protobuf
  published_at timestamptz
);

-- Relay scans unpublished rows in insert order.
CREATE INDEX IF NOT EXISTS outbox_unpublished_idx
  ON outbox (id) WHERE published_at IS NULL;

-- Review R11 (v4.2 T7.7) — one row per escalated task; the PRIMARY KEY is
-- the "at most one escalation per task" rule. Written in the same
-- transaction as the outbox row on swarm.tasks.escalation.
CREATE TABLE IF NOT EXISTS escalations (
  task_id      uuid PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
  reason       text NOT NULL,              -- why the normal path gave up
  failing_diff text NOT NULL,              -- the last attempt, `git diff` vs the base
  gate_output  text NOT NULL,              -- the gate (or rubric) output that failed it
  outcome      text,                       -- pr_opened | the DLQ reason; NULL = waiting
  created_at   timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz
);

CREATE TABLE IF NOT EXISTS lessons (
  lesson_id  uuid PRIMARY KEY,
  task_id    uuid REFERENCES tasks,
  text       text NOT NULL,
  tag        text,                    -- retrieval flywheel (v4.1 T0.2 restore)
  source     text,                    -- L2.4 codex-index: relative source path
  content_sha text,                   -- L2.4 sha256 of the indexed record
  embedding  vector(384),             -- EMBEDDING_DIM (all-minilm, bge-small, MiniLM-L6)
  embedder   text,                    -- R4: `<backend>:<model>` that wrote the vector
  created_at timestamptz DEFAULT now()
);

CREATE INDEX IF NOT EXISTS lessons_embedding_idx
  ON lessons USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS lessons_tag_idx ON lessons(tag);

-- Lean & Precise L2.4 — incremental codex index (mirrors 008_lessons_source.sql;
-- the ALTER keeps a re-applied schema.sql safe on a pre-L2.4 database).
ALTER TABLE lessons ADD COLUMN IF NOT EXISTS source text,
  ADD COLUMN IF NOT EXISTS content_sha text;
CREATE UNIQUE INDEX IF NOT EXISTS lessons_codex_source_idx
  ON lessons(source) WHERE tag = 'codex-index';

-- Lean & Precise L2.2 — hybrid retrieval (mirrors db/migrations/007_lessons_fts.sql).
ALTER TABLE lessons ADD COLUMN IF NOT EXISTS fts tsvector
  GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED;
CREATE INDEX IF NOT EXISTS lessons_fts_idx ON lessons USING gin(fts);

-- The sparse CTE orders before its LIMIT (otherwise LIMIT keeps an
-- arbitrary k*4 of the matches) and the score is cast to float8 to match
-- the declared result type (DECISIONS D-023).
-- Review R4 (mirrors 010_lessons_embedder.sql): the embedder that wrote each
-- vector; dense search ranks only rows of the caller's embedder.
ALTER TABLE lessons ADD COLUMN IF NOT EXISTS embedder text;
CREATE INDEX IF NOT EXISTS lessons_embedder_idx ON lessons(embedder);
DROP FUNCTION IF EXISTS match_lessons_hybrid(text, vector, text, int);
CREATE OR REPLACE FUNCTION match_lessons_hybrid(
  query_text text, query_embedding vector, current_embedder text, want_tag text, k int DEFAULT 5)
RETURNS TABLE (lesson_id uuid, lesson_text text, score float8)
LANGUAGE sql STABLE AS $$
  WITH dense AS (
    SELECT l.lesson_id, row_number() OVER (ORDER BY l.embedding <=> query_embedding) AS r
    FROM lessons l
    WHERE l.embedding IS NOT NULL AND l.embedder = current_embedder
      AND (want_tag IS NULL OR l.tag = want_tag)
    ORDER BY l.embedding <=> query_embedding LIMIT k * 4),
  sparse AS (
    SELECT l.lesson_id,
           row_number() OVER (ORDER BY ts_rank_cd(l.fts, websearch_to_tsquery('simple', query_text)) DESC) AS r
    FROM lessons l
    WHERE l.fts @@ websearch_to_tsquery('simple', query_text)
      AND (want_tag IS NULL OR l.tag = want_tag)
    ORDER BY r LIMIT k * 4)
  SELECT l.lesson_id, l.text,
         (COALESCE(1.0 / (60 + d.r), 0) + COALESCE(1.0 / (60 + s.r), 0))::float8 AS score
  FROM lessons l
  LEFT JOIN dense d USING (lesson_id)
  LEFT JOIN sparse s USING (lesson_id)
  WHERE d.lesson_id IS NOT NULL OR s.lesson_id IS NOT NULL
  ORDER BY score DESC LIMIT k;
$$;

-- Lane C (mirrors 020_task_reports.sql): what was written of a task on its GitHub issue.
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

-- v4.1 T4.1 — per-node hardware capabilities for tier-aware scheduling.
CREATE TABLE IF NOT EXISTS node_caps (
  node_id     text PRIMARY KEY,
  free_vram_mb bigint NOT NULL DEFAULT 0,
  total_ram_mb bigint NOT NULL DEFAULT 0,
  cpu_count    int    NOT NULL DEFAULT 0,
  can_serve    text[] NOT NULL DEFAULT '{}',
  ollama_spill boolean NOT NULL DEFAULT false,
  updated_at   timestamptz NOT NULL DEFAULT now()
);

-- CDC relay option (runbook §7): logical-replication publication on outbox.
-- wal_level=logical is set in deploy/compose.yaml; relay/relay_cdc.ts tails it.
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_publication WHERE pubname = 'outbox_pub') THEN
    CREATE PUBLICATION outbox_pub FOR TABLE outbox;
  END IF;
END $$;
