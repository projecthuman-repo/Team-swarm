#!/usr/bin/env bash
# `make release-check` (PHC-fit round, A0): runs the check of every lane, and those of the
# rounds before, and says of each what its last line was. The last line of all is
#   RELEASE-CHECK: READY      each allows the release, by its last line and   exit 0
#                             its exit code: READY or COMPLETE with 0, OWNER <n> with 3
#   RELEASE-CHECK: OPEN <n>   <n> of them do not                              exit 1
# A lane's check that is not there counts as open: a release without it is not whole.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
n_open=0
ask() { # $1 = script, $2 = the word its last line begins with
  local last="no such check" code=1
  if [ -x "$1" ]; then
    last="$("$1" 2>/dev/null)"
    code=$?
    last="$(tail -1 <<< "$last")"
  fi
  if { [ "$code" = 0 ] && grep -qxE -- "$2: (READY|COMPLETE)" <<< "$last"; } \
    || { [ "$code" = 3 ] && grep -qxE -- "$2: OWNER [0-9]+" <<< "$last"; }; then
    printf 'ok     %s\n' "$last"
  else
    n_open=$((n_open + 1))
    printf 'open   %s  (%s)\n' "${last:-no last line}" "$1"
  fi
}
for lane in a b c d g; do ask "scripts/lane_${lane}_check.sh" "LANE-${lane^^}"; done
ask scripts/product_check.sh PRODUCT-CHECK
ask scripts/finish_check.sh FINISH-CHECK
if [ "$n_open" -gt 0 ]; then echo "RELEASE-CHECK: OPEN $n_open"; exit 1; fi
echo "RELEASE-CHECK: READY"
