#!/usr/bin/env bash
# `make lane-b-check` (lane B of the PHC-fit round, row B0): decides every row
# B0-B7 of docs/loop/lane-b/CHARTER.md from artifacts — files, recorded results,
# git — and never from what docs/loop/lane-b/STATE.md says about a row.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   LANE-B: READY       every row is proven on this code        exit 0
#   LANE-B: OWNER <n>   nothing left to do here, <n> rows wait  exit 3
#   LANE-B: OPEN <n>    <n> rows have work left here            exit 1
# That line is the last on standard output, and the first line of
# docs/loop/lane-b/HANDOFF.md must be the same: B7 stays open until it is
# (`scripts/lane_b_check.sh --handoff` writes it there).
#
# What it reads, all in docs/loop/lane-b/:
#   evidence.tsv    one row per check ("B2 …"), written by scripts/finish_record.sh:
#     name, result, commit, …; a result counts only while no code has changed since
#   blocked.tsv     what cannot be done here: key, kind, argument, reason; the kinds of
#     scripts/finish_lib.sh. Keys: B2:merge, B2:red, B4:live, B6:live
#   OWNER_STOP.md   the owner's action for every key that is blocked
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
LOOP="docs/loop/lane-b"
EVIDENCE="$LOOP/evidence.tsv"
BLOCKED="$LOOP/blocked.tsv"
# shellcheck disable=SC2034 # read by close_row
OWNER="$LOOP/OWNER_STOP.md"
HANDOFF="$LOOP/HANDOFF.md"
EXTENSIONS="conventions/extensions.d/lane-b.toml"
# the post, byte for byte
CHARTER_SHA256="4c2323ada0a252089cbf1d5b35d9ce2b251281ca45bd00534969a48d95d38236"

# the product round's notion of code: only documents and reports are not
CODE=("${PRODUCT_CODE[@]}")

# a live proof may wait for the owner: one that never ran on a block that kept it from
# running, one that failed on three written attempts (kind `attempts`: a file of the
# lane with a "## Attempt" heading for each) — never the other way round
attempted() { case "$1" in "$LOOP"/*) tracked "$1" && [ "$(grep -c '^## Attempt' "$1")" -ge 3 ] ;; *) false ;; esac; }
waits() { # $1 = the block's key, $2 = attempts or before; sets REASON
  local key kind arg reason
  while IFS=$'\t' read -r key kind arg reason || [ -n "$key" ]; do
    [ "$key" = "$1" ] || continue
    case "$2 $kind" in
      "attempts attempts") attempted "$arg" ;;
      "attempts "* | "before attempts") false ;;
      *) holds "$kind" "$arg" ;;
    esac && { REASON="$reason"; return 0; }
  done < <(cat "$BLOCKED" 2>/dev/null)
  return 1
}
shown() { # $1 = the evidence's name, $2 = the key of the block that may cover it, if any
  local when=""
  judge "$EVIDENCE" "$1" && return
  case "$WHY" in "never run") when=before ;; FAIL | SKIP) when=attempts ;; esac
  if [ -n "${2:-}" ] && [ -n "$when" ] && waits "$2" "$when"; then
    WAITS+=("$1: $WHY: $REASON") KEYS+=("$2")
  else
    todo "$1: $WHY"
  fi
}
there() { local f; for f in "$@"; do tracked "$f" || todo "$f is not committed"; done; }
target() { grep -qE "^$1:" mk/lane-b.mk 2>/dev/null || todo "make $1 does not exist"; }
piece() { says "$EXTENSIONS" "^kind = \"$1\"" || todo "$EXTENSIONS registers no $1"; }

row B0
there "$LOOP/CHARTER.md" "$LOOP/STATE.md" "$LOOP/JOURNAL.md" "$HANDOFF" "$LOOP/DECISIONS.md" \
  "$LOOP/LEDGER.md" "$EXTENSIONS" mk/lane-b.mk scripts/lane_b_check.sh tests/test_lane_b_check.py
[ "$(sha256sum "$LOOP/CHARTER.md" 2>/dev/null | cut -d' ' -f1)" = "$CHARTER_SHA256" ] \
  || todo "CHARTER.md is not the post, unchanged"
[ "$(tail -1 Makefile)" = "-include mk/*.mk" ] || todo "the Makefile does not end with: -include mk/*.mk"
target lane-b-check
shown "B0 tests"
close_row

row B1
there conventions/packs.md
target pack-check
piece pack-form
shown "B1 tests"
close_row

row B2
for t in pack pack-status pack-continue; do target "$t"; done
shown "B2 tests"
shown "B2 three prompts merge three pull requests in order" B2:merge
shown "B2 a red second prompt stops the pack" B2:red
close_row

row B3
shown "B3 tests"
close_row

row B4
target pack-write
shown "B4 tests"
shown "B4 a pack drafted by the local model" B4:live
close_row

row B5
for t in engine-lane hosted-key; do target "$t"; done
piece hosted-engine
shown "B5 tests"
shown "B5 no image contains either tool"
close_row

row B6
piece hosted-route
shown "B6 tests"
shown "B6 the local route answers through the pinned gateway" B6:live
close_row

row B7
there docs/PACKS.md docs/HOSTED_ENGINES.md
for word in 'make pack-check' 'make pack ' 'make pack-write' 'make pack-status' 'make pack-continue' 'STOP gate'; do
  says docs/PACKS.md "$word" || todo "docs/PACKS.md does not name: $word"
done
for word in 'make engine-lane' 'make hosted-key' HOSTED_BUDGET_USD HOSTED_TASK_USD 'leaves the machine' \
  '[Nn]ot verified'; do
  says docs/HOSTED_ENGINES.md "$word" || todo "docs/HOSTED_ENGINES.md does not say: $word"
done
shown "B7 ci-local"
shown "B7 postgres suite"

verdict() { # $1 = open rows, $2 = rows that wait
  if [ "$1" -gt 0 ]; then echo "LANE-B: OPEN $1"
  elif [ "$2" -gt 0 ]; then echo "LANE-B: OWNER $2"
  else echo "LANE-B: READY"; fi
}
# what the last line is once HANDOFF.md begins with it
if [ ${#TODO[@]} -gt 0 ]; then due="$(verdict $((n_open + 1)) "$n_owner")"; else due="$(verdict "$n_open" "$n_owner")"; fi
if [ "${1:-}" = --handoff ]; then
  { printf '%s\n' "$due"; sed '1{/^LANE-B: /d;}' "$HANDOFF" 2>/dev/null; } > "$HANDOFF.new" && mv "$HANDOFF.new" "$HANDOFF"
fi
[ "$(head -1 "$HANDOFF" 2>/dev/null)" = "$due" ] || todo "$HANDOFF does not begin with \"$due\""
# last, and not part of the line that is due: a commit and a push of what is here end both
[ -z "$(git status --porcelain)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify "origin/$(git branch --show-current)")" ] \
  || todo "the last commit is not pushed"
close_row

last="$(verdict "$n_open" "$n_owner")"
echo "$last"
case "$last" in *READY) exit 0 ;; *OWNER*) exit 3 ;; *) exit 1 ;; esac
