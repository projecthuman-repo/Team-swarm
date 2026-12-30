#!/usr/bin/env bash
# Run one check of the finish loop and record its result (F1).
#   finish_record.sh <table.tsv> <name> -- <command...>
# The row holds the name, PASS / FAIL / SKIP (exit 77, as scripts/vi_step.sh),
# the commit it ran on, the seconds it took and the UTC time; it replaces the
# name's earlier row. A run on uncommitted code, or one during which the code
# was committed or changed, is recorded as `<commit>-dirty`, which
# scripts/finish_check.sh never accepts. Exits with the command's exit code.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
if [ $# -lt 4 ] || [ "$3" != "--" ]; then
  echo "usage: finish_record.sh <table.tsv> <name> -- <command...>" >&2
  exit 2
fi
table="$1" name="$2"
case "$table" in # the product round calls more things code (scripts/product_check.sh), and
  # so does lane D of the PHC-fit round (scripts/lane_d_check.sh)
  */product-evidence.tsv | */lane-d/evidence.tsv) CODE=("${PRODUCT_CODE[@]}") ;;
esac
shift 3
said="" # lane D's table says what was run, too
case "$table" in */lane-d/evidence.tsv) said=$'\t'"$(tr '\t\n' '  ' <<< "$*" | sed 's/ *$//')" ;; esac

dirty() { [ -n "$(git status --porcelain -- "${CODE[@]}")" ]; }
commit="$(git rev-parse HEAD)" || exit 2
mark=""
dirty && mark="-dirty"
start="$(date +%s)"
"$@"
rc=$?
seconds=$(($(date +%s) - start))
# the code moved while it ran: the result belongs to no commit
git diff --quiet "$commit" HEAD -- "${CODE[@]}" || mark="-dirty"
dirty && mark="-dirty"
case $rc in 0) result=PASS ;; 77) result=SKIP ;; *) result=FAIL ;; esac

[ -f "$table" ] || printf '# name\tresult\tcommit\tseconds\tutc\n' > "$table"
tmp="$(mktemp)"
NAME="$name" awk -F'\t' '$1 != ENVIRON["NAME"]' "$table" > "$tmp"
printf '%s\t%s\t%s%s\t%s\t%s%s\n' "$name" "$result" "$commit" "$mark" "$seconds" \
  "$(date -u +%FT%TZ)" "$said" >> "$tmp"
cat "$tmp" > "$table"
rm -f "$tmp"
echo "<== [$name] $result (${seconds}s, ${commit:0:7}$mark)"
exit "$rc"
