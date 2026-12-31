#!/usr/bin/env bash
# `make hosted-key PROVIDER=anthropic|openai|… [FILE=<file>]` (lane B, rows B5 and B6;
# docs/HOSTED_ENGINES.md): puts a provider's API key into OpenBao, at
# secret/swarm/hosted-<provider>, field api_key. From there an engine lane or the gateway
# leases it. The key comes from the first line of FILE, or is typed here and not shown;
# it is never on a command line, in the environment of another program, or printed.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=hosted-key
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
# shellcheck source=scripts/jq.sh
. scripts/jq.sh
set +x # a caller's trace would print the key
case "${PROVIDER:-}" in
  "" | [!a-z]* | *[!a-z0-9-]*)
    die "usage: make hosted-key PROVIDER=anthropic|openai|… [FILE=<file with the key on its first line>]" ;;
esac
key="" more=""
if [ -n "${FILE:-}" ]; then
  { [ -f "$FILE" ] && [ -r "$FILE" ]; } || die "FILE=$FILE: no such file"
  { IFS= read -r key || true; IFS= read -r more || true; } < "$FILE"
  [ -z "$more" ] || die "FILE=$FILE has more than one line: it is to hold the key alone. Nothing was stored."
elif [ -t 0 ]; then
  printf '%s: the API key for %s (it is not shown): ' "$ME" "$PROVIDER" >&2
  IFS= read -rs key || true
  echo >&2
else
  die "give the key as FILE=<file>, or run this in a terminal and type it"
fi
key="${key%$'\r'}"
case "$key" in
  "") die "the key is empty. Nothing was stored." ;;
  *[[:space:]]*) die "that is no key: it has a space in it. Nothing was stored." ;;
esac

key_stays_here
BAO="${OPENBAO_ADDR:-http://localhost:8200}/v1/secret/data/swarm/hosted-$PROVIDER"
bao() { printf 'X-Vault-Token: %s\n' "${OPENBAO_TOKEN:-$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env 2> /dev/null | grep . || echo dev-root)}"; }
# printf is the shell's own: the key reaches jq and curl on standard input only
printf '%s\n' "$key" | jq -Rnc '{data: {api_key: input}}' \
  | curl -sSf --noproxy '*' -X POST "$BAO" -H @<(bao) -H "Content-Type: application/json" -d @- > /dev/null \
  || die "OpenBao did not take it (${OPENBAO_ADDR:-http://localhost:8200}): is the stack up (make start)? Nothing was stored."
say "stored the key for $PROVIDER in OpenBao (secret/swarm/hosted-$PROVIDER)"
say "OpenBao's development server keeps it in memory only: after it restarts (make down, a reboot) run this again"
