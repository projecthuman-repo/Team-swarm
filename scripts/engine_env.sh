#!/usr/bin/env bash
# What a hosted engine needs to run on this machine (lane B; docs/HOSTED_ENGINES.md), for
# scripts/engine_lane.sh and `make pack-write`. To be sourced after scripts/product_lib.sh.
# Works with bash 3.2, the one a Mac has.

engine_is_on() { # $1 = claude|codex: does HOSTED_ENGINES name it?
  case ",$(chosen HOSTED_ENGINES | tr -d ' ' | tr '[:upper:]' '[:lower:]')," in
    *",$1,"*) return 0 ;;
    *) return 1 ;;
  esac
}
# the names deploy/.env may give what runs here: the agents', the gate's, its own
engine_settings() {
  sed -n 's/^name = "\(.*\)"$/\1/p' deploy/agent-settings.toml
  sed -n 's/^#\{0,1\}\(HOSTED_[A-Z_]*\)=.*/\1/p' .env.example
  printf '%s\n' RUNTIME AGENT_IMAGE AGENT_PIDS_LIMIT AGENT_MEM_LIMIT ESCALATION_GATE \
    ESCALATION_GATE_IMAGE ESCALATION_GATE_TIMEOUT_S ESCALATION_GATE_TMPFS_SIZE
}
# The settings the agents have — what the shell sets, else what deploy/.env says — and a
# Python with the locked `agent` and `gate` groups, in a directory of its own: ENGINE_PYTHON
engine_env() {
  local name value dir="${TMPDIR:-/tmp}/engine-lane-env"
  command -v uv > /dev/null 2>&1 ||
    die "uv is not installed on this machine: https://docs.astral.sh/uv/ (a hosted engine runs here, not in a container)"
  while IFS= read -r name; do
    if [ -z "${!name+set}" ] && in_env_file "$name"; then
      value="$(env_value "$name")"
      [ -z "$value" ] || export "$name=$value" # an empty line is no setting: a number would not be one
    fi
  done < <(engine_settings)
  own_addresses > /dev/null
  if [ -x scripts/openbao_access.sh ]; then # not the store's own (A5b)
    OPENBAO_TOKEN="$(./scripts/openbao_access.sh token engine)"
    export OPENBAO_TOKEN
  fi
  export FORGEJO_URL=http://localhost:3000
  OLLAMA_API_BASE="$(ollama_url)" # for the swarm's own reviewers, when a switch asks for them
  export OLLAMA_API_BASE
  # this machine's own ports are never asked for through a proxy
  NO_PROXY="${NO_PROXY:-${no_proxy:-}}"
  export NO_PROXY="${NO_PROXY:+$NO_PROXY,}localhost,127.0.0.1"
  export no_proxy="$NO_PROXY"
  export UV_PYTHON="${UV_PYTHON:-3.12}"
  UV_PROJECT_ENVIRONMENT="$dir" uv sync -q --frozen --no-install-project --group agent --group gate ||
    die "uv could not make the Python environment in $dir"
  export PATH="$dir/bin:$PATH"
  # shellcheck disable=SC2034 # read by who sources this
  ENGINE_PYTHON="$dir/bin/python"
}
