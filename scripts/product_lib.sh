#!/usr/bin/env bash
# Shared by the user's commands (product round P1): scripts/doctor.sh, start.sh,
# add_repo.sh, task.sh, status.sh, results.sh and stop.sh. Sourced, not run.
#
# The user's machine has a container runtime with compose, git, make, bash and
# curl, plus what every Linux and macOS has (coreutils, sed, awk, grep, tar).
# Whatever else a command needs — Python, jq — runs in the product's own images.
# Works with bash 3.2, the one a Mac has.
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
AGENT_TAG=swarm-agent:dev
INGEST_TAG=swarm-ingest:dev
SECRETS=deploy/.secrets
LOCAL=deploy/.local # git-ignored: what `start` measured, where each repository came from
LOGS="$LOCAL/logs"
MODEL="maxwell1500/ornith-9b:Q4_K_M"
EMBED="${EMBED_MODEL:-all-minilm}"
ME="${ME:-swarm}"
# the commands talk to this machine's own ports; a proxy in the shell is not asked for them
no_proxy="${no_proxy:-${NO_PROXY:-}}"
case ",$no_proxy," in
  ",*," | *,localhost,*127.0.0.1,*) ;; # `*` counts only alone: no proxy at all
  *) no_proxy="localhost,127.0.0.1${no_proxy:+,$no_proxy}" ;;
esac
NO_PROXY="$no_proxy"
export no_proxy NO_PROXY

say() { echo "$ME: $*"; }
die() { echo "$ME: $*" >&2; exit 1; }
fetch_flags() { # what a machine behind a proxy hands to a build, one word a line -> FETCH
  local line inputs
  FETCH=()
  inputs="$(./scripts/runtime_inputs.sh build)" || exit 1
  while IFS= read -r line; do [ -z "$line" ] || FETCH+=("$line"); done <<< "$inputs"
}
logged() { # $1 = log name, rest = command; its output goes to the log
  local log="$LOGS/$1.log"
  shift
  mkdir -p "$LOGS"
  "$@" > "$log" 2>&1 < /dev/null || { tail -15 "$log" >&2; die "failed: $* — $log"; }
}
env_value() { ./scripts/dotenv_value.sh "$1"; } # what deploy/.env gives a name
chosen() { # $1 = name: the shell's value, else deploy/.env's
  if [ -n "${!1+set}" ]; then printf '%s' "${!1}"; else env_value "$1"; fi
}
in_env_file() { grep -qE "^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=" deploy/.env 2> /dev/null; }
add_setting() { # $1 = name, $2 = value: only where deploy/.env gives the name no value
  [ -z "$(env_value "$1")" ] || return 0
  [ -z "$(tail -c 1 deploy/.env 2> /dev/null)" ] || echo >> deploy/.env # a last line without its end
  echo "$1=$2 # make start" >> deploy/.env
}
put_setting() { # $1 = name, $2 = value: replaces the name's lines, unless they say so already
  local rest
  if in_env_file "$1" && [ "$(env_value "$1")" = "$2" ]; then return 0; fi
  rest="$(grep -vE "^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=" deploy/.env 2> /dev/null || true)"
  # written into the file that is there: it keeps its owner and mode
  { [ -z "$rest" ] || printf '%s\n' "$rest"; echo "$1=$2 # make start"; } > deploy/.env
}
keep_setting() { # $1 = name: what the shell or the make command line says is remembered,
  # unless deploy/.env has a line of the user's own
  [ -z "${!1:-}" ] || ! ours "$1" || put_setting "$1" "${!1}"
}
ours() { # the line of this name in deploy/.env is one the product wrote, or there is none
  ! in_env_file "$1" || grep -E "^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=" deploy/.env | tail -n 1 | grep -q ' # make start$'
}
# is something listening on this machine's port?
reach() { (exec 3<> "/dev/tcp/127.0.0.1/$1") 2> /dev/null; }

# Containers of this product, found by compose's own labels: a name can match a
# stranger's container.
service() { # $1 = service: the running container's id, or nothing
  "$RUNTIME" ps -q --filter label=com.docker.compose.project=deploy \
    --filter "label=com.docker.compose.service=$1" 2> /dev/null | head -1
}
running() { [ -n "$(service "$1")" ]; }
# The compose project is always `deploy`, so a second checkout would take the
# first one's containers and volumes over.
other_checkout() { # prints the other checkout's directory, if its containers are here
  local here ids dirs dir
  here="$(cd deploy && pwd -P)"
  ids="$("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy 2> /dev/null)"
  [ -n "$ids" ] || return 0
  # shellcheck disable=SC2086 # one id a word
  dirs="$("$RUNTIME" inspect --format \
    '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' $ids 2> /dev/null | sort -u)"
  while IFS= read -r dir; do
    if [ -n "$dir" ] && [ "$dir" != "$here" ]; then echo "$dir"; return 0; fi
  done <<< "$dirs"
}
ollama_url() { # the model server as this machine reaches it (scripts/model_server.sh)
  local base host port
  base="$(chosen OLLAMA_API_BASE)"
  if [ -z "$base" ] && [ "$(chosen MODEL_SERVER)" = host ]; then
    host="$(chosen MODEL_SERVER_HOST)" port="$(chosen MODEL_SERVER_PORT)"
    [ "${host:-host.docker.internal}" != host.docker.internal ] || host=localhost
    base="http://$host:${port:-11434}"
  fi
  echo "${base:-http://localhost:11434}"
}
need_started() {
  [ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
  "$RUNTIME" info > /dev/null 2>&1 || die "$RUNTIME does not answer: make doctor"
  local name
  for name in postgres openbao forgejo; do
    running "$name" || die "$name is not running: make start"
  done
  "$RUNTIME" image inspect "$AGENT_TAG" > /dev/null 2>&1 || die "$AGENT_TAG is not built: make start"
}
# A command in one of the product's images, on the swarm's network, with the
# active repository's settings; standard input is passed on.
in_image() { # $1 = image, rest = command; IN_ENV = more -e / -v flags
  local image="$1"
  shift
  "$RUNTIME" run --rm -i --network deploy_swarm-internal --cap-drop ALL \
    --security-opt no-new-privileges=true \
    -e DATABASE_URL=postgres://postgres:dev@postgres:5432/swarm \
    -e OPENBAO_ADDR=http://openbao:8200 -e OPENBAO_TOKEN=dev-root \
    -e FORGEJO_URL=http://forgejo:3000 \
    -e "FORGEJO_OWNER=$(active_owner)" -e "FORGEJO_REPO=$(active_repo)" \
    ${IN_ENV[@]+"${IN_ENV[@]}"} "$image" "$@"
}
active_owner() { local v; v="$(chosen FORGEJO_OWNER)"; echo "${v:-swarm}"; }
active_repo() { local v; v="$(chosen FORGEJO_REPO)"; echo "${v:-sandbox-repo}"; }
target_tag() { # the image name of a repository: lower case, single separators; two
  # repositories that differ only in what that loses get different names
  local name
  name="$(tr '[:upper:]' '[:lower:]' <<< "$1" | sed 's/[^a-z0-9][^a-z0-9]*/-/g; s/^-//; s/-$//')"
  [ "$name" = "$1" ] || name="$name-$(cksum <<< "$1" | cut -d' ' -f1)"
  echo "swarm-target-$name:dev"
}
# compose with this machine's settings (the Makefile's COMPOSE)
compose() { make --no-print-directory compose ARGS="$*"; }
# scripts/forgejo_admin.py as Forgejo's administrator, whose token goes in on
# standard input
admin() { in_image "$AGENT_TAG" python scripts/forgejo_admin.py "$@" < "$SECRETS/swarm-admin.token"; }
