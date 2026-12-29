#!/usr/bin/env bash
# `make eval-images`: the images comparisons 7a and 7b run in (scripts/evaluate.py),
# Codex's and mini-swe-agent's, on the target image of the pack's repository, so that its
# tests find on both sides what they need (docs/loop/DECISIONS.md, D-111).
#   AGENT_IMAGE=<the target image>   default: the one deploy/.env names
set -euo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
[ -n "$RUNTIME" ] || { echo "eval-images: neither podman nor docker found" >&2; exit 1; }
base="${AGENT_IMAGE:-$(./scripts/dotenv_value.sh AGENT_IMAGE)}"
if [ "${base:-swarm-agent:dev}" = swarm-agent:dev ]; then
  echo "eval-images: name the target image of the pack's repository (make target-image): AGENT_IMAGE=<it>" >&2
  exit 2
fi
inputs="$(./scripts/runtime_inputs.sh build)"
FETCH=()
while IFS= read -r line; do [ -z "$line" ] || FETCH+=("$line"); done <<< "$inputs"
"$RUNTIME" build -f deploy/Containerfile.codex -t swarm-codex:dev . ${FETCH[@]+"${FETCH[@]}"}
"$RUNTIME" build -f deploy/Containerfile.codex-target --build-arg "AGENT_IMAGE=$base" \
  -t swarm-codex:dev . ${FETCH[@]+"${FETCH[@]}"}
"$RUNTIME" build -f deploy/Containerfile.engine --build-arg ENGINE=mini \
  --build-arg "AGENT_IMAGE=$base" -t swarm-engine-mini:dev . ${FETCH[@]+"${FETCH[@]}"}
