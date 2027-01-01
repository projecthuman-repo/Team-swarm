#!/usr/bin/env bash
# The live proofs of lane B (docs/loop/lane-b/CHARTER.md), on the active repository of the
# running swarm. Run through scripts/finish_record.sh:
#   lane_b_proofs.sh merge   B2: a pack of three prompts merges three pull requests in order
#   lane_b_proofs.sh older   B11: the same with a pack as people wrote them before, in bold leads
#   lane_b_proofs.sh red     B2: a pack whose second prompt cannot be met stops there
#   lane_b_proofs.sh draft   B4: the local model writes a pack from a plan; pack-check reads it
#   lane_b_proofs.sh route   B6: make litellm, and the local model answers through it
# `merge`, `older` and `red` leave commits, issues and packs behind: for a repository of trials that
# no proof has touched (make add-repo SRC=<a copy> NAME=<new name> for another try).
# PROOF_HOURS (6) is how long a pack may take: a model on the processor is slow.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=lane-b-proofs
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
need_started
PROOFS=docs/loop/lane-b/proofs
REPO="$(active_owner)/$(active_repo)"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
fail() { echo "FAILED: $*" >&2; exit 1; }
sql() { "$RUNTIME" exec "$(service postgres)" psql -U postgres -d swarm -tA -F '|' -c "$1"; }
api() { # $1 = path under the repository
  printf 'Authorization: token %s\n' "$(cat "$SECRETS/swarm-bot.token")" \
    | curl -sSf --noproxy '*' -H @- "http://localhost:3000/api/v1/repos/$REPO$1"
}
at() { api "$1" | jq -r "$2"; } # $1 = path, $2 = jq filter

run() { # $1 = a pack of $PROOFS: given to the swarm under a name of its own -> PACK_ID, STATUS
  local name end
  name="$1-$(date -u +%Y%m%d%H%M%S)"
  sed -e "s|^pack: .*|pack: $name|" -e "s|^program: .*|program: $name|" -e "s|^repository: .*|repository: $REPO|" \
    "$PROOFS/$1.md" > "$work/$name.md"
  make --no-print-directory pack FILE="$work/$name.md" || fail "make pack refused $1"
  PACK_ID="$(sql "SELECT pack_id FROM packs WHERE name='$name'")"
  [ -n "$PACK_ID" ] || fail "no pack $name in the database"
  end=$(($(date +%s) + ${PROOF_HOURS:-6} * 3600))
  while STATUS="$(sql "SELECT status FROM packs WHERE pack_id=$PACK_ID")"; do
    case "$STATUS" in gate | red | held | passed) break ;; esac
    [ "$(date +%s)" -lt "$end" ] || fail "$name is $STATUS after ${PROOF_HOURS:-6} hours: $(prompts)"
    sleep 15
  done
  make --no-print-directory pack-status PACK="$name"
}
prompts() { sql "SELECT position, status, coalesce(reason, '') FROM pack_prompts WHERE pack_id=$PACK_ID ORDER BY 1"; }
field() { sql "SELECT coalesce(p.$2::text, '') FROM pack_prompts p WHERE pack_id=$PACK_ID AND position=$1"; }
seconds() { date -u -d "$1" +%s; }

merged() { # $1 = position: its pull request is in integration, and names what it was held to
  local pr base when before
  pr="$(field "$1" pr_number)"
  [ -n "$pr" ] || fail "prompt $1 has no pull request"
  [ "$(at "/pulls/$pr" .merged)" = true ] || fail "pull request $pr of prompt $1 is not merged"
  base="$(at "/pulls/$pr" .base.ref)" when="$(at "/pulls/$pr" .merged_at)"
  [ "$base" = integration ] || fail "pull request $pr went into $base"
  grep -q '^### Named tests and gates' <<< "$(at "/pulls/$pr" .body)" || fail "pull request $pr does not list its named tests"
  if [ "$1" -gt 1 ]; then # released only after the merge before it
    before="$(at "/pulls/$(field $(($1 - 1)) pr_number)" .merged_at)"
    [ "$(seconds "$(at "/issues/$(field "$1" issue)" .created_at)")" -ge "$(seconds "$before")" ] \
      || fail "prompt $1 was released before the merge of prompt $(($1 - 1))"
  fi
  sql "SELECT 'prompt $1: pull request $pr merged into integration at $when; written by ' || claimed_by
         || ', ' || coalesce(tokens_spent, 0) || ' tokens, ' || coalesce(repair_cycles, 0) || ' repair cycle(s), engine '
         || CASE engine WHEN '' THEN 'local' ELSE engine END
       FROM tasks WHERE task_id='$(field "$1" task_id)'"
  at "/pulls/$pr" .body | sed -n '/^### Named tests and gates/,/^### /p' | grep '^- ' | sed 's/^/  /'
}

merge() {
  run sample-1
  [ "$STATUS" = gate ] || fail "the pack is $STATUS: $(prompts)"
  for i in 1 2 3; do merged "$i"; done
  [ "$(sql "SELECT count(*) FROM jsonb_array_elements((SELECT checklist FROM packs WHERE pack_id=$PACK_ID)) c WHERE c->>'state' <> 'met'")" = 0 ] \
    || fail "an item of the completion checklist is not met"
  echo "the completion checklist is met; the pack stands at its STOP gate"
}

verified() { # $1 = position: what the task has to verify it with, and the files that were changed
  local cmd
  cmd="$(sql "SELECT encode(payload, 'base64') FROM tasks WHERE task_id='$(field "$1" task_id)'" | tr -d '\n' \
    | "$RUNTIME" run --rm -i --network none --entrypoint python "$AGENT_TAG" -c '
import base64, sys
from agent.packs.release import task_pb2
print(task_pb2.Task.FromString(base64.b64decode(sys.stdin.read())).verify_cmd)')" || fail "the task of prompt $1 cannot be read"
  grep -q pytest <<< "$cmd" || fail "the gate of prompt $1 has no command of the pack: $cmd"
  printf '%s\n' "  the last stage of its gate:" "$cmd" | sed '2,$s/^/    /'
  at "/pulls/$(field "$1" pr_number)/files" '.[] | "  changed: \(.filename)"'
}

older() {
  run older-4
  [ "$STATUS" = gate ] || fail "the pack is $STATUS: $(prompts)"
  for i in 1 2 3; do
    merged "$i"
    verified "$i"
  done
}

red() {
  local issue
  run sample-red
  [ "$STATUS" = red ] || fail "the pack is $STATUS: $(prompts)"
  merged 1
  [ "$(field 2 status)" = red ] || fail "prompt 2 is $(field 2 status)"
  [ -z "$(field 2 merged_sha)" ] || fail "prompt 2 was merged"
  echo "prompt 2 is red: $(field 2 reason)"
  issue="$(sql "SELECT issue FROM packs WHERE pack_id=$PACK_ID")"
  [ "$(at "/issues/$issue" '.state == "open" and any(.labels[]; .name == "needs-human")')" = true ] \
    || fail "issue $issue is not an open needs-human issue"
  echo "issue $issue asks for a person: $(at "/issues/$issue" .title)"
  sleep 180 # the runner looks several times meanwhile
  [ "$(field 3 status)|$(field 3 issue)|$(field 3 task_id)" = "waiting||" ] || fail "prompt 3 was released"
  [ "$(sql "SELECT status FROM packs WHERE pack_id=$PACK_ID")" = red ] || fail "the pack went on"
  echo "three minutes later prompt 3 is not released: no issue, no task"
}

draft() { # what the model wrote is kept: it is for reading
  local out="$PROOFS/draft-by-the-local-model.md" rc
  rm -f "$out"
  ENGINE=local make --no-print-directory pack-write SPEC="$PROOFS/plan.md" OUT="$out"
  rc=$?
  [ -s "$out" ] || fail "make pack-write ended with $rc and wrote no draft"
  if [ "$rc" = 0 ]; then
    make --no-print-directory pack-check FILE="$out" > "$work/check" || { cat "$work/check"; fail "pack-check refuses what pack-write called good"; }
    cat "$work/check"
    [ "$(grep -cE '^## Prompt ' "$out")" = 3 ] || fail "the plan has three steps, the pack has $(grep -cE '^## Prompt ' "$out") prompts"
    echo "the local model's draft passes make pack-check"
  else # the row takes this too, when it says what failed
    grep -q '^<!-- pack-write: a draft that the check refused' "$out" || fail "the draft does not say what is wrong with it"
    echo "the local model's draft does not pass make pack-check; the draft says what failed:"
    sed -n '/^<!--/,/-->/p' "$out"
  fi
}

route() {
  make --no-print-directory litellm || fail "make litellm"
  make --no-print-directory litellm-smoke || fail "make litellm-smoke"
}

case "${1:-}" in
  merge | older | red | draft | route) "$1" ;;
  *) die "usage: lane_b_proofs.sh merge|older|red|draft|route" ;;
esac
