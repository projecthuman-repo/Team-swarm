#!/usr/bin/env bash
# D3 of the PHC-fit round's lane D (docs/loop/lane-d/CHARTER.md): one of PHC's stack shapes,
# tests/fixtures/stacks/<name>, as a user brings it to the running swarm:
#   1. `make add-repo` proposes its checks profile, which needs no edit, builds its image and
#      reports a green base, in that image and without a network
#   2. a hand-made pull request with a failing test is judged red and stays unmerged
#   3. one that a check before the tests refuses is red there, where the shape has one
#   4. one that is good is judged green and merged into `integration` by Forgejo
# Run through scripts/finish_record.sh: lane_d_shapes.sh <name>. It makes the copy the active
# repository (`make add-repo` of the one before switches back); without a server:
# lane_d_proofs.sh shape <name>. The pull requests come from the bot, as an agent's do.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=lane-d-shapes
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
NAME="${1:-}"
SHAPE="tests/fixtures/stacks/$NAME" WITH="tests/fixtures/stacks/_with/$NAME"
[ -n "$NAME" ] && [ -d "$WITH" ] || die "usage: lane_d_shapes.sh <a folder of tests/fixtures/stacks>"
need_started
URL=http://localhost:3000
NOW="$(date -u +%Y%m%d%H%M%S)"
STATUS="swarm-gates / gates (pull_request_target)"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
who() { printf 'Authorization: token %s\n' "$(cat "$SECRETS/$1.token")"; }
call() { # $1 = account, $2 = method, $3 = path under the repository, $4 = JSON
  who "$1" | curl -sSf --noproxy '*' -X "$2" -H @- -H 'Content-Type: application/json' \
    ${4:+-d "$4"} "$URL/api/v1/repos/$REPO$3"
}
as() { # $1 = account, rest = git arguments in the clone
  local a="$1"
  shift
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="$(who "$a")" \
    no_proxy=localhost NO_PROXY=localhost \
    git -C "$work/clone" -c user.name=swarm-bot -c user.email=swarm-bot@swarm.local "$@"
}
request() { # $1 = green|failing|unsafe: a pull request with that change; its number in $n, its commit in $sha
  local b="feature/$1-$NOW"
  as swarm-bot fetch -q "$URL/$REPO.git" integration && as swarm-bot checkout -qf -B "$b" FETCH_HEAD \
    && as swarm-bot apply --index "$PWD/$WITH/$1.patch" && as swarm-bot commit -qm "$NAME: $1" \
    && as swarm-bot push -q "$URL/$REPO.git" "$b:$b" 2> "$work/err" || die "the change '$1' was not pushed: $(cat "$work/err")"
  sha="$(as swarm-bot rev-parse HEAD)"
  n="$(call swarm-bot POST /pulls "{\"head\": \"$b\", \"base\": \"integration\", \"title\": \"$NAME: $1\"}" | jq -r .number)"
  [ -n "$n" ] || die "no pull request for '$1'"
}
verdict() { # of the pull request made last: success, failure or error
  local state
  for _ in $(seq 200); do
    state="$(call swarm-bot GET "/commits/$sha/statuses?limit=50" \
      | jq -r --arg c "$STATUS" '[.[] | select(.context == $c)] | max_by(.id).status // "none"')"
    case "$state" in success | failure | error) echo "$state"; return ;; esac
    sleep 3
  done
  echo "none in 10 minutes"
}
state() { call swarm-bot GET "/pulls/$n" | jq -r 'if .merged then "merged" else .state end'; } # open, closed, merged; or nothing
merged() { [ "$(state)" = merged ]; }
still_open() { [ "$(state)" = open ] || die "pull request $n ${1:-has a failing test} and is $(state)"; }
review() { call swarm-bot GET "/pulls/$n/reviews" | jq -r '[.[] | select(.user.login == "swarm-checker")] | last | "\(.state): \(.body)"'; }

# --- 1. as a user brings it ------------------------------------------------------------------
for old in $("$RUNTIME" images --format '{{.Repository}}:{{.Tag}}' | grep '^swarm-target-stack-' || true); do
  [ "$old" = "$(chosen AGENT_IMAGE)" ] || "$RUNTIME" image rm "$old" > /dev/null 2>&1 || true # of a shape before
done
nth=1 # a new copy each time: the one of before has the good change already
while COPY="stack-$NAME-$nth" REPO="$(active_owner)/stack-$NAME-$nth"; call swarm-admin GET "" > /dev/null 2>&1; do nth=$((nth + 1)); done
cp -R "$SHAPE" "$work/source"
[ ! -e "$work/source/.swarm" ] || die "the fixture brings a profile: nothing would be proposed"
git -C "$work/source" init -q -b main && git -C "$work/source" add -A \
  && GIT_COMMITTER_DATE="2026-01-01T00:00:00Z" git -C "$work/source" -c user.name=x -c user.email=x@example.invalid \
    commit -qm "$NAME" --date=2026-01-01T00:00:00Z || die "no repository of $SHAPE"
SRC="$work/source" NAME="$COPY" ./scripts/add_repo.sh > "$work/added" 2>&1 || { tail -15 "$work/added"; die "add-repo ended early"; }
grep '^the swarm starts from GREEN' "$work/added" || { tail -40 "$work/added"; die "the base is not green"; }
mkdir "$work/clone" && as swarm-bot init -q && as swarm-bot fetch -q "$URL/$REPO.git" integration || die "the copy is not there"
as swarm-bot show FETCH_HEAD:.swarm/checks.toml | sed 1,2d > "$work/profile"
sed '1,/^$/d' "$WITH/checks.toml" | diff - "$work/profile" || die "the profile is not the one of $WITH/checks.toml"
echo "the profile: as proposed, without an edit"
grep '^  | # ' "$work/added" | sed 's/^  | # /note: /' || true

# --- 2. a failing test ------------------------------------------------------------------------
request failing
state="$(verdict)"
[ "$state" = failure ] || die "the failing test: the check of pull request $n is $state: $(review | head -c 600)"
for _ in 1 2 3; do still_open; sleep 3; done
make --no-print-directory status 2>&1 | grep -E "^ *#$n\b" | tee "$work/said"
grep -q 'red in full' "$work/said" || die "it is red, but not in its tests: $(review | head -c 600)"
test="$(sed -n '1s/^Fails: //p' "$WITH/failing.patch")"
review > "$work/review"
grep -m 2 -E '×|✖|●|FAIL|not ok' <<< "$(grep -F "$test" "$work/review")" || { cat "$work/review"; die "it is red, but not for '$test'"; }
echo "pull request $n has a failing test: red, and not merged"
red="$n"

# --- 3. what a check before the tests refuses -------------------------------------------------------
if [ -f "$WITH/unsafe.patch" ]; then
  request unsafe
  state="$(verdict)"
  [ "$state" = failure ] || die "the unsafe change: the check of pull request $n is $state: $(review | head -c 600)"
  make --no-print-directory status 2>&1 | grep -E "^ *#$n\b" | tee "$work/said"
  grep -q 'red in fast' "$work/said" || die "it is red, but not before its tests: $(review | head -c 600)"
  review | grep -m 1 -F "$(sed -n '1s/^Fails: //p' "$WITH/unsafe.patch")" || die "it is red for another reason: $(review | head -c 600)"
  still_open "is refused"
  echo "pull request $n $(sed -n '2s/^It //p' "$WITH/unsafe.patch"): red before the tests, and not merged"
  call swarm-bot PATCH "/pulls/$n" '{"state": "closed"}' > /dev/null
fi

# --- 4. a good change ---------------------------------------------------------------------------
request green
state="$(verdict)"
[ "$state" = success ] || die "the good change: the check of pull request $n is $state: $(review | head -c 600)"
for _ in $(seq 30); do ! merged || break; sleep 2; done
merged || die "pull request $n is green and was not merged"
call swarm-bot GET "/pulls/$n" | jq -r '"pull request \(.number) is green and merged into \(.base.ref) as \(.merge_commit_sha[:9]) for \(.merged_by.login)"'
[ "$(call swarm-bot GET "/pulls/$n" | jq -r .base.ref)" = integration ] || die "merged into something else"
n="$red"
still_open "had a failing test"
call swarm-bot PATCH "/pulls/$red" '{"state": "closed"}' > /dev/null
say "$NAME: a green base, a failing test unmerged, a good change merged"
