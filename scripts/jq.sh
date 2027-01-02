#!/usr/bin/env bash
# jq for the bring-up scripts, on a machine that has none (product round P1): the
# one in the agent image. Sourced, not run; where jq is installed nothing changes.
# Data comes on standard input or in the arguments; the only files read are proto/.
# As root in there: the image's own user cannot enter a checkout closed to others.
if ! command -v jq > /dev/null 2>&1; then
  jq() {
    "${RUNTIME:-$(command -v podman || command -v docker)}" run --rm -i --network none --user 0 \
      -v "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)/proto:/app/proto:ro" \
      swarm-agent:dev jq "$@"
  }
fi
