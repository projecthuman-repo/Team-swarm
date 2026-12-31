#!/usr/bin/env bash
# Who may read what in the development OpenBao (PHC-fit round, A5b). Each container holds a
# token of its own that reads the secrets it needs and no other; the store's root token is
# random, on this machine alone, and in no container but the store's.
#   keys     deploy/.secrets/openbao/<who>.env, one line each, made once (`make up`)
#   apply    those tokens and their rights in the store, which forgets them when it restarts
#            (scripts/bootstrap.sh)
#   token <who>  prints one, for a command on this machine
# On Kubernetes deploy/k8s/openbao.sh does the same with a login instead of tokens.
set -euo pipefail
cd "$(dirname "$0")/.."
KEYS=deploy/.secrets/openbao
BAO="${OPENBAO_ADDR:-http://localhost:8200}/v1"

# who | secrets it reads | secrets it writes
#   agents   the four agents, the pack runner, the relay's images  chat  `make ingest-container`
#   github   lane C's service         gateway  lane B's hosted routes
#   engine   a hosted engine's lane, on this machine: the engine itself never gets the token
#   lane     the escalation lane on this machine (`make escalation`): Claude's key
#   host     developer commands on this machine (agent/openbao.py)
WHO='agents|forgejo gateway-agents|
chat|telegram slack discord forgejo|
github|github forgejo|
gateway|hosted-*|gateway-agents
engine|forgejo gateway-agents hosted-*|
lane|forgejo claude OTHER|
host|forgejo telegram slack discord gateway-agents|'
other="${ESCALATION_SECRET_NAME:-$(./scripts/dotenv_value.sh ESCALATION_SECRET_NAME 2> /dev/null || true)}" # its key by another name
[[ "$other" =~ ^[A-Za-z0-9_-]+$ ]] || other=""
WHO="${WHO/ OTHER/${other:+ $other}}"

token() { sed -n 's/^OPENBAO_TOKEN=//p' "$KEYS/$1.env" 2> /dev/null || true; }
keys() {
  local who
  (umask 077 && mkdir -p "$KEYS")
  chmod go= "$KEYS"
  for who in root $(cut -d'|' -f1 <<< "$WHO"); do
    [ -n "$(token "$who")" ] || (umask 077 && printf 'OPENBAO_TOKEN=swarm-%s\n' "$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')" > "$KEYS/$who.env")
  done
  # the name the server takes its first root token from
  [ "$(sed -n 's/^BAO_DEV_ROOT_TOKEN_ID=//p' "$KEYS/server.env" 2> /dev/null)" = "$(token root)" ] || (umask 077 && printf 'BAO_DEV_ROOT_TOKEN_ID=%s\n' "$(token root)" > "$KEYS/server.env")
}
ask() { # $1 = method, $2 = path, the body on standard input
  curl -sf --noproxy '*' -m 10 -X "$1" -H @<(printf 'X-Vault-Token: %s\n' "$ROOT") -d @- -o /dev/null "$BAO/$2"
}
apply() {
  local who reads writes one rules
  ROOT="${OPENBAO_TOKEN:-$(token root)}"
  [ -n "$ROOT" ] || { echo "openbao: no $KEYS/root.env: make up" >&2; exit 1; }
  # tokens that live as long as the store, which is as long as its container runs
  ask POST sys/auth/token/tune <<< '{"max_lease_ttl": "87600h"}' || { echo "openbao: the store does not take $KEYS/root.env's token: make up makes its container anew" >&2; exit 1; }
  while IFS='|' read -r who reads writes; do
    rules=""
    # shellcheck disable=SC2086 # names
    for one in $reads; do rules="$rules path \\\"secret/data/swarm/$one\\\" { capabilities = [\\\"read\\\"] }"; done
    for one in $writes; do rules="$rules path \\\"secret/data/swarm/$one\\\" { capabilities = [\\\"create\\\", \\\"update\\\", \\\"read\\\"] }"; done
    ask PUT "sys/policies/acl/swarm-$who" <<< "{\"policy\": \"$rules\"}"
    ask POST auth/token/lookup <<< "{\"token\": \"$(token "$who")\"}" \
      || ask POST auth/token/create <<< "{\"id\": \"$(token "$who")\", \"policies\": [\"swarm-$who\"], \"no_default_policy\": true, \"no_parent\": true, \"ttl\": \"87600h\", \"display_name\": \"$who\"}"
  done <<< "$WHO"
  echo "each reader of the secret store has a token of its own"
}
case "${1:-}" in
  keys | apply) "$1" ;;
  # without a file: a store that somebody started with the token everybody knows
  token) said="$(token "$2")"; echo "${said:-dev-root}" ;;
  *) echo "usage: scripts/openbao_access.sh keys | apply | token <who>" >&2; exit 2 ;;
esac
