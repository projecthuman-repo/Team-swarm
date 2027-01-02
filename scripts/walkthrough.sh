#!/usr/bin/env bash
# The guide's path, walked as a stranger would (product round P7): the commands of
# docs/USER_GUIDE.md between `<!-- walkthrough -->` and `<!-- /walkthrough -->`, word
# for word, from a `git archive` of HEAD unpacked outside this checkout, with a PATH
# that holds only what a user's machine has (scripts/bare_path.sh), beginning with
# an empty Docker.
#
#   scripts/walkthrough.sh --wipe      DELETES EVERY container, image, volume and build
#                                      cache of this machine's runtime first; asked for
#                                      by name, because it does not ask back
#   scripts/walkthrough.sh --no-wipe   with what is here (a trial: it proves less)
#   … --more                           and then on (A6): a second repository of another stack, a
#                                      pack of three prompts, a second model that reviews; hours
#
# FETCH_PROXY, FETCH_CA, FETCH_NETWORK of this shell are passed on, nothing else.
# It makes its own sample repository and gives one small task; a run in which the
# swarm worked and the model's work stayed red is given again, three times at most.
# Everything goes to docs/loop/walkthrough.log too, whose last line is the verdict.
# For the machine it is developed on: the checks between the commands use jq.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
here="$(pwd -P)"
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
TASK_HOURS="${WALKTHROUGH_TASK_HOURS:-4}" # one task's time, waiting included
case "${1:-}" in
  --wipe | --no-wipe) ;;
  *) sed -n '8,14p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac
[ -n "$RUNTIME" ] || { echo "walkthrough: no container runtime" >&2; exit 1; }
commit="$(git rev-parse HEAD)"
[ -z "$(git status --porcelain)" ] || echo "walkthrough: uncommitted changes are not part of it" >&2
place="$(mktemp -d)" # outside the checkout: the product, the sample and the task's text
exec > >(tee docs/loop/walkthrough.log) 2>&1
say() { echo "== $*"; }
fail() { echo "!! $*"; finish FAIL; }
secrets() { find "$place/swarm/deploy/.secrets" -type f ! -name '*.pub' -exec sed '/^-----/d; s/^[A-Z][A-Z_]*=//' {} + 2> /dev/null | grep -E '.{8,}'; }
finish() {
  local verdict="$1"
  sync
  if secrets | grep -qFf - "$here/docs/loop/walkthrough.log"; then
    echo "!! a generated secret is in this log"
    verdict=FAIL
  fi
  [ "$verdict" = PASS ] || say "left as it is: $place"
  echo "WALKTHROUGH: $verdict"
  sleep 1 # tee writes the last line
  [ "$verdict" = PASS ] && exit 0
  exit 1
}
fetch=()
for name in FETCH_PROXY FETCH_CA FETCH_NETWORK; do
  value="${!name:-$(./scripts/dotenv_value.sh "$name")}"
  [ -z "$value" ] || fetch+=("$name=$value")
done
as_user() { # $1 = a command line of the guide, run by its shell in the product's directory
  (cd "$place/swarm" && "$here/scripts/bare_path.sh" ${fetch[@]+"${fetch[@]}"} bash -c "$1")
}
timed() { # shows and runs a command of the guide; its output also in $out
  local start rc
  start="$(date +%s)"
  echo
  echo "\$ $1"
  as_user "$1" 2>&1 | tee "$place/out"
  rc=${PIPESTATUS[0]}
  out="$(cat "$place/out")"
  echo "   ($(($(date +%s) - start)) s, exit $rc)"
  return "$rc"
}
api() { # $1 = path under the sample's repository
  printf 'Authorization: token %s\n' "$(cat "$place/swarm/deploy/.secrets/swarm-bot.token")" \
    | curl -sS --noproxy '*' -m 30 -H @- "http://localhost:3000/api/v1/repos/swarm/numbers$1"
}
sql() {
  "$RUNTIME" exec "$("$RUNTIME" ps -qf label=com.docker.compose.service=postgres)" \
    psql -U postgres -d swarm -tAc "$1"
}

# --- before the first command ------------------------------------------------------------
say "commit $commit"
say "$(uname -srm), $(nproc) processors, $("$RUNTIME" --version)"
if [ "$1" = --wipe ]; then
  ids="$("$RUNTIME" ps -aq)"
  # shellcheck disable=SC2086 # one id a word
  [ -z "$ids" ] || "$RUNTIME" rm -f $ids > /dev/null
  "$RUNTIME" system prune -af --volumes > /dev/null
  volumes="$("$RUNTIME" volume ls -q)"
  # shellcheck disable=SC2086
  [ -z "$volumes" ] || "$RUNTIME" volume rm -f $volumes > /dev/null
  "$RUNTIME" builder prune -af > /dev/null 2>&1
  [ -z "$("$RUNTIME" ps -aq)$("$RUNTIME" images -aq)$("$RUNTIME" volume ls -q)" ] || fail "Docker is not empty"
  say "Docker is empty: no container, no image, no volume"
fi
mkdir "$place/swarm" "$place/numbers"
git archive "$commit" | tar -x -C "$place/swarm"
[ ! -e "$place/swarm/.git" ] && [ ! -e "$place/swarm/deploy/.env" ] && [ ! -e "$place/swarm/deploy/.secrets" ] \
  || fail "the unpacked tree is not a fresh one"
for tool in python3 node jq psql uv; do
  ! as_user "command -v $tool" > /dev/null || fail "$tool is on the user's PATH"
done
say "the product is unpacked from git archive; the PATH holds no python3, node, jq, psql or uv"
(
  cd "$place/numbers" || exit 1
  mkdir tests
  printf '[project]\nname = "numbers-kit"\nversion = "0.1.0"\n\n[tool.ruff]\nline-length = 100\n\n[tool.pytest.ini_options]\npythonpath = ["."]\n' > pyproject.toml
  printf '"""Small number helpers."""\n\n\ndef double(n: int) -> int:\n    return 2 * n\n' > doubling.py
  printf 'from doubling import double\n\n\ndef test_double():\n    assert double(4) == 8\n' > tests/test_doubling.py
  printf '__pycache__/\n.pytest_cache/\n.ruff_cache/\n' > .gitignore
  export GIT_AUTHOR_NAME=user GIT_AUTHOR_EMAIL=user@example.invalid GIT_COMMITTER_NAME=user GIT_COMMITTER_EMAIL=user@example.invalid
  git init -q -b main && git add -A && git commit -qm "Number helpers" && git branch other
  echo "not committed" > notes.txt
) || fail "the sample repository could not be made"
cat > "$place/task.md" << 'E'
Add the file evenness.py with a function `is_even(n: int) -> bool` that is true for
even integers and false for odd ones. Add tests/test_evenness.py, which imports it
with `from evenness import is_even` and tests it for 0, 1, 2 and -3.
Change nothing else.
E
sample() { # what must stay as it is in the user's checkout
  git -C "$place/numbers" for-each-ref | grep -v 'refs/heads/swarm-integration$'
  git -C "$place/numbers" symbolic-ref HEAD
  git -C "$place/numbers" status --porcelain
  cksum "$place/numbers/.git/config" "$place"/numbers/*.* "$place"/numbers/tests/*.py
}
sample > "$place/sample.before"
say "a sample repository, a small Python project, in ../numbers; its task in ../task.md"

# --- the guide's commands --------------------------------------------------------------------
commands="$(sed -n '/<!-- walkthrough -->/,/<!-- \/walkthrough -->/p' "$place/swarm/docs/USER_GUIDE.md" | grep '^make ')"
want="doctor start add-repo task status results stop start status"
[ "$(awk '{ print $2 }' <<< "$commands" | tr '\n' ' ')" = "$want " ] || fail "the guide's commands are not: $want"
line() { sed -n "$1p" <<< "$commands"; }

tree_of() { (cd "$place/swarm" && find . -type f -exec cksum {} + | sort -k3); }
tree_of > "$place/tree.before"
timed "$(line 1)" || fail "doctor finds something missing"
cmp -s "$place/tree.before" <(tree_of) || fail "doctor changed a file"

timed "$(line 2)" || fail "start failed"
SERVICES="nats postgres apicurio valkey seaweedfs openbao ollama forgejo relay agent-backend agent-frontend
agent-review agent-triage actions-runner gate-checker gate-sandbox"
all_run() {
  local name
  for name in $SERVICES; do
    [ -n "$("$RUNTIME" ps -qf "label=com.docker.compose.service=$name")" ] || { echo "$name"; return 1; }
  done
}
absent="$(all_run)" || fail "$absent does not run after start"
say "all sixteen services run"
"$place/swarm/scripts/images.sh" verify || fail "what was pulled is not what is recorded"
state() { # runner and sandbox are replaced after every job, by design
  local name
  for name in $SERVICES; do
    case "$name" in actions-runner | gate-sandbox) continue ;; esac
    "$RUNTIME" inspect --format '{{.Id}} {{.State.StartedAt}}' "$("$RUNTIME" ps -qf "label=com.docker.compose.service=$name")"
  done
  cksum "$place/swarm/deploy/.env"
}
state > "$place/state"
timed "$(line 2)" || fail "the second start failed"
cmp -s "$place/state" <(state) || fail "the second start changed something"
say "the second start restarted nothing and left deploy/.env as it was"

timed "$(line 3)" || fail "add-repo failed"
grep -q 'the swarm starts from GREEN' <<< "$out" || fail "add-repo does not report a green base"
api "/branches/integration" | jq -e '.protected and .status_check_contexts == ["swarm-gates / gates (pull_request_target)"]' > /dev/null \
  || fail "integration does not wait for the local check"
main="$(api /branches/main | jq -r .commit.id)"
[ "$main" = "$(git -C "$place/numbers" rev-parse main)" ] || fail "the copy's main is another commit"

merged=""
for try in 1 2 3; do
  timed "$(line 4)" || fail "task failed"
  task="$(sed -n 's/^task \([0-9a-f-]*\)$/\1/p' <<< "$out")"
  [ -n "$task" ] || fail "task printed no id"
  timed "$(line 5)" || fail "status failed"
  start="$(date +%s)" ended=""
  while [ $(($(date +%s) - start)) -lt $((TASK_HOURS * 3600)) ]; do
    ended="$(sql "SELECT status FROM tasks WHERE task_id = '$task'")"
    case "$ended" in done | failed) break ;; esac
    sleep 15
  done
  timed "make status TASK=${task:0:8}"
  say "try $try: the task is '$ended' after $(($(date +%s) - start)) s"
  case "$ended" in
    failed)
      why="$(sql "SELECT failure_reason FROM tasks WHERE task_id = '$task'")"
      # the model's own failures; anything else is the swarm's
      grep -qE '^(red after|no change|blocked:|gave up after [0-9]+ deliveries, the last: aider exceeded|reason=snowball .*wall clock)' <<< "$why" \
        || fail "not the model's failure: $(head -c 300 <<< "$why")"
      continue ;;
    done) ;;
    *) fail "the task has not ended in $TASK_HOURS hours" ;;
  esac
  pr="$(sql "SELECT pr_number FROM tasks WHERE task_id = '$task'")"
  for _ in $(seq 100); do
    [ "$(api "/pulls/$pr" | jq -r '.merged // .state == "closed"')" != true ] || { merged="$pr"; break; }
    [ "$(api "/pulls/$pr/reviews" | jq -r 'last(.[] | select(.user.login == "swarm-checker")).state // ""')" != REQUEST_CHANGES ] || break
    sleep 6
  done
  [ -z "$merged" ] || break
  say "try $try: pull request $pr was not merged: $(api "/pulls/$pr/reviews" | jq -r 'last.body // "no review"' | head -1)"
done
[ -n "$merged" ] || fail "no task of three was merged"
pull="$(api "/pulls/$merged")"
sha="$(jq -r .head.sha <<< "$pull")"
check="$(api "/commits/$sha/statuses?limit=50" | jq -r '[.[] | select(.context == "swarm-gates / gates (pull_request_target)" and .status == "success")] | max_by(.id).created_at // ""')"
[ -n "$check" ] || fail "pull request $merged has no green check"
jq -e --arg check "$check" '.merged and .base.ref == "integration" and (.merged_at | fromdate) >= ($check | fromdate)' <<< "$pull" > /dev/null \
  || fail "pull request $merged was not merged into integration after its green check"
say "pull request $merged: the check went green at $check, Forgejo merged it into integration at $(jq -r .merged_at <<< "$pull")"
[ "$(api /branches/main | jq -r .commit.id)" = "$main" ] || fail "main moved"

timed "$(line 6)" || fail "results failed"
tip="$(git -C "$place/numbers" rev-parse refs/heads/swarm-integration)" || fail "no swarm-integration in the sample"
[ "$tip" = "$(api /branches/integration | jq -r .commit.id)" ] || fail "swarm-integration is another commit than integration"
git -C "$place/numbers" diff --stat main...swarm-integration
[ -n "$(git -C "$place/numbers" ls-tree swarm-integration evenness.py)" ] || fail "the change is not on it"
cmp -s "$place/sample.before" <(sample) || { diff "$place/sample.before" <(sample); fail "something else changed in the sample's checkout"; }
say "the sample's checkout: one new branch, swarm-integration; everything else as it was"
image="$(cd "$place/swarm" && ./scripts/dotenv_value.sh AGENT_IMAGE)"
tested="$(git -C "$place/numbers" archive swarm-integration | "$RUNTIME" run --rm -i --network none "$image" \
  sh -c 'mkdir /tmp/x && tar -xf - -C /tmp/x && cd /tmp/x && python -m pytest -q -p no:cacheprovider')" \
  || fail "the sample's tests do not pass there: $tested"
tail -1 <<< "$tested"
grep -qE '[2-9][0-9]* passed|1[0-9]+ passed' <<< "$tested" || fail "no new test ran"

history() { sql "SELECT task_id, status, pr_number FROM tasks ORDER BY created_at"; }
history > "$place/history"
timed "$(line 7)" || fail "stop failed"
[ -z "$("$RUNTIME" ps -q)" ] || fail "something still runs after stop"
timed "$(line 8)" || fail "start after stop failed"
absent="$(all_run)" || fail "$absent does not run after stop and start"
cmp -s "$place/history" <(history) || fail "the tasks are not what they were"
[ "$(api "/pulls/$merged" | jq -r .merged)" = true ] || fail "the pull request is not what it was"
timed "$(line 9)" || fail "status after stop and start failed"
grep -q "${task:0:8} .*merged" <<< "$out" || fail "status does not show the merged task"
say "after stop and start: the same tasks and the same pull requests"
# shellcheck source=scripts/walkthrough_more.sh
[ "${2:-}" != --more ] || . "$here/scripts/walkthrough_more.sh"
finish PASS
