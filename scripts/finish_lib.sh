#!/usr/bin/env bash
# Shared by scripts/finish_check.sh and scripts/finish_record.sh (finish loop
# F1; docs/loop/FINISH.md): what counts as code when a recorded result is
# asked whether it still holds. Sourced, not run.

# Everything except documentation, evaluation reports and the two data files a
# step or a row of the loop itself produces (DECISIONS D-085).
# shellcheck disable=SC2034 # used by the scripts that source this
CODE=(. ':(exclude)docs' ':(exclude)eval/reports' ':(exclude)eval/last_report.md'
  ':(exclude)eval/packs/team-swarm')
# the product round's (docs/loop/PRODUCT.md section 3): only documents and reports are not
# shellcheck disable=SC2034
PRODUCT_CODE=(. ':(exclude)docs' ':(exclude)eval/reports')

# the result row of a name in a results table: "<result> <commit>", or nothing
#   columns: name, result, commit, seconds, UTC time (tab-separated)
result_of() { # $1 = table, $2 = name
  [ -f "$1" ] || return 0
  NAME="$2" awk -F'\t' '$1 == ENVIRON["NAME"] { r = $2 " " $3 } END { print r }' "$1"
}

# --- what the two checks share (scripts/finish_check.sh, scripts/product_check.sh) ------
# They set LOOP, EVIDENCE, BLOCKED (the blocks' table) and OWNER (the owner's page).
n_open=0 n_owner=0
TODO=() WAITS=() KEYS=() ROW=""

# --- probes -------------------------------------------------------------------
local_curl() { curl --noproxy '*' -sf -m "${T:-10}" "$@" 2>/dev/null; }
tracked() { git ls-files --error-unmatch -- "$@" >/dev/null 2>&1; }
says() { grep -qE -- "$2" "$1" 2>/dev/null; } # $1 = file, $2 = pattern

holds() { # is this block (kind, argument) still true?
  case "$1" in
    host) ! curl -s -o /dev/null -m 20 "https://$2/" ;;
    gpu) ! grep -q GPU <<< "$(nvidia-smi -L 2>/dev/null)" ;;
    disk) [ "$(df -BG --output=avail . | tail -1 | tr -dc 0-9)" -lt "$2" ] ;;
    estimate) awk -v h="$2" -v max="${FINISH_STEP_MAX_HOURS:-8}" 'BEGIN { exit !(h + 0 > max + 0) }' ;;
    attempts) case "$2" in "$LOOP"/*) tracked "$2" ;; *) false ;; esac ;;
    *) false ;;
  esac
}
declare -A HOLDS=() # one probe per kind and argument, however many rows ask
blocked() { # $1 = key; sets REASON to the first block of the key that holds
  local key kind arg reason
  [ -f "$BLOCKED" ] || return 1
  while IFS=$'\t' read -r key kind arg reason || [ -n "$key" ]; do
    [ "$key" = "$1" ] || continue
    if [ -z "${HOLDS["$kind $arg"]:-}" ]; then
      if holds "$kind" "$arg"; then HOLDS["$kind $arg"]=yes; else HOLDS["$kind $arg"]=no; fi
    fi
    if [ "${HOLDS["$kind $arg"]}" = yes ]; then REASON="$reason"; return 0; fi
  done < "$BLOCKED"
  return 1
}

# --- a row ----------------------------------------------------------------------
row() { ROW="$1" TODO=() WAITS=() KEYS=(); }
todo() { TODO+=("$1"); }                 # work left that is done here
gated() { # $1 = what is missing, $2 = the block key that may cover it
  if blocked "$2"; then
    WAITS+=("$1: $REASON") KEYS+=("${2#F5:}")
  else
    todo "$1"
  fi
}
close_row() {
  local key more=""
  for key in ${KEYS[@]+"${KEYS[@]}"}; do
    { grep -qwF -- "$key" "$OWNER" 2>/dev/null \
      && says "$OWNER" "\b$ROW\b"; } \
      || todo "OWNER_STOP.md has no action for $key"
  done
  if [ ${#TODO[@]} -gt 0 ]; then
    n_open=$((n_open + 1))
    [ ${#TODO[@]} -gt 1 ] && more=" (+$((${#TODO[@]} - 1)) more)"
    printf '%-4s open   %s%s\n' "$ROW" "${TODO[0]}" "$more"
  elif [ ${#WAITS[@]} -gt 0 ]; then
    n_owner=$((n_owner + 1))
    [ ${#WAITS[@]} -gt 1 ] && more=" (+$((${#WAITS[@]} - 1)) more)"
    printf '%-4s owner  %s%s\n' "$ROW" "${WAITS[0]}" "$more"
  else
    printf '%-4s ok\n' "$ROW"
  fi
}

# --- recorded results ----------------------------------------------------------
in_history() { [[ "$1" =~ ^[0-9a-f]{40}$ ]] && git merge-base --is-ancestor "$1" HEAD 2>/dev/null; }
judge() { # $1 = table, $2 = name; sets WHY; 0 = PASS (or the result in $3) on this code
  local result commit
  read -r result commit <<< "$(result_of "$1" "$2")"
  if [ -z "$result" ]; then WHY="never run"
  elif [ "$result" != PASS ] && [ "$result" != "${3:-PASS}" ]; then WHY="$result"
  elif ! in_history "$commit"; then WHY="ran on code that is not in this history (${commit:0:7}${commit:40})"
  elif [ "${4:-fresh}" = fresh ] && ! git diff --quiet "$commit" -- "${CODE[@]}"; then
    WHY="stale: the code changed since ${commit:0:7}"
  else return 0; fi
  return 1
}
# a check of F1-F6: PASS on a commit of this history (F10 asks for fresh ones);
# $2 = the block key that may cover it, if any — only a check that never ran, and
# only while a live probe of the row waits on a block too (F3:images has none):
# a check that ran and failed is work here, whatever is blocked
proved() {
  judge "$EVIDENCE" "$1" PASS any && return
  if [ "$WHY" = "never run" ] && { [ "${2:-}" = F3:images ] || { [ -n "${2:-}" ] && [ ${#WAITS[@]} -gt 0 ]; }; }; then
    gated "$1: $WHY" "$2"
  else
    todo "$1: $WHY"
  fi
}
