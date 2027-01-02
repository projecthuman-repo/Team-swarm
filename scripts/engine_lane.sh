#!/usr/bin/env bash
# `make engine-lane ENGINE=claude|codex [REPO=<name>]` (lane B, row B5; docs/HOSTED_ENGINES.md): runs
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
# lane C: a further repository has a lane of its own; without REPO= it is the first one's
USED=/dev/null use_repo
SWARM_REPO_KEY="$(repo_key)"
export SWARM_REPO_KEY
engine_env
# lane D: what runs beside this repository's checks, as scripts/escalation_lane.sh has it
its="$LOCAL/services/$(active_repo)"
if [ -e "$its" ]; then
  CHECK_SERVICES="$({ cat "$its" "$LOCAL/services/.yours" 2> /dev/null || true; } | tr -s ', ' '\n\n' | sort -u | { grep . || true; } | paste -s -d , -)"
fi
export CHECK_SERVICES="${CHECK_SERVICES-$(env_value CHECK_SERVICES)}"
exec "$ENGINE_PYTHON" -m agent.hosted.lane "$ENGINE"
