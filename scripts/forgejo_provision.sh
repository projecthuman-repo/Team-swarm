#!/usr/bin/env bash
# `make forgejo-provision` (finish loop F4): make the local Forgejo ready for
# the swarm, without its web installer. Idempotent: a second run changes nothing.
#   1. start the compose service and install it (its own app.ini, in its volume)
#   2. an admin account, FORGEJO_ADMIN_USER (default swarm-admin)
#   3. the organisation and repository (FORGEJO_OWNER/FORGEJO_REPO, default
#      swarm/sandbox-repo), seeded from deploy/forgejo/sandbox-repo when new;
#      with FORGEJO_SEED=0 a repository that is not there stays away: exit 4
#   4. the bot account (FORGEJO_BOT_USER, default swarm-bot), write access to
#      that repository only, its token in OpenBao at secret/data/swarm/forgejo
#   5. scripts/forgejo_setup.sh: labels, `integration`, branch protection
# For a local, loopback-bound Forgejo and its throwaway accounts — not for a
# Forgejo people already use: there, create the bot by hand (docs/RUNBOOK.md).
#
# The generated secrets stay in deploy/.secrets/ (git-ignored, mode 600) and in
# OpenBao. OpenBao's dev server forgets them when it restarts; run this again.
# No secret is printed or put on a command line of this machine: they travel on
# standard input or in the environment.
set -euo pipefail
cd "$(dirname "$0")/.."
export FORGEJO_URL="${FORGEJO_URL:-http://localhost:3000}"
export FORGEJO_OWNER="${FORGEJO_OWNER:-swarm}" FORGEJO_REPO="${FORGEJO_REPO:-sandbox-repo}"
export FORGEJO_BOT_USER="${FORGEJO_BOT_USER:-swarm-bot}"
ADMIN="${FORGEJO_ADMIN_USER:-swarm-admin}"
BAO="${OPENBAO_ADDR:-http://localhost:8200}/v1/secret/data/swarm/forgejo"
SECRETS=deploy/.secrets
SEED=deploy/forgejo/sandbox-repo
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
[ -n "$RUNTIME" ] || { echo "forgejo-provision: neither podman nor docker found" >&2; exit 1; }
say() { echo "forgejo-provision: $*"; }
# shellcheck source=scripts/jq.sh
. scripts/jq.sh
umask 077
mkdir -p "$SECRETS"
chmod go= "$SECRETS" # a directory with a default ACL (every GitHub codespace's) ignores the umask
trap 'rm -f "$SECRETS"/new.*' EXIT

header() { printf 'Authorization: token %s\n' "$(cat "$SECRETS/$1")"; } # $1 = token file
# api <token file> <method> <path> [<json>]: prints the body; fails on HTTP errors.
# The token arrives on standard input, the JSON holds no secret.
api() {
  header "$1" | curl -sS --fail-with-body -X "$2" "$FORGEJO_URL/api/v1$3" -H @- \
    -H 'Content-Type: application/json' ${4:+-d "$4"}
}
has() { api "$1" GET "$2" > /dev/null 2>&1; }

# --- 1. the service, installed ---------------------------------------------------
forgejos() { "$RUNTIME" ps "$@" --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME:-deploy}" \
  --filter label=com.docker.compose.service=forgejo | head -1; }
make --no-print-directory forgejo
container="$(forgejos -q)"
forgejo() { "$RUNTIME" exec -u git "$container" forgejo "$@"; }
answers() { # $1 = path, $2 = the status that means not yet; 60 s
  local code
  for _ in $(seq 60); do
    code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$FORGEJO_URL$1" || true)"
    case "$code" in 000 | 5?? | "$2") sleep 1 ;; *) return ;; esac
  done
  return 1
}
answers / 000 || {
  container="$(forgejos -aq)" # one that stopped at once is there too
  [ -z "$container" ] || "$RUNTIME" logs --tail 5 "$container" >&2
  echo "forgejo-provision: nothing answers at $FORGEJO_URL" >&2
  exit 1
}
# lane D (D5): whose data these are, once for each new container (deploy/forgejo/series.sh)
if [ "$(cat "$SECRETS/forgejo.seen" 2> /dev/null || true)" != "$container" ]; then
  "$RUNTIME" logs "$container" 2>&1 | grep '^forgejo-series: ' || true
  echo "$container" > "$SECRETS/forgejo.seen"
fi
# installed or not is what its own configuration says: an installed server that
# asks for a sign-in refuses API calls too, and must keep its SECRET_KEY
# shellcheck disable=SC2016 # expanded inside the container
if ! "$RUNTIME" exec -u git "$container" sh -c \
  'grep -qiE "^INSTALL_LOCK *= *true" "$GITEA_CUSTOM/conf/app.ini"'; then
  # shellcheck disable=SC2016 # expanded inside the container, where the keys stay
  "$RUNTIME" exec -u git "$container" sh -c '
    export FORGEJO__security__INSTALL_LOCK=true
    export FORGEJO__security__SECRET_KEY="$(forgejo generate secret SECRET_KEY)"
    export FORGEJO__security__INTERNAL_TOKEN="$(forgejo generate secret INTERNAL_TOKEN)"
    export FORGEJO__service__DISABLE_REGISTRATION=true
    environment-to-ini --config "$GITEA_CUSTOM/conf/app.ini" && forgejo migrate' > /dev/null
  "$RUNTIME" restart "$container" > /dev/null
  answers /api/v1/version 404 || { echo "forgejo-provision: no API after the installation" >&2; exit 1; }
  say "installed"
fi

# --- 2. and 4. accounts and tokens ---------------------------------------------------
# lane D (D5): each series of Forgejo has accounts of its own, so <name>.password.<series>
# keeps the password of each, and <name>.password is the one of the server that runs. An empty
# <name>.password.<series> is an account whose password was not written down: the run stopped
series="$(forgejo --version | sed -n 's/^[Ff]orgejo version \([0-9][0-9]*\).*/\1/p')"
[ -n "$series" ] || { echo "forgejo-provision: forgejo --version tells no version" >&2; exit 1; }
write_to() { cp "$1" "$SECRETS/new.put" && mv "$SECRETS/new.put" "$2" || { echo "forgejo-provision: cannot write $2" >&2; exit 1; }; }
keep() { # $1 = a password file about to be written: what it has stays in another one
  local all="${1%.password*}.password" one
  [ -s "$1" ] || return 0
  for one in "$all" "$all".*; do
    if [ "$one" != "$1" ] && cmp -s "$1" "$one"; then return 0; fi
  done
  write_to "$1" "$all.of-$(date -u +%Y%m%dT%H%M%S)-$RANDOM"
}
put() { # $1 = a file with a password, $2 = where to: there whole or not at all
  cmp -s "$1" "$2" || { keep "$2"; write_to "$1" "$2"; }
}
signs_in() { # $1 = name, $2 = file with the password
  local code
  code="$(printf 'user = "%s:%s"\n' "$1" "$(sed 's/["\\]/\\&/g' "$2")" \
    | curl -s -o /dev/null -w '%{http_code}' -K - "$FORGEJO_URL/api/v1/user" || true)"
  case "$code" in 200 | 403) return 0 ;; 401) return 1 ;; esac
  echo "forgejo-provision: $FORGEJO_URL answers a sign-in with $code" >&2 # says nothing about the password
  exit 1
}
account() { # $1 = name, rest = extra flags; the password goes to the secrets directory
  local name="$1" out
  shift
  out="$(forgejo admin user list)" || exit 1 # an error does not say that there is none
  if awk '{ print $2 }' <<< "$out" | grep -x "$name" > /dev/null; then return; fi
  keep "$SECRETS/$name.password.$series"
  : > "$SECRETS/$name.password.$series"
  out="$(forgejo admin user create --username "$name" --email "$name@swarm.local" \
    --random-password --random-password-length 32 --must-change-password=false "$@")"
  sed -n "s/^generated random password is '\(.*\)'$/\1/p" <<< "$out" > "$SECRETS/new.password"
  [ -s "$SECRETS/new.password" ] || { echo "forgejo-provision: no password for $name" >&2; exit 1; }
  put "$SECRETS/new.password" "$SECRETS/$name.password.$series"
  put "$SECRETS/new.password" "$SECRETS/$name.password"
  say "created the account $name"
}
password() { # $1 = name: the file has this server's, or it is found again, or a new one is set
  local file="$SECRETS/$1.password" mine="$SECRETS/$1.password.$series" one
  for one in "$file" "$mine" "$file".*; do
    if [ ! -s "$one" ] || ! signs_in "$1" "$one"; then continue; fi
    put "$one" "$mine"
    [ "$one" != "$file" ] || return 0
    put "$mine" "$file"
    say "the password of $1 is the one of this server again"
    return 0
  done
  if [ -s "$file" ] && { [ ! -e "$mine" ] || [ -s "$mine" ]; }; then # as before: not ours to change
    say "the password in $file does not sign in; if $1 has another one on this server, write it there"
    return 0
  fi
  # the secrets directory was lost, the volume was not
  od -An -N20 -tx1 /dev/urandom | tr -d ' \n' > "$SECRETS/new.password"
  jq -Rnc --arg n "$1" '{login_name: $n, source_id: 0, password: input, must_change_password: false}' \
    < "$SECRETS/new.password" \
    | curl -sSf -X PATCH "$FORGEJO_URL/api/v1/admin/users/$1" -H @<(header "$ADMIN.token") \
      -H 'Content-Type: application/json' -d @- > /dev/null
  put "$SECRETS/new.password" "$mine"
  put "$SECRETS/new.password" "$file"
  say "set a new password for $1"
}
token() { # $1 = name, $2 = scopes: a working token in deploy/.secrets/<name>.token
  local file="$1.token"
  if [ -s "$SECRETS/$file" ] && has "$file" /user; then return; fi
  forgejo admin user generate-access-token --username "$1" --scopes "$2" --raw \
    --token-name "provision-$(date -u +%Y%m%dT%H%M%SZ)" > "$SECRETS/new.token"
  mv "$SECRETS/new.token" "$SECRETS/$file"
  has "$file" /user || { echo "forgejo-provision: the new token of $1 does not work" >&2; exit 1; }
  say "created a token for $1"
}
account "$ADMIN" --admin
token "$ADMIN" all
password "$ADMIN"
account "$FORGEJO_BOT_USER"
password "$FORGEJO_BOT_USER"
token "$FORGEJO_BOT_USER" write:repository,write:issue,read:user,read:organization
if [ "${SWARM_LOCAL_CI:-0}" = 1 ]; then # P2: whose approval merges (scripts/forgejo_gates.sh)
  account swarm-checker
  password swarm-checker
  token swarm-checker write:repository,read:user
fi

# --- 3. the organisation and the repository ---------------------------------------------
root="$ADMIN.token"
owns="/orgs/$FORGEJO_OWNER"
if ! has "$root" "$owns"; then
  if has "$root" "/users/$FORGEJO_OWNER"; then # a Forgejo set up by hand: an ordinary account
    owns="/admin/users/$FORGEJO_OWNER"
  else
    api "$root" POST /orgs "$(jq -nc --arg n "$FORGEJO_OWNER" '{username: $n, visibility: "private"}')" > /dev/null
    say "created the organisation $FORGEJO_OWNER"
  fi
fi
repo="/repos/$FORGEJO_OWNER/$FORGEJO_REPO"
if [ "${FORGEJO_SEED:-1}" = 0 ]; then # an error is no answer: only 404, or an empty one
  there="$(header "$root" | curl -sS -o "$SECRETS/new.repo" -w '%{http_code}' -H @- "$FORGEJO_URL/api/v1$repo")"
  case "$there:$(jq .empty < "$SECRETS/new.repo" 2> /dev/null || true)" in
    200:false) ;;
    404:* | 200:true) echo "forgejo-provision: $FORGEJO_OWNER/$FORGEJO_REPO is not there" >&2; exit 4 ;;
    *) echo "forgejo-provision: Forgejo answers $there for $FORGEJO_OWNER/$FORGEJO_REPO" >&2; exit 1 ;;
  esac
fi
has "$root" "$repo" || {
  api "$root" POST "$owns/repos" \
    "$(jq -nc --arg n "$FORGEJO_REPO" '{name: $n, private: true, default_branch: "main"}')" > /dev/null
  say "created the repository $FORGEJO_OWNER/$FORGEJO_REPO"
}
if [ "$(api "$root" GET "$repo" | jq .empty)" = true ]; then
  work="$(mktemp -d)"
  cp -r "$SEED/." "$work/"
  git -C "$work" init -q -b main
  git -C "$work" add -A
  # nobody's signature and nobody's hooks: the user's own git configuration may ask for both
  git -C "$work" -c user.name="$ADMIN" -c user.email="$ADMIN@swarm.local" \
    -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q -m "A small task tracker"
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="$(header "$root")" \
    git -C "$work" -c push.gpgSign=false -c core.hooksPath=/dev/null push -q "$FORGEJO_URL/$FORGEJO_OWNER/$FORGEJO_REPO.git" main
  rm -rf "${work:?}"
  for _ in $(seq 30); do # the API knows a pushed branch a moment later
    has "$root" "$repo/branches/main" && break
    sleep 1
  done
  say "seeded main from $SEED"
elif ! has "$root" "$repo/branches/main"; then
  echo "forgejo-provision: $FORGEJO_OWNER/$FORGEJO_REPO has commits but no branch main: nothing changed in it" >&2
  exit 1
fi
if [ "$(api "$root" GET "$repo/collaborators/$FORGEJO_BOT_USER/permission" 2> /dev/null | jq -r .permission)" != write ]; then
  api "$root" PUT "$repo/collaborators/$FORGEJO_BOT_USER" '{"permission": "write"}' > /dev/null
  say "gave $FORGEJO_BOT_USER write access"
fi

# --- 4. the bot's token in OpenBao ----------------------------------------------------------
bao() { printf 'X-Vault-Token: %s\n' "${OPENBAO_TOKEN:-$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env 2> /dev/null | grep . || echo dev-root)}"; }
bot="$SECRETS/$FORGEJO_BOT_USER.token"
if ! cmp -s <(curl -sf "$BAO" -H @<(bao) | jq -r '.data.data.token') "$bot"; then
  jq -Rnc '{data: {token: input}}' < "$bot" | curl -sSf -X POST "$BAO" -H @<(bao) -d @- > /dev/null
  say "stored the bot token in OpenBao"
fi

# --- 5. labels, integration, protection --------------------------------------------------------
FORGEJO_TOKEN="$(cat "$SECRETS/$root")" ./scripts/forgejo_setup.sh > "$SECRETS/new.setup" || {
  cat "$SECRETS/new.setup" >&2
  exit 1
}
grep '^changed: ' "$SECRETS/new.setup" || true
say "ready: $FORGEJO_URL/$FORGEJO_OWNER/$FORGEJO_REPO (accounts in $SECRETS/)"
