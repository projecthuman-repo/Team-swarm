#!/usr/bin/env bash
# `make status [TASK=<id>] [REPO=]` (product round P1): what runs, the model server, the
# active repository, its tasks and pull requests, what waits for a human. Reads only.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=status
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
[ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
"$RUNTIME" info > /dev/null 2>&1 || die "$(basename "$RUNTIME") does not answer: make doctor"
use_repo # lane C: REPO=, else the one used last
up="" down=""
for name in nats postgres valkey openbao seaweedfs apicurio ollama forgejo relay \
  agent-backend agent-frontend agent-review agent-triage; do
  if running "$name"; then up="$up $name"; else down="$down $name"; fi
done
[ -n "$up" ] || { echo "nothing is started: make start"; exit 0; }
gates="the local check of pull requests"
if running actions-runner && running gate-checker; then up="$up $gates"
elif [ "$(chosen SWARM_LOCAL_CI)" = 0 ]; then gates="switched off (SWARM_LOCAL_CI=0)"
else down="$down, $gates"; fi
if [ -z "${TASK:-}" ]; then
  if [ -z "$down" ]; then echo "swarm    all runs: the spine, Forgejo, the relay, four agents, $gates"
  else echo "swarm    not running:$down — make start"; fi
  speed="not measured: make start"
  if [ -s "$LOCAL/speed" ]; then
    read -r prompt output _ < "$LOCAL/speed"
    speed="$prompt prompt and $output output tokens a second when measured"
  fi
  mode="$(chosen MODEL_SERVER)"
  echo "model    $(model_now architect), MODEL_SERVER=${mode:-container}, $speed"
  if [ "$mode" = remote ]; then
    if tunnel="$(./scripts/model_remote.sh state)"; then echo "tunnel   to $(chosen MODEL_SSH) is up"
    else echo "tunnel   to $(chosen MODEL_SSH) is $tunnel — tasks wait until it is back"; fi
  fi
  from="$(cat "$LOCAL/repos/$(active_repo)" 2> /dev/null || true)"
  echo "repo     $(active_owner)/$(active_repo)${from:+ from $from}  (http://localhost:3000/$(active_owner)/$(active_repo))"
  repos_line # lane C: the others, where there are others
  ./scripts/github_issues.sh line # lane C: where it is turned on
fi
for name in postgres openbao forgejo; do
  running "$name" || { echo "tasks    unknown while $name is down"; exit 1; }
done
IN_ENV=(-e VALKEY_URL=valkey://valkey:6379 -e "MODEL_TURNS=$(chosen MODEL_TURNS)")
if [ -n "${TASK:-}" ]; then in_image "$AGENT_TAG" python scripts/swarm_status.py task "$TASK" < /dev/null
else
  in_image "$AGENT_TAG" python scripts/swarm_status.py < /dev/null || exit
  [ ! -f scripts/lane_b_status.sh ] || ./scripts/lane_b_status.sh # the packs and the engine lanes
fi
