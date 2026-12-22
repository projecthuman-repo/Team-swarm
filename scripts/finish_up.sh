#!/usr/bin/env bash
# `make finish-up` (finish loop; docs/loop/FINISH.md §5): bring the runtime up
# from nothing; safe to repeat. In order: the container daemon, syft and percli,
# the build inputs, the images, the spine, Forgejo, the models.
#
# What the machine needs comes from this shell, not from this file:
#   HTTPS_PROXY, SSL_CERT_FILE  become FETCH_PROXY / FETCH_CA / FETCH_NETWORK in
#       deploy/.env (git-ignored), in lines marked `# finish-up` that each run
#       writes anew; a line of your own wins. A proxy that only speaks CONNECT
#       gets scripts/finish_proxy.py in front of it. With the model on the
#       processor, OLLAMA_CONTEXT_LENGTH=16384 is written there the same way
#   FINISH_REGISTRY_MIRROR      a Docker Hub mirror for a daemon started here
#       (Docker Hub allows an address 100 anonymous pulls an hour); default
#       Google's public cache, empty = none
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
LOGS="docs/loop/logs"
MIRROR="${FINISH_REGISTRY_MIRROR-https://mirror.gcr.io}"
SHIM_PORT="${FINISH_PROXY_PORT:-46480}"
MODEL="maxwell1500/ornith-9b:Q4_K_M"
IMAGES=(agent relay ingest headroom codex) # deploy/Containerfile.<name> -> swarm-<name>:dev
mkdir -p "$LOGS"
RUNTIME="$(command -v podman || command -v docker || true)"
say() { echo "finish-up: $*"; }
die() { echo "finish-up: $*" >&2; exit 1; }
logged() { # $1 = log name, rest = command; its output goes to the log
  local log="$LOGS/$1.log"
  shift
  "$@" > "$log" 2>&1 || { tail -15 "$log" >&2; die "failed: $* — $log"; }
}
reach() { timeout 2 bash -c "</dev/tcp/127.0.0.1/$1" 2> /dev/null; }
[ -n "$RUNTIME" ] || die "neither podman nor docker found"

# --- the container daemon ---------------------------------------------------------
if "$RUNTIME" info > /dev/null 2>&1; then
  say "container runtime ready ($("$RUNTIME" --version))"
else
  command -v dockerd > /dev/null || die "$RUNTIME does not answer and there is no dockerd to start"
  setsid dockerd ${MIRROR:+--registry-mirror "$MIRROR"} > "$LOGS/dockerd.log" 2>&1 < /dev/null &
  for _ in $(seq 60); do
    "$RUNTIME" info > /dev/null 2>&1 && break
    sleep 1
  done
  "$RUNTIME" info > /dev/null 2>&1 || {
    tail -5 "$LOGS/dockerd.log" >&2
    die "dockerd did not come up in 60 s — $LOGS/dockerd.log"
  }
  say "started dockerd ($LOGS/dockerd.log)"
fi

# --- syft and percli ------------------------------------------------------------------
./scripts/finish_tools.sh || exit 1

# --- the build inputs --------------------------------------------------------------------
proxy="${HTTPS_PROXY:-${https_proxy:-}}"
case "$proxy" in *@*) die "HTTPS_PROXY has credentials: FETCH_PROXY takes none (they would show in process lists)" ;; esac
[ ! -f deploy/.env ] || sed -i '/ # finish-up$/d' deploy/.env
setting() {
  grep -qE "^$1=" deploy/.env 2> /dev/null && return
  [ -z "$(tail -c 1 deploy/.env 2> /dev/null)" ] || echo >> deploy/.env # a last line without its end
  echo "$1=$2 # finish-up" >> deploy/.env
}
# Codex cannot work in the 4096 tokens Ollama gives a model on the processor;
# with a GPU, Ollama chooses by its memory
case "${MODEL_SERVER-$(./scripts/dotenv_value.sh MODEL_SERVER)}" in
  "" | container) setting OLLAMA_CONTEXT_LENGTH 16384 ;;
esac
front="$LOGS/finish_proxy" # .pid, .upstream
if [ -s "$front.pid" ] && [ "$(cat "$front.upstream" 2> /dev/null)" != "$proxy" ] \
  && grep -q finish_proxy.py "/proc/$(cat "$front.pid")/cmdline" 2> /dev/null; then
  kill "$(cat "$front.pid")" # it leads to a proxy this shell no longer has
  sleep 1
fi
if [ -n "$proxy" ]; then
  # a plain-http request through it: 405 = it carries https only
  code="$(curl -s -o /dev/null -m 20 -w '%{http_code}' --noproxy '' -x "$proxy" http://deb.debian.org/ || true)"
  if [ "$code" = 405 ]; then
    if ! reach "$SHIM_PORT"; then
      setsid python3 -I scripts/finish_proxy.py "$SHIM_PORT" "$proxy" ${SSL_CERT_FILE:+"$SSL_CERT_FILE"} \
        > "$LOGS/finish_proxy.log" 2>&1 < /dev/null &
      echo "$!" > "$front.pid"
      echo "$proxy" > "$front.upstream"
      sleep 1
      reach "$SHIM_PORT" || die "scripts/finish_proxy.py did not start — $LOGS/finish_proxy.log"
    fi
    proxy="http://127.0.0.1:$SHIM_PORT"
  fi
  setting FETCH_PROXY "$proxy"
  [ -z "${SSL_CERT_FILE:-}" ] || setting FETCH_CA "$SSL_CERT_FILE"
  case "$proxy" in *://127.*:* | *://localhost:*) setting FETCH_NETWORK host ;; esac
  say "builds and model pulls go through $(./scripts/dotenv_value.sh FETCH_PROXY)"
fi

# --- the images -------------------------------------------------------------------------------
FETCH=() inputs="$(./scripts/runtime_inputs.sh build)" || exit 1
[ -z "$inputs" ] || mapfile -t FETCH <<< "$inputs"
for name in "${IMAGES[@]}"; do
  logged "build-$name" "$RUNTIME" build -f "deploy/Containerfile.$name" -t "swarm-$name:dev" . \
    ${FETCH[@]+"${FETCH[@]}"}
done
logged build-engine "$RUNTIME" build -f deploy/Containerfile.engine --build-arg ENGINE=mini \
  --build-arg AGENT_IMAGE=swarm-agent:dev -t swarm-engine-mini:dev . ${FETCH[@]+"${FETCH[@]}"}
say "images built: ${IMAGES[*]} engine-mini"

# --- the spine -----------------------------------------------------------------------------------
# HOSTPORTS as this host needs it (scripts/lite_smoke_modes.sh decides the same way)
hostports=0
"$RUNTIME" network inspect swarm-host > /dev/null 2>&1 && hostports=1
logged up make --no-print-directory up "HOSTPORTS=$hostports"
for _ in $(seq 15); do reach 5432 && break; sleep 1; done
if ! reach 5432 && [ "$hostports" = 0 ]; then
  hostports=1
  logged up make --no-print-directory up HOSTPORTS=1
fi
for port in 5432 4222 6379 8200; do
  for _ in $(seq 60); do reach "$port" && break; sleep 1; done
  reach "$port" || die "nothing answers on port $port — $LOGS/up.log"
done
logged bootstrap make --no-print-directory bootstrap
logged schemas ./scripts/register_schemas.sh
say "spine up and bootstrapped (HOSTPORTS=$hostports)"

# --- Forgejo ----------------------------------------------------------------------------------------
image="$(sed -n 's/^    image: \(codeberg.org.*\)/\1/p' deploy/compose.yaml)"
if ! "$RUNTIME" image inspect "$image" > /dev/null 2>&1 && ! "$RUNTIME" pull -q "$image" > "$LOGS/pull-forgejo.log" 2>&1; then
  # Forgejo's documentation: where codeberg.org cannot be accessed, its own
  # mirror data.forgejo.org has every image under the same path
  mirror="data.forgejo.org/${image#codeberg.org/}"
  logged pull-forgejo "$RUNTIME" pull -q "$mirror"
  "$RUNTIME" tag "$mirror" "$image"
  say "$image comes from $mirror"
fi
logged forgejo-provision ./scripts/forgejo_provision.sh
say "Forgejo provisioned"

# --- the models ------------------------------------------------------------------------------------
ollama="${OLLAMA_API_BASE:-http://localhost:11434}" # MODEL_SERVER=host may have it elsewhere
for _ in $(seq 60); do curl -sf --noproxy '*' -m 3 -o /dev/null "$ollama/api/tags" && break; sleep 1; done
tags="$(curl -sf --noproxy '*' "$ollama/api/tags" | jq -r '.models[].name')" || die "no model server at $ollama"
if grep -qxF "$MODEL" <<< "$tags" && grep -q '^all-minilm:' <<< "$tags"; then
  say "models present"
else
  logged models make --no-print-directory models
  say "models pulled"
fi
