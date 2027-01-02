#!/usr/bin/env bash
# The escalation lane (review R11; v4.2 T7.7) — a HOST-RUN worker.
#
#   ROUTE_API_FALLBACK=1 make escalation     consume swarm.tasks.escalation until stopped
#   scripts/escalation_lane.sh --smoke       one real escalation, end to end
#                                            (a `make verify-integration` step)
#   scripts/escalation_lane.sh --sealed-check  a patch whose test opens a socket
#                                            and looks for a host process must be
#                                            red (review R15; verify-integration)
#
# Review R15: the gate that runs the patched clone is sealed in a container
# from the agent image (ESCALATION_GATE=container, the default); this script
# builds that image (ESCALATION_GATE_IMAGE, default swarm-agent:dev) from
# deploy/Containerfile.agent when it is absent. Without a runtime the worker
# refuses to start. ESCALATION_GATE=host keeps the gate on this host.
# Q8/Q16: AGENT_IMAGE (the shell, else deploy/.env, as compose reads it) is the
# gate image when ESCALATION_GATE_IMAGE is not set — a target image, which
# `make target-image` builds; this script never builds it.
#
# Never in a sealed agent container and never in an image: the lane needs
# Anthropic egress, and claude-agent-sdk's wheel bundles a CLI under
# commercial terms (conventions/licensing.md). Its environment is the locked
# `agent` group plus the `escalation` extra, in its own directory:
#   uv sync --frozen --group agent --extra escalation
#
# Off by default (INV-027): without ROUTE_API_FALLBACK=1 the worker refuses
# to start and the smoke is skipped (exit 77). The Claude key is an OpenBao
# lease: secret/swarm/claude, field api_key (ESCALATION_SECRET_NAME).
#
# The host reaches the spine on its published loopback ports; the defaults
# below are those.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_PYTHON="${UV_PYTHON:-3.12}"
ENV_DIR="${ESCALATION_ENV:-${TMPDIR:-/tmp}/escalation-env}"
# the swarm's own services, whatever this shell has for a project of its user (A5d); and of the
# secret store what this lane needs (A5b)
unset DATABASE_URL NATS_URL VALKEY_URL OPENBAO_ADDR APICURIO_URL
export FORGEJO_URL=http://localhost:3000
unset OPENBAO_TOKEN
if [ -x scripts/openbao_access.sh ]; then
  OPENBAO_TOKEN="$(./scripts/openbao_access.sh token lane)"
  export OPENBAO_TOKEN
fi
# what one call may cost and take, as deploy/.env says
for name in ESCALATION_MAX_USD ESCALATION_CALL_TIMEOUT_S ESCALATION_MODEL ESCALATION_SECRET_NAME; do
  value="${!name:-$(./scripts/dotenv_value.sh "$name")}"
  if [ -n "$value" ]; then export "$name=$value"; else unset "$name"; fi
done
# the call takes the leased key and nothing of this user's: not a login of the shell's, and
# not what their Claude remembers of this checkout (lane G, A-15)
unset ANTHROPIC_AUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_CUSTOM_HEADERS \
  CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY
export CLAUDE_CONFIG_DIR="$ENV_DIR-claude" # emptied at every start
rm -rf "${CLAUDE_CONFIG_DIR:?}"
(umask 077 && mkdir -p "$CLAUDE_CONFIG_DIR")
export OLLAMA_API_BASE="${OLLAMA_API_BASE:-http://localhost:11434}"
# Q16 (C17): the agents' image from deploy/.env reaches the sealed gate too
AGENT_IMAGE="${AGENT_IMAGE:-$(./scripts/dotenv_value.sh AGENT_IMAGE)}"
if [ -n "$AGENT_IMAGE" ]; then export AGENT_IMAGE; else unset AGENT_IMAGE; fi
# and the active repository, which `make add-repo` writes there: the task is its task.
# The smoke's made-up task stays in the sample repository, never in a user's
for name in FORGEJO_OWNER FORGEJO_REPO FORGEJO_BOT_USER FORGEJO_BASE_BRANCH; do
  [ "${1:-}" != --smoke ] || break
  value="${!name:-$(./scripts/dotenv_value.sh "$name")}"
  if [ -n "$value" ]; then export "$name=$value"; else unset "$name"; fi
done
# lane D: the services beside the checks, of this repository's own profile where that is noted
# (scripts/services_lib.sh); make hands over those of every repository
its="deploy/.local/services/${FORGEJO_REPO:-sandbox-repo}"
if [ -e "$its" ]; then
  CHECK_SERVICES="$({ cat "$its" "${its%/*}/.yours" 2> /dev/null || true; } | tr -s ', ' '\n\n' | sort -u | { grep . || true; } | paste -s -d , -)"
fi
export CHECK_SERVICES="${CHECK_SERVICES-$(./scripts/dotenv_value.sh CHECK_SERVICES)}"
SWARM_CANON="${SWARM_CANON:-$(./scripts/dotenv_value.sh SWARM_CANON)}" # lane D: 0 = no canon here either
if [ -n "$SWARM_CANON" ]; then export SWARM_CANON; else unset SWARM_CANON; fi

ensure_gate_image() {
  [ "${ESCALATION_GATE:-container}" = container ] || return 0
  local rt image
  rt="${RUNTIME:-$(command -v podman || command -v docker || true)}"
  image="${ESCALATION_GATE_IMAGE:-swarm-agent:dev}"
  [ -n "$rt" ] || return 0 # the worker refuses to start, and says why
  if [ -z "${ESCALATION_GATE_IMAGE:-}" ] && [ -n "${AGENT_IMAGE:-}" ]; then
    return 0 # a target image (sealed_gate.image()): never built here; the worker
    # refuses to start without it and names make target-image
  fi
  if ! "$rt" image inspect "$image" >/dev/null 2>&1; then
    echo "building the sealed gate image $image from deploy/Containerfile.agent"
    # F3: what a machine behind a proxy hands to a build; nothing by default
    local fetch=() inputs="" arg
    for arg in FETCH_PROXY FETCH_CA FETCH_NETWORK; do
      [ -n "${!arg-$(./scripts/dotenv_value.sh "$arg")}" ] || continue
      inputs="$(./scripts/runtime_inputs.sh build)"
      break
    done
    while IFS= read -r arg; do [ -z "$arg" ] || fetch+=("$arg"); done <<< "$inputs"
    "$rt" build -f deploy/Containerfile.agent -t "$image" . ${fetch[@]+"${fetch[@]}"}
  fi
}

if [ "${1:-}" = "--sealed-check" ]; then
  ensure_gate_image
  UV_PROJECT_ENVIRONMENT="$ENV_DIR" uv sync -q --frozen --no-install-project --group agent --extra escalation
  PATH="$ENV_DIR/bin:$PATH" exec "$ENV_DIR/bin/python" -m agent.sealed_gate_check
fi

if [ "${1:-}" != "--smoke" ]; then
  ensure_gate_image
  UV_PROJECT_ENVIRONMENT="$ENV_DIR" uv sync -q --frozen --no-install-project --group agent --extra escalation
  PATH="$ENV_DIR/bin:$PATH" exec "$ENV_DIR/bin/python" -m agent.escalation_worker "$@"
fi

if [ "${ROUTE_API_FALLBACK:-0}" != 1 ]; then
  echo "SKIP: ROUTE_API_FALLBACK is not 1. The escalation lane is a hosted fallback: opt-in, off by default (INV-027)."
  echo "      To run this step: ROUTE_API_FALLBACK=1 with a Claude key at OpenBao secret/swarm/claude (field api_key)."
  exit 77
fi
ensure_gate_image
UV_PROJECT_ENVIRONMENT="$ENV_DIR" uv sync -q --frozen --no-install-project --group agent --extra escalation
if ! "$ENV_DIR/bin/python" -c "
import os
from agent.openbao import lease_secret
assert lease_secret(os.environ.get('ESCALATION_SECRET_NAME', 'claude'), field='api_key')
" >/dev/null 2>&1; then
  echo "SKIP: ROUTE_API_FALLBACK=1 but the Claude key lease failed (OpenBao secret/swarm/${ESCALATION_SECRET_NAME:-claude}, field api_key)."
  exit 77
fi

# Stage one hand-off exactly as the normal path writes it (task row, failing
# diff, gate output and the outbox event in one transaction), then let the
# lane handle it: SDK call, patch, the two-stage gate, push, PR_OPENED.
PATH="$ENV_DIR/bin:$PATH" FETCH_TIMEOUT_S="${FETCH_TIMEOUT_S:-120}" \
  "$ENV_DIR/bin/python" - <<'PY'
import asyncio
import sys
import uuid

import asyncpg

from agent import escalation, escalation_worker
from agent.agent_worker import DATABASE_URL
from swarm.v1 import task_pb2

TITLE = (
    "[swarm-hard] Add slug.py with slugify(text): lower-case, runs of "
    "non-alphanumerics become one '-', no leading or trailing '-'. Add "
    "tests/test_slug.py covering 'Hello, World!' -> 'hello-world'."
)


async def main() -> int:
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    tid = str(uuid.uuid4())
    task = task_pb2.Task(
        task_id=tid, role="backend", title=TITLE, branch=f"feature/{tid}", budget_tokens=1
    )
    # one that was cut off left its message first in the queue: it is not picked up again, and
    # not paid for (lane G, A-4)
    await pool.execute(
        "UPDATE tasks SET status='failed', updated_at=now(), failure_reason='an earlier smoke, cut off' "
        "WHERE status IN ('escalated', 'claimed') AND payload IS NOT NULL AND title=$1 "
        "AND task_id IN (SELECT task_id FROM escalations WHERE finished_at IS NULL)", TITLE,
    )
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, claimed_by, title, branch, budget_tokens, labels, "
        "payload) VALUES($1, 'backend', 'claimed', 'escalation-smoke', $2, $3, 1, '{swarm-hard}', $4)",
        uuid.UUID(tid), TITLE, task.branch, task.SerializeToString(),
    )
    staged = await escalation.hand_off(
        pool, task, "smoke: staged repair-budget failure", "",
        "$ pytest -q\nE   ModuleNotFoundError: No module named 'slug'", "escalation-smoke",
    )
    assert staged, "hand-off was refused"
    print(f"staged escalation for task {tid}; waiting for the relay and the lane")
    code = await escalation_worker.main(once=True)
    row = await pool.fetchrow(
        "SELECT t.status, t.escalated_at, e.outcome FROM tasks t "
        "JOIN escalations e USING (task_id) WHERE t.task_id=$1", uuid.UUID(tid),
    )
    print(f"task {tid}: status={row['status']} outcome={row['outcome']}")
    ok = code == 0 and row["status"] == "done" and row["outcome"] == "pr_opened"
    return 0 if ok and row["escalated_at"] else 1


sys.exit(asyncio.run(main()))
PY
