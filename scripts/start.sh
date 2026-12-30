#!/usr/bin/env bash
# `make start` (product round P1): everything up from nothing; safe to repeat, and a
# second run changes nothing. In order: doctor, deploy/.env, the images, the spine,
# Forgejo, the model and how fast it is here, the local check of pull requests, the
# relay and the four agents; then `status`.
#
# deploy/.env gets what is missing in it, in lines marked `# make start`; a value you
# set there stays and wins; one given in the shell or on the make command line is
# remembered there:
#   MODEL_SERVER   what doctor found        MODEL_TURNS=1   tasks take turns at the model
#   AGENT_IMAGE    swarm-agent:dev          SWARM_LOCAL_CI=1
#   MODEL_ONE_WINDOW=1  every request names OLLAMA_CONTEXT_LENGTH, if there is one
#   FORGEJO_SSH_PORT  only where another program has 2222: the next free one
#   HOSTPORTS      what this runtime needs  OLLAMA_CONTEXT_LENGTH=16384 (container mode)
#   AIDER_MODEL    a stronger model than the default, where one fits (docs/MODELS.md);
#                  MODEL_AUTO=0: never
#   TASK_TIMEOUT_S, MAX_TASK_WALL_S, QUALITY_CHECK_TIMEOUT_S, AIDER_TIMEOUT
#                  only where the model is slow: limits that fit what was measured
# Behind a proxy: FETCH_PROXY, FETCH_CA, FETCH_NETWORK (docs/USER_GUIDE.md).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=start
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
mkdir -p "$LOGS"

found="$(./scripts/doctor.sh)" || { printf '%s\n' "$found"; exit 1; }
grep -A1 '^warn' <<< "$found" || true
mode="$(sed -n 's/^model: \([a-z-]*\) .*/\1/p' <<< "$found")"
say "$(sed -n 's/^model: \([^;]*\);.*/the model runs in mode \1/p' <<< "$found")"

# --- deploy/.env --------------------------------------------------------------------
[ -f deploy/.env ] || { (umask 077 && : > deploy/.env); say "made deploy/.env"; }
chmod go= deploy/.env # a directory with a default ACL (every GitHub codespace's) ignores the umask
[ -n "${FORGEJO_SSH_PORT:-}" ] || unset FORGEJO_SSH_PORT # empty is no choice, but compose would take it for one
# given in the shell or on the command line: later commands must see the same
for name in FETCH_PROXY FETCH_CA FETCH_NETWORK MODEL_SERVER MODEL_SERVER_HOST MODEL_SERVER_PORT \
  OLLAMA_API_BASE OLLAMA_CONTEXT_LENGTH HOSTPORTS SWARM_BIND_ADDR FORGEJO_SSH_PORT SWARM_LOCAL_CI MODEL_TURNS MODEL_ONE_WINDOW \
  TASK_TIMEOUT_S MAX_TASK_WALL_S AIDER_TIMEOUT QUALITY_CHECK_TIMEOUT_S SANDBOX_TMPFS_SIZE \
  MODEL_AUTO AIDER_MODEL AIDER_EDITOR_MODEL VERIFIER_MODEL FORGEJO_SERIES; do
  keep_setting "$name"
done
[ -n "$(chosen MODEL_SERVER)" ] || add_setting MODEL_SERVER "$mode"
[ -n "$(chosen AGENT_IMAGE)" ] || add_setting AGENT_IMAGE "$AGENT_TAG"
ssh_port="$(sed -n 's/^  FORGEJO_SSH_PORT=\([0-9]*\)$/\1/p' <<< "$found")" # only where it has to move
[ -z "$ssh_port" ] || { put_setting FORGEJO_SSH_PORT "$ssh_port"; say "Forgejo's SSH goes to port $ssh_port: another program has the one before"; }
[ -n "$(chosen MODEL_TURNS)" ] || add_setting MODEL_TURNS 1
[ -n "$(chosen SWARM_LOCAL_CI)" ] || add_setting SWARM_LOCAL_CI 1
# the strongest model that fits here, unless somebody chose (A1; docs/MODELS.md)
for name in AIDER_MODEL OLLAMA_CONTEXT_LENGTH; do
  value="$(sed -n "s/^  $name=\(.*\)\$/\1/p" <<< "$found")"
  [ -z "$value" ] || [ -n "$(chosen "$name")" ] || { add_setting "$name" "$value"; [ "$name" != AIDER_MODEL ] || profiles; }
done
grep '^choice: ' <<< "$found" || true
# Codex cannot work in the 4096 tokens Ollama gives a model on the processor
[ "$mode" != container ] || [ -n "$(chosen OLLAMA_CONTEXT_LENGTH)" ] || add_setting OLLAMA_CONTEXT_LENGTH 16384
# for a request that names another window Ollama loads the model anew
[ -n "$(chosen MODEL_ONE_WINDOW)" ] || add_setting MODEL_ONE_WINDOW 1

repos_prepare # lane C: the containers of further repositories, before anything reads them

# --- the images ----------------------------------------------------------------------
fetch_flags
say "building the images (the first time takes some minutes; $LOGS/build-*.log)"
pids=()
for name in agent ingest relay; do
  "$RUNTIME" build -f "deploy/Containerfile.$name" -t "swarm-$name:dev" . \
    ${FETCH[@]+"${FETCH[@]}"} > "$LOGS/build-$name.log" 2>&1 < /dev/null &
  pids+=("$!:$name")
done
for one in "${pids[@]}"; do
  wait "${one%%:*}" || {
    kill "${pids[@]%%:*}" 2> /dev/null # lane C: the others would leave images after the end
    wait
    tail -15 "$LOGS/build-${one#*:}.log" >&2; die "the image swarm-${one#*:}:dev does not build — $LOGS/build-${one#*:}.log"; }
done

# --- the spine ---------------------------------------------------------------------------
if [ -z "$(chosen HOSTPORTS)" ]; then
  # does this runtime forward the ports of a container on an internal network only?
  hostports=0
  "$RUNTIME" network inspect swarm-host > /dev/null 2>&1 && hostports=1
  logged up make --no-print-directory up "HOSTPORTS=$hostports"
  if [ "$hostports" = 0 ]; then
    for _ in $(seq 20); do reach 5432 && break; sleep 1; done
    reach 5432 || hostports=1
  fi
  add_setting HOSTPORTS "$hostports"
fi
logged up make --no-print-directory up
for port in 5432 4222 6379 8200; do
  for _ in $(seq 90); do reach "$port" && break; sleep 1; done
  reach "$port" || die "nothing answers on port $port — $LOGS/up.log"
done
# a task may wait longer than a day for a model that does one thing at a time
export TASKS_MAX_AGE="${TASKS_MAX_AGE:-720h}"
logged bootstrap make --no-print-directory bootstrap
logged schemas ./scripts/register_schemas.sh
say "the spine is up"

# --- Forgejo ----------------------------------------------------------------------------------
SWARM_LOCAL_CI="$(chosen SWARM_LOCAL_CI)" FORGEJO_OWNER="$(active_owner)" FORGEJO_REPO="$(active_repo)"
export SWARM_LOCAL_CI FORGEJO_OWNER FORGEJO_REPO
if [ -s "$LOCAL/repos/$FORGEJO_REPO" ]; then # a copy add-repo made: never the sample under its name
  FORGEJO_SEED=0 ./scripts/forgejo_provision.sh > "$LOGS/forgejo.log" 2>&1 < /dev/null
  rc=$?
  if [ "$rc" = 4 ]; then # Forgejo's volume was removed, this directory was not
    say "$FORGEJO_REPO is no longer in Forgejo: make add-repo SRC='$(cat "$LOCAL/repos/$FORGEJO_REPO")' NAME=$FORGEJO_REPO brings it back"
    [ "$(chosen AGENT_IMAGE)" != "$(target_tag "$FORGEJO_REPO")" ] || put_setting AGENT_IMAGE "$AGENT_TAG"
    put_setting FORGEJO_REPO sandbox-repo # first: a start cut off here must not seed the sample there
    rm -f "$LOCAL/repos/$FORGEJO_REPO"
    services_none sandbox-repo
    export FORGEJO_REPO=sandbox-repo
    logged forgejo ./scripts/forgejo_provision.sh
  elif [ "$rc" != 0 ]; then
    tail -15 "$LOGS/forgejo.log" >&2
    die "failed: ./scripts/forgejo_provision.sh — $LOGS/forgejo.log"
  fi
else
  logged forgejo ./scripts/forgejo_provision.sh
fi
grep '^forgejo-series: ' "$LOGS/forgejo.log" || true # lane D (D5): whose data it has, when that is news
say "Forgejo is up: http://localhost:3000 (user swarm-admin, password in $SECRETS/swarm-admin.password)"
case "$(chosen AGENT_IMAGE)" in
  "$AGENT_TAG") ;;
  *) ./scripts/target_build.sh --if-older || exit 1 ;; # its agent code is the image's above
esac

# --- the model ---------------------------------------------------------------------------------
ollama="$(ollama_url)"
for _ in $(seq 60); do curl -sf --noproxy '*' -m 3 -o /dev/null "$ollama/api/tags" && break; sleep 1; done
tags="$(curl -sf --noproxy '*' -m 10 "$ollama/api/tags")" || die "no model server answers at $ollama"
absent="" size=""
for name in architect editor review; do
  served_here "$name" || continue
  tag="$(model_now "$name")"
  case "$tag" in *:*) ;; *) tag="$tag:latest" ;; esac
  grep -qF "\"$tag\"" <<< "$tags" || absent=1
done
grep -qF "\"$EMBED:" <<< "$tags" || absent=1
if [ -n "$absent" ]; then
  if [ -f scripts/models_lib.sh ] && served_here architect; then size="$(field "$(model_row "$(model_now architect)")" bytes)"; fi
  say "pulling the models (about $([ -z "$size" ] && echo 6 || awk -v b="$size" 'BEGIN { printf "%d", b / 1e9 + 1 }') GB, once; $LOGS/models.log)"
  logged models make --no-print-directory models
fi
./scripts/images.sh models > /dev/null # says so when a model is not the one that was proven
measure_model "$mode"

# --- the local check, the relay and the agents ------------------------------------------------------
logged gates ./scripts/forgejo_gates.sh
repos_start # lane C: the further repositories' images and local checks
logged swarm make --no-print-directory swarm
for name in relay agent-backend agent-frontend agent-review agent-triage; do
  running "$name" || die "$name does not run — $LOGS/swarm.log, $RUNTIME logs deploy-$name-1"
done
say "the relay and the four agents are up"
repos_wait # lane C
./scripts/github_issues.sh again < /dev/null # lane C: only where it was turned on
./scripts/pack.sh runner # lane B: the pack runner again, where a pack was started before
for role in backend frontend review triage; do # lane B: the agents of the api tier
  ! running "api-agent-$role" || { ./scripts/api_tier.sh renew || exit 1; break; }
done
echo
./scripts/status.sh
