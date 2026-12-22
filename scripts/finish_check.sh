#!/usr/bin/env bash
# `make finish-check` (finish loop F1): decides every row F0-F10 of
# docs/loop/FINISH.md from artifacts — files, recorded results, git, live
# probes — and never from what docs/loop/STATE.md says about a row.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   FINISH-CHECK: COMPLETE     every row is ok                         exit 0
#   FINISH-CHECK: OWNER <n>    nothing left to do here, <n> rows wait  exit 3
#   FINISH-CHECK: OPEN <n>     <n> rows have work left here            exit 1
# That line is the last on standard output; make reports a non-zero exit on
# standard error.
#
# What it reads:
#   docs/loop/verify-integration.tsv   one row per step of make verify-integration
#   docs/loop/finish-evidence.tsv      one row per other check ("F4 …")
#     both written by scripts/finish_record.sh: name, result, commit, …
#   docs/loop/blocked.tsv              what this machine cannot do:
#     key <tab> kind <tab> argument <tab> reason
#     key   what waits: F2:syft, F2:percli, F3:images, F3:model, F4:forgejo,
#           F6:image, F8, F9, or one step of F5 (F5:<the step's whole name>)
#     kind  is probed again on every run; a block that no longer holds is void:
#       host <name>      this machine cannot reach https://<name>
#       gpu -            it has no NVIDIA GPU
#       disk <GB>        less than <GB> GB are free
#       estimate <hours> above FINISH_STEP_MAX_HOURS (8)
#       attempts <file>  three different fixes failed; the file under
#                        docs/loop/ tells them
# A block covers only the item its key names, never the row's other work, and
# counts only with its action in OWNER_STOP.md, which names the key (a step by
# its name, beside F5).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
LOOP="docs/loop"
VI="$LOOP/verify-integration.tsv"
EVIDENCE="$LOOP/finish-evidence.tsv"
PACK="eval/packs/team-swarm"
MODEL="maxwell1500/ornith-9b:Q4_K_M"
OLLAMA="${OLLAMA_API_BASE:-http://localhost:11434}"
FORGEJO="${FORGEJO_URL:-http://localhost:3000}"
BAO="${OPENBAO_ADDR:-http://localhost:8200}"
RUNTIME="$(command -v podman || command -v docker || true)"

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
  [ -f "$LOOP/blocked.tsv" ] || return 1
  while IFS=$'\t' read -r key kind arg reason || [ -n "$key" ]; do
    [ "$key" = "$1" ] || continue
    if [ -z "${HOLDS["$kind $arg"]:-}" ]; then
      if holds "$kind" "$arg"; then HOLDS["$kind $arg"]=yes; else HOLDS["$kind $arg"]=no; fi
    fi
    if [ "${HOLDS["$kind $arg"]}" = yes ]; then REASON="$reason"; return 0; fi
  done < "$LOOP/blocked.tsv"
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
    { grep -qwF -- "$key" "$LOOP/OWNER_STOP.md" 2>/dev/null \
      && says "$LOOP/OWNER_STOP.md" "\b$ROW\b"; } \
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

# --- the rows ---------------------------------------------------------------------
row F0
tracked "$LOOP/HOST.md" || todo "docs/loop/HOST.md is not committed"
for fact in processors memory "free disk"; do
  says "$LOOP/HOST.md" "^- $fact: .+" || todo "HOST.md does not record: $fact"
done
for fact in "docker daemon" "container run" "internal network" "push"; do
  says "$LOOP/HOST.md" "^- $fact: ok\b" || todo "HOST.md does not record as ok: $fact"
done
says "$LOOP/HOST.md" "^## Hosts" || todo "HOST.md lists no outside hosts"
close_row

row F1
for f in scripts/finish_check.sh scripts/finish_job.sh scripts/finish_up.sh scripts/finish_record.sh; do
  { [ -x "$f" ] && tracked "$f"; } || todo "$f is not committed and executable"
done
for f in FINISH.md STATE.md JOURNAL.md HANDOFF.md HOST.md; do
  tracked "$LOOP/$f" || todo "docs/loop/$f is not committed"
done
says "$LOOP/STATE.md" "^## Finish round \(F0–F10\)" || todo "STATE.md has no table for the finish round"
for d in "$LOOP/logs" deploy/.secrets; do
  git check-ignore -q "$d/x" || todo "$d/ is not git-ignored"
done
proved "F1 tests"
close_row

row F2
syft version >/dev/null 2>&1 || gated "syft does not run" F2:syft
grep -qE '\b0\.55\.1\b' <<< "$(percli version 2>/dev/null)" || gated "percli 0.55.1 does not run" F2:percli
UV_PYTHON="${UV_PYTHON:-3.12}" uv sync -q --frozen --check --group agent --group dev \
  --extra orchestration >/dev/null 2>&1 || todo "the locked environment is not in place (uv sync)"
proved "F2 ci-local"
close_row

row F3
{ [ -n "$RUNTIME" ] && "$RUNTIME" info >/dev/null 2>&1; } \
  || todo "the container runtime does not answer: make finish-up"
says Makefile '\bMODEL_SERVER\b' || todo "MODEL_SERVER does not exist"
tags="$(local_curl "$OLLAMA/api/tags" | jq -r '.models[].name' 2>/dev/null)"
if ! grep -qxF "$MODEL" <<< "$tags"; then
  gated "the model server does not list $MODEL" F3:model
elif ! T="${FINISH_GENERATE_TIMEOUT_S:-540}" local_curl "$OLLAMA/api/generate" \
  -d "{\"model\":\"$MODEL\",\"prompt\":\"hi\",\"stream\":false,\"options\":{\"num_predict\":1}}" \
  | jq -e '.done == true and .eval_count >= 1' >/dev/null 2>&1; then
  gated "the model did not answer a one-token generation" F3:model
fi
grep -qE '^all-minilm(:|$)' <<< "$tags" || gated "the model server does not list all-minilm" F3:model
proved "F3 images build" F3:images
proved "F3 compose unchanged"
proved "F3 embed" F3:model
proved "F3 generation" F3:model
proved "F3 agent network" F3:model
proved "F3 finish-up from empty" F3:model
for fact in "prompt tokens per second" "output tokens per second"; do
  says "$LOOP/HOST.md" "^- $fact: [0-9]" || gated "HOST.md does not record: $fact" F3:model
done
close_row

row F4
{ [ -x scripts/forgejo_provision.sh ] && says Makefile '^forgejo-provision:'; } \
  || todo "scripts/forgejo_provision.sh / make forgejo-provision do not exist"
# the two probes of OWNER_STOP step 1; the token travels on standard input
bot_header() {
  printf 'X-Vault-Token: %s\n' "${OPENBAO_TOKEN:-dev-root}" \
    | local_curl -H @- "$BAO/v1/secret/data/swarm/forgejo" \
    | jq -er '"Authorization: token " + .data.data.token' 2>/dev/null
}
bot_header | local_curl -H @- -o /dev/null "$FORGEJO/api/v1/user" \
  || gated "Forgejo does not accept the bot token in OpenBao" F4:forgejo
bot_header | local_curl -H @- "$FORGEJO/api/v1/repos/swarm/sandbox-repo" \
  | jq -e '.permissions.push == true' >/dev/null 2>&1 \
  || gated "the bot may not push to swarm/sandbox-repo" F4:forgejo
proved "F4 second run changes nothing" F4:forgejo
proved "F4 push to main refused, to feature/x accepted" F4:forgejo
close_row

row F5
mapfile -t steps < <(sed -n 's/^\t@\$(VI) "\([^"]*\)".*/\1/p' Makefile)
[ ${#steps[@]} -gt 0 ] || todo "the Makefile has no verify-integration step"
for step in ${steps[@]+"${steps[@]}"}; do
  # the real escalation run (hosted fallback, off by INV-027) is the one SKIP allowed
  case "$step" in "R11/R15 v4.2 real escalation run"*) other=SKIP ;; *) other=PASS ;; esac
  judge "$VI" "$step" "$other" || gated "${step:0:60}: $WHY" "F5:$step"
done
# what the target produces waits, if at all, with the step that produces it and
# only while that step has no accepted result: then committing it is work here
made_by() {
  local step
  step="$(grep -F -m1 -- "$1" <<< "$(printf '%s\n' ${steps[@]+"${steps[@]}"})")"
  judge "$VI" "$step" || printf 'F5:%s' "$step"
}
says docs/footprint-baseline.md '^\| `[^`]*swarm-agent:dev` \| [0-9]+ \|' \
  || gated "docs/footprint-baseline.md has no image sizes" "$(made_by "L0.1 footprint")"
[ -n "$(git ls-files eval/reports/smoke)" ] || gated "eval/reports/smoke/ is not committed" "$(made_by "Q13 the baseline on the smoke pack")"
tracked eval/last_report.md || gated "eval/last_report.md is not committed" "$(made_by "shadow-eval, full ten-task golden pack")"
close_row

row F6
image="$(./scripts/dotenv_value.sh AGENT_IMAGE 2>/dev/null)"
{ [ -n "$image" ] && "$RUNTIME" image inspect "$image" >/dev/null 2>&1; } \
  || gated "AGENT_IMAGE in deploy/.env names no image here" F6:image
proved "F6 fast, types and full in the target image without network" F6:image
close_row

row F7
valid="$(git ls-files "$PACK/*/task.json" | wc -l)"
[ "$valid" -gt 0 ] || todo "$PACK has no validated instance committed"
tracked "$PACK/rejected.jsonl" || todo "$PACK/rejected.jsonl is not committed"
says "$LOOP/JOURNAL.md" "\bF7\b.*\b$valid validated\b" || todo "the journal does not name the count ($valid validated)"
if [ "$valid" -lt 30 ]; then
  says "$LOOP/HANDOFF.md" "fewer than 30" || todo "HANDOFF.md does not say the pack has fewer than 30 instances"
fi
close_row

row F8
for word in 'make baseline PACK=team-swarm' 'make finish-up' MODEL_SERVER 'baseline estimate: .*[0-9]'; do
  says "$LOOP/OWNER_STOP.md" "$word" || todo "OWNER_STOP.md does not say: $word"
done
says "$LOOP/HOST.md" '^- baseline estimate: .*[0-9]' || todo "HOST.md has no baseline estimate"
{ tracked eval/reports/team-swarm/environment.json \
  && says eval/reports/team-swarm/baseline.md 'Runs per task: ([3-9]|[1-9][0-9]+)\.'; } \
  || gated "the baseline has not run" F8
close_row

row F9
{ tracked "$LOOP/compare-all-plan.md" && says "$LOOP/compare-all-plan.md" '^compare-all on team-swarm'; } \
  || todo "the dry-run plan (docs/loop/compare-all-plan.md) is not committed"
for word in 'make compare-all PACK=team-swarm' EVAL_REVIEW_MODEL EVAL_MAKER_MODEL '\bADOPT\b'; do
  says "$LOOP/OWNER_STOP.md" "$word" || todo "OWNER_STOP.md does not say: $word"
done
# scripts/evaluate.py's numbering; 7c (OpenHands) is not evaluable and 8 has one
# row per model the machine can serve: at least one of them
decided="$(grep -E '^\| [0-9-]+ \| team-swarm \| [0-9]+[a-z]? ' eval/reports/DECISIONS.md 2>/dev/null)"
labels="$(cut -d'|' -f4 <<< "$decided" | awk 'NF { print $1 }' | sed 's/^8[a-z]$/8/' | sort -u)"
missing=""
for n in 1 2 3 4 5 6 7a 7b 8 9 10 11a 11b 11c; do
  grep -qx "$n" <<< "$labels" || missing="$missing $n"
done
[ -z "$missing" ] || gated "comparisons not run:$missing" F9
adopted="$(grep -cE '\| ADOPT \|$' <<< "$decided")"
[ "$(git log --oneline --grep='^finish(F9): adopt' | wc -l)" -ge "$adopted" ] \
  || todo "$adopted ADOPT row(s), fewer commits finish(F9): adopt …"
close_row

row F10
for name in "F10 ci-local" "F10 postgres suite"; do
  judge "$EVIDENCE" "$name" || todo "$name: $WHY"
done
for doc in README.md docs/RUNBOOK.md; do
  for word in MODEL_SERVER 'make forgejo-provision' 'make finish-up' 'make finish-check'; do
    says "$doc" "$word" || todo "$doc does not mention $word"
  done
done
says "$LOOP/STATE.md" '^\*\*The finish round is closed\*\*' || todo "STATE.md: the round is not closed"
for word in '#3' '#4' MODEL_SERVER finish-close; do
  says "$LOOP/OWNER_STOP.md" "$word" || todo "OWNER_STOP.md does not mention $word"
done
git rev-parse -q --verify refs/tags/finish-close >/dev/null \
  || says "$LOOP/OWNER_STOP.md" 'git tag finish-close [0-9a-f]{7}' || todo "the tag finish-close does not exist"
[ -z "$(git status --porcelain)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify "origin/$(git branch --show-current)")" ] || todo "the last commit is not pushed"
close_row

if [ "$n_open" -gt 0 ]; then
  echo "FINISH-CHECK: OPEN $n_open"
  exit 1
elif [ "$n_owner" -gt 0 ]; then
  echo "FINISH-CHECK: OWNER $n_owner"
  exit 3
fi
echo "FINISH-CHECK: COMPLETE"
