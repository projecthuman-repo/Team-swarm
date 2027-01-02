#!/usr/bin/env bash
# The agents of the `api` tier (lane B, row B6): tasks labelled tier:api are done with the
# hosted routes of the model gateway, in their order and under their caps.
#   api_tier.sh start   make api-tier        needs a gateway with a route on
#   api_tier.sh stop    make api-tier-stop   a task at work is given back and waits
#   api_tier.sh renew   after make start and make add-repo: the agents that run are made
#                       anew, with the image and the repository of now, or stopped
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=api-tier
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
own_addresses
FILE_API="-f deploy/compose.api-tier.yaml"
AGENTS="api-agent-backend api-agent-frontend api-agent-review api-agent-triage"

services_beside() { # lane D: they run the checks too, so they get what agent-backend gets
  local names name mounts="" file="$LOCAL/compose.api-services.yaml"
  # shellcheck disable=SC2153 # scripts/product_lib.sh
  names="$(cat "$SERVICES_AT/.yours" "$SERVICES_AT/$(if several; then first_repo; else active_repo; fi)" 2> /dev/null | tr ', ' '\n\n' | grep . | sort -u)"
  rm -f "$file"
  [ -n "$names" ] || return 0
  for name in $names; do mounts="$mounts, \"check-$name:/run/services/$name:ro\""; done
  {
    echo "# Written by scripts/api_tier.sh"
    echo "services:"
    for name in $AGENTS; do echo "  $name: { volumes: [${mounts#, }] }"; done
  } > "$file"
  FILE_API="$FILE_API -f $file"
}
start() {
  local image on
  need_started
  running litellm || die "the model gateway is not running: make litellm-routes"
  image="$(chosen AGENT_IMAGE)"
  image="${image:-$AGENT_TAG}"
  IN_ENV=(-e GATEWAY_URL=http://litellm:4000/v1)
  # asked as an agent asks it: from their network, with their key
  on="$(in_image "$image" python -m agent.gateway < /dev/null 2>&1)" \
    || die "$(tail -n 1 <<< "$on") (an image from before 4.5: make start builds it again)"
  grep -qx swarm-api <<< "$on" \
    || die "no hosted route for tasks is on, so nothing could do them: make litellm-routes says why"
  # their queues: swarm.tasks.<role>.api
  logged bootstrap-api env TIERS=api TASK_ACK_WAIT_S="$(chosen TASK_ACK_WAIT_S)" ./scripts/bootstrap_jetstream.sh
  # the label they are asked with, in the active repository
  admin label tier:api "a hosted route does it, for money (make api-tier)" > "$LOGS/api-tier-label.log" 2>&1 \
    || say "the label tier:api is not in $(active_owner)/$(active_repo): $(tail -n 1 "$LOGS/api-tier-label.log")"
  services_beside
  logged api-tier compose "$FILE_API up -d $AGENTS"
  echo "the agents of the api tier are up: they take the tasks labelled tier:api (make task … LABELS=tier:api). make api-tier-stop ends them"
}
some_run() {
  local name
  for name in $AGENTS; do ! running "$name" || return 0; done
  return 1
}
renew() { # an agent left as it is would go on in the repository that was active before
  some_run || return 0
  (start) || stop
}
stop() {
  some_run || return 0
  logged api-tier-stop compose "$FILE_API rm --stop --force $AGENTS"
  echo "the agents of the api tier are stopped; tasks labelled tier:api wait"
}
case "${1:-}" in
  start | stop | renew) "$1" ;;
  *) die "usage: scripts/api_tier.sh start|stop|renew" ;;
esac
