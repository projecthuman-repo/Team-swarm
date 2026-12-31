#!/usr/bin/env bash
# Code-quality round Q8 on the runtime host (`make verify-integration`): the
# target image builds for the committed TypeScript fixture
# (tests/fixtures/ts-target, its only dependency TypeScript), and a scripted
# task passes fast, types and full inside it with no network.
set -uo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
[ -n "$RUNTIME" ] || { echo "target-smoke: neither podman nor docker found" >&2; exit 1; }
TAG="${TARGET_SMOKE_IMAGE:-swarm-target-ts-fixture:check}"

# F3: what a machine behind a proxy hands to a build; nothing by default
FETCH=() inputs="$(./scripts/runtime_inputs.sh build)" || exit 1
while IFS= read -r arg; do [ -z "$arg" ] || FETCH+=("$arg"); done <<< "$inputs"
"$RUNTIME" image inspect swarm-agent:dev >/dev/null 2>&1 \
  || "$RUNTIME" build -f deploy/Containerfile.agent -t swarm-agent:dev . ${FETCH[@]+"${FETCH[@]}"} || exit 1
RUNTIME="$RUNTIME" python scripts/target_image.py tests/fixtures/ts-target --tag "$TAG" || exit 1
"$RUNTIME" run --rm --network none \
  -v "$PWD/tests/fixtures/ts-target:/fixture:ro" \
  -v "$PWD/tests/fake_engine.py:/tmp/fake_engine.py:ro" \
  "$TAG" python /app/scripts/target_task_smoke.py
