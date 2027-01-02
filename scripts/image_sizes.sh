#!/usr/bin/env bash
# Build the swarm images and check their size targets (Lean & Precise L1.4):
#   agent <= 850 MB · ingest <= 450 MB · relay <= 160 MB · headroom <= 760 MB
#   (1 MB = 10^6 bytes of the files in the image's layers, which
#   `image inspect .Size` says closely outside Docker's containerd image store;
#   scripts/image_bytes.py). Builds all four, reports
#   all, then fails if any build failed or any image is over its target.
#   Targets follow the evidence (review R6, DECISIONS D-040): the agent's
#   locked environment with the quality-gate tools measures ~574 MB before
#   the base image and git; the ingest environment 236 MB before the base.
#   headroom: 565 MB locked environment + ~120 MB python:3.12-slim, +10 %
#   (DECISIONS D-035).
set -uo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker)}"
fail=0
# F3: what a machine behind a proxy hands to a build; nothing by default
FETCH=() inputs="$(./scripts/runtime_inputs.sh build)" || exit 1
while IFS= read -r arg; do [ -z "$arg" ] || FETCH+=("$arg"); done <<< "$inputs"

check() { # $1 = image (Containerfile suffix), $2 = target MB
  local tag="swarm-$1:dev" bytes mb
  if ! "$RUNTIME" build -f "deploy/Containerfile.$1" -t "$tag" . ${FETCH[@]+"${FETCH[@]}"}; then
    echo "BUILD FAILED  $1"
    fail=1
    return
  fi
  bytes="$(python3 scripts/image_bytes.py "$RUNTIME" "$tag")" || { fail=1; return; }
  mb=$((bytes / 1000000))
  if [ "$mb" -le "$2" ]; then
    echo "ok    $1: ${mb} MB (target <= $2 MB)"
  else
    echo "OVER  $1: ${mb} MB (target <= $2 MB)"
    fail=1
  fi
}

check agent 850
check ingest 450
check relay 160
check headroom 760
exit "$fail"
