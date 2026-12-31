#!/usr/bin/env bash
# What the optional settings below add to the container commands, one argument per
# line (finish loop F3). The Makefile and the scripts that build or compose
# all ask here. Nothing set -> nothing printed: the commands are what they were.
#   runtime_inputs.sh compose   -f <override file> …
#   runtime_inputs.sh build     flags for `<runtime> build`
#
# MODEL_SERVER — where the model server runs (default `container`):
#   container         the compose service `ollama`, on the processor
#   container-nvidia  the same service with this machine's NVIDIA GPUs (needs
#                     the NVIDIA Container Toolkit)
#   host              Ollama runs on this machine itself (a Mac: no container
#                     can use its GPU); the service `ollama` only forwards
#   remote            the model server runs on a machine that this one reaches by
#                     SSH (MODEL_SSH); the service `ollama` holds the tunnel
#
# OLLAMA_CONTEXT_LENGTH — the window, in tokens, the two container modes load a
# model with when a request names none (default: Ollama's own choice);
# deploy/compose.ollama-context.yaml.
#
# MODEL_ONE_WINDOW=1 — the agents name that same window in every request, in any mode
# (default: aider names one for each); deploy/compose.one-window.yaml.
#
# FETCH_PROXY, FETCH_CA, FETCH_NETWORK — for a machine that reaches the
# internet through a proxy (default: none). They serve what must fetch — image
# builds, and `make models` — and nothing else: no image keeps them, no
# service gets them, agents have no egress either way.
#   FETCH_PROXY    the proxy's URL, for http and https; without credentials (it
#                  shows in process lists)
#   FETCH_CA       a PEM bundle to trust besides the public roots, when the proxy
#                  re-terminates TLS: its absolute path. The layer cache knows it by that path: after
#                  replacing the file in place, build once with --no-cache
#   FETCH_NETWORK  `host` when the proxy listens on this machine's loopback
#
# Each is read from the environment, else from deploy/.env.
set -euo pipefail
cd "$(dirname "$0")/.."
for name in MODEL_SERVER OLLAMA_CONTEXT_LENGTH MODEL_ONE_WINDOW FETCH_PROXY FETCH_CA FETCH_NETWORK; do
  [ -n "${!name+set}" ] || printf -v "$name" '%s' "$(./scripts/dotenv_value.sh "$name")"
done
case "$OLLAMA_CONTEXT_LENGTH" in
  *[!0-9]*) echo "OLLAMA_CONTEXT_LENGTH=$OLLAMA_CONTEXT_LENGTH: a number of tokens is needed" >&2; exit 1 ;;
esac
case "$FETCH_PROXY$FETCH_CA$FETCH_NETWORK" in
  *[[:space:]]*) echo "FETCH_PROXY, FETCH_CA, FETCH_NETWORK: no value may hold a space" >&2; exit 1 ;;
esac
case "$FETCH_CA" in "" | /*) ;; *) echo "FETCH_CA=$FETCH_CA: an absolute path is needed" >&2; exit 1 ;; esac
case "$FETCH_PROXY" in # it would show in process lists; not repeated here
  *@*) echo "FETCH_PROXY has a user or a password in it: none is taken" >&2; exit 1 ;;
esac
if [ -n "$FETCH_CA" ] && ! [ -s "$FETCH_CA" ]; then
  echo "FETCH_CA=$FETCH_CA: no such file" >&2
  exit 1
fi

case "${1:-}" in
  compose)
    # before compose.agent-image.yaml, which takes the agents' build away again
    [ -z "$FETCH_CA$FETCH_NETWORK" ] || printf '%s\n' -f deploy/compose.fetch.yaml
    [ -z "$FETCH_PROXY" ] || printf '%s\n' -f deploy/compose.fetch-proxy.yaml
    case "${MODEL_SERVER:-container}" in
      container) ;;
      container-nvidia) printf '%s\n' -f deploy/compose.ollama-nvidia.yaml ;;
      host) printf '%s\n' -f deploy/compose.ollama-host.yaml ;;
      remote) printf '%s\n' -f deploy/compose.ollama-remote.yaml ;;
      *) echo "MODEL_SERVER=$MODEL_SERVER: expected container, container-nvidia or host, or remote" >&2; exit 1 ;;
    esac
    [ -z "$OLLAMA_CONTEXT_LENGTH" ] || [ "$MODEL_SERVER" = host ] || [ "$MODEL_SERVER" = remote ] \
      || printf '%s\n' -f deploy/compose.ollama-context.yaml
    [ -z "$OLLAMA_CONTEXT_LENGTH" ] || [ "$MODEL_ONE_WINDOW" != 1 ] \
      || printf '%s\n' -f deploy/compose.one-window.yaml
    ;;
  build)
    [ -z "$FETCH_NETWORK" ] || printf '%s\n' "--network=$FETCH_NETWORK"
    [ -z "$FETCH_PROXY" ] || for name in HTTP_PROXY HTTPS_PROXY http_proxy https_proxy; do
      printf '%s\n' "--build-arg=$name=$FETCH_PROXY" # predefined: in no layer, in no cache key
    done
    [ -z "$FETCH_CA" ] || printf '%s\n' "--secret=id=fetch_ca,src=$FETCH_CA" "--build-arg=FETCH_CA=$FETCH_CA"
    ;;
  *) echo "usage: runtime_inputs.sh compose | build" >&2; exit 2 ;;
esac
