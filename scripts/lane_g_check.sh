#!/usr/bin/env bash
# `make lane-g-check`: decides every row G0-G10 of docs/loop/lane-g/CHARTER.md from
# artifacts — files, docs/loop/lane-g/evidence.tsv, git — never from what STATE.md says.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   LANE-G: READY       every row is proven                      exit 0
#   LANE-G: OWNER <n>   <n> rows have a proof only the owner or another machine
#                       can make; nothing is left to do here     exit 3
#   LANE-G: OPEN <n>    <n> rows have work left here             exit 1
# That line is the first of docs/loop/lane-g/HANDOFF.md, and spelled LANE-M the first
# of docs/loop/lane-m/HANDOFF.md, which lane A reads.
#
# evidence.tsv, tab-separated, one line per proof:
#   row, what was proven, PASS | FAIL | NOT PROVEN, commit, seconds, cost, UTC time,
#   where the evidence is — for NOT PROVEN: "<file>; needs: <what it needs>"
# A cost is "0", "<n.nn> USD" or "<n> login run(s)". The evidence is a committed log that
# names the commit and holds the passing line of its tool; where the tool has none, its last
# line is "PROOF: PASS". A proof belongs to the commit it names: part one's to 4.4, part
# two's to code that holds the commit docs/loop/phc-fit/READY names.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
LOOP="docs/loop/lane-g"
EVIDENCE="$LOOP/evidence.tsv"
CHARTER_SHA=392134ecd44440252c0cdfac0b9b097c61d13b5076b3d450e0acc479a476aa5c # the post as it arrived

committed() { [ -f "$1" ] && [ -s "$1" ] && tracked "$1" && git diff --quiet HEAD -- "$1"; }
there() { local f; for f in "$@"; do committed "$f" || todo "$f is not committed"; done; }
released="$(grep -oE '\b[0-9a-f]{40}\b' docs/loop/phc-fit/READY 2> /dev/null | head -n 1)" # 4.5.0's commit
# $1 = what, as the evidence names it; $2 = the passing line its log has to hold, if the
# last one is not "PROOF: PASS"
need() {
  local lines count result commit seconds cost utc where file
  lines="$(ROW="$ROW" WHAT="$1" awk -F'\t' '$1 == ENVIRON["ROW"] && $2 == ENVIRON["WHAT"]' "$EVIDENCE" 2> /dev/null)"
  count="$(grep -c . <<< "$lines")"
  [ "$count" -gt 0 ] || { todo "$1: never run"; return; }
  [ "$count" -eq 1 ] || { todo "$1: $count lines in $EVIDENCE"; return; }
  # an empty field must not shift the next one: read folds tabs, not this character
  IFS=$'\x1f' read -r _ _ result commit seconds cost utc where <<< "${lines//$'\t'/$'\x1f'}"
  in_history "$commit" || { todo "$1: ran on a commit that is not in this history ($commit)"; return; }
  case "$ROW" in G[4-9])
    { in_history "$released" && git merge-base --is-ancestor "$released" "$commit"; } \
      || { todo "$1: did not run on 4.5.0"; return; } ;;
  esac
  [[ "$seconds" =~ ^[0-9]+$ ]] || { todo "$1: no seconds"; return; }
  [[ "$cost" =~ ^(0|[0-9]+\.[0-9]+\ USD|[0-9]+\ login\ runs?)$ ]] || { todo "$1: no cost"; return; }
  [[ "$utc" =~ ^20[0-9-]+T[0-9:]+Z$ ]] || { todo "$1: no time"; return; }
  file="${where%%;*}"
  case "$file" in *.log) ;; *) todo "$1: its evidence is no log: $file"; return ;; esac
  committed "$file" || { todo "$1: its evidence is not committed: $file"; return; }
  says "$file" "\b${commit:0:7}" || { todo "$1: $file does not name its commit"; return; }
  ! says "$file" "\b${commit:0:7}[0-9a-f]*-dirty" || { todo "$1: ran on uncommitted code"; return; }
  case "$result" in
    PASS)
      if [ -n "${2:-}" ]; then grep -qxE -- "$2" "$file" || todo "$1: $file does not say: $2"
      else [ "$(tail -n 1 "$file")" = "PROOF: PASS" ] || todo "$1: $file does not end in PROOF: PASS"; fi ;;
    "NOT PROVEN")
      [[ "$where" =~ \;\ needs:\ +[[:alnum:]] ]] || { todo "$1: not proven, and not what it needs"; return; }
      WAITS+=("$1: not proven; needs ${where#*; needs: }") ;;
    *) todo "$1: ${result:-no result}" ;;
  esac
}
sum() { awk -F'\t' -v unit="$1" '$6 ~ unit { s += $6 } END { printf "%.2f", s }' "$EVIDENCE" 2> /dev/null; }
over() { awk -v s="${1:-0}" -v max="$2" 'BEGIN { exit !(s > max) }'; }
table() { # the table rows under a heading of the handoff
  awk -v h="## $1" 'index($0, "## ") == 1 { on = ($0 == h); next } on && /^\|/ && !/^\|[ -]*-/ { n++; if (n > 1) print }' "$LOOP/HANDOFF.md" 2> /dev/null
}

row G0
there "$LOOP/CHARTER.md" "$LOOP/STATE.md" "$LOOP/JOURNAL.md" "$LOOP/HANDOFF.md" "$EVIDENCE" \
  mk/lane-g.mk scripts/lane_g_check.sh docs/loop/lane-m/HANDOFF.md
[ "$(sha256sum < "$LOOP/CHARTER.md" 2> /dev/null | cut -c1-64)" = "$CHARTER_SHA" ] || todo "CHARTER.md is not the post, unchanged"
[ "$(tail -n 1 Makefile)" = "-include mk/*.mk" ] || todo "the Makefile does not end in: -include mk/*.mk"
says "$LOOP/STATE.md" '^- start: 20[0-9-]+T[0-9:]+Z, [0-9]+ processors' || todo "STATE.md has no start time and processor count"
need "doctor says this machine's disk is too small" 'missing  disk: [0-9]+ GB free, about 38 needed'
# no key and none of this checkout's generated secrets in a committed page
! git grep -qE 'sk-ant-[A-Za-z0-9]' -- docs conventions eval || todo "a committed page holds something like a Claude key"
for f in deploy/.secrets/* deploy/.secrets/*/*; do
  case "$f" in *.pub) continue ;; esac
  [ -f "$f" ] && [ -s "$f" ] || continue
  ! git grep -qFf <(sed '/^-----/d; s/^[A-Z][A-Z_]*=//' "$f" | grep -E '.{8,}') -- docs conventions || todo "a committed page holds a value of $f"
done
! over "$(sum ' USD$')" 40 || todo "$(sum ' USD$') USD spent, 40 allowed"
! over "$(sum ' login runs?$')" 10 || todo "$(sum ' login runs?$') login runs, 10 allowed"
hours="$(grep -oE 'core hours [0-9.]+' "$LOOP/JOURNAL.md" 2> /dev/null | tail -n 1)"
[ -n "$hours" ] || todo "JOURNAL.md has no running total of core hours"
! over "${hours##* }" 64 || todo "$hours, 16 and 48 allowed"
close_row

row G1
need "the user's path from a git archive, a task merged" 'WALKTHROUGH: PASS'
need "make ci-local on a second machine" 'ci-local: all gates passed'
says "$LOOP/JOURNAL.md" '^## Findings of part one' || todo "JOURNAL.md does not list the findings"
close_row

row G2
need "the real escalation run" '<== .*real escalation run.*\] PASS( .*)?'
close_row

row G3
there "$LOOP/HANDOFF.md" docs/loop/lane-m/HANDOFF.md
says "$LOOP/HANDOFF.md" '^part (one|two) of two$' || todo "HANDOFF.md does not say which part"
for lane in g m; do
  grep -qE "^LANE-${lane^^}: (READY|OWNER [0-9]+|OPEN [0-9]+)\$" <<< "$(head -n 1 "docs/loop/lane-$lane/HANDOFF.md" 2> /dev/null)" \
    || todo "docs/loop/lane-$lane/HANDOFF.md does not begin with a verdict"
done
git diff --quiet HEAD origin/feature/codespace -- docs/loop/lane-g docs/loop/lane-m 2> /dev/null || todo "the handoff is not pushed"
close_row

row G4
in_history "$released" || todo "4.5.0, the commit docs/loop/phc-fit/READY names, is not merged"
need "release 4.5.0 starts here"
need "make release-check"
need "the key stored with make hosted-key"
close_row

row G5
need "a pack of three by the Claude engine in key mode, merged in order"
need "the per-task limit refuses a run"
need "the per-task limit stops a run"
need "status shows what was spent"
need "the same pack in login mode"
need "the Codex engine"
close_row

row G6
need "a pack written by a hosted engine passes pack-check and runs"
need "the owner's packs through pack-check"
close_row

row G7
need "the gateway's Anthropic route answers"
need "a local change read by a reviewer on that route before the push"
close_row

row G8
need "two repositories of different stacks at once, a task merged on each"
need "a model-written task for each stack shape"
need "GitHub: add-repo, sync and one task merged"
need "GitHub: publish as a pull request"
need "GitHub: a swarm-ready issue read and answered"
close_row

row G9
need "make selftest"
need "make report"
close_row

verdict() { # $1 = open rows, $2 = rows that wait
  if [ "$1" -gt 0 ]; then echo "OPEN $1"; elif [ "$2" -gt 0 ]; then echo "OWNER $2"; else echo READY; fi
}
row G10
says "$LOOP/HANDOFF.md" '^part two of two$' || todo "part two is not handed over"
[ -n "$(table Proven)" ] || todo "HANDOFF.md has no table under: ## Proven"
for item in "stronger model" "a Mac's GPU" "container-nvidia" "command template" "codespace adapter" "macOS" "Windows" "84-task"; do
  grep -qF -- "$item" <<< "$(table "Not proven")" || todo "HANDOFF.md, ## Not proven, has no row for: $item"
done
need "the pull request for 4.5.0 is open"
wanted="$(verdict $((n_open + (${#TODO[@]} > 0))) $((n_owner + (${#TODO[@]} == 0 && ${#WAITS[@]} > 0))))"
for lane in g m; do
  [ "$(head -n 1 "docs/loop/lane-$lane/HANDOFF.md" 2> /dev/null)" = "LANE-${lane^^}: $wanted" ] \
    || { echo "docs/loop/lane-$lane/HANDOFF.md has to begin with: LANE-${lane^^}: $wanted"; todo "docs/loop/lane-$lane/HANDOFF.md begins with another verdict"; }
done
[ -z "$(git status --porcelain --untracked-files=normal)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify origin/feature/codespace)" ] || todo "the last commit is not pushed"
close_row

echo "LANE-G: $(verdict "$n_open" "$n_owner")"
if [ "$n_open" -gt 0 ]; then exit 1; elif [ "$n_owner" -gt 0 ]; then exit 3; fi
