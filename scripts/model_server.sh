#!/usr/bin/env bash
# `ollama pull` for the model server wherever MODEL_SERVER puts it, with or
# without a terminal (finish loop F3): `make models`, models-35b, models-bf16
# and scripts/lite_smoke.sh.
#   model_server.sh ollama pull <model>
# container, container-nvidia: `ollama pull` inside the running service. With
#   FETCH_PROXY or FETCH_CA (scripts/runtime_inputs.sh) a second, one-shot
#   server pulls into the service's volume with them, because it is the server
#   that downloads and the service itself is given neither. OLLAMA_NO_CLOUD
#   (default 1) holds for it too.
# host: the machine's own Ollama is asked through its API, with whatever proxy
#   it runs under, at OLLAMA_API_BASE, else where the forwarder finds it
#   (MODEL_SERVER_HOST, MODEL_SERVER_PORT; host.docker.internal is localhost here).
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/jq.sh
. scripts/jq.sh
if [ $# -ne 3 ] || [ "$1 $2" != "ollama pull" ]; then
  echo "usage: model_server.sh ollama pull <model>" >&2
  exit 2
fi
model="$3"
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
for name in MODEL_SERVER OLLAMA_NO_CLOUD FETCH_PROXY FETCH_CA FETCH_NETWORK MODEL_SERVER_HOST MODEL_SERVER_PORT; do
  [ -n "${!name+set}" ] || printf -v "$name" '%s' "$(./scripts/dotenv_value.sh "$name")"
done
./scripts/runtime_inputs.sh compose > /dev/null # refuses a value that means nothing

if [ "$MODEL_SERVER" = remote ]; then # the service `ollama` is the way there (A2)
  MODEL_SERVER=host OLLAMA_API_BASE="${OLLAMA_API_BASE:-http://localhost:11434}"
fi
if [ "$MODEL_SERVER" = host ]; then
  [ "${MODEL_SERVER_HOST:-host.docker.internal}" != host.docker.internal ] || MODEL_SERVER_HOST=localhost
  base="${OLLAMA_API_BASE:-http://$MODEL_SERVER_HOST:${MODEL_SERVER_PORT:-11434}}"
  echo "==> pulling $model into the Ollama at $base"
  # one JSON object per line; the last one says how it ended
  last="$(jq -n --arg model "$model" '{model: $model}' \
    | curl -sSfN "$base/api/pull" -d @- | tail -n 1)"
  jq -e '.status == "success"' <<< "$last" > /dev/null || { echo "pull failed: $last" >&2; exit 1; }
  exit 0
fi

[ -n "$RUNTIME" ] || { echo "model-server: neither podman nor docker found" >&2; exit 1; }
server="$("$RUNTIME" ps -qf name=ollama | head -1)"
[ -n "$server" ] || { echo "model-server: the ollama service is not running: make ollama" >&2; exit 1; }
if [ -z "$FETCH_PROXY$FETCH_CA" ]; then
  tty=()
  [ -t 0 ] && [ -t 1 ] && tty=(-t)
  exec "$RUNTIME" exec -i ${tty[@]+"${tty[@]}"} "$server" ollama pull "$model"
fi

opts=(--rm --init --volumes-from "$server" --entrypoint /bin/sh
  -e OLLAMA_HOST=127.0.0.1:11435 -e OLLAMA_NOPRUNE=1 -e "OLLAMA_NO_CLOUD=${OLLAMA_NO_CLOUD:-1}")
[ -z "$FETCH_NETWORK" ] || opts+=(--network "$FETCH_NETWORK")
[ -z "$FETCH_PROXY" ] || opts+=(-e "HTTPS_PROXY=$FETCH_PROXY")
[ -z "$FETCH_CA" ] || opts+=(-v "$FETCH_CA:/etc/ssl/certs/fetch_ca.pem:ro")
"$RUNTIME" run "${opts[@]}" "$("$RUNTIME" inspect --format '{{.Image}}' "$server")" -c '
  ollama serve > /tmp/serve.log 2>&1 &
  for _ in $(seq 60); do ollama list > /dev/null 2>&1 && break; sleep 1; done
  ollama pull "$1" || { tail -5 /tmp/serve.log >&2; exit 1; }
' sh "$model"
