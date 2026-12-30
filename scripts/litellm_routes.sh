#!/usr/bin/env bash
# `make litellm-routes` (lane B, row B6): the model gateway with the hosted routes this
# machine's owner turned on, and one line per route that says whether it is on and why.
#
# A route of deploy/litellm/routes.toml is on when its key is in OpenBao and its cap is
# above zero: HOSTED_ROUTE_CAPS=anthropic=5,openai=2.50 in deploy/.env or here, in US
# dollars for all requests together. A new key or another cap counts from the next
# `make litellm-routes`; what was spent before stays counted. `make litellm` turns every
# hosted route off again.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=litellm-routes
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
# shellcheck source=scripts/gateway_lib.sh
. scripts/gateway_lib.sh

[ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
for name in postgres openbao; do running "$name" || die "$name is not running: make start"; done
LITELLM_MASTER_KEY="$(./scripts/gateway_key.sh)" || die "no key for the gateway"
export LITELLM_MASTER_KEY
# made anew each time: a key that is new in OpenBao is read at the start
logged litellm-routes compose \
  "-f deploy/compose.routes.yaml --profile litellm up -d --force-recreate litellm"
gateway_answers 180 || die "the gateway does not answer at $GATEWAY: $(basename "$RUNTIME") logs $(service litellm)"
lines="$("$RUNTIME" logs "$(service litellm)" 2>&1 | grep '^litellm: .*hosted route' | sed 's/^litellm: //')"
printf '%s\n' "$lines"
if grep -q ': on, ' <<< "$lines"; then
  echo "the gateway is up. Tasks labelled tier:api: make api-tier. The review step (RUBRIC_ENABLED=1 for every task, CODEX_REVIEW=1 for swarm-hard ones) asks it with REVIEW_ROUTE=swarm-review"
else
  echo "the gateway is up with the local model only"
fi
if [ -n "$(chosen REVIEW_ROUTE)" ] && [ "$(chosen RUBRIC_ENABLED)" != 1 ] && [ "$(chosen CODEX_REVIEW)" != 1 ]; then
  echo "note: REVIEW_ROUTE is set, but no review is switched on: changes are pushed unread. RUBRIC_ENABLED=1 has every task reviewed, CODEX_REVIEW=1 the swarm-hard ones"
fi
