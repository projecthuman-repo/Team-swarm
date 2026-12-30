#!/usr/bin/env bash
# The live proofs of lane C's rows (docs/loop/lane-c/CHARTER.md), on a started swarm (make
# start). Each makes repositories of its own, lane-c-…, and leaves them for a look:
#   one-repository     with one repository: 4.4's services, 4.4's status, a task merged by its
#                      way; green merged, red not, main refused
#   two-repositories   two of them, a task each at the same moment, both merged, each on its image
#   private-address    a private address is read with this machine's own login, and nothing kept
#   sync               the source's new commits come in, a conflict stops with an issue and is
#                      settled the way the issue says
#   publish            the merged work goes to the source's home, and never to a default branch
#   selftest, report   make selftest and make report, beside the swarm that runs
# What stands in for GitHub is tests/git_host.py on this machine; sync and publish go on with
# the repository that private-address added.
#
#   lane_c_proofs.sh record <name>…   each through scripts/finish_record.sh; what it printed
#                                     is docs/loop/lane-c/proofs/<name>.log
#   lane_c_proofs.sh <name>           only runs it
#   lane_c_proofs.sh clear            takes the repositories lane-c-… out again
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
unset FORGEJO_REPO FORGEJO_OWNER AGENT_IMAGE REPO # whose swarm this is, deploy/.env says
# shellcheck disable=SC2034 # read by the library
ME=lane-c-proofs
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
LOOP=docs/loop/lane-c
OF_4_4=1a99134580d270c7ef1e598aa4f5eefc05db5b5a # the tree this lane began with
PLACE="$(pwd -P)/$LOCAL/proofs"
PORT=18418
LIBRARY=scripts/product_lib.sh
HOME_URL="http://127.0.0.1:$PORT"
TASK_S=14400 # one task's time, waiting included

evidence() {
  case "$1" in
    one-repository) echo "C1 one repository behaves as in 4.4" ;;
    two-repositories) echo "C1 two repositories, a task each at once, both merged, each on its own image" ;;
    private-address) echo "C2 a private address is read with the developer's own login" ;;
    sync) echo "C2 the source's new commits arrive, a conflict stops with an issue" ;;
    publish) echo "C3 the merged work reaches the second git server" ;;
    selftest) echo "C5 the self-test passes beside a started swarm" ;;
    report) echo "C5 the report is written beside a started swarm" ;;
    *) die "there is no proof called $1" ;;
  esac
}
fail() { echo "FAILED: $*" >&2; exit 1; }
shows() { echo "   $*"; }
mk() { # a command as a user types it
  printf '\n$ make'
  printf ' %q' "$@"
  echo
  make --no-print-directory "$@" < /dev/null
}
sql() { "$RUNTIME" exec -i "$(service postgres)" psql -v ON_ERROR_STOP=1 -U postgres -d swarm -tA; }
api() { # $1 = account, $2 = method, $3 = path below the repository in $R, $4 = JSON
  printf 'Authorization: token %s\n' "$(cat "$SECRETS/$1.token")" \
    | curl -sS --noproxy '*' -X "$2" -H @- -H 'Content-Type: application/json' ${4:+-d "$4"} \
      "http://localhost:3000/api/v1/repos/$(active_owner)/$R$3"
}
there() { git --git-dir "$PLACE/there/team/lane-c-app.git" "$@"; } # the home, as its server has it
copy() { # the swarm's copy of $R, anew, in $PLACE/copy
  rm -rf "${PLACE:?}/copy"
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader \
    GIT_CONFIG_VALUE_0="Authorization: token $(cat "$SECRETS/swarm-admin.token")" no_proxy=localhost \
    git clone -q "http://localhost:3000/$(active_owner)/$R.git" "$PLACE/copy" || fail "the copy of $R cannot be read"
}
has() { git -C "$PLACE/copy" merge-base --is-ancestor "$1" "origin/$2"; }
as_user() { # git as the developer whose source this is
  GIT_AUTHOR_NAME=user GIT_AUTHOR_EMAIL=user@example.invalid GIT_COMMITTER_NAME=user \
    GIT_COMMITTER_EMAIL=user@example.invalid git -c commit.gpgsign=false -c core.hooksPath=/dev/null "$@"
}
kit() { # $1 = folder, $2 = a package and its version, which the kit's tests need. pytest is of
  # this repository too: that of the agents' image does not see what stands in the repository's own
  local package="${2%%==*}"
  rm -rf "${1:?}"
  mkdir -p "$1/tests"
  printf '[project]\nname = "%s"\nversion = "0.1.0"\n\n[tool.ruff]\nline-length = 100\n\n[tool.pytest.ini_options]\npythonpath = ["."]\n' "$(basename "$1")" > "$1/pyproject.toml"
  printf '%s\npytest==8.4.2\n' "$2" > "$1/requirements.txt"
  printf '"""Small number helpers."""\n\n\ndef double(n: int) -> int:\n    return 2 * n\n' > "$1/doubling.py"
  printf 'import %s\n\nfrom doubling import double\n\n\ndef test_double():\n    assert %s and double(4) == 8\n' "$package" "$package" > "$1/tests/test_doubling.py"
  printf '__pycache__/\n.pytest_cache/\n.ruff_cache/\n' > "$1/.gitignore"
  { as_user init -q -b main "$1" && as_user -C "$1" add -A && as_user -C "$1" commit -qm "Number helpers"; } || fail "no sample in $1"
}
say_what() { # $1 = a module, $2 = its function, $3 = what it does: a task the model can do
  printf 'Add the file %s.py with a function `%s`. Add tests/test_%s.py, which imports it with\n`from %s import %s` and tests it with four values.\nChange nothing else.\n' \
    "$1" "$3" "$1" "$1" "$2"
}
left_over() { # a copy of $1 in Forgejo that an add-repo left which broke off, and noted nowhere
  (export FORGEJO_REPO="$1" && admin delete > /dev/null) || fail "the copy of $1 is still there"
}
MINE="lane-c-one lane-c-alpha lane-c-beta lane-c-app" # what these proofs add, and nothing else goes
clear() {
  local name last=""
  for name in $MINE; do
    [ -n "$(spelled "$name")" ] || continue
    if [ "$name" = "$(first_repo)" ]; then last="$name"; continue; fi
    mk remove-repo NAME="$name" DATA=delete || fail "$name is still there"
  done
  [ -z "$last" ] || mk remove-repo NAME="$last" DATA=delete || fail "$last is still there"
  for name in $MINE; do left_over "$name"; done
}
one_of_mine() { # takes $1 out where an earlier try left it
  [ -z "$(spelled "$1")" ] && [ ! -e "$LOCAL/repos/$1" ] || mk remove-repo NAME="$1" DATA=delete || fail "$1 is still there"
  left_over "$1"
}
state() { make --no-print-directory status TASK="$1" 2>&1 < /dev/null; }
wait_for() { # $1 = task: until it has ended; its state in $ended
  local begun said
  begun="$(date +%s)"
  while [ $(($(date +%s) - begun)) -lt "$TASK_S" ]; do
    said="$(state "$1")"
    ended="$(sed -n 's/^state  *\([a-z ]*\).*/\1/p' <<< "$said")"
    case "$ended" in merged* | red* | declined* | closed* | escalated*) break ;; esac
    case "$ended $(sed -n 's/^pull  *#[0-9]* *//p' <<< "$said")" in "in review"*" red"*) ended="red in review"; break ;; esac
    sleep 15
  done
  echo "$said"
}
until_merged() { # $1 = repository, $2 = title, $3 = its text's file. The model's own mistake is
  # no fault of the swarm: a red task is given again, twice at most
  local try id ended=""
  for try in 1 2 3; do
    mk task REPO="$1" TITLE="$2" BODY="$3" | tee "$PLACE/said" || fail "make task"
    id="$(sed -n 's/^task //p' "$PLACE/said")"
    wait_for "$id"
    shows "try $try of $1: ${ended:-no answer}"
    case "$ended" in merged*) merged_task="$id"; return ;; red* | declined*) ;; *) fail "the task is ${ended:-not known}" ;; esac
  done
  fail "nothing was merged on $1 in three tries"
}

without_deleted() { # $1 = what `make status` of 4.4 said, without the tasks whose repository
  # `make remove-repo DATA=delete` took away since: nothing is left to do there (LEDGER.md).
  # The first six that are left are said, and how many more: 4.4 was asked for all of them
  awk -v gone=" $(sql <<< "SELECT left(task_id::text, 8) FROM tasks WHERE repo LIKE '% (deleted)'" | tr '\n' ' ')" '
    /^waits for a human$/ { held = 1; next }
    held && /^  task / { if (index(gone, " " $2 " ")) next }
    held && /^  / { if (!said) print "waits for a human"; if (++said <= 6) print; next }
    held { ends(); held = 0 }
    { print }
    END { if (held) ends() }
    function ends() {
      if (!said) print "waits for a human: nothing"
      if (said > 6) print "  … and " (said - 6) " more"
    }' "$1"
}

# --- C1 -------------------------------------------------------------------------------------
one_repository() {
  local old="$PLACE/v4.4" task name added
  git cat-file -e "$OF_4_4^{commit}" || fail "the tree of 4.4 is not in this checkout"
  [ ! -e "$LOCAL/github.env" ] || fail "make github-issues OFF=1 first: this compares the defaults with 4.4"
  clear
  [ -z "$(more_repos)" ] || fail "other repositories are served here: $(more_repos | tr '\n' ' ')"
  [ "$(place_of lane-c-one)" = first ] || fail "$(first_repo) has the first place: this is about a swarm that serves one repository"
  kit "$PLACE/lane-c-one" roman==5.3.post0
  mk add-repo SRC="$PLACE/lane-c-one" | tee "$PLACE/said"
  grep -q 'the swarm starts from GREEN' "$PLACE/said" || fail "it does not start from green"
  say_what evenness is_even 'is_even(n: int) -> bool' > "$PLACE/one.md"
  until_merged lane-c-one "Add evenness.py with a function is_even and its tests" "$PLACE/one.md"
  task="$merged_task"
  name="$(sql <<< "SELECT subject FROM outbox WHERE msg_id = '$task' ORDER BY id LIMIT 1")"
  shows "published on $name, claimed by $(sql <<< "SELECT claimed_by FROM tasks WHERE task_id = '$task'")"
  [ "$name" = swarm.tasks.backend ] || fail "4.4 publishes on swarm.tasks.backend"

  echo
  echo "== beside the tree of 4.4 ($OF_4_4), on the same swarm"
  rm -rf "${old:?}"
  mkdir -p "$old"
  git archive "$OF_4_4" | tar -x -C "$old" || fail "no tree of 4.4"
  cp -R deploy/.env deploy/.secrets "$old/deploy/"
  mkdir -p "$old/$LOCAL"
  cp -R "$LOCAL/repos" "$LOCAL/speed" "$old/$LOCAL/" 2> /dev/null
  # what 4.4 says of tasks, its own file says, not the one in the image, which is today's
  # shellcheck disable=SC2016 # it is for that script
  sed -i.bak 's#run --rm -i --network deploy_swarm-internal#& -v "$(pwd -P)/scripts/swarm_status.py:/app/scripts/swarm_status.py:ro"#' "$old/$LIBRARY"
  grep -qF ':/app/scripts/swarm_status.py:ro' "$old/$LIBRARY" || fail "4.4's status would be today's"
  sed -i.bak 's/^TASKS, PULLS, WAITS = 8, 6, 6 /TASKS, PULLS, WAITS = 8, 6, 999 /' "$old/scripts/swarm_status.py"
  grep -q 'WAITS = 8, 6, 999 ' "$old/scripts/swarm_status.py" || fail "4.4 says its first six alone" # see without_deleted
  config() { (cd "$1" && make --no-print-directory compose ARGS="--profile '*' config" 2> /dev/null | sed "s#$1#TREE#g"); }
  config "$old" > "$PLACE/services.old"
  config "$(pwd -P)" > "$PLACE/services.new"
  [ -s "$PLACE/services.old" ] || fail "4.4 says nothing of its services"
  # the container that reads issues is told whose, which 4.4 did not (docs/loop/lane-c/LEDGER.md)
  added="$(diff "$PLACE/services.old" "$PLACE/services.new" | grep '^[<>]')"
  ! grep -vqE '^> +(FORGEJO_OWNER|FORGEJO_REPO|SWARM_REPOS): ' <<< "$added" || { echo "$added"; fail "the services are not 4.4's"; }
  [ "$(grep -c . <<< "$added")" = 3 ] || { echo "$added"; fail "that is more than what chat-ingress is told"; }
  shows "compose config: $(grep -c . "$PLACE/services.old") lines, the same, and three for chat-ingress:"
  echo "$added"
  mk results > /dev/null || fail "make results" # its branch is new the first time, and says so
  for name in status results; do
    (cd "$old" && make --no-print-directory "$name" < /dev/null) > "$PLACE/$name.old" 2>&1 || { cat "$PLACE/$name.old"; fail "make $name of 4.4"; }
    make --no-print-directory "$name" < /dev/null > "$PLACE/$name.new" 2>&1 || { cat "$PLACE/$name.new"; fail "make $name"; }
    # how long ago something was goes on between the two
    diff <(without_deleted "$PLACE/$name.old" | sed -E 's/ *[0-9]+ (s|min|h|d) / … /g') <(sed -E 's/ *[0-9]+ (s|min|h|d) / … /g' "$PLACE/$name.new") \
      || fail "make $name does not say what 4.4 says"
    shows "make $name: $(grep -c . "$PLACE/$name.new") lines, the same"
  done
  rm -rf "${old:?}"
  for name in green red main; do
    echo
    echo "\$ scripts/product_proofs.sh $name"
    ./scripts/product_proofs.sh "$name" || fail "$name"
  done
}

given_at_once() { # $1 = try: a task for each at the same moment, and both ended; their ids in $ids
  local name id other both="" words
  # what was merged in an earlier try is there: each try asks for something else
  case "$1" in
    1) words="evenness is_even 'is_even(n: int) -> bool'  halving half 'half(n: int) -> int'" ;;
    2) words="oddness is_odd 'is_odd(n: int) -> bool'  squaring square 'square(n: int) -> int'" ;;
    3) words="signs is_negative 'is_negative(n: int) -> bool'  adding add 'add(a: int, b: int) -> int'" ;;
  esac
  eval "set -- $words"
  say_what "$1" "$2" "$3" > "$PLACE/lane-c-alpha.md"
  say_what "$4" "$5" "$6" > "$PLACE/lane-c-beta.md"
  for name in lane-c-alpha lane-c-beta; do
    make --no-print-directory task REPO="$name" TITLE="Add $1.py with a function $2 and its tests" \
      BODY="$PLACE/$name.md" < /dev/null > "$PLACE/$name.said" 2>&1 &
    shift 3
  done
  wait
  cat "$PLACE/lane-c-alpha.said" "$PLACE/lane-c-beta.said"
  ids=""
  for name in lane-c-alpha lane-c-beta; do
    id="$(sed -n 's/^task //p' "$PLACE/$name.said")"
    [ -n "$id" ] || fail "$name has no task"
    ids="$ids $id"
  done
  read -r id other <<< "$ids"
  for _ in $(seq 240); do # both have their own worker: they are at work together
    both="$(sql <<< "SELECT string_agg(repo || ' by ' || claimed_by, ', ' ORDER BY repo) FROM tasks
      WHERE task_id IN ('$id', '$other') AND status = 'claimed' HAVING count(*) = 2")"
    [ -z "$both" ] || break
    sleep 1
  done
  [ -n "$both" ] || fail "they were not under way together"
  shows "at $(date -u +%T) both are under way: $both"
}

two_repositories() {
  local name id other ids="" key worker image try ended merged=0
  one_of_mine lane-c-alpha
  one_of_mine lane-c-beta
  kit "$PLACE/lane-c-alpha" roman==5.3.post0
  kit "$PLACE/lane-c-beta" humanize==4.17.0
  for name in lane-c-alpha lane-c-beta; do
    mk add-repo SRC="$PLACE/$name" | tee "$PLACE/said"
    grep -q 'the swarm starts from GREEN' "$PLACE/said" || fail "$name does not start from green"
  done
  mk repos
  for try in 1 2 3; do # where the model does not get one of them green, both are given anew
    echo
    echo "== a task for each, both commands at once: try $try"
    given_at_once "$try"
    merged=0
    for id in $ids; do
      wait_for "$id"
      shows "${ended:-no answer}"
      case "$ended" in merged*) merged=$((merged + 1)) ;; red* | declined*) ;; *) fail "the task is ${ended:-not known}" ;; esac
    done
    [ "$merged" != 2 ] || break
  done
  [ "$merged" = 2 ] || fail "in three tries no two tasks of one moment were both merged"
  read -r id other <<< "$ids"
  sql <<< "SELECT '   ' || repo || ': ' || title || ', pull request #' || pr_number || ', given ' || to_char(created_at, 'HH24:MI:SS')
    || ', claimed by ' || claimed_by FROM tasks WHERE task_id IN ('$id', '$other') ORDER BY repo"
  [ "$(sql <<< "SELECT count(DISTINCT repo) FROM tasks WHERE task_id IN ('$id', '$other')")" = 2 ] || fail "both are of one repository"

  echo
  echo "== which image each ran on: what a repository needs is in it under the sum of its requirements.txt"
  for name in lane-c-alpha lane-c-beta; do
    case "$name" in *alpha) other=lane-c-beta ;; *) other=lane-c-alpha ;; esac
    key="$(key_of "$name")" worker="$(service "$(worker_of "$name" backend)")"
    image="$("$RUNTIME" inspect --format '{{.Config.Image}}' "$worker")"
    [ "$image" = "$(target_tag "$name")" ] || fail "the worker of $name is on $image"
    for worker in $worker $(service "${key:+repo-$key-}gate-sandbox"); do
      "$RUNTIME" exec "$worker" test -d "/opt/swarm-deps/$(sha256sum < "$PLACE/$name/requirements.txt" | cut -c1-64)" \
        || fail "a container of $name has not what $name needs"
      ! "$RUNTIME" exec "$worker" test -e "/opt/swarm-deps/$(sha256sum < "$PLACE/$other/requirements.txt" | cut -c1-64)" \
        || fail "a container of $name has what $other needs"
      shows "$name: $("$RUNTIME" inspect --format '{{.Name}} on {{.Config.Image}}' "$worker" | cut -c2-) has $(head -1 "$PLACE/$name/requirements.txt") and not $(head -1 "$PLACE/$other/requirements.txt")"
    done
    "$RUNTIME" ps --filter "ancestor=$(target_tag "$name")" --format '{{.Names}}' | sort > "$PLACE/on-it"
    if grep -qE "$(if [ -n "$key" ]; then echo '^deploy-(agent|gate)'; else echo '^deploy-repo-'; fi)" "$PLACE/on-it"; then
      cat "$PLACE/on-it"
      fail "another repository's container is on the image of $name"
    fi
  done
  R=lane-c-alpha copy
  key="$(sed -n '1s/^Add the file \([a-z]*\.py\).*/\1/p' "$PLACE/lane-c-beta.md")"
  git -C "$PLACE/copy" ls-tree --name-only origin/integration | grep '\.py$' | sed 's/^/   on alpha: /'
  [ -n "$key" ] && [ -z "$(git -C "$PLACE/copy" ls-tree origin/integration "$key")" ] || fail "alpha has beta's change"
  mk status REPO=lane-c-beta
}

# --- C2, C3: against a second git server -------------------------------------------------------
login=""
host_up() { # tests/git_host.py with a login that is made for this proof
  [ -n "$login" ] || login="dev:$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  mkdir -p "$PLACE/there/team"
  ! reach "$PORT" || fail "port $PORT is taken"
  LOGIN="$login" python3 -I tests/git_host.py "$PLACE/there" "$PORT" > "$PLACE/host.log" 2>&1 &
  host=$!
  trap 'kill "$host" 2> /dev/null; rm -f "${PLACE:?}/login"' EXIT
  for _ in $(seq 50); do
    if reach "$PORT"; then kill -0 "$host" && return; fi
    sleep 0.1
  done
  fail "the second git server did not start: $(tail -1 "$PLACE/host.log")"
}
with_login() { # this machine's own login: a credential helper of git's, as gh sets one up, and
  # no other beside it, which would keep this login for the developer
  printf 'http://%s@127.0.0.1:%s\n' "$login" "$PORT" > "$PLACE/login"
  chmod 600 "$PLACE/login"
  export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0="" \
    GIT_CONFIG_KEY_1=credential.helper GIT_CONFIG_VALUE_1="store --file=$PLACE/login"
}
push_home() { # $1 = message; what stands in $PLACE/dev goes to the home's main
  { as_user -C "$PLACE/dev" add -A && as_user -C "$PLACE/dev" commit -qm "$1" \
    && as_user -C "$PLACE/dev" push -q "$PLACE/there/team/lane-c-app.git" HEAD:main; } || fail "no commit at the home"
  git -C "$PLACE/dev" rev-parse HEAD
}
need_app() {
  R=lane-c-app
  [ -n "$(spelled "$R")" ] && [ -d "$PLACE/dev" ] || fail "run private-address first: it adds $R"
}

private_address() {
  local src="$HOME_URL/team/lane-c-app.git" found
  R=lane-c-app
  one_of_mine "$R"
  rm -rf "${PLACE:?}/there" "${PLACE:?}/dev"
  mkdir -p "$PLACE/there/team"
  kit "$PLACE/dev" roman==5.3.post0
  python3 -I -c 'import sys; sys.path.insert(0, "."); from tests.git_host import make; make(sys.argv[1], "lane-c-app")' "$PLACE/there/team" || fail "no home"
  as_user -C "$PLACE/dev" push -q "$PLACE/there/team/lane-c-app.git" main || fail "no home"
  host_up
  echo "== without a login"
  mk add-repo SRC="$src" > "$PLACE/said" 2>&1 && fail "a private repository was read without a login"
  tail -2 "$PLACE/said"
  [ -z "$(spelled "$R")" ] || fail "it was added all the same"
  echo
  echo "== with this machine's own"
  with_login
  mk add-repo SRC="$src" 2>&1 | tee "$PLACE/said"
  grep -q 'the swarm starts from GREEN' "$PLACE/said" || fail "it does not start from green"
  copy
  [ "$(git -C "$PLACE/copy" rev-parse origin/main)" = "$(there rev-parse main)" ] || fail "main is not the home's"
  shows "main of the copy is the home's: $(there rev-parse --short main)"
  echo
  echo "== where the login is now"
  found="$(grep -rlF -e "${login#*:}" -e "$(printf %s "$login" | base64 | tr -d '\n')" deploy mk scripts docs --exclude-dir=proofs 2> /dev/null)"
  [ -z "$found" ] || fail "it was kept: $found"
  for found in $("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy); do
    seen="$("$RUNTIME" inspect "$found")" && [ -n "$seen" ] || fail "a container could not be looked at"
    ! grep -qF "${login#*:}" <<< "$seen" || fail "a container knows it"
  done
  found="$("$RUNTIME" inspect --format '{{range .Mounts}}{{.Destination}} {{end}}' "$(service forgejo)")"
  [ -n "${found// /}" ] || fail "where Forgejo keeps its data is not known"
  # shellcheck disable=SC2086 # one folder a word
  "$RUNTIME" exec "$(service forgejo)" grep -rqF "${login#*:}" $found
  [ $? = 1 ] || fail "Forgejo has it, or its data could not be read"
  shows "in no file of deploy/, no setting of a container, not in Forgejo's data: only in this machine's own helper"
}

merged_by_bot() { # a green pull request of the bot's: work that the swarm has merged
  FORGEJO_REPO="$R" ./scripts/product_proofs.sh green || fail "the bot's own pull request"
}

landed() { # $1 = a commit of the source's: the pull request that brought it into integration
  local number sha said
  said="$(api swarm-bot GET "/pulls?state=closed&limit=20" | jq -r '.[] | select(.merged and .base.ref == "integration"
    and ((.head.label // .head.ref) | startswith("sync/"))) | "\(.number) \(.head.sha)"')"
  while read -r number sha; do
    [ -n "$sha" ] && git -C "$PLACE/copy" merge-base --is-ancestor "$1" "$sha" || continue
    [ "$(api swarm-bot GET "/commits/$sha/status" | jq -r .state)" = success ] || fail "pull request #$number was merged without a green check"
    shows "pull request #$number brought ${1:0:9} into integration, as ${sha:0:9}, which the local check found green"
    return
  done <<< "$said"
  fail "no pull request brought ${1:0:9} into integration"
}

sync() {
  local one two mine number place main_was body at
  need_app
  host_up
  with_login
  merged_by_bot
  copy
  mine="$(git -C "$PLACE/copy" rev-parse origin/integration)" at="$(date -u +%FT%TZ)"
  has "$(there rev-parse main)" integration || fail "an earlier try stopped half way: run private-address first, which makes both anew"
  git -C "$PLACE/dev" fetch -q "$PLACE/there/team/lane-c-app.git" main && git -C "$PLACE/dev" reset -q --hard FETCH_HEAD
  echo
  echo "== a new commit at the home"
  printf '"""Tripling, %s."""\n\n\ndef triple(n: int) -> int:\n    return 3 * n\n' "$at" > "$PLACE/dev/tripling.py"
  printf 'from tripling import triple\n\n\ndef test_triple():\n    assert triple(4) == 12\n' > "$PLACE/dev/tests/test_tripling.py"
  one="$(push_home "Add tripling")" || exit 1
  mk sync REPO="$R" || fail "make sync"
  copy
  [ "$(git -C "$PLACE/copy" rev-parse origin/main)" = "$one" ] || fail "main does not follow the source"
  has "$one" integration || fail "integration has not the new commit"
  has "$mine" integration || fail "integration lost what the swarm merged"
  shows "main is the home's ${one:0:9}; integration has it, and ${mine:0:9}, which the swarm had merged"
  landed "$one"
  mk sync REPO="$R" || fail "make sync once more"
  [ "$(there rev-parse main)" = "$one" ] || fail "the home was written to"

  echo
  echo "== a commit that conflicts with what the swarm has merged"
  # the same new file on both sides: the swarm has merged one, the developer writes another
  place="$(git -C "$PLACE/copy" ls-tree --name-only origin/integration | grep '^proof_' | tail -1)"
  [ -n "$place" ] || fail "nothing of the swarm's is on integration"
  main_was="$(git -C "$PLACE/copy" rev-parse origin/main)"
  printf '"""Twice, %s."""\n\n\ndef twice(n: int) -> int:\n    return n + n\n' "$at" > "$PLACE/dev/$place"
  two="$(push_home "Twice, by adding")" || exit 1
  mk sync REPO="$R" 2>&1 | tee "$PLACE/said"
  [ "${PIPESTATUS[0]}" != 0 ] || fail "a conflict went through"
  number="$(sed -n 's/.*stopped: issue #\([0-9]*\) needs you.*/\1/p' "$PLACE/said")"
  [ -n "$number" ] || fail "no issue"
  body="$(api swarm-bot GET "/issues/$number")"
  jq -r '"   issue #\(.number) \(.title | @json), \(.state), labels: \([.labels[].name] | join(", "))\n", .body' <<< "$body"
  [ "$(jq -r '.state + " " + ([.labels[].name] | join(" "))' <<< "$body")" = "open needs-human" ] || fail "that issue does not wait for a human"
  copy
  has "$two" main || fail "main does not follow the source"
  [ "$main_was" != "$two" ] && ! has "$two" integration || fail "integration has it all the same"
  shows "main has it, integration waits"

  echo
  echo "== settled with the commands of the issue"
  jq -r .body <<< "$body" | sed -n 's/^    //p' | grep -vE '^make sync' > "$PLACE/by-hand"
  grep -q '^git checkout' "$PLACE/by-hand" || fail "the issue has no commands"
  sed -n '/^git merge/q;p' "$PLACE/by-hand" > "$PLACE/first"
  (
    rm -rf "${PLACE:?}/hand"
    mkdir -p "$PLACE/hand"
    cd "$PLACE/hand" || exit 1
    export GIT_CONFIG_COUNT=3 GIT_CONFIG_KEY_0=http.extraHeader no_proxy=localhost \
      GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null GIT_CONFIG_KEY_2=commit.gpgsign GIT_CONFIG_VALUE_2=false \
      GIT_AUTHOR_NAME=user GIT_AUTHOR_EMAIL=user@example.invalid GIT_COMMITTER_NAME=user GIT_COMMITTER_EMAIL=user@example.invalid
    GIT_CONFIG_VALUE_0="Authorization: token $(cat "$OLDPWD/$SECRETS/swarm-admin.token")"
    export GIT_CONFIG_VALUE_0
    # the file is the swarm's and the source's; the source's stays
    # shellcheck disable=SC1090 # the commands of the issue, as a human types them
    . "$PLACE/first" && { eval "$(grep '^git merge' "$PLACE/by-hand")" || true; } \
      && git checkout -q --theirs -- "$place" && git add -A && git commit -qm "Take the source's" \
      && eval "$(grep '^git push' "$PLACE/by-hand")" && git rev-parse HEAD > "$PLACE/settled"
  ) || fail "the issue's commands do not work"
  mk sync REPO="$R" SETTLED="integration:$(cat "$PLACE/settled")" || fail "what was settled does not go in"
  copy
  has "$two" integration || fail "integration has not the source's commit"
  grep -q 'n + n' <<< "$(git -C "$PLACE/copy" show "origin/integration:$place")" || fail "integration has another content"
  [ "$(api swarm-bot GET "/issues/$number" | jq -r .state)" = closed ] || fail "the issue is still open"
  landed "$two"
  shows "integration has ${two:0:9} and what was settled; issue #$number is closed"
  [ "$(there rev-parse main)" = "$two" ] || fail "the home was written to"
  shows "the home's main is what its developer pushed: ${two:0:9}"
}

publish() {
  local was refs
  need_app
  host_up
  with_login
  there update-ref -d refs/heads/swarm/integration # of an earlier try that broke off
  rm -rf "${PLACE:?}/other"
  say_what evenness is_even 'is_even(n: int) -> bool' > "$PLACE/app.md"
  copy
  if [ -z "$(git -C "$PLACE/copy" ls-tree origin/integration evenness.py)" ]; then
    until_merged "$R" "Add evenness.py with a function is_even and its tests" "$PLACE/app.md"
  fi
  was="$(there rev-parse main)"
  echo
  echo "== a default branch, and one that is not the swarm's"
  for refs in main swarm-integration; do
    mk publish REPO="$R" BRANCH="$refs" && fail "it went to $refs"
  done
  mk publish REPO="$R" || fail "make publish"
  copy
  [ "$(there rev-parse swarm/integration)" = "$(git -C "$PLACE/copy" rev-parse origin/integration)" ] || fail "the home has not what is merged"
  [ "$(there rev-parse main)" = "$was" ] || fail "main at the home has moved"
  shows "at the home now:"
  there for-each-ref --format='   %(refname) %(objectname:short)'
  echo
  echo "== the pull request's text"
  cat "$LOCAL/publish/$R.md"
  grep -q '^- \*\*Add evenness.py with a function is_even .*(task ' "$LOCAL/publish/$R.md" || fail "the task is not in it"
  echo
  echo "== once more, after more was merged"
  merged_by_bot
  mk publish REPO="$R" || fail "make publish"
  copy
  [ "$(there rev-parse swarm/integration)" = "$(git -C "$PLACE/copy" rev-parse origin/integration)" ] || fail "the home has not what is merged"
  [ "$(there rev-parse main)" = "$was" ] || fail "main at the home has moved"
  shows "$(there for-each-ref --format='%(refname) %(objectname:short)' refs/heads/swarm)"
  grep '(no task, merged by the local check, ' "$LOCAL/publish/$R.md" || fail "it does not say who merged that"
  echo
  echo "== somebody at the home has added to that branch"
  as_user clone -q -b swarm/integration "$PLACE/there/team/lane-c-app.git" "$PLACE/other" 2> /dev/null \
    && as_user -C "$PLACE/other" commit -q --allow-empty -m "Mine" && as_user -C "$PLACE/other" push -q origin HEAD || fail "no commit there"
  refs="$(git -C "$PLACE/other" rev-parse HEAD)"
  rm -rf "${PLACE:?}/other"
  merged_by_bot
  mk publish REPO="$R" && fail "it forced the branch"
  [ "$(there rev-parse swarm/integration)" = "$refs" ] || fail "that commit is gone"
  shows "that commit is still there: ${refs:0:9}"
  there update-ref -d refs/heads/swarm/integration
}

# --- C5 -----------------------------------------------------------------------------------------
standing() { # the swarm that runs: which containers, since when
  # shellcheck disable=SC2046 # one id a word
  "$RUNTIME" inspect --format '{{.Name}} {{.Id}} {{.State.Status}} {{.State.StartedAt}}' \
    $("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy) | sort
}
selftest() {
  local before
  before="$(standing)"
  shows "of the swarm here $(grep -c ' running ' <<< "$before") containers run"
  mk selftest || fail "make selftest"
  [ "$(standing)" = "$before" ] || { diff <(echo "$before") <(standing); fail "the swarm here is not as it was"; }
  shows "the same containers, running since the same moment"
}
report() {
  local file="$LOCAL/report.txt" part
  rm -f "$file"
  mk report || fail "make report"
  echo
  cat "$file"
  for part in "== the system" "== versions" "== make doctor" "== the last make selftest" "verdict " "measured: "; do
    grep -qF -- "$part" "$file" || fail "it says nothing of: $part"
  done
  ! grep -qFf <(cat "$SECRETS"/* 2> /dev/null | grep -E '.{8,}') "$file" || fail "a secret is in it"
}

# --- how they are run -----------------------------------------------------------------------------
run() { # $1 = name; ends with PROOF: PASS | FAIL
  need_started
  mkdir -p "$PLACE"
  echo "== $1: $(evidence "$1")"
  echo "== commit $(git rev-parse HEAD), $(date -u +%FT%TZ)"
  if ("${1//-/_}"); then echo "PROOF: PASS"; else echo "PROOF: FAIL"; return 1; fi
}
logged_run() { # what it printed, without this machine's folders, its name and its proxy
  local rc host
  mkdir -p "$LOOP/proofs"
  host="$(uname -n)"
  [ "${#host}" -gt 3 ] || host="<machine>"
  run "$1" 2>&1 | sed -u -e "s#$(pwd -P)#<swarm>#g" -e "s#$HOME/#<home>/#g" -e "s#$host#<machine>#g" \
    -e 's#\( through \)[a-z0-9]*://[^ ]*#\1<a proxy>#g' | tee "$LOOP/proofs/$1.log"
  rc="${PIPESTATUS[0]}"
  if grep -qFf <(cat "$SECRETS"/* 2> /dev/null | grep -E '.{8,}') "$LOOP/proofs/$1.log"; then
    rm -f "${LOOP:?}/proofs/$1.log"
    die "a secret was in what $1 printed: the log is deleted"
  fi
  return "$rc"
}
case "${1:-}" in
  record)
    shift
    worst=0
    for name in "$@"; do
      title="$(evidence "$name")" || exit 2
      ./scripts/finish_record.sh "$LOOP/product-evidence.tsv" "$title" -- ./scripts/lane_c_proofs.sh logged "$name" || worst=1
    done
    exit "$worst" ;;
  # exit: this file may have been changed meanwhile, and bash would go on reading in it
  logged) logged_run "$2"; exit ;;
  clear) need_started; mkdir -p "$PLACE"; clear; exit ;;
  "") sed -n '2,/^set /s/^# \{0,1\}//p' scripts/lane_c_proofs.sh; exit 2 ;;
  *) evidence "$1" > /dev/null && run "$1"; exit ;;
esac
