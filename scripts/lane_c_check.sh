#!/usr/bin/env bash
# `make lane-c-check`: decides every row C0-C7 of docs/loop/lane-c/CHARTER.md from
# artifacts — files, recorded results, git — and never from what STATE.md says about
# a row.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   LANE-C: READY       every row is proven on this code       exit 0
#   LANE-C: OWNER <n>   nothing left to do here, <n> rows wait  exit 3
#   LANE-C: OPEN <n>    <n> rows have work left here            exit 1
# That line is the last on standard output, and has to be the first of HANDOFF.md.
#
# What it reads, all in docs/loop/lane-c/:
#   product-evidence.tsv  one row per check ("C2 …"), written by
#     scripts/finish_record.sh: name, result, commit, …; a result counts only while
#     no code has changed since: nothing outside docs/ and eval/reports/, but for a
#     proof on the running swarm the test modules tests/test_*.py, which it does not use
#   proofs/<name>.log     what such a proof printed; it names the commit it ran on and
#     ends in a line `PROOF: PASS`
#   blocked.tsv           what cannot be done here: key, kind, argument, reason
#     (scripts/finish_lib.sh `holds`). A key is `C<n>:<proof>` and needs a numbered
#     action that names it in HANDOFF.md. A proof that never ran waits for a host, a
#     gpu, disk or time; one that failed, on this code, only on kind `attempts`: the
#     argument is attempts-<proof>.md here, with its `## Attempt 1`, `2` and `3`
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
unset FINISH_STEP_MAX_HOURS # the verdict is not the shell's to change
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
LOOP="docs/loop/lane-c"
EVIDENCE="$LOOP/product-evidence.tsv" # a name finish_record.sh knows: the same idea of code
BLOCKED="$LOOP/blocked.tsv"
OWNER="$LOOP/HANDOFF.md"
CHARTER_SHA=4804c7da2c7a37551b744d520bd40f77e2850b243b3b18254f58e9c82e0a321b # the post as it arrived

LIVE_CODE=("${PRODUCT_CODE[@]}" ':(exclude)tests/test_*.py')

there() { local f; for f in "$@"; do { tracked "$f" && [ -s "$f" ]; } || todo "$f is not committed"; done; }
target() { grep -qE "^$1:.*## " mk/lane-c.mk 2> /dev/null || todo "make $1 does not exist"; }
tells() { # $1 = file, rest = what it has to say
  local f="$1" word
  shift
  there "$f"
  for word in "$@"; do says "$f" "$word" || todo "$f does not say: $word"; done
}
waits() { # $1 = what is missing, $2 = its key, $3 = the kinds of block that may cover it
  local key kind arg reason
  while IFS=$'\t' read -r key kind arg reason || [ -n "$key" ]; do
    [ "$key" = "$2" ] && [[ " $3 " == *" $kind "* ]] && holds "$kind" "$arg" || continue
    if [ "$kind" = attempts ]; then
      [ "$arg" = "$LOOP/attempts-${2#*:}.md" ] && [ "$(grep -cE '^## Attempt [123]\b' "$arg")" = 3 ] || continue
    fi
    says "$OWNER" "^[0-9]+\. .*\b$key\b" || { todo "HANDOFF.md has no numbered action for $key"; return; }
    WAITS+=("$1: $reason")
    return
  done < <(cat "$BLOCKED" 2> /dev/null)
  todo "$1"
}
# $1 = the evidence's name; a test has to have passed, no block covers it
shown() {
  CODE=("${PRODUCT_CODE[@]}")
  judge "$EVIDENCE" "$1" || todo "$1: $WHY"
}
# a proof on the running swarm: $1 = its name in scripts/lane_c_proofs.sh, $2 = the
# evidence's name. Its log is part of it
live() {
  local log="$LOOP/proofs/$1.log" commit result
  # shellcheck disable=SC2034 # read by judge
  CODE=("${LIVE_CODE[@]}")
  if ! judge "$EVIDENCE" "$2"; then
    case "$WHY" in
      "never run") waits "$2: $WHY" "$ROW:$1" "host gpu disk estimate" ;;
      FAIL | SKIP) # a failure of other code says nothing of this one
        result="$WHY"
        if judge "$EVIDENCE" "$2" "$result"; then waits "$2: $result" "$ROW:$1" attempts
        else todo "$2: $result, and $WHY"; fi ;;
      *) todo "$2: $WHY" ;;
    esac
    return
  fi
  tracked "$log" || { todo "$log is not committed"; return; }
  read -r _ commit <<< "$(result_of "$EVIDENCE" "$2")"
  says "$log" "\b$commit\b" || todo "$log is not of the recorded commit"
  [ "$(tail -n 1 "$log")" = "PROOF: PASS" ] || todo "$log does not end in a pass"
}

row C0
there "$LOOP/CHARTER.md" "$LOOP/STATE.md" "$LOOP/JOURNAL.md" "$LOOP/HANDOFF.md" \
  "$LOOP/DECISIONS.md" "$LOOP/LEDGER.md" "$EVIDENCE" mk/lane-c.mk scripts/lane_c_check.sh \
  tests/test_lane_c_check.py
[ "$(sha256sum < "$LOOP/CHARTER.md" 2> /dev/null | cut -c1-64)" = "$CHARTER_SHA" ] \
  || todo "CHARTER.md is not the post, unchanged"
[ "$(tail -n 1 Makefile)" = "-include mk/*.mk" ] || todo "the Makefile does not end in: -include mk/*.mk"
target lane-c-check
! grep -q 'overriding recipe' <<< "$(make -n lane-c-check 2>&1)" || todo "a target of mk/ takes one of the Makefile's away"
# a value this checkout's bring-up made is in no page and no log of the lane
for f in deploy/.secrets/* deploy/.secrets/*/*; do
  case "$f" in *.pub) continue ;; esac
  [ -f "$f" ] && [ -s "$f" ] || continue
  ! git grep -qF -f <(sed '/^-----/d; s/^[A-Z][A-Z_]*=//' "$f" | grep -E '.{8,}') -- docs conventions 2> /dev/null || todo "a committed page holds a value of $f"
done
shown "C0 tests"
close_row

row C1
target repos
target remove-repo
there agent/repos.py scripts/repos_lib.sh scripts/lane_c_proofs.sh
shown "C1 tests"
live two-repositories "C1 two repositories, a task each at once, both merged, each on its own image"
live one-repository "C1 one repository behaves as in 4.4"
close_row

row C2
# 4.4 has a `make sync` too, for the Python environment: one target, both meanings (LC-5)
grep -qE '^sync:.*## .*REPO=' Makefile || todo "make sync does not know REPO="
there scripts/sync.sh
shown "C2 tests"
live private-address "C2 a private address is read with the developer's own login"
live sync "C2 the source's new commits arrive, a conflict stops with an issue"
close_row

row C3
target publish
shown "C3 tests"
live publish "C3 the merged work reaches the second git server"
close_row

row C4
there ingest/github_issues.py
shown "C4 tests"
grep -q '^- the run against the real GitHub' \
  <<< "$(awk '/^\*\*Not verified:\*\*/ { on = 1; next } on && !/^(- |  )/ { exit } on' "$OWNER" 2> /dev/null)" \
  || todo "HANDOFF.md does not list the real GitHub run under Not verified"
close_row

row C5
target selftest
target report
shown "C5 tests"
live selftest "C5 the self-test passes beside a started swarm"
live report "C5 the report is written beside a started swarm"
close_row

row C6
target conformance
tells docs/EXTENDING.md '^## .*[Ee]ngine' '^## .*[Mm]odel$' '^## .*[Mm]odel route' '^## .*[Cc]loud provider' \
  '^## .*[Tt]oolchain tool' '^## .*[Ss]ervice' '^## .*[Ss]ource of tasks' '^## .*[Pp]lace results go' \
  '^## .*[Cc]heck stage' 'conventions/evaluation\.md' 'make conformance'
tells conventions/extensions.d/lane-c.toml '^\[\[extension\]\]$' '^kind = "' '^name = "' '^entry = "' '^check = '
shown "C6 tests"
shown "C6 conformance of this lane's pieces"
close_row

row C7
tells docs/REPOSITORIES.md 'make add-repo' 'make repos' 'make remove-repo' 'make sync' 'REPO='
tells docs/GITHUB.md 'make sync' 'make publish' 'swarm-ready' 'secret/data/swarm/github'
shown "C7 ci-local"
shown "C7 postgres suite"
says "$LOOP/STATE.md" '^\*\*Lane C is closed\*\*' || todo "STATE.md: the lane is not closed"
[ -z "$(git status --porcelain --untracked-files=normal)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify "origin/$(git branch --show-current)")" ] || todo "the last commit is not pushed"
# the first line of the handoff is the last one below, as the other rows leave it
verdict() { # $1 = open rows, $2 = rows that wait
  if [ "$1" -gt 0 ]; then echo "LANE-C: OPEN $1"
  elif [ "$2" -gt 0 ]; then echo "LANE-C: OWNER $2"
  else echo "LANE-C: READY"; fi
}
wanted="$(verdict $((n_open + (${#TODO[@]} > 0))) "$n_owner")"
[ "$(head -n 1 "$OWNER" 2> /dev/null)" = "$wanted" ] || todo "HANDOFF.md has to begin with: $wanted"
close_row

verdict "$n_open" "$n_owner"
if [ "$n_open" -gt 0 ]; then exit 1; elif [ "$n_owner" -gt 0 ]; then exit 3; fi
