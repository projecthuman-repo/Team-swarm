#!/usr/bin/env bash
# Review R12 — the four queue scenarios (tests/test_r12_nats.py) on a
# THROWAWAY JetStream server: two workers on one durable, a task running for
# three ack waits, a killed holder taken over, a transient failure retried,
# five transient failures in SWARM_DLQ — and (review R13, tests/test_r13_nats.py)
# a terminated task: MSG_TERMINATED advisory, not in SWARM_DLQ, triaged from
# its `failed` row. A `make verify-integration` step.
#
# The test deletes and re-creates the SWARM_* streams of the server it is
# given, so it never runs against the spine's NATS: this script starts its
# own nats:2.12 (the version compose pins) on a loopback port and stops it.
# Needs the spine's Postgres (DATABASE_URL) and a container runtime.
set -euo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker)}"
PORT="${R12_NATS_PORT:-14222}"
NAME="swarm-r12-nats-$$"

"$RUNTIME" run -d --rm --name "$NAME" -p "127.0.0.1:$PORT:4222" nats:2.12.15@sha256:0764f1952d72e92e35ad8b152da0f9652a49cb1186b6445fdd45131d81ad6d7e -js >/dev/null
trap '"$RUNTIME" stop "$NAME" >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 50); do
  if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then break; fi
  sleep 0.2
done

NATS_TEST_URL="nats://127.0.0.1:$PORT" REQUIRE_NATS=1 REQUIRE_POSTGRES=1 \
  uv run --no-sync pytest -q tests/test_r12_nats.py tests/test_r13_nats.py
