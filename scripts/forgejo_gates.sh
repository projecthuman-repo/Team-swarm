#!/usr/bin/env bash
# `make forgejo-gates` (product round P2): pull requests of the active repository
# (lane C: of each repository served, by services of its own)
# are checked and merged on this machine. `make start` and `make add-repo` run it.
#   SWARM_LOCAL_CI=1 (default)  Forgejo's runner, the checker and the sandbox of
#                               deploy/compose.yaml, profile `gates`; `integration`
#                               takes only what the checker found green and merges
#   SWARM_LOCAL_CI=0            none of them: pull requests wait, armed, for the
#                               status `gates` from a runner elsewhere, as before
# `forgejo_gates.sh bounds`: what the server refuses the bot, in every repository it has, also
# one that is not served now, or not any more (A5a); `make start` runs it.
# Idempotent. The runner's secret and the checker's token go from deploy/.secrets/
# into a volume each, on standard input; no agent, and not OpenBao, which the agents
# can read, ever holds them.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2034 # read by the library
ME=forgejo-gates
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
umask 077
need_started
bounded=1 # A5a: the bot's token opens feature/* and nothing else
[ "$(chosen SWARM_BOT_BOUNDED)" != 0 ] || bounded=0
install_hook() { # $1 = its name on the server, $2 = the file here, $3 = what it does
  local wanted
  wanted="$(sed "s/@BOT@/$(chosen FORGEJO_BOT_USER | grep . || echo swarm-bot)/; s/@BOUNDED@/$bounded/" "$2")"
  if [ "$("$RUNTIME" exec -u git "$forgejo" cat "$1" 2> /dev/null || true)" != "$wanted" ]; then
    # shellcheck disable=SC2016 # expanded inside the container
    "$RUNTIME" exec -i -u git "$forgejo" sh -c 'cat > "$1.new" && chmod 755 "$1.new" && mv "$1.new" "$1"' \
      _ "$1" <<< "$wanted"
    echo "changed: the server refuses the bot $3"
  fi
}
install_bounds() { # $1 = a repository's directory on the server
  # lane C: a human promotes to main, whoever checks the pull requests
  install_hook "$1/hooks/pre-receive.d/swarm-human" deploy/forgejo/pre-receive-swarm-human.sh "a push or a merge into main"
  install_hook "$1/hooks/reference-transaction" deploy/forgejo/reference-transaction-swarm-human.sh "another branch in the place of main or integration"
}
if [ "${1:-}" = bounds ]; then
  forgejo="$(service forgejo)" owner="$(active_owner)"
  # shellcheck disable=SC2016 # expanded inside the container
  while IFS= read -r one; do
    case "$one" in "" | *.wiki.git) ;; *) install_bounds "$one" < /dev/null ;; esac
  done <<< "$("$RUNTIME" exec -u git "$forgejo" sh -c 'ls -1d "/data/git/repositories/$1/"*.git 2> /dev/null' _ "$(tr '[:upper:]' '[:lower:]' <<< "$owner")")"
  admin bounds "$bounded" all
  exit
fi
# lane C: run by hand, it sees to every repository; with FORGEJO_REPO set, to that one
if [ -z "${FORGEJO_REPO:-}" ]; then
  each_gate || die "the local check of a further repository failed: $LOGS"
  # and then to whose the four agents are, which a shell may have named when they were started
  if several && [ "$(first_repo)" != "$(active_repo)" ]; then on_repo "$(first_repo)"; fi
fi
repo="$(active_repo)" owner="$(active_owner)" key="$(repo_key)"
p="${key:+repo-$key-}" # a further repository's services and volumes begin so
hooks=/data/git/repositories/"$(tr '[:upper:]' '[:lower:]' <<< "$owner/$repo")".git/hooks/pre-receive.d
hook="$hooks/swarm-protect"
forgejo="$(service forgejo)"
[ -s "$SECRETS/swarm-admin.token" ] || die "no administrator's token in $SECRETS: make start"
SERVICES="${p}actions-runner ${p}gate-checker ${p}gate-sandbox"

install_bounds "${hooks%/hooks/*}"
admin bounds "$bounded"
services_for "$repo" || die "a service that the checks of $repo name does not run" # lane D

if [ "$(chosen SWARM_LOCAL_CI)" = 0 ]; then
  admin off
  compose "--profile gates rm -sf $SERVICES" > /dev/null 2>&1
  "$RUNTIME" exec -u git "$forgejo" rm -f "$hook"
  say "off: pull requests of $owner/$repo wait for the status 'gates' of a runner elsewhere"
  exit 0
fi

# --- the checker's account, its rights and the bot's -------------------------------
[ -s "$SECRETS/swarm-checker.token" ] || die "no checker's token in $SECRETS: SWARM_LOCAL_CI=1 make forgejo-provision"
admin access

# --- what the bot may not push --------------------------------------------------------
install_hook "$hook" deploy/forgejo/pre-receive-swarm-protect.sh "changes to what defines the checks"

# --- the rule, and whose check it is -----------------------------------------------------
said="$(admin on)" || exit 1
grep '^changed: ' <<< "$said" || true
if own="$(grep '^own ' <<< "$said")"; then
  compose "--profile gates rm -sf $SERVICES" > /dev/null 2>&1
  mkdir -p "$LOCAL/own-gates"
  echo "$own" > "$LOCAL/own-gates/$repo" # make status: nothing is missing
  say "$owner/$repo has a gates job of its own: ${own#own }. It needs a runner with that label, registered by you; the swarm's local check stays out of its way"
  exit 0
fi

rm -f "$LOCAL/own-gates/${repo:?}"

# --- the runner's registration ---------------------------------------------------------------
secret="$SECRETS/runner-$repo.secret"
[ -s "$secret" ] || od -An -N20 -tx1 /dev/urandom | tr -d ' \n' > "$secret"
# `=true`: a lone `-` is an argument of its own to Forgejo 15, which then registers a
# runner for every repository and says nothing (lane D, D5); 11 takes both
uuid="$("$RUNTIME" exec -i -u git "$forgejo" forgejo forgejo-cli actions register --secret-stdin=true \
  --scope "$owner/$repo" --name local --labels swarm-gates < "$secret" \
  | grep -oE '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}' | tail -1)"
[ -n "$uuid" ] || die "Forgejo did not register the runner"

# --- a volume for each secret ---------------------------------------------------------------------
compose "--profile gates create $SERVICES" > "$SECRETS/new.create" 2>&1 || {
  cat "$SECRETS/new.create" >&2
  die "the services of the local check could not be made"
}
rm -f "$SECRETS/new.create"
fill() { # $1 = volume, $2 = owner, $3 = directory whose files go in; prints "changed" if they were others
  local image
  image="$("$RUNTIME" inspect --format '{{.Config.Image}}' "$("$RUNTIME" ps -aq \
    --filter label=com.docker.compose.project=deploy --filter "label=com.docker.compose.service=$4" | head -1)")"
  # shellcheck disable=SC2016 # expanded inside the container
  tar -C "$3" -cf - . | "$RUNTIME" run --rm -i --network none --user 0 --entrypoint sh \
    -v "deploy_$1:/volume" "$image" -c '
      set -e
      mkdir /tmp/new && tar -xf - -C /tmp/new
      same=yes
      for f in /tmp/new/*; do cmp -s "$f" "/volume/$(basename "$f")" || same=no; done
      [ "$same" = no ] || exit 0
      cp /tmp/new/* /volume/ && chown -R "$1:$1" /volume && chmod 700 /volume && chmod 400 /volume/*
      echo changed' _ "$2"
}
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
mkdir "$work/runner" "$work/checker"
cp "$secret" "$work/runner/secret"
cp "$SECRETS/swarm-checker.token" "$work/checker/token"
cat > "$work/runner/config.yaml" << E
log: { level: warning, job_level: info }
runner:
  capacity: 1
  timeout: 6h
  shutdown_timeout: 10s
  envs: { GATE_CHECKER: "${p}gate-checker" }
cache: { enabled: false }
host: { workdir_parent: /data/work }
server:
  connections:
    local:
      url: http://forgejo:3000/
      uuid: $uuid
      token_url: file:/config/secret
      labels: ["swarm-gates:host"]
E
runner="$(fill "${p}gates-runner" 1000 "$work/runner" "${p}actions-runner")"
checker="$(fill "${p}gates-checker" 10001 "$work/checker" "${p}gate-checker")"
compose "--profile gates up -d --no-deps $SERVICES" > "$work/up" 2>&1 || {
  cat "$work/up" >&2
  die "the local check does not start"
}
# another Forgejo refused the runner until it was registered above (lane D, D5)
server="$("$RUNTIME" inspect --format '{{.Id}}' "$forgejo")"
[ "$(cat "$SECRETS/runner-$repo.server" 2> /dev/null || true)" = "$server" ] || runner=changed
[ -z "$runner" ] || "$RUNTIME" restart "$(service "${p}actions-runner")" > /dev/null
echo "$server" > "$SECRETS/runner-$repo.server"
[ -z "$checker" ] || "$RUNTIME" restart "$(service "${p}gate-checker")" > /dev/null
[ -z "$runner$checker" ] || echo "changed: the runner and the checker have their secrets"
say "pull requests of $owner/$repo into integration are checked and merged here"
