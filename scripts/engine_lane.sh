#!/usr/bin/env bash
# `make engine-lane ENGINE=claude|codex` (lane B, row B5; docs/HOSTED_ENGINES.md): runs
# until it is stopped and takes the tasks that ask for this engine. It uses the Claude
# Code or Codex installed on this machine and runs here, never in a container of the
# swarm: neither tool is in an image. Off until HOSTED_ENGINES in deploy/.env names it.
#
# The lane (agent/hosted/lane.py) has the settings the agents have: what the shell sets,
# else what deploy/.env says. Its Python environment is the locked `agent` and `gate`
# groups in a directory of its own. Works with bash 3.2, the one a Mac has.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2034 # read by the library
ME=engine-lane
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
case "${ENGINE:-}" in
  claude | codex) ;;
  *) die "usage: make engine-lane ENGINE=claude|codex" ;;
esac
case ",$(chosen HOSTED_ENGINES | tr -d ' ' | tr '[:upper:]' '[:lower:]')," in
  *",$ENGINE,"*) ;;
  *) die "$ENGINE is not turned on for this machine: what it reads leaves the machine, so it is off until HOSTED_ENGINES in deploy/.env names it (HOSTED_ENGINES=$ENGINE, or HOSTED_ENGINES=claude,codex). Nothing was taken from the queue." ;;
esac
command -v uv > /dev/null 2>&1 || die "uv is not installed on this machine: https://docs.astral.sh/uv/ (the lane runs here, not in a container)"

settings() { # the names deploy/.env may give the lane: the agents', the gate's, its own
  sed -n 's/^name = "\(.*\)"$/\1/p' deploy/agent-settings.toml
  sed -n 's/^#\{0,1\}\(HOSTED_[A-Z_]*\)=.*/\1/p' .env.example
  printf '%s\n' RUNTIME AGENT_IMAGE AGENT_PIDS_LIMIT AGENT_MEM_LIMIT ESCALATION_GATE \
    ESCALATION_GATE_IMAGE ESCALATION_GATE_TIMEOUT_S ESCALATION_GATE_TMPFS_SIZE
}
while IFS= read -r name; do
  if [ -z "${!name+set}" ] && in_env_file "$name"; then export "$name=$(env_value "$name")"; fi
done < <(settings)
export FORGEJO_URL="${FORGEJO_URL:-http://localhost:3000}"
OLLAMA_API_BASE="$(ollama_url)" # for the swarm's own reviewers, when a switch asks for them
export OLLAMA_API_BASE
# this machine's own ports are never asked for through a proxy
NO_PROXY="${NO_PROXY:-${no_proxy:-}}"
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}localhost,127.0.0.1"
export no_proxy="$NO_PROXY"

export UV_PYTHON="${UV_PYTHON:-3.12}"
ENV_DIR="${TMPDIR:-/tmp}/engine-lane-env"
UV_PROJECT_ENVIRONMENT="$ENV_DIR" uv sync -q --frozen --no-install-project --group agent --group gate
PATH="$ENV_DIR/bin:$PATH" exec "$ENV_DIR/bin/python" -m agent.hosted.lane "$ENGINE"
