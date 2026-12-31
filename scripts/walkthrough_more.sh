#!/usr/bin/env bash
# The second half of `scripts/walkthrough.sh --wipe --more` (PHC-fit round, A6), read by it: a
# second repository of another stack, a pack of three prompts merged in order, and a second
# model that reviews. The commands are the guides' (docs/REPOSITORIES.md, PACKS.md, MODELS.md).
# Uses its `timed`, `say`, `fail`, `sql` and `place`. The model's own failures are given again.
# shellcheck disable=SC2154 # place, out and TASK_HOURS are the walkthrough's
MODELS_OWN='^(red after|.*rubric MISS twice|no change|blocked:|gave up after [0-9]+ deliveries, the last: aider exceeded|reason=snowball .*wall clock)'
until_merged() { # $1 = make's words, $2 = repository; three tries -> $merged_task
  local try started status state
  for try in 1 2 3; do
    timed "$1" || fail "task failed"
    merged_task="$(sed -n 's/^task \([0-9a-f-]*\)$/\1/p' <<< "$out")" started="$(date +%s)" status=""
    [ -n "$merged_task" ] || fail "task printed no id"
    while [ $(($(date +%s) - started)) -lt $((TASK_HOURS * 3600)) ]; do
      status="$(as_user "make status TASK=${merged_task:0:8} REPO=$2" 2>&1)"
      state="$(sed -n 's/^state *\([a-z]*\).*/\1/p' <<< "$status")"
      case "$state" in merged | red | declined | closed | done) break ;; esac
      sleep 20
    done
    say "try $try: ${merged_task:0:8} is '$state' after $(($(date +%s) - started)) s"
    [ "$state" != merged ] || return 0
    head -14 <<< "$status"
    [ "$state" != "done" ] || continue # green, and red on the result of the merge
    grep -qE "$MODELS_OWN" <<< "$(sql "SELECT failure_reason FROM tasks WHERE task_id = '$merged_task'")" \
      || fail "not the model's failure: $(sql "SELECT left(failure_reason, 300) FROM tasks WHERE task_id = '$merged_task'")"
  done
  fail "no task of three was merged in $2"
}

# --- a second repository, of another stack -------------------------------------------------------
mkdir -p "$place/greetings/src" "$place/greetings/tests"
(
  cd "$place/greetings" || exit 1
  printf '{\n  "name": "greetings",\n  "version": "1.0.0",\n  "private": true,\n  "type": "module",\n  "scripts": { "test": "node --test" },\n  "engines": { "node": ">=22" }\n}\n' > package.json
  printf '{\n  "name": "greetings",\n  "version": "1.0.0",\n  "lockfileVersion": 3,\n  "requires": true,\n  "packages": { "": { "name": "greetings", "version": "1.0.0", "engines": { "node": ">=22" } } }\n}\n' > package-lock.json
  # shellcheck disable=SC2016 # JavaScript's
  printf 'export function greet(name) {\n  return `Hello, ${name}!`;\n}\n' > src/greet.js
  printf 'import test from "node:test";\nimport assert from "node:assert/strict";\nimport { greet } from "../src/greet.js";\n\ntest("greets by name", () => {\n  assert.equal(greet("Ada"), "Hello, Ada!");\n});\n' > tests/greet.test.js
  printf 'node_modules/\n' > .gitignore
  export GIT_AUTHOR_NAME=user GIT_AUTHOR_EMAIL=user@example.invalid GIT_COMMITTER_NAME=user GIT_COMMITTER_EMAIL=user@example.invalid
  git init -q -b main && git add -A && git commit -qm "Greetings"
) || fail "the second sample could not be made"
cat > "$place/farewell.md" << 'E'
Add the file src/farewell.js, which exports a function `farewell(name)` that returns
"Goodbye, <name>!". Add tests/farewell.test.js, in the way of tests/greet.test.js: it imports
`farewell` from "../src/farewell.js" and tests that farewell("Ada") is "Goodbye, Ada!".
Change nothing else.
E
echo
say "a second repository, a small JavaScript project, in ../greetings"
timed "make add-repo SRC=../greetings" || fail "add-repo of the second repository failed"
grep -q 'the swarm starts from GREEN' <<< "$out" || fail "the second repository does not start from green"
timed "make repos" || fail "repos failed"
grep -q numbers <<< "$out" && grep -q greetings <<< "$out" || fail "not both are served"
until_merged "make task REPO=greetings TITLE=\"Add src/farewell.js with a function farewell and its test\" BODY=../farewell.md" greetings
say "MORE 1 of 3: a task merged in a second repository, of another stack"

# --- a pack of three prompts ------------------------------------------------------------------------
prompt() { # $1 = number, $2 = module, $3 = function, $4 = what it returns, $5 = the asserts
  cat << E

## Prompt $1 — $2.py with $3

### Context

The repository has small number helpers, a file for each: \`doubling.py\` with \`double\`, its test in \`tests/test_doubling.py\`.

### Objective

A function \`$3(n: int) -> int\` in the new file \`$2.py\`.

### Constraints

None.

### Steps

1. Write \`$2.py\` with \`$3(n: int) -> int\`, which returns $4.
2. Write \`tests/test_$2.py\` with one test, \`test_$3\`, which imports it with \`from $2 import $3\` and asserts $5.

### Acceptance

- Tests: \`tests/test_$2.py::test_$3\`
- Gates: none

### Out of scope

Every other file.

### Idempotency note

Where \`$2.py\` is there already, only what is missing is added.
E
}
{
  printf -- '---\npack: helpers-1\ntitle: Three more number helpers\nprogram: helpers\nnumber: 1\nrepository: swarm/numbers\nengine: local\nrole: backend\n---\n\n# Three more number helpers\n'
  prompt 1 tripling triple '`3 * n`' '`triple(4) == 12`'
  prompt 2 squaring square '`n * n`' '`square(-3) == 9`'
  prompt 3 negating negate '`-n`' '`negate(5) == -5`'
  printf '\n## Pack Completion Checklist\n\n'
  for one in tripling squaring negating; do printf -- '- [ ] `%s.py` exists\n' "$one"; done
  printf '\n## STOP gate\n\nA person reads the three pull requests.\n'
} > "$place/helpers-1.md"
timed "make pack-check REPO=../numbers FILE=../helpers-1.md" || fail "the pack has a problem"
timed "make pack REPO=swarm/numbers FILE=../helpers-1.md" || fail "pack failed"
started="$(date +%s)" again=0
pack() { sql "SELECT p.$1 FROM packs p WHERE p.name = 'helpers-1' ORDER BY p.pack_id DESC LIMIT 1"; }
while [ $(($(date +%s) - started)) -lt $((3 * TASK_HOURS * 3600)) ]; do
  case "$(pack status)" in
    running | waiting | "") ;;
    red) # the model's own failure: a person gives the prompt again, as the guide says
      again=$((again + 1))
      [ "$again" -le 4 ] || break
      timed "make pack-status"
      timed "make pack-continue PACK=helpers-1" || fail "pack-continue failed" ;;
    *) break ;;
  esac
  sleep 20
done
timed "make pack-status"
say "the pack is '$(pack status)' after $(($(date +%s) - started)) s, given on $again time(s)"
sql "SELECT '   prompt ' || number || ': pull request #' || pr_number || ', ' || status FROM pack_prompts
  WHERE pack_id = (SELECT max(pack_id) FROM packs WHERE name = 'helpers-1') ORDER BY position" | tee "$place/prompts"
[ "$(grep -c 'merged$' "$place/prompts")" = 3 ] || fail "not all three prompts are merged"
[ "$(sed 's/.*#\([0-9]*\).*/\1/' "$place/prompts")" = "$(sed 's/.*#\([0-9]*\).*/\1/' "$place/prompts" | sort -n)" ] || fail "they were not merged in order"
say "MORE 2 of 3: a pack of three prompts, merged in order"

# --- a second model, that reviews -------------------------------------------------------------------------
timed "make model-add TAG=qwen2.5-coder:1.5b" || fail "model-add failed"
timed "make model-use NAME=qwen2.5-coder-1.5b ROLE=review" || fail "model-use failed"
echo 'RUBRIC_ENABLED=1' >> "$place/swarm/deploy/.env"
timed "make start" || fail "start with a reviewer failed"
printf 'Add the file halving.py with a function `half(n: int) -> int` that returns `n // 2`.\nAdd tests/test_halving.py, which imports it with `from halving import half` and tests it for 0, 4 and 7.\nChange nothing else.\n' > "$place/half.md"
until_merged "make task REPO=numbers TITLE=\"Add halving.py with a function half and its tests\" BODY=../half.md" numbers
"$RUNTIME" ps -q --filter label=com.docker.compose.project=deploy | while read -r one; do "$RUNTIME" logs "$one" 2>&1; done \
  | grep "task $merged_task: reviewed by .*qwen2.5-coder:1.5b" | tail -3 | tee "$place/reviewed"
[ -s "$place/reviewed" ] || fail "no log says that the second model reviewed it"
say "MORE 3 of 3: a second model was added and reviewed a change that was merged"
