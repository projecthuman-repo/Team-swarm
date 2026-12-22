#!/usr/bin/env bash
# `make finish-up` (finish loop F1; docs/loop/FINISH.md §5): bring the runtime
# up from nothing; safe to repeat. So far: the container daemon, and syft and
# percli; F3 and F4 add the images, the spine, the models and Forgejo.
# The daemon inherits this shell's environment (a proxy, a certificate).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
LOGS="docs/loop/logs"
mkdir -p "$LOGS"
RUNTIME="$(command -v podman || command -v docker || true)"
[ -n "$RUNTIME" ] || { echo "finish-up: neither podman nor docker found" >&2; exit 1; }

if "$RUNTIME" info > /dev/null 2>&1; then
  echo "finish-up: container runtime ready ($("$RUNTIME" --version))"
else
  command -v dockerd > /dev/null || { echo "finish-up: $RUNTIME does not answer and there is no dockerd to start" >&2; exit 1; }
  setsid dockerd > "$LOGS/dockerd.log" 2>&1 < /dev/null &
  for _ in $(seq 60); do
    "$RUNTIME" info > /dev/null 2>&1 && break
    sleep 1
  done
  "$RUNTIME" info > /dev/null 2>&1 || {
    echo "finish-up: dockerd did not come up in 60 s — $LOGS/dockerd.log" >&2
    tail -5 "$LOGS/dockerd.log" >&2
    exit 1
  }
  echo "finish-up: started dockerd ($LOGS/dockerd.log)"
fi

./scripts/finish_tools.sh || exit 1
