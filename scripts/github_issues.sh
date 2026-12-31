#!/usr/bin/env bash
# `make github-issues [OFF=1]` (lane C, C4): issues labelled `swarm-ready` in the GitHub
# home of each repository the swarm serves become tasks, and each task's result is written
# back on its issue. Off until a token is there; docs/GITHUB.md says which it should be.
#   … | make github-issues     the token on standard input: gh auth token | make github-issues
#   make github-issues         asks for it on a terminal, unless one is kept here already
#   make github-issues OFF=1   ends it, and forgets the token
# The token is kept in deploy/.secrets/github.token, readable by you alone, because the
# development OpenBao forgets on a restart; from there it goes to secret/data/swarm/github,
# where the reader leases it. It is never an argument, a setting or a line of a log.
#   github_issues.sh again     make start, add-repo and remove-repo: as before, where it is on
#   github_issues.sh line      its line of `make status`
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=github-issues
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
KEPT="$SECRETS/github.token"
SETTINGS="$LOCAL/github.env"
WHOSE="$LOCAL/github.server" # the server that the kept token is for, and its API
asked="$(chosen GITHUB_HOST)$(chosen GITHUB_API_URL)" # empty: whatever server it is on
server="$(chosen GITHUB_HOST)" server="${server:-github.com}"
api="$(chosen GITHUB_API_URL)" api="${api%/}"
if [ -z "$api" ]; then
  case "$server" in
    github.com) api=https://api.github.com ;;
    *.ghe.com) api="https://api.$server" ;;
    *) api="https://$server/api/v3" ;;
  esac
fi

its_own() { # `server` and `api` are those of the kept token, whatever this shell says of them
  local its_server its_api
  read -r its_server its_api 2> /dev/null < "$WHOSE" || return 0 # none, or put there by hand
  server="$its_server" api="$its_api"
}
key_stays_here
bao() { # $1 = method, $2 = path below /v1/secret, rest = curl's words
  local method="$1" path="$2"
  shift 2
  curl -sf --noproxy '*' -m 10 -X "$method" -H @<(printf 'X-Vault-Token: %s\n' "${OPENBAO_TOKEN:-$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env 2> /dev/null | grep . || echo dev-root)}") \
    "$@" "${OPENBAO_ADDR:-http://localhost:8200}/v1/secret/$path"
}
store() { # the token on standard input -> OpenBao
  { printf '{"data":{"token":"'; tr -d '[:space:]'; printf '"}}'; } | bao POST data/swarm/github -d @- > /dev/null
}
homes() { # "<repository here>=<repository there> …", of those whose home is on that server
  local name home web map=""
  while IFS= read -r name; do
    [ -n "$(source_of "$name")" ] && home="$(home_of "$name" 2> /dev/null)" || continue
    web="$(web_of "$home")" home="${web#*://*/}"
    case "$(lower "$web")" in "http://$(lower "$server")/"* | "https://$(lower "$server")/"*) ;; *) continue ;; esac
    case "$home" in */*/* | /* | */) ;; */*) map="$map $(active_owner)/$name=$home" ;; esac
  done <<< "$(all_repos)"
  echo "${map# }"
}
end_it() { # one that begins again and again is none that runs
  [ -z "$("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy \
    --filter label=com.docker.compose.service=github-issues 2> /dev/null)" ] \
    || logged github compose "--profile github rm -sf github-issues"
}
can_begin() {
  local every
  every="$(chosen GITHUB_POLL_S)"
  case "${every:=60}" in *[!0-9]* | ? | 0*) die "GITHUB_POLL_S=$every: a number of seconds, 10 at least" ;; esac
  "$RUNTIME" run --rm --network none --entrypoint test "$INGEST_TAG" -f ingest/github_issues.py < /dev/null > /dev/null 2>&1 \
    || die "the image $INGEST_TAG is of an earlier version: make start"
}
begin() { # $1 = the homes; returns when the reader has said that it reads
  local said
  can_begin
  printf '%s\n' "GITHUB_API_URL=$api" "GITHUB_HOMES=$1" "SWARM_REPOS=$(repos_map)" \
    "FORGEJO_OWNER=$(active_owner)" "FORGEJO_REPO=$(first_repo)" > "$SETTINGS"
  logged github compose "--profile github up -d --no-deps github-issues"
  for _ in $(seq 60); do # it starts in a second or two; one that ends at once is started again
    said="$("$RUNTIME" logs --tail 300 "$(service github-issues)" 2>&1)"
    case "$said" in *"github-issues INFO "* | *"github-issues WARNING "*) return ;; esac
    sleep 0.5
  done
  die "the reader does not start: $(tail -1 <<< "$said")"
}
sees() { # $1 = a repository there; the token on standard input: the answer's status
  local proxy
  proxy="$(chosen GITHUB_PROXY)"
  { printf 'Authorization: Bearer '; tr -d '[:space:]'; echo; } \
    | curl -sL -o /dev/null -m 30 -w '%{http_code}' ${proxy:+-x "$proxy"} -H @- "$api/repos/$1/issues?per_page=1"
}

case "${1:-}" in
  line)
    its_own
    if ! running github-issues; then
      [ ! -s "$KEPT" ] || echo "github   the issues on $server are not read: make start"
      exit 0
    fi
    # its last word on how it goes; what it made and wrote is no answer to that
    said="$("$RUNTIME" logs --tail 300 "$(service github-issues)" 2>&1)"
    last="$(grep -E '^github-issues (WARNING|ERROR) |^github-issues INFO (reading|all of it) ' <<< "$said" | tail -1)"
    grep -qE '^(github-issues|issue-sync) ' <<< "$said" || [ -z "$said" ] \
      || last="- ERROR it does not start: $(tail -1 <<< "$said")"
    names="$(sed -n 's/^GITHUB_HOMES=//p' "$SETTINGS" 2> /dev/null | tr ' ' '\n' | sed 's/^[^=]*=//' | tr '\n' ' ')"
    echo "github   issues labelled swarm-ready become tasks: ${names% } on $server"
    case "$last" in *" ERROR "* | *" WARNING "*) echo "         its last word: ${last#* }" ;; esac
    exit 0 ;;
  again)
    its_own # and it stays there, until make github-issues is given one for another
    # one that is there already counts, the kept one or another that somebody put there
    if ! bao GET data/swarm/github > /dev/null; then
      [ -s "$KEPT" ] || { end_it; exit 0; }
      store < "$KEPT" || say "warning: OpenBao did not take GitHub's token: no issue is read until it has one (make start)"
    fi
    map="$(homes)"
    if [ -z "$map" ]; then
      end_it
      say "no repository served here has its home on $server: no issue is read there"
    else
      (begin "$map") || say "warning: the reader of GitHub's issues does not start"
    fi
    exit 0 ;;
  on) ;;
  *) echo "usage: github_issues.sh on | again | line" >&2; exit 2 ;;
esac

need_started
if [ -n "${OFF:-}" ] && [ "$OFF" != 0 ]; then
  its_own
  end_it
  bao DELETE metadata/swarm/github > /dev/null || die "OpenBao did not take the token away: make start, and this again"
  rm -f "$KEPT" "$SETTINGS" "$WHOSE"
  say "off: no issue on $server is read any more, and the token is forgotten here. Take it back there too, if nothing else uses it"
  exit 0
fi
token="" why=""
if [ ! -t 0 ]; then IFS= read -r -t 20 token || true; fi
token="$(tr -d '[:space:]' <<< "$token")"
# for the server that GITHUB_HOST names, else for the one that issues are read on, else github.com;
# the kept one goes to its own and to no other
[ -n "$asked" ] || its_own
if [ -z "$token" ] && { [ ! -s "$WHOSE" ] || [ "$(cat "$WHOSE")" = "$server $api" ]; }; then
  token="$(cat "$KEPT" 2> /dev/null)"
fi
map="$(homes)"
[ -n "$map" ] || die "no repository served here has its home on $server: make repos (another server: GITHUB_HOST=)"
"$RUNTIME" image inspect "$INGEST_TAG" > /dev/null 2>&1 || die "$INGEST_TAG is not built: make start"
ask() { # the token, on a terminal
  printf '%s: a token for %s that may read and write issues (it is not shown): ' "$ME" "$server"
  IFS= read -rs token
  echo
  token="$(tr -d '[:space:]' <<< "$token")"
}
refused() { # does every home take the token? Else why not, in `why`
  local one there
  case "$token" in *[!A-Za-z0-9_.-]*) why="that is no token of $server"; return 0 ;; esac
  for one in $map; do
    there="${one#*=}"
    case "$(sees "$there" <<< "$token")" in
      200) ;;
      401) why="$server does not know this token"; return 0 ;;
      403) why="this token may not read the issues of $there"; return 0 ;;
      404) why="this token does not see $there"; return 0 ;;
      410) why="$there has its issues switched off"; return 0 ;;
      *) why="$api does not answer for $there"; return 0 ;;
    esac
  done
  return 1
}
if [ -t 0 ]; then
  if [ -z "$token" ]; then ask
  elif refused; then # the kept one: it ends one day
    say "$why (the one that is kept here)"
    ask
  fi
fi
[ -n "$token" ] || die "no token: gh auth token | make github-issues, or a narrower one as docs/GITHUB.md says"
! refused || die "$why"
can_begin
# the reader that runs would lease this one with its next pass and take it to its own server; and
# one that begins anew tries at once what an earlier token was refused
end_it
rm -f "$KEPT"
echo "$server $api" > "$WHOSE"
(umask 077 && mkdir -p "$SECRETS" && printf '%s\n' "$token" > "$KEPT")
store < "$KEPT" || die "OpenBao did not take the token"
begin "$map"
say "an open issue labelled swarm-ready on $server becomes a task, and its result a comment there:"
for one in $map; do echo "  ${one#*=} -> ${one%%=*}"; done
say "labels it reads: role:backend|frontend|review|triage (none: triage), swarm-hard. make github-issues OFF=1 ends it"
