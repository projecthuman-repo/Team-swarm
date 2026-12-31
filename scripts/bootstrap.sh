#!/usr/bin/env bash
# One-shot Tier A bootstrap: schema -> streams -> dev secrets -> schemas.
# Run after `make up` (or `podman compose -f deploy/compose.yaml up -d`), or
# after `make up-lite`: lite mode (apicurio/seaweedfs not running) skips the
# Protobuf schema registration with a message instead of a failed curl.
#
#   scripts/bootstrap.sh            bootstrap the running spine
#   scripts/bootstrap.sh --dry-run  detect the mode, print every step, touch nothing
set -euo pipefail
cd "$(dirname "$0")/.."

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

DATABASE_URL="${DATABASE_URL:-postgres://postgres:dev@localhost:5432/swarm}"
OPENBAO_ADDR="${OPENBAO_ADDR:-http://localhost:8200}"
[ "${OPENBAO_TOKEN:-}" != dev-root ] || unset OPENBAO_TOKEN # of 4.4
OPENBAO_TOKEN="${OPENBAO_TOKEN:-$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env 2> /dev/null | grep . || echo dev-root)}"
APICURIO_URL="${APICURIO_URL:-http://localhost:8081}"
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"

container() { # $1 = compose service name: its running container — by compose's label, as
  # a name may match a stranger's (P1); by name where the runtime gives no label
  local id
  id="$("$RUNTIME" ps -q --filter label=com.docker.compose.project=deploy \
    --filter "label=com.docker.compose.service=$1" 2>/dev/null | head -1)"
  [ -n "$id" ] || id="$("$RUNTIME" ps -qf "name=$1" 2>/dev/null | head -1)"
  echo "$id"
}
running() { # $1 = compose service name; true when a container for it runs
  [ -n "$RUNTIME" ] && [ -n "$(container "$1")" ]
}

LITE=0
missing=""
for svc in apicurio seaweedfs; do
  running "$svc" || missing="$missing $svc"
done
if [ -n "$missing" ]; then
  LITE=1
  echo "==> lite mode:${missing} not running (make up-lite) — the steps that need them are skipped"
else
  echo "==> full spine detected"
fi

if [ "$DRY_RUN" = 1 ]; then
  echo "==> dry run: would wait for postgres, ensure the apicurio and langfuse databases,"
  echo "    apply db/schema.sql, create JetStream streams + consumers, seed"
  echo "    OpenBao dev secrets (forgejo telegram slack discord)"
  if [ "$LITE" = 1 ]; then
    echo "==> dry run: would SKIP Protobuf schema registration (apicurio absent)"
  else
    echo "==> dry run: would register Protobuf schemas with Apicurio ($APICURIO_URL)"
  fi
  exit 0
fi
[ -n "$RUNTIME" ] || { echo "bootstrap: neither podman nor docker found" >&2; exit 1; }

echo "==> waiting for postgres"
for _ in $(seq 1 60); do
  if "$RUNTIME" exec "$(container postgres)" \
      pg_isready -U postgres -d swarm >/dev/null 2>&1; then break; fi
  sleep 2
done

pg="$(container postgres)"
# A newer image can bring a newer C library, which may sort text in another way than the
# one a volume's indexes were built with. PostgreSQL then warns, and refuses to make a
# database out of template1. Tried again: a relay at work can deadlock with the REINDEX.
for db in $("$RUNTIME" exec "$pg" psql -U postgres -tAc "SELECT datname FROM pg_database WHERE datallowconn
    AND datcollversion IS DISTINCT FROM pg_database_collation_actual_version(oid)" 2>/dev/null); do
  echo "==> the database $db is from another C library: building its indexes again"
  for try in 1 2 3 4 5; do
    "$RUNTIME" exec "$pg" psql -q -v ON_ERROR_STOP=1 -U postgres -d "$db" \
      -c "REINDEX DATABASE \"$db\"" -c "ALTER DATABASE \"$db\" REFRESH COLLATION VERSION" && break
    [ "$try" -lt 5 ] || exit 1
    sleep 1
  done
done

echo "==> ensuring the databases of apicurio and langfuse exist"
for db in apicurio langfuse; do
  "$RUNTIME" exec "$pg" psql -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'" \
    | grep -q 1 && continue
  "$RUNTIME" exec "$pg" psql -U postgres -c "CREATE DATABASE $db"
  if [ "$db" = apicurio ] && running apicurio; then # it could not start without it
    "$RUNTIME" restart "$(container apicurio)" >/dev/null
  fi
done

echo "==> applying db/schema.sql (idempotent)"
if command -v psql >/dev/null 2>&1; then
  psql "$DATABASE_URL" -f db/schema.sql
else
  "$RUNTIME" exec -i "$(container postgres)" \
    psql -U postgres -d swarm < db/schema.sql
fi

echo "==> creating JetStream streams + consumers"
streams="$(./scripts/bootstrap_jetstream.sh)" || { printf '%s\n' "$streams"; exit 1; }
printf '%s\n' "$streams"
# 4.1 took the message of a task whose worker had died out of the queue and left its row:
# nothing would ever end it, and `make add-repo` waits for tasks under way. With no
# message in the queue and none to be sent, such a row cannot run any more. Tasks with
# their message in the row (since migration 013) can be replayed and are left alone.
if grep -qx 'SWARM_TASKS holds 0 message(s)' <<< "$streams"; then
  "$RUNTIME" exec -i "$(container postgres)" psql -v ON_ERROR_STOP=1 -U postgres -d swarm <<'E'
UPDATE tasks SET status = 'failed', updated_at = now(),
    failure_reason = 'left over from an earlier version, its message is gone: give it again'
  WHERE payload IS NULL AND status IN ('pending', 'claimed')
    AND COALESCE(heartbeat_at, updated_at) < now() - interval '10 minutes'
    AND NOT EXISTS (SELECT FROM outbox
                    WHERE published_at IS NULL OR published_at > now() - interval '10 minutes');
E
fi

if [ "$OPENBAO_TOKEN" = "$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env 2> /dev/null | grep . || echo dev-root)" ] && [ -s deploy/.secrets/openbao/root.env ]; then
  echo "==> who may read what in OpenBao"
  OPENBAO_TOKEN="$OPENBAO_TOKEN" ./scripts/openbao_access.sh apply
fi

echo "==> seeding OpenBao dev secrets (placeholders only where none is stored yet)"
seed_placeholder() { # $1 = secret name; never overwrites a stored secret
  if curl -sf "$OPENBAO_ADDR/v1/secret/data/swarm/$1" \
      -H @<(printf 'X-Vault-Token: %s\n' "$OPENBAO_TOKEN") >/dev/null; then
    echo "    swarm/$1: already set — kept"
    return
  fi
  curl -sf -X POST "$OPENBAO_ADDR/v1/secret/data/swarm/$1" \
    -H @<(printf 'X-Vault-Token: %s\n' "$OPENBAO_TOKEN") \
    -d "{\"data\":{\"token\":\"REPLACE_WITH_$(tr a-z A-Z <<< "$1")_BOT_TOKEN\"}}" >/dev/null
  echo "    swarm/$1: placeholder seeded"
}
for name in forgejo telegram slack discord; do
  seed_placeholder "$name"
done

if [ "$LITE" = 1 ]; then
  echo "==> skipping Protobuf schema registration: apicurio is not running (lite spine)."
  echo "    The swarm runs without it; the compatibility gate stays in CI (proto-compat)."
  echo "    For the full spine: make up && ./scripts/register_schemas.sh"
else
  echo "==> registering Protobuf schemas with Apicurio (compatibility-gated)"
  for _ in $(seq 1 60); do # it takes a while to start
    curl -sf -m 3 "$APICURIO_URL/apis/registry/v3/system/info" >/dev/null && break
    sleep 2
  done
  ./scripts/register_schemas.sh || echo "    (apicurio not ready yet — rerun scripts/register_schemas.sh)"
fi

echo
echo "Bootstrap complete. Next steps:"
echo "  1. Pull the models:     make models"
echo "  2. Store real secrets:  docs/RUNBOOK.md, section 7 (never on a command line)"
echo "  3. Start the swarm:     make swarm   (relay + backend agent)"
echo "  4. Inject a test task:  make inject"
