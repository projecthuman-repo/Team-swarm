#!/usr/bin/env bash
# `make litellm-smoke` (lane B, row B6): does the running model gateway answer with the
# local model, to those who have its key, and with that alone? One line per check, then
# PASS or FAIL. Reads only; the one completion costs the local model a few seconds, more
# when it has to load the model first (SMOKE_ANSWER_S, default 600).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=litellm-smoke
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
asked="${GATEWAY:-}" # another gateway than this machine's own
# shellcheck source=scripts/gateway_lib.sh
. scripts/gateway_lib.sh

failed=0
check() { # $1 = 0 or not, $2 = what holds, $3 = what is seen when it does not
  if [ "$1" = 0 ]; then echo "ok    $2"; else echo "FAIL  $2: $3"; failed=1; fi
}
gateway_answers 5
up=$?
if [ "$up" != 0 ] && [ -z "$asked" ] && running litellm; then
  say "the gateway is starting; that takes half a minute"
  end=$(($(date +%s) + 180))
  while [ "$up" != 0 ] && [ "$(date +%s)" -lt "$end" ] && running litellm; do
    gateway_answers 5
    up=$?
  done
  [ "$up" = 0 ] || ! running litellm || silent="its container is there and does not answer: $(basename "$RUNTIME") logs $(service litellm)"
fi
check "$up" "the gateway answers at $GATEWAY" "${silent:-nothing there: make litellm}"
[ "$up" = 0 ] || { echo FAIL; exit 1; }

code="$(curl -s -m 10 --noproxy '*' -o /dev/null -w '%{http_code}' "$GATEWAY/v1/models")"
refused=1
[ "$code" != 401 ] || refused=0
check "$refused" "without a key it answers 401" "it answered $code"

models="$(ask_gateway /v1/models -m 10 2> /dev/null | grep -o '"id": *"[^"]*"' | sed 's/.*"\([^"]*\)"$/\1/')"
grep -qx swarm-local <<< "$models"
check $? "with the key it lists swarm-local" "it lists: $(tr '\n' ' ' <<< "$models")"

others="$(grep -vxE 'swarm-local(-35b)?' <<< "$models" | grep . | tr '\n' ' ')"
only=1
[ -z "$models" ] || [ -n "$others" ] || only=0
check "$only" "no hosted route is on" "${others:-the list is empty}"

answer="$(ask_gateway /v1/chat/completions -m "${SMOKE_ANSWER_S:-600}" \
  -H 'Content-Type: application/json' \
  -d '{"model":"swarm-local","max_tokens":16,"messages":[{"role":"user","content":"Say hello."}]}' 2>&1)"
grep -q '"choices"' <<< "$answer" && grep -qE '"completion_tokens": *[1-9]' <<< "$answer"
check $? "swarm-local answers, with its token count" "$(cut -c1-300 <<< "$answer")"

if [ "$failed" = 0 ]; then echo PASS; else echo FAIL; fi
exit "$failed"
