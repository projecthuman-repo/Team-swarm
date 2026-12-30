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

PACK_ID=2 issue=11
echo "issue: $(at "/issues/$issue" '.state == "open" and any(.labels[]; .name == "needs-human")'); a wrong label: $(at "/issues/10" '.state == "open" and any(.labels[]; .name == "needs-human")')"
[ -z "$(field 2 merged_sha)" ] && echo "prompt 2 not merged"
[ "$(field 3 status)|$(field 3 issue)|$(field 3 task_id)" = "waiting||" ] && echo "prompt 3 not released, $(( $(date +%s) - $(date -u -d 2026-12-30T05:10:13Z +%s) )) s after the red"
[ "$(sql "SELECT status FROM packs WHERE pack_id=$PACK_ID")" = red ] && echo "pack red"
