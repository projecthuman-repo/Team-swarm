#!/usr/bin/env bash
# `make product-check` (product round P0): decides every row P0-P8 of
# docs/loop/PRODUCT.md from artifacts — files, recorded results, git, live
# probes — and never from what docs/loop/STATE.md says about a row.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   PRODUCT-CHECK: READY       every row is proven on this code       exit 0
#   PRODUCT-CHECK: OWNER <n>   nothing left to do here, <n> rows wait  exit 3
#   PRODUCT-CHECK: OPEN <n>    <n> rows have work left here            exit 1
# That line is the last on standard output; make reports a non-zero exit on
# standard error.
#
# What it reads:
#   docs/loop/product-evidence.tsv   one row per check ("P2 …"), written by
#     scripts/finish_record.sh: name, result, commit, …; a result counts only
#     while nothing outside docs/ and eval/reports/ has changed since
#   docs/loop/product-blocked.tsv    what cannot be done here; columns, kinds and
#     rules as in docs/loop/blocked.tsv (scripts/finish_check.sh). Keys:
#     P2:runner (no design of the local check holds), P6:smoke, P7:walkthrough
# P6 asks scripts/finish_check.sh, which must still end as P0 found it: only the
# rows F5, F8 and F9 wait, for the owner.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
# shellcheck disable=SC2034 # read by judge
CODE=("${PRODUCT_CODE[@]}")
LOOP="docs/loop"
EVIDENCE="$LOOP/product-evidence.tsv"
BLOCKED="$LOOP/product-blocked.tsv"
OWNER="$LOOP/OWNER_STOP.md"
VERSION="4.5.0"
COMMANDS=(doctor start add-repo task status results stop)
SMOKE="eval/reports/smoke"
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"

# asked now, read in P6: it takes as long as all the rest
asked="$(mktemp)"
trap 'rm -f "$asked"' EXIT
./scripts/finish_check.sh > "$asked" 2>/dev/null &

# $1 = the evidence's name, $2 = the block key that may cover it, if any. A result
# that is stale is work here whatever is blocked, and a check that ran and failed
# is covered only by a block that tells the attempts made.
shown() {
  judge "$EVIDENCE" "$1" && return
  case "${2:-} $WHY" in
    " "*) todo "$1: $WHY" ;;
    *" never run") gated "$1: $WHY" "$2" ;;
    *" FAIL" | *" SKIP")
      if grep -q "^$2$(printf '\t')attempts$(printf '\t')" "$BLOCKED" 2>/dev/null; then gated "$1: $WHY" "$2"
      else todo "$1: $WHY"; fi ;;
    *) todo "$1: $WHY" ;;
  esac
}
there() { local f; for f in "$@"; do tracked "$f" || todo "$f is not committed"; done; }
target() { grep -qE "^$1:" Makefile; }

row P0
there "$LOOP/PRODUCT.md" "$EVIDENCE" tests/test_p0_product_check.py
for s in "### 1. What" "### 7. Rows" "\*\*P8 · Close"; do
  says "$LOOP/PRODUCT.md" "^$s" || todo "PRODUCT.md does not hold the charter: $s"
done
{ [ -x scripts/product_check.sh ] && tracked scripts/product_check.sh && target product-check; } \
  || todo "make product-check is not committed"
says "$LOOP/STATE.md" '^## Product round \(P0–P8\)' || todo "STATE.md has no table for the product round"
says "$LOOP/JOURNAL.md" '\bP0\b.*FINISH-CHECK: OWNER 3' || todo "the journal does not hold the finish check's last line"
shown "P0 tests"
close_row

row P1
for c in help "${COMMANDS[@]}"; do target "$c" || todo "make $c does not exist"; done
if target help; then
  # the first seven commands `make help` names, in the order a user needs them
  first="$(make --no-print-directory help 2>/dev/null | grep -oE '^ *make [a-z-]+' | awk '{ print $2 }' | head -7 | tr '\n' ' ')"
  [ "$first" = "${COMMANDS[*]} " ] || todo "make help does not show the seven commands first"
fi
shown "P1 tests"
shown "P1 doctor and start with only the named tools"
close_row

row P2
{ [ -n "$RUNTIME" ] && [ -n "$("$RUNTIME" ps -q --filter label=com.docker.compose.service=actions-runner 2>/dev/null)" ]; } \
  || gated "the runner is not running: make start" P2:runner
says conventions/licensing.md '[Ff]orgejo.*[Rr]unner' || todo "conventions/licensing.md has no row for the runner"
shown "P2 tests"
shown "P2 a green pull request is merged by Forgejo" P2:runner
shown "P2 a failing test stays open and status names the stage" P2:runner
shown "P2 a weakened workflow or profile is not merged" P2:runner
shown "P2 the bot's push to main is refused" # no runner needed
shown "P2 no public address answers from inside a job" P2:runner
shown "P2 a job reads no token and leaves nothing to the next" P2:runner
close_row

row P3
shown "P3 tests"
shown "P3 the recorded no-op repair changes something"
shown "P3 a whole task without a cloud call"
close_row

row P4
there deploy/images.lock deploy/models.lock
shown "P4 tests"
shown "P4 start from empty pulls the recorded digests"
close_row

row P5
there docs/USER_GUIDE.md docs/TROUBLESHOOTING.md CHANGELOG.md "docs/RELEASE_NOTES-$VERSION.md"
says pyproject.toml "^version = \"$VERSION\"" || todo "the version is not $VERSION"
says CHANGELOG.md "^## .*$VERSION" || todo "CHANGELOG.md has no entry for $VERSION"
says "docs/RELEASE_NOTES-$VERSION.md" '[Nn]ot proven' || todo "the release notes do not say what is not proven"
for c in "${COMMANDS[@]}"; do
  says README.md "make $c\b" || todo "README.md does not name make $c"
  says docs/USER_GUIDE.md "make $c\b" || todo "docs/USER_GUIDE.md does not name make $c"
done
shown "P5 tests"
close_row

row P6
wait
finish="$(cat "$asked")"
last="$(tail -1 <<< "$finish")"
waits="$(awk '$2 == "owner" { printf "%s ", $1 }' <<< "$finish")"
{ [ "$last" = "FINISH-CHECK: OWNER 3" ] && [ "$waits" = "F5 F8 F9 " ]; } \
  || todo "make finish-check: ${last:-no answer}, $(awk '$2 == "open" { printf "%s ", $1 }' <<< "$finish")open"
for name in "F10 ci-local" "F10 postgres suite"; do
  # its own table, but read with this round's idea of code
  judge "$LOOP/finish-evidence.tsv" "$name" || todo "$name: $WHY"
done
there "$SMOKE/2026-12-22/baseline.json"
shown "P6 the ten-task baseline again" P6:smoke
if judge "$EVIDENCE" "P6 the ten-task baseline again"; then
  # <day>/baseline.json, all ten tasks, on the recorded commit
  again="$(git ls-files "$SMOKE/*/baseline.json" | grep -vF "/2026-12-22/" | tail -1)"
  read -r _ ran <<< "$(result_of "$EVIDENCE" "P6 the ten-task baseline again")"
  both="$SMOKE/side-by-side.md"
  there "$both"
  if [ -z "$again" ]; then todo "the second baseline is not committed"
  else
    [ "$(grep -c '"latency_s"' "$again")" = 10 ] || todo "$again does not hold ten tasks"
    for day in 2026-12-22 "$(basename "$(dirname "$again")")" "${ran:0:7}"; do
      says "$both" "$day" || todo "$both does not name $day"
    done
  fi
fi
close_row

row P7
there scripts/walkthrough.sh
shown "P7 walkthrough" P7:walkthrough
if judge "$EVIDENCE" "P7 walkthrough"; then
  there "$LOOP/walkthrough.log"
  read -r _ ran <<< "$(result_of "$EVIDENCE" "P7 walkthrough")"
  says "$LOOP/walkthrough.log" "\b${ran:-none}\b" || todo "walkthrough.log is not of the recorded commit"
  [ "$(tail -1 "$LOOP/walkthrough.log" 2>/dev/null)" = "WALKTHROUGH: PASS" ] || todo "walkthrough.log does not end in a pass"
fi
if [ -f "$LOOP/walkthrough.log" ]; then
  # the values this checkout's bring-up made; the walkthrough looks for its own
  while IFS= read -r f; do # in its folders, too (model-ssh, openbao)
    [ -s "$f" ] || continue
    ! grep -qF -f <(sed '/^-----/d; s/^[A-Z][A-Z_]*=//' "$f" | grep -E '.{8,}') "$LOOP/walkthrough.log" || todo "walkthrough.log holds a value of $f"
  done < <(find deploy/.secrets -type f ! -name '*.pub' 2> /dev/null)
fi
close_row

row P8
for word in '#3' '#4' 'Create a merge commit' 'Draft a new release' "v$VERSION" "RELEASE_NOTES-$VERSION\.md"; do
  says "$OWNER" "$word" || todo "OWNER_STOP.md does not say: $word"
done
# the taps come first, in their order
last=0
for word in '#3' '#4' 'Draft a new release' 'make baseline PACK=team-swarm'; do
  at="$(grep -nE -m1 -- "$word" "$OWNER" 2>/dev/null | cut -d: -f1)"
  [ "${at:-0}" -gt "$last" ] || { todo "OWNER_STOP.md does not begin with the three taps in order ($word)"; break; }
  last="$at"
done
says "$LOOP/STATE.md" '^\*\*The product round is closed\*\*' || todo "STATE.md: the round is not closed"
says "$LOOP/JOURNAL.md" '\bP8\b.*#4' || todo "the journal does not record pull request #4's description"
[ -z "$(git status --porcelain)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify "origin/$(git branch --show-current)")" ] || todo "the last commit is not pushed"
close_row

if [ "$n_open" -gt 0 ]; then
  echo "PRODUCT-CHECK: OPEN $n_open"
  exit 1
elif [ "$n_owner" -gt 0 ]; then
  echo "PRODUCT-CHECK: OWNER $n_owner"
  exit 3
fi
echo "PRODUCT-CHECK: READY"
