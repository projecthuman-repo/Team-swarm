#!/usr/bin/env bash
# `make engine-lane ENGINE=claude|codex` (lane B, row B5; docs/HOSTED_ENGINES.md): runs
# until it is stopped and takes the tasks that ask for this engine. It uses the Claude
# Code or Codex installed on this machine and runs here, never in a container of the
# swarm. Off until HOSTED_ENGINES in deploy/.env names it.
# Its settings and its Python environment: scripts/engine_env.sh; the lane itself:
# agent/hosted/lane.py. Works with bash 3.2, the one a Mac has.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2034 # read by the library
ME=engine-lane
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
# shellcheck source=scripts/engine_env.sh
. scripts/engine_env.sh
case "${ENGINE:-}" in
  claude | codex) ;;
  *) die "usage: make engine-lane ENGINE=claude|codex" ;;
esac
engine_is_on "$ENGINE" ||
  die "$ENGINE is not turned on for this machine: what it reads leaves the machine, so it is off until HOSTED_ENGINES in deploy/.env names it (HOSTED_ENGINES=$ENGINE, or HOSTED_ENGINES=claude,codex). Nothing was taken from the queue."
engine_env
exec "$ENGINE_PYTHON" -m agent.hosted.lane "$ENGINE"
