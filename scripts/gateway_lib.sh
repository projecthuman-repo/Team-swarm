#!/usr/bin/env bash
# Shared by the commands of the model gateway (lane B, row B6): scripts/litellm_routes.sh
# and gateway_smoke.sh. Sourced after product_lib.sh, not run. Works with bash 3.2.

# where this machine reaches the gateway: its published port
gateway_url() {
  local addr
  addr="$(chosen SWARM_BIND_ADDR)"
  case "$addr" in "" | 0.0.0.0) addr=127.0.0.1 ;; esac
  echo "http://$addr:4000"
}
# GATEWAY=<url> asks another one
GATEWAY="${GATEWAY:-$(gateway_url)}"

# a request to the gateway. The key goes to curl on its standard input, never as an
# argument; a proxy of this machine's never sees it.
ask_gateway() { # $1 = path, rest = more for curl
  local path="$1"
  shift
  printf 'header = "Authorization: Bearer %s"\n' "$(./scripts/gateway_key.sh)" \
    | curl -sS --noproxy '*' -K - "$@" "$GATEWAY$path"
}
gateway_answers() { # $1 = seconds to wait for it
  local _
  for _ in $(seq "$1"); do
    curl -fsS -m 3 --noproxy '*' "$GATEWAY/health/liveliness" > /dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}
