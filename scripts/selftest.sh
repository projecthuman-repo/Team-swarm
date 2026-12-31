#!/usr/bin/env bash
# `make selftest` (lane C, C5): does the swarm work on this machine? The guide's commands
# (docs/USER_GUIDE.md, between the walkthrough marks), from `make doctor` to the last `make
# status`, with a small sample repository and one small task that the model solves, the
# local check judges and Forgejo merges.
#
# It runs in a swarm of its own (scripts/selftest_lib.sh): the commit that is checked out,
# unpacked into deploy/.local/selftest, under another compose project, on other ports. One
# that runs stays as it is and lends its model server. At the end the second swarm is
# taken away again, and nothing else: what was here before is listed before and after.
#
#   KEEP=1   leaves the second swarm as it is, to be looked at; the next run takes it away
#   OFF=1    only takes away what a run left
#
# The log is deploy/.local/logs/selftest.log; `make report` passes the result on.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=selftest
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
# shellcheck source=scripts/selftest_lib.sh
. scripts/selftest_lib.sh
TASK_HOURS=4 # one task's time, waiting included

[ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
"$RUNTIME" info > /dev/null 2>&1 || die "$(basename "$RUNTIME") does not answer: make doctor"
mkdir -p "$SELFTEST" "$LOGS"
trap unlock EXIT
if ! lock; then
  has="$(holder)"
  case "${has%% *}" in "" | *[!0-9]*) ;; *) ! at_work "${has%% *}" \
    || die "another self-test runs: process ${has%% *}, in ${has#* }. Is that process something else? $(basename "$RUNTIME") volume rm $LOCK" ;; esac
  "$RUNTIME" volume rm "$LOCK" > /dev/null 2>&1 # of one that was killed
  lock || die "the volume $LOCK, by which only one self-test runs at a time, could not be made"
fi
place="$(pwd -P)/$SELFTEST" tree="$(pwd -P)/$SELFTEST/swarm"
still="$(still_at_work)"
if [ -n "${OFF:-}" ]; then
  take_away || die "the second swarm could not be taken away: containers and volumes $SECOND…"
  rm -rf "${place:?}/swarm" "${place:?}/numbers" "${place:?}/task.md"
  # what ended meanwhile may have left something behind
  still="${still:-$(still_at_work)}"
  [ -z "$still" ] || die "a self-test was killed, and what it had begun still works: $still. Once that has ended: make selftest OFF=1"
  say "nothing of the second swarm is left"
  exit 0
fi
[ -z "$still" ] || die "a self-test was killed, and what it had begun still works: $still. Run this again when that has ended"
if running postgres; then
  busy="$("$RUNTIME" exec "$(service postgres)" psql -U postgres -d swarm -tAc \
    "SELECT count(*) FROM tasks WHERE status IN ('pending', 'claimed')" 2> /dev/null || echo 0)"
  [ "${busy:-0}" = 0 ] || die "$busy task(s) are under way: the self-test would take the model from them. make status"
fi
take_away || die "what an earlier self-test left could not be taken away: containers and volumes $SECOND…"
model_of_the_first
free="$(free_gb)" needed="$(needs_gb)"
[ "${free:-$needed}" -ge "$needed" ] || die "$free GB of memory are free, and $needed are needed: 3 for the second swarm$([ "$needed" = 3 ] || echo ', 8 for the model'). Close something, or make stop"

commit=""
[ ! -e .git ] || commit="$(git rev-parse HEAD)" # a worktree's .git is a file
# a terminal that closes, or a session that breaks off, takes neither this one's end nor its log
exec > >(trap '' HUP INT TERM PIPE; exec tee "$LOGS/selftest.log") 2>&1
begun="$(date +%s)" steps="" task="" speed=""
mark() { echo "== $*"; }
result() { # $1 = PASS or FAIL, $2 = why
  {
    echo "verdict $1"
    [ -z "${2:-}" ] || echo "why $2"
    echo "commit ${commit:-an unpacked tree, not a git checkout}"
    echo "ended $(date -u +%Y-%m-%dT%H:%M:%SZ), after $((($(date +%s) - begun) / 60)) min"
    [ -z "$speed" ] || echo "speed $speed"
    printf '%s' "$steps"
  } > "$SELFTEST/result"
}
result UNFINISHED "it runs, or it was killed"
# --- the end, whatever it is ---------------------------------------------------------
ended=0
end() { # $1 = PASS or FAIL, $2 = why
  local verdict="$1" why="${2:-}" gone still stopped=""
  [ "$ended" = 0 ] || return 0
  ended=1
  trap '' HUP INT TERM PIPE
  [ -z "$why" ] || echo "!! $why"
  if [ "$verdict" != PASS ] && [ -n "$(second_ids -q)" ]; then last_words; fi
  if [ "${KEEP:-}" = 1 ]; then
    mark "left as it is: $tree — its Forgejo is at http://localhost:23000; make selftest OFF=1 takes it away"
  else
    if take_away; then rm -rf "${place:?}/swarm" "${place:?}/numbers" "${place:?}/task.md"
    else verdict=FAIL why="${why:-the second swarm could not be taken away: containers and volumes $SECOND…}"; fi
  fi
  if ! others > "$place/after"; then
    verdict=FAIL why="${why:-what is on this machine now could not be listed}"
  else
    gone="$(grep -vxF -f "$place/after" "$place/before" || true)"
    # one that is not there does not run either
    still="$(sed -n 's/^container /running /p' "$place/after")"
    [ -z "$gone" ] || { stopped="$(grep '^running ' <<< "$gone" | grep -xF -e "$still" || true)" gone="$(grep -v '^running ' <<< "$gone" || true)"; }
    if [ -n "$gone" ]; then
      echo "!! what was here before and is not any more:"
      echo "$gone"
      verdict=FAIL why="${why:-something of this machine is gone, see the log}"
    fi
    if [ -n "$stopped" ]; then
      echo "!! of the swarm here, these ran before and do not now (make start brings them back):"
      sed 's/^running //' <<< "$stopped"
      verdict=FAIL why="${why:-a part of the swarm here has stopped meanwhile, see the log: did you stop it, or is this machine too small for two?}"
    fi
    [ -n "$gone$stopped" ] || mark "everything that was on this machine before is there, and what ran of the swarm here runs"
  fi
  result "$verdict" "$why"
  echo "SELFTEST: $verdict${why:+ — $why}"
  unlock
  sleep 1 # tee writes the last line
  [ "$verdict" = PASS ] && exit 0
  exit 1
}
fail() { end FAIL "$*"; }
last_words() { # of the containers that would know why
  local id
  mark "the last words of the second swarm"
  for id in $(second_ids -aq); do
    "$RUNTIME" inspect --format '--- {{.Name}} {{.State.Status}}' "$id"
    "$RUNTIME" logs --tail 12 "$id" 2>&1 | cut -c1-300
  done
}
trap 'end FAIL "stopped"' HUP INT TERM PIPE
trap 'end FAIL "ended before its end"' EXIT

mark "commit ${commit:-none}, $(uname -srm)"
others > "$place/before" && [ -s "$place/before" ] || fail "what is on this machine could not be listed"

# --- the second swarm -----------------------------------------------------------------
rm -rf "${place:?}/swarm" "${place:?}/numbers"
mkdir "$tree" "$place/numbers"
if [ -n "$commit" ]; then
  [ -z "$(git status --porcelain --untracked-files=no)" ] || mark "changes that are not committed are not part of it"
  git archive "$commit" | tar -x -C "$tree"
else # unpacked from an archive: as it is, without what this machine wrote
  tar -cf - --exclude ./deploy/.local --exclude ./deploy/.secrets --exclude ./deploy/.env --exclude ./.env --exclude ./.venv \
    --exclude node_modules . | tar -x -C "$tree"
fi || fail "the tree could not be unpacked"
renamed "$tree" || fail "the names of the second swarm could not be written"
strange="$(left_over "$tree")"
[ -z "$strange" ] || { echo "$strange"; fail "these lines would reach the first swarm; scripts/selftest_lib.sh does not know them. Nothing was started"; }
second_compose "$tree" "$MODEL_YAML" || fail "the second swarm's compose file could not be written"
case "$MODEL_YAML" in *deploy_ollama*) # the models stay for `make start`, which would pull them too
  "$RUNTIME" volume inspect deploy_ollama > /dev/null 2>&1 || {
    "$RUNTIME" volume create --label com.docker.compose.project=deploy --label com.docker.compose.volume=ollama \
      deploy_ollama > /dev/null || fail "no volume for the models"
    mark "the models it pulls stay here, in the volume deploy_ollama, for make start"
  } ;;
esac
(
  cd "$place/numbers" || exit 1
  mkdir tests
  printf '[project]\nname = "numbers-kit"\nversion = "0.1.0"\n\n[tool.ruff]\nline-length = 100\n\n[tool.pytest.ini_options]\npythonpath = ["."]\n' > pyproject.toml
  printf '"""Small number helpers."""\n\n\ndef double(n: int) -> int:\n    return 2 * n\n' > doubling.py
  printf 'from doubling import double\n\n\ndef test_double():\n    assert double(4) == 8\n' > tests/test_doubling.py
  printf '__pycache__/\n.pytest_cache/\n.ruff_cache/\n' > .gitignore
  export GIT_AUTHOR_NAME=user GIT_AUTHOR_EMAIL=user@example.invalid GIT_COMMITTER_NAME=user GIT_COMMITTER_EMAIL=user@example.invalid
  git init -q -b main && git add -A && git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -qm "Number helpers"
) || fail "the sample repository could not be made"
cat > "$place/task.md" << 'E'
Add the file evenness.py with a function `is_even(n: int) -> bool` that is true for
even integers and false for odd ones. Add tests/test_evenness.py, which imports it
with `from evenness import is_even` and tests it for 0, 1, 2 and -3.
Change nothing else.
E

# --- the guide's commands in it ------------------------------------------------------------
# with what a new terminal has, and nothing that this shell, or make, says to the first swarm
GIVE+=("RUNTIME=$RUNTIME" "GIT_CEILING_DIRECTORIES=$place") # git does not look above the copy
for name in FETCH_PROXY FETCH_CA FETCH_NETWORK SWARM_BIND_ADDR; do
  value="$(chosen "$name")"
  [ -z "$value" ] || GIVE+=("$name=$value")
done
hide=()
while IFS= read -r name; do hide+=(-u "$name"); done <<< "$(foreign_env)"
second() { # $1 = a command line, in the second swarm's tree. What it is given is exported: a
  # login in a proxy's address does not stand on a command line
  (cd "$tree" && export "${GIVE[@]}" && exec env "${hide[@]}" bash -c "$1" < /dev/null)
}
step() { # shows and runs a command of the guide; its output also in $out
  local start rc took
  start="$(date +%s)"
  echo
  echo "\$ $1"
  second "$1" 2>&1 | tee "$place/out"
  rc=${PIPESTATUS[0]}
  out="$(cat "$place/out")" took=$(($(date +%s) - start))
  rm -f "$place/out"
  echo "   ($took s, exit $rc)"
  steps="${steps}step $(cut -d' ' -f1,2 <<< "$1"), $took s, $([ "$rc" = 0 ] && echo ok || echo "exit $rc")
"
  return "$rc"
}
commands="$(sed -n '/<!-- walkthrough -->/,/<!-- \/walkthrough -->/p' "$tree/docs/USER_GUIDE.md" | grep '^make ')"
want="doctor start add-repo task status results stop start status"
[ "$(awk '{ print $2 }' <<< "$commands" | tr '\n' ' ')" = "$want " ] || fail "the guide's commands are not: $want"
line() { sed -n "$1p" <<< "$commands"; }

step "$(line 1)" || fail "make doctor finds something missing"
step "$(line 2)" || fail "make start failed"
read -r prompt output _ < "$tree/$LOCAL/speed" && speed="$prompt prompt and $output output tokens a second"
step "$(line 3)" || fail "make add-repo failed"
grep -q 'the swarm starts from GREEN' <<< "$out" || fail "the sample's own checks are not green"

state="" asked="$(date +%s)"
for try in 1 2 3; do
  step "$(line 4)" || fail "make task failed"
  task="$(sed -n 's/^task \([0-9a-f-]*\)$/\1/p' <<< "$out")"
  [ -n "$task" ] || fail "make task printed no id"
  start="$(date +%s)" state="" told=0
  while [ $(($(date +%s) - start)) -lt $((TASK_HOURS * 3600)) ]; do
    said="$(second "make --no-print-directory status TASK=${task:0:8}" 2>&1)"
    state="$(sed -n 's/^state  *\([a-z ]*\).*/\1/p' <<< "$said")" pull="$(sed -n 's/^pull  *#[0-9]* *//p' <<< "$said")"
    case "$state" in merged* | red* | declined* | closed* | escalated*) break ;; esac
    case "$state $pull" in "in review"*" red"* | "in review"*"human merges"*) break ;; esac
    [ $(($(date +%s) - start - told)) -lt 300 ] || { told=$(($(date +%s) - start)); mark "after $((told / 60)) min: ${state:-no answer}"; }
    sleep 15
  done
  echo "$said"
  mark "try $try: the task is ${state:-not known} after $((($(date +%s) - start) / 60)) min"
  case "$state" in
    merged*) break ;;
    red* | declined* | "in review"*) ;; # the model's own work: once more
    *) fail "the task is ${state:-not known} after $TASK_HOURS hours at most" ;;
  esac
done
steps="${steps}step the task, $(($(date +%s) - asked)) s, $state after $try tries
"
case "$state" in merged*) ;; *) fail "nothing was merged in three tries, the last: ${state% } $(sed -n 's/^reason  *//p' <<< "$said")" ;; esac

all_runs() { grep -q '^swarm  *all runs' <<< "$out" || fail "make status says that a part of the swarm does not run"; }
step "$(line 5)" || fail "make status failed"
all_runs
step "$(line 6)" || fail "make results failed"
[ -n "$(git -C "$place/numbers" ls-tree swarm-integration evenness.py)" ] || fail "the change is not on swarm-integration"
[ -z "$(git -C "$place/numbers" status --porcelain)" ] || fail "make results changed the checkout"
image="$(cd "$tree" && ./scripts/dotenv_value.sh AGENT_IMAGE)"
tested="$(git -C "$place/numbers" archive swarm-integration | "$RUNTIME" run --rm -i --network none "$image" \
  sh -c 'mkdir /tmp/x && tar -xf - -C /tmp/x && cd /tmp/x && python -m pytest -q -p no:cacheprovider' 2>&1)" \
  || { echo "$tested"; fail "the sample's tests do not pass with the change"; }
mark "the sample's tests with the change: $(tail -1 <<< "$tested")"

step "$(line 7)" || fail "make stop failed"
[ -z "$(second_ids -q)" ] || fail "something of it still runs after make stop"
step "$(line 8)" || fail "make start after make stop failed"
step "$(line 9)" || fail "make status failed after stop and start"
all_runs
grep -q "${task:0:8} .*merged" <<< "$out" || fail "the task is forgotten after stop and start"
if grep -qFf <(find "$tree/deploy/.secrets" -type f ! -name '*.pub' -exec sed '/^-----/d; s/^[A-Z][A-Z_]*=//' {} + 2> /dev/null | grep -E '.{8,}') "$LOGS/selftest.log"; then
  fail "a secret is in the log"
fi
end PASS
