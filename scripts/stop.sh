#!/usr/bin/env bash
# `make stop` (product round P1): everything down, the data kept. A task at work is
# given back and starts again after `make start`.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=stop
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
[ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
"$RUNTIME" info > /dev/null 2>&1 || die "$(basename "$RUNTIME") does not answer: nothing is running"
other="$(other_checkout)"
[ -z "$other" ] || die "the containers here are another checkout's: make -C '$(dirname "$other")' stop"
if [ -z "$("$RUNTIME" ps -q --filter label=com.docker.compose.project=deploy)" ]; then
  echo "nothing is running"
  exit 0
fi
./scripts/pack.sh runner-down # lane B: no prompt is released meanwhile
# the workers first, while what they give their tasks back to still answers
./scripts/api_tier.sh stop # lane B: the agents of the api tier, from a compose file of their own
logged stop compose "--profile '*' stop relay agent-backend agent-frontend agent-review agent-triage$(more_workers)"
logged stop compose "--profile '*' stop"
echo "stopped. The tasks, the repositories and the models are kept: make start"
