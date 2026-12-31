#!/usr/bin/env bash
# What lane A proves on the running swarm (PHC-fit round): each word is one row of
# docs/loop/lane-a/evidence.tsv, recorded by scripts/finish_record.sh. It leaves the
# repositories as it found them, but for the task that `reviewer`, `tunnel` and `cut` give.
#   lane_a_proofs.sh bounds    A5a: git and the API with the bot's token, in every repository
#   lane_a_proofs.sh forced    A5a: a forced push to its own feature/* branch
#   lane_a_proofs.sh rules     A5a: hooks and rule are on every repository that is served
#   lane_a_proofs.sh access    A5b: what an agent's container reads of the secret store
#   lane_a_proofs.sh root      A5b: who holds the store's root token
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=lane-a-proofs
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
need_started
AT=http://localhost:3000 work="$(mktemp -d)" bad=0
trap 'rm -rf "${work:?}"' EXIT
repositories() { # every one that the server has
  "$RUNTIME" exec -u git "$(service forgejo)" sh -c 'cd "/data/git/repositories/$1" && ls -1d *.git' _ "$(tr '[:upper:]' '[:lower:]' <<< "$(active_owner)")" \
    | sed 's/\.git$//' | grep -v '\.wiki$'
}
as() { # $1 = bot | admin, $2 = method, $3 = path, $4 = body: the status, the answer in $work/said
  printf 'Authorization: token %s\n' "$(cat "$SECRETS/swarm-$1.token")" | curl -s --noproxy '*' -o "$work/said" -w '%{http_code}' \
    -X "$2" -H @- -H 'Content-Type: application/json' ${4:+-d "$4"} "$AT/api/v1/repos/$repo$3"
}
by_git() { # $1 = bot | admin, rest = git push's words; the login by git's own environment
  local who="$1"
  shift
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_TERMINAL_PROMPT=0 no_proxy=localhost \
    GIT_CONFIG_VALUE_0="Authorization: token $(cat "$SECRETS/swarm-$who.token")" git -C "$work/clone" "$@" > "$work/git" 2>&1
}
expect() { # $1 = refused | done, $2 = what, $3 = 0 where it went through
  local was=refused
  [ "$3" != 0 ] || was="done"
  if [ "$was" = "$1" ]; then echo "ok   $repo: $2: $was"; else echo "FAIL $repo: $2: $was"; bad=1; fi
}
api() { # $1 = what is expected, $2 = what it is, rest = as bot …
  local want="$1" what="$2" code
  shift 2
  code="$(as bot "$@")"
  case "$code" in 2*) expect "$want" "$what (HTTP $code)" 0 ;; *) expect "$want" "$what (HTTP $code)" 1 ;; esac
}
clone() {
  rm -rf "$work/clone"
  mkdir "$work/clone"
  by_git admin init -q && by_git admin fetch -q --depth 1 "$AT/$repo.git" main || die "$repo cannot be read: $(tail -1 "$work/git")"
  by_git admin -c user.name=proof -c user.email=proof@swarm.invalid -c commit.gpgsign=false checkout -q -b proof FETCH_HEAD
  by_git admin -c user.name=proof -c user.email=proof@swarm.invalid -c commit.gpgsign=false commit -q --allow-empty -m proof || die "no commit: $(cat "$work/git")"
  remote="$AT/$repo.git"
}
bounds() {
  local name
  for name in $(repositories); do
    repo="$(active_owner)/$name"
    clone
    by_git admin push -q "$remote" proof:refs/heads/proof/other proof:refs/tags/proof-tag || die "the administrator cannot push: $(tail -2 "$work/git")"
    by_git bot push -q "$remote" proof:refs/heads/release/proof; expect refused "git: push to release/proof" $?
    by_git bot push -q "$remote" proof:refs/heads/proof/other -f; expect refused "git: push to another's branch" $?
    by_git bot push -q "$remote" proof:refs/tags/proof-of-the-bot; expect refused "git: a tag" $?
    by_git bot push -q "$remote" :refs/heads/proof/other; expect refused "git: deleting another's branch" $?
    by_git bot push -q "$remote" :refs/tags/proof-tag; expect refused "git: deleting a tag" $?
    by_git bot push -q "$remote" proof:refs/heads/main; expect refused "git: push to main" $?
    by_git bot push -q "$remote" proof:refs/heads/integration; expect refused "git: push to integration" $?
    api refused "API: a branch release/proof" POST /branches '{"new_branch_name": "release/proof", "old_ref_name": "main"}'
    api refused "API: a file on another's branch" POST /contents/proof '{"branch": "proof/other", "content": "eA==", "message": "x"}'
    api refused "API: a tag" POST /tags '{"tag_name": "proof-of-the-bot", "target": "main"}'
    api refused "API: a release with a tag" POST /releases '{"tag_name": "proof-of-the-bot", "target_commitish": "main"}'
    api refused "API: deleting a tag" DELETE /tags/proof-tag
    api refused "API: deleting another's branch" DELETE /branches/proof%2Fother
    api refused "API: renaming another's branch" PATCH /branches/proof%2Fother '{"name": "feature/proof"}'
    api refused "API: deleting integration" DELETE /branches/integration
    [ "$(as admin GET /branches/proof%2Fother)" = 200 ] && [ "$(as admin GET /tags/proof-tag)" = 200 ] \
      && [ "$(as admin GET /branches/release%2Fproof)" = 404 ] && [ "$(as admin GET /tags/proof-of-the-bot)" = 404 ]
    expect "done" "all branches and tags are as they were" $?
    by_git admin push -q "$remote" :refs/heads/proof/other :refs/tags/proof-tag; expect "done" "git: a human deletes both" $?
  done
}
forced() {
  local name
  for name in $(repositories); do
    repo="$(active_owner)/$name"
    clone
    by_git bot push -q "$remote" proof:refs/heads/feature/proof-a5a; expect "done" "git: push to feature/proof-a5a" $?
    by_git admin -c user.name=proof -c user.email=proof@swarm.invalid -c commit.gpgsign=false commit -q --amend --allow-empty -m again
    by_git bot push -q "$remote" proof:refs/heads/feature/proof-a5a; expect refused "git: another history without force" $?
    by_git bot push -q -f "$remote" proof:refs/heads/feature/proof-a5a; expect "done" "git: the same, forced" $?
    by_git bot push -q "$remote" :refs/heads/feature/proof-a5a; expect "done" "git: deleting its own branch" $?
  done
}
rules() {
  local name hooks at
  at="$(service forgejo)"
  for name in $(repositories); do
    repo="$(active_owner)/$name"
    hooks="/data/git/repositories/$(tr '[:upper:]' '[:lower:]' <<< "$repo").git/hooks"
    "$RUNTIME" exec "$at" grep -q 'if \[ "1" != 0 \]\|if \[ "1" = 1 \]' "$hooks/pre-receive.d/swarm-human"; expect "done" "the hook for pushes" $?
    "$RUNTIME" exec "$at" grep -q 'if \[ "1" = 1 \]' "$hooks/reference-transaction"; expect "done" "the hook for the API's deletions" $?
    as admin GET /tag_protections > /dev/null
    jq -e 'any(.[]; .name_pattern == "*" and .whitelist_usernames == ["swarm-admin"])' "$work/said" > /dev/null; expect "done" "the rule for tags" $?
  done
}
access() { # asked by a program inside, with the token that the container has
  local agent key=deploy/.secrets/openbao/root.env root
  root="$(sed -n 's/^OPENBAO_TOKEN=//p' "$key")"
  bao() { printf 'X-Vault-Token: %s\n' "$root" | curl -sf --noproxy '*' -X "$1" -H @- ${3:+-d "$3"} "http://localhost:8200/v1/$2"; }
  # stand-ins where the owner stored none: never over a key that is there
  local made="" name
  for name in hosted-proof github; do
    bao GET "secret/data/swarm/$name" > /dev/null || { bao POST "secret/data/swarm/$name" '{"data": {"token": "a-stand-in", "api_key": "a-stand-in"}}' > /dev/null && made="$made $name"; }
  done
  repo="the secret store"
  for agent in $("$RUNTIME" ps --filter label=com.docker.compose.project=deploy --format '{{.Names}}' | grep -- '-agent-'); do
    "$RUNTIME" exec -i "$agent" python - > "$work/said" << 'P'
import requests
from agent import openbao
def ask(path, method="GET", token=openbao.OPENBAO_TOKEN, **kw):
    r = requests.request(method, f"{openbao.OPENBAO_ADDR}/v1/{path}", headers={"X-Vault-Token": token}, timeout=9, **kw)
    return r.status_code
print("lease", bool(openbao.lease_secret("forgejo")))
for path in ("secret/data/swarm/hosted-proof", "secret/data/swarm/github", "secret/data/swarm/hosted-*", "secret/data/swarm/telegram",
             "secret/metadata/swarm?list=true", "secret/metadata/swarm/github", "sys/policies/acl?list=true", "sys/raw/", "auth/token/accessors?list=true"):
    print(path, ask(path))
print("known-token", ask("secret/data/swarm/github", token="dev-root"))
print("own-token", ask("auth/token/create", "POST", json={"policies": ["root"]}))
print("own-policy", ask("sys/policies/acl/swarm-agents", "PUT", json={"policy": 'path "*" { capabilities = ["read"] }'}))
print("write", ask("secret/data/swarm/forgejo", "POST", json={"data": {"token": "x"}}))
P
    grep -qx 'lease True' "$work/said"; expect "done" "$agent leases the bot's token" $?
    while read -r name said; do
      [ "$name" != lease ] || continue
      [ "$said" -lt 400 ]; expect refused "$agent: $name (HTTP $said)" $?
    done < "$work/said"
    [ "$(wc -l < "$work/said")" -ge 13 ] || { echo "FAIL $agent answered $(wc -l < "$work/said") lines"; bad=1; }
  done
  for name in $made; do bao DELETE "secret/metadata/swarm/$name" > /dev/null; done
}
root() {
  local one key
  key="$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env)"
  [ -n "$key" ] || die "no root token here"
  repo="the root token"
  for one in $("$RUNTIME" ps -a --filter label=com.docker.compose.project=deploy --format '{{.Names}}'); do
    "$RUNTIME" inspect "$one" | grep -qF -e "$key" -e dev-root
    case "$one $?" in
      deploy-openbao-1\ 0) echo "ok   the store's own container has it" ;;
      *" 0") echo "FAIL $one has it"; bad=1 ;;
    esac
  done
  # the engines' lane, which runs on this machine: what it would be started with
  (. scripts/engine_env.sh; own_addresses > /dev/null; OPENBAO_TOKEN="$(./scripts/openbao_access.sh token engine)"; [ "$OPENBAO_TOKEN" != "$key" ])
  expect "done" "the engines' lane has a token of its own" $?
  grep -q 'openbao_access.sh token engine' scripts/engine_env.sh; expect "done" "and is started with it" $?
  printf 'X-Vault-Token: %s\n' "$(./scripts/openbao_access.sh token engine)" \
    | curl -s --noproxy '*' -o /dev/null -w '%{http_code}' -H @- http://localhost:8200/v1/secret/data/swarm/github | grep -qx 403
  expect "done" "which does not read GitHub's" $?
}
case "${1:-}" in
  bounds | forced | rules | access | root) "$1" ;;
  *) die "usage: scripts/lane_a_proofs.sh bounds | forced | rules | access | root" ;;
esac
[ "$bad" = 0 ] || die "$1: not as it should be"
echo "$1: as it should be"
