#!/usr/bin/env bash
# Code-quality round Q12 on the runtime host (`make verify-integration`): the
# engine image builds for mini-swe-agent; inside it, with no network, the
# swarm's invocation completes a task against a scripted model on loopback
# (scripts/engine_image_check.py); and ENGINE=openhands refuses to build (the
# license gate refuses its closure — docs/loop/OWNER_STOP.md).
set -uo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
[ -n "$RUNTIME" ] || { echo "engine-smoke: neither podman nor docker found" >&2; exit 1; }

make --no-print-directory engine-image ENGINE=mini RUNTIME="$RUNTIME" || exit 1
"$RUNTIME" run --rm --network none --read-only --tmpfs /tmp --tmpfs /home/swarm \
  --cap-drop ALL --security-opt no-new-privileges \
  swarm-engine-mini:dev python /app/scripts/engine_image_check.py || exit 1
if make --no-print-directory engine-image ENGINE=openhands RUNTIME="$RUNTIME" >/dev/null 2>&1; then
  echo "engine-smoke: ENGINE=openhands built an image; it must not (not evaluable)" >&2
  exit 1
fi
echo "engine-smoke: PASS"
