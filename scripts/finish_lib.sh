#!/usr/bin/env bash
# Shared by scripts/finish_check.sh and scripts/finish_record.sh (finish loop
# F1; docs/loop/FINISH.md): what counts as code when a recorded result is
# asked whether it still holds. Sourced, not run.

# Everything except documentation, evaluation reports and the two data files a
# step or a row of the loop itself produces (DECISIONS D-085).
# shellcheck disable=SC2034 # used by the scripts that source this
CODE=(. ':(exclude)docs' ':(exclude)eval/reports' ':(exclude)eval/last_report.md'
  ':(exclude)eval/packs/team-swarm')

# the result row of a name in a results table: "<result> <commit>", or nothing
#   columns: name, result, commit, seconds, UTC time (tab-separated)
result_of() { # $1 = table, $2 = name
  [ -f "$1" ] || return 0
  NAME="$2" awk -F'\t' '$1 == ENVIRON["NAME"] { r = $2 " " $3 } END { print r }' "$1"
}
