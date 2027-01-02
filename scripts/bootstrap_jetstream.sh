#!/usr/bin/env bash
# Create the JetStream streams and durable pull consumers (runbook §5,
# v4.1 T4.2 tier subjects, T5.1 retry ladder). Idempotent: an existing
# consumer is brought to the settings below in place (review R12).
#
#   REPLICAS=1 (Tier A default) | 3 (Tier B HA)
#   NATS_URL=nats://localhost:4222
#   TIERS="9b-q4 35b-q4"   model tiers to pre-create consumers for
#   TASK_ACK_WAIT_S=90     the SWARM_TASKS consumers' ack wait, in seconds
#   TASKS_MAX_AGE=24h      how long a task may wait in its queue; set, it is
#                          applied to an existing stream too (P1: `make start` sets
#                          720h — an unclaimed task older than this loses its message)
#
# Subjects: swarm.tasks.<role> is the v4.0/default tier (backward
# compatible); swarm.tasks.<role>.<tier> routes capacity-labelled tasks
# (T4.2).
#
# Review R12: every SWARM_TASKS consumer has an explicit ack wait and NO
# server-side backoff. A backoff replaces the ack wait — its first entry,
# 1 s, became the wait before a running task's message was redelivered —
# and does not delay a nak. The workers keep a message alive with an
# in-progress ack every TASK_HEARTBEAT_S and nak a transient failure with
# the ladder 1s,5s,1m,5m,10m themselves (agent/delivery.py). max-deliver
# stays 5: the 5th failed delivery emits MAX_DELIVERIES -> SWARM_DLQ.
set -euo pipefail

NATS_URL="${NATS_URL:-nats://localhost:4222}"
REPLICAS="${REPLICAS:-1}"
ROLES=(backend frontend review triage)
TIERS=(${TIERS:-9b-q4 35b-q4})

CFG_DIR="$(mktemp -d)"
trap 'rm -rf "$CFG_DIR"' EXIT

if command -v nats >/dev/null 2>&1; then
  NATS=(nats -s "$NATS_URL")
else
  RUNTIME="${RUNTIME:-$(command -v podman || command -v docker)}"
  # host network so the container can reach the compose-published port;
  # mount the config dir so --config files are visible inside.
  NATS=("$RUNTIME" run --rm --network=host -v "$CFG_DIR:$CFG_DIR:ro" \
    natsio/nats-box:0.20.2@sha256:5162fca0f56ebe6f78e612e1ded143ce978e088393476033020e6251358dba6f nats -s "$NATS_URL")  # natscli 0.5.1
fi

stream_exists() { "${NATS[@]}" stream info "$1" >/dev/null 2>&1; }
consumer_exists() { "${NATS[@]}" consumer info "$1" "$2" >/dev/null 2>&1; }

# The ack wait in nanoseconds (the JSON API's unit for durations)
ACK_WAIT_NS="$(( ${TASK_ACK_WAIT_S:-90} * 1000000000 ))"

# name, max_waiting (the server's default) and an empty metadata map are
# spelled out so that a second run finds nothing to change.
write_consumer_cfg() { # $1=durable $2=filter subject
  cat > "$CFG_DIR/$1.json" <<EOF
{
  "name": "$1",
  "durable_name": "$1",
  "filter_subject": "$2",
  "ack_policy": "explicit",
  "ack_wait": $ACK_WAIT_NS,
  "max_deliver": 5,
  "max_ack_pending": 8,
  "max_waiting": 512,
  "metadata": {}
}
EOF
}

add_consumer() { # $1=durable $2=filter
  write_consumer_cfg "$1" "$2"
  if consumer_exists SWARM_TASKS "$1"; then
    # natscli `consumer edit --config` sends the whole file as the new
    # configuration (no backoff key = no backoff); ack wait, backoff and
    # max-deliver are among what nats-server lets an update change. --force
    # skips the confirmation prompt; an unchanged consumer is left as it is.
    "${NATS[@]}" consumer edit SWARM_TASKS "$1" --config "$CFG_DIR/$1.json" --force
  else
    "${NATS[@]}" consumer add SWARM_TASKS "$1" --config "$CFG_DIR/$1.json"
  fi
}

# Work-queue stream for tasks — 'swarm.tasks.>' covers role AND role.tier
if ! stream_exists SWARM_TASKS; then
  "${NATS[@]}" stream add SWARM_TASKS \
    --subjects='swarm.tasks.>' --storage=file --replicas="$REPLICAS" \
    --retention=work --discard=old --max-age="${TASKS_MAX_AGE:-24h}" --dupe-window=2m \
    --defaults
elif [ -n "${TASKS_MAX_AGE:-}" ]; then
  "${NATS[@]}" stream edit SWARM_TASKS --max-age="$TASKS_MAX_AGE" --force >/dev/null
fi

for role in "${ROLES[@]}"; do
  # default tier: the unchanged v4.0 subject
  add_consumer "$role" "swarm.tasks.$role"
  # capacity tiers (T4.2): claimed only by nodes that can_serve them
  for tier in "${TIERS[@]}"; do
    add_consumer "$role-$tier" "swarm.tasks.$role.$tier"
  done
done

# Escalation lane (review R11; v4.2 T7.7): a dedicated subject with its own
# durable consumer, inside SWARM_TASKS (work-queue retention). A message
# that exhausts max-deliver reaches SWARM_DLQ, as for every consumer here;
# a failed escalation is terminated instead, which removes the message and
# raises a MSG_TERMINATED advisory — it never reaches SWARM_DLQ, and morning
# triage finds it by its `failed` row (review R13).
# Only the host-run `make escalation` worker binds it; nothing is published
# there unless ROUTE_API_FALLBACK=1.
add_consumer escalation swarm.tasks.escalation
for name in claude codex; do add_consumer "engine-$name" "swarm.tasks.engine.$name"; done # lane B: the engine lanes (make engine-lane)

# Event/audit stream
if ! stream_exists SWARM_EVENTS; then
  "${NATS[@]}" stream add SWARM_EVENTS \
    --subjects='swarm.events.>' --storage=file --replicas="$REPLICAS" \
    --retention=limits --max-age=168h --defaults
fi

# DLQ fed by the MAX_DELIVERIES advisory (JetStream has no built-in DLQ)
if ! stream_exists SWARM_DLQ; then
  "${NATS[@]}" stream add SWARM_DLQ \
    --subjects='$JS.EVENT.ADVISORY.CONSUMER.MAX_DELIVERIES.SWARM_TASKS.*' \
    --storage=file --retention=work --discard=new --defaults
fi

# how many tasks wait or are being worked on (work-queue retention: gone when they ended)
waiting="$("${NATS[@]}" stream info SWARM_TASKS --json | sed -n 's/^ *"messages": *\([0-9]*\).*/\1/p' | head -1)"
echo "SWARM_TASKS holds ${waiting:-?} message(s)"
echo "JetStream bootstrap complete:"
"${NATS[@]}" stream ls
