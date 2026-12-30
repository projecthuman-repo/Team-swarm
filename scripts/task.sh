#!/usr/bin/env bash
# `make task TITLE="…" [BODY=<file>] [ROLE=backend] [LABELS="a b"] [REPO=]` (product round
# P1): an issue on the active repository and the ingest pass that makes it a task
# (ingest/new_task.py, in the ingest image).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=task
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
[ -n "${TITLE:-}" ] || die 'usage: make task TITLE="…" [BODY=<file>] [ROLE=backend] [LABELS="…"]'
body=/dev/null
if [ -n "${BODY:-}" ]; then
  { [ -f "$BODY" ] && [ -r "$BODY" ]; } || die "BODY=$BODY: no such file"
  body="$BODY"
fi
use_repo # lane C: REPO=, else the one used last
need_started
mkdir -p "$LOGS"
"$RUNTIME" image inspect "$INGEST_TAG" > /dev/null 2>&1 || die "$INGEST_TAG is not built: make start"
for name in relay "$(worker_of "$(active_repo)" "${ROLE:-backend}")"; do
  case "$name" in agent-backend | agent-frontend | agent-review | agent-triage | relay | repo-*) ;; *) continue ;; esac
  running "$name" || die "$name is not running, the task would wait: make start"
done
# the text goes in by name and on standard input: a shell never reads it
export TASK_TITLE="$TITLE" TASK_ROLE="${ROLE:-backend}" TASK_LABELS="${LABELS:-}"
IN_ENV=(-e TASK_TITLE -e TASK_ROLE -e TASK_LABELS -e SEAWEED_FILER_URL=http://seaweedfs:8888)
IN_ENV+=(-e "SWARM_HARD_ENGINE=$(chosen SWARM_HARD_ENGINE)") # lane B: the engine of a swarm-hard issue
said="$(in_image "$INGEST_TAG" python -m ingest.new_task < "$body" 2> "$LOGS/task.log")" || {
  grep -vE '^(Traceback|  )' "$LOGS/task.log" | tail -3 >&2
  exit 1
}
printf '%s\n' "$said"
id="$(sed -n 's/^task //p' <<< "$said")"
case "${ROLE:-backend}" in
  review | triage) echo "note: an agent of this role gets the same work as any other: a task that changes no file ends red" ;;
esac
[ -z "$(repo_key)" ] || echo "repo  $(active_owner)/$(active_repo)"
case ",${TASK_LABELS//[[:space:]]/,}," in # lane B
  *,tier:api,*) running "api-agent-${ROLE:-backend}" || echo "note: no agent takes tier:api now, the task waits: make litellm-routes, then make api-tier" ;;
esac
echo "watch: make status TASK=${id:0:8}"
