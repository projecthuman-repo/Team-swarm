-- Lane B (PHC-fit round), row B6: the hosted routes of the model gateway, what each has
-- spent and what is held for requests that are out. The most a request can cost is held
-- before it is sent, so that requests at the same moment cannot pass a cap together, and
-- a restart of the gateway forgets nothing. Idempotent; mirrored in db/schema.sql.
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
