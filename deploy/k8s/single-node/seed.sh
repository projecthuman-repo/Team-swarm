#!/usr/bin/env bash
# SINGLE_NODE=1: the Forgejo of forgejo.yaml made ready for the swarm, as
# scripts/forgejo_provision.sh does it for compose: the accounts swarm-admin and swarm-bot,
# swarm/sandbox-repo from deploy/forgejo/sandbox-repo, the labels, `integration` and the
# branch rules (scripts/forgejo_setup.sh). Their tokens go from Forgejo to OpenBao on
# standard input: secret/swarm/forgejo is the bot's, which the agents may read;
# secret/swarm-admin/forgejo the administrator's, which they may not. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/../../.."
export FORGEJO_OWNER="${FORGEJO_OWNER:-swarm}" FORGEJO_REPO="${FORGEJO_REPO:-sandbox-repo}"
export FORGEJO_BOT_USER="${FORGEJO_BOT_USER:-swarm-bot}"
ADMIN=swarm-admin
say() { echo "seed: $*"; }
# shellcheck source=scripts/jq.sh
. scripts/jq.sh
work="$(mktemp -d)"
trap 'kill "${forward:-0}" 2> /dev/null || true; rm -rf "${work:?}"' EXIT

forgejo() { kubectl exec -n swarm deploy/forgejo -- su-exec git forgejo "$@"; }
# the development server's root token stays in its pod
bao() { # shellcheck disable=SC2016
  kubectl exec -i -n swarm openbao-0 -c openbao -- sh -c 'BAO_TOKEN="$VAULT_DEV_ROOT_TOKEN_ID" exec bao "$@"' _ "$@"
}
stored() { bao kv get -mount=secret -field=token "$1" 2> /dev/null || true; }

kubectl port-forward -n swarm service/forgejo :3000 > "$work/forward" 2>&1 &
forward=$!
for _ in $(seq 50); do
  port="$(sed -n 's/^Forwarding from 127\.0\.0\.1:\([0-9]*\) .*/\1/p' "$work/forward")"
  [ -z "$port" ] || break
  sleep 0.2
done
[ -n "$port" ] || { cat "$work/forward" >&2; exit 1; }
export FORGEJO_URL="http://127.0.0.1:$port"
export NO_PROXY="127.0.0.1${NO_PROXY:+,$NO_PROXY}" no_proxy="127.0.0.1${no_proxy:+,$no_proxy}"

# api <token> <method> <path> [<json>]: the token goes to curl on standard input
api() {
  printf 'Authorization: token %s\n' "$1" | curl -sS --fail-with-body -X "$2" "$FORGEJO_URL/api/v1$3" \
    -H @- -H 'Content-Type: application/json' ${4:+-d "$4"}
}
has() { api "$1" GET "$2" > /dev/null 2>&1; }

account() { # $1 = name, rest = more flags; its password is nobody's: tokens are what is used
  local name="$1" there
  shift
  there="$(forgejo admin user list | awk '{ print $2 }')"
  ! grep -qx "$name" <<< "$there" || return 0
  forgejo admin user create --username "$name" --email "$name@swarm.local" --random-password \
    --random-password-length 32 --must-change-password=false "$@" > /dev/null
  say "created the account $name"
}
token() { # $1 = name, $2 = scopes, $3 = where OpenBao keeps it: a working one -> TOKEN
  TOKEN="$(stored "$3")"
  if [ -n "$TOKEN" ] && has "$TOKEN" /user; then return; fi
  TOKEN="$(forgejo admin user generate-access-token --username "$1" --scopes "$2" --raw \
    --token-name "seed-$(date -u +%Y%m%dT%H%M%SZ)")"
  has "$TOKEN" /user || { echo "seed: the new token of $1 does not work" >&2; exit 1; }
  jq -Rnc '{token: input}' <<< "$TOKEN" | bao kv put -mount=secret "$3" - > /dev/null
  say "stored a new token of $1 in OpenBao: secret/$3"
}
account "$ADMIN" --admin
account "$FORGEJO_BOT_USER"
token "$FORGEJO_BOT_USER" write:repository,write:issue,read:user,read:organization swarm/forgejo
token "$ADMIN" all swarm-admin/forgejo

has "$TOKEN" "/orgs/$FORGEJO_OWNER" || {
  api "$TOKEN" POST /orgs "$(jq -nc --arg n "$FORGEJO_OWNER" '{username: $n, visibility: "private"}')" > /dev/null
  say "created the organisation $FORGEJO_OWNER"
}
repo="/repos/$FORGEJO_OWNER/$FORGEJO_REPO"
has "$TOKEN" "$repo" || {
  api "$TOKEN" POST "/orgs/$FORGEJO_OWNER/repos" \
    "$(jq -nc --arg n "$FORGEJO_REPO" '{name: $n, private: true, default_branch: "main"}')" > /dev/null
  say "created the repository $FORGEJO_OWNER/$FORGEJO_REPO"
}
if [ "$(api "$TOKEN" GET "$repo" | jq .empty)" = true ]; then
  cp -R deploy/forgejo/sandbox-repo "$work/repo"
  git -C "$work/repo" init -q -b main
  git -C "$work/repo" add -A
  git -C "$work/repo" -c user.name="$ADMIN" -c user.email="$ADMIN@swarm.local" commit -q -m "A small task tracker"
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $TOKEN" \
    git -C "$work/repo" -c push.negotiate=false push -q "$FORGEJO_URL/$FORGEJO_OWNER/$FORGEJO_REPO.git" main
  for _ in $(seq 30); do # the API knows a pushed branch a moment later
    ! has "$TOKEN" "$repo/branches/main" || break
    sleep 1
  done
  say "seeded main from deploy/forgejo/sandbox-repo"
fi
if [ "$(api "$TOKEN" GET "$repo/collaborators/$FORGEJO_BOT_USER/permission" 2> /dev/null | jq -r .permission)" != write ]; then
  api "$TOKEN" PUT "$repo/collaborators/$FORGEJO_BOT_USER" '{"permission": "write"}' > /dev/null
  say "gave $FORGEJO_BOT_USER write access"
fi
FORGEJO_TOKEN="$TOKEN" ./scripts/forgejo_setup.sh > "$work/setup" || { cat "$work/setup" >&2; exit 1; }
grep '^changed: ' "$work/setup" || true
say "ready: $FORGEJO_OWNER/$FORGEJO_REPO"
