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
printable() { LC_ALL=C tr -cd ' -~\n'; } # what another machine or program said, for a terminal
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
  # with quotes where the value is empty: compose takes `NAME= # …` for the value "# …"
  { [ -z "$rest" ] || printf '%s\n' "$rest"; echo "$1=${2:-\"\"} # make start"; } > deploy/.env
}
keep_setting() { # $1 = name: what the shell or the make command line says is remembered,
  # unless deploy/.env has a line of the user's own
  [ -z "${!1:-}" ] || ! ours "$1" || put_setting "$1" "${!1}"
}
ours() { # the line of this name in deploy/.env is one the product wrote, or there is none
  ! in_env_file "$1" || grep -E "^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=" deploy/.env | tail -n 1 | grep -q ' # make start$'
}
# A user's shell may hold the addresses of a project of their own: DATABASE_URL would get the
# swarm's tables, FORGEJO_URL its administrator's password (A5d). The swarm's services are here
own_addresses() {
  local name had=""
  for name in DATABASE_URL NATS_URL VALKEY_URL OPENBAO_ADDR OPENBAO_TOKEN APICURIO_URL FORGEJO_URL; do
    [ -z "${!name:-}" ] || had="$had, $name"
    unset "$name"
  done
  [ -z "$had" ] || say "not used here, the swarm has its own: ${had#, } (from your shell)"
}
key_stays_here() { # a key goes to the secret store of this machine, wherever OPENBAO_ADDR points
  local here='^(http://(localhost|127\.0\.0\.1):[0-9]+/?)?$'
  [[ "${OPENBAO_ADDR:-}" =~ $here ]] || {
    say "not used here, the swarm has its own: OPENBAO_ADDR (from your shell)"
    unset OPENBAO_ADDR
  }
  unset OPENBAO_TOKEN # of that project, or 4.4's, which everybody knew
}
# is something listening on this machine's port?
reach() { (exec 3<> "/dev/tcp/127.0.0.1/$1") 2> /dev/null; }

disk_free() { # GB free where images and volumes go: on the fuller disk, where they are two
  local root also="" one free least=""
  root="$("$RUNTIME" info --format '{{.DockerRootDir}}' 2> /dev/null)"
  [ -d "$root" ] || root=. # a Mac: inside the virtual machine; its disk file is here
  # Docker 29 leaves the images to containerd, which has a root of its own when it is a
  # service of the machine and not Docker's own
  case "$("$RUNTIME" info --format '{{.DriverStatus}}' 2> /dev/null)" in
    *io.containerd.snapshotter*)
      if [ ! -d "$root/containerd/daemon" ]; then
        also="$(ps -eo args 2> /dev/null | sed -n 's/^[^ ]*containerd .*--root[= ]\([^ ]*\).*/\1/p' | head -1)"
        [ -n "$also" ] || also="$(sed -n "s/^root *= *[\"']\([^\"']*\)[\"'].*/\1/p" /etc/containerd/config.toml 2> /dev/null | head -1)"
        also="${also:-/var/lib/containerd}"
      fi ;;
  esac
  for one in "$root" "$also"; do
    [ -n "$one" ] && [ -d "$one" ] || continue
    free="$(df -Pk "$one" 2> /dev/null | awk 'NR == 2 { print int($4 / 1000000) }')"
    [ -z "$free" ] || { [ -n "$least" ] && [ "$least" -le "$free" ]; } || least="$free"
  done
  echo "$least"
}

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
  own_addresses > /dev/null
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
  local token=(--env-file "$SECRETS/openbao/agents.env") # reads the bot's lease (A5b)
  # before the first `make start` of this version the store that runs is 4.4's, with 4.4's token
  [ -s "${token[1]}" ] || token=(-e OPENBAO_TOKEN=dev-root)
  shift
  repo_env
  "$RUNTIME" run --rm -i --network deploy_swarm-internal --cap-drop ALL \
    --security-opt no-new-privileges=true \
    -e DATABASE_URL=postgres://postgres:dev@postgres:5432/swarm \
    -e OPENBAO_ADDR=http://openbao:8200 "${token[@]}" \
    -e FORGEJO_URL=http://forgejo:3000 \
    -e "FORGEJO_OWNER=$(active_owner)" -e "FORGEJO_REPO=$(active_repo)" \
    ${REPO_ENV[@]+"${REPO_ENV[@]}"} ${IN_ENV[@]+"${IN_ENV[@]}"} "$image" "$@"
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
admin() ( # a subshell: what is added to IN_ENV is gone after it
  IN_ENV+=(-e "HOSTED_ENGINES=$(chosen HOSTED_ENGINES)") # lane B: their labels (engine:claude, engine:codex)
  in_image "$AGENT_TAG" python scripts/forgejo_admin.py "$@" < "$SECRETS/swarm-admin.token"
)
# The active repository's own checks, once, on the untouched integration, in its image,
# sealed as an agent's gate is. Sets base (the commit), green (green | red) and gate
# (why it is red); 1 when nothing could be checked, and gate says why
check_base() {
  local dir nonce size limit line ran
  gate="the copy could not be read back"
  dir="$(mktemp -d)"
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader \
    GIT_CONFIG_VALUE_0="Authorization: token $(cat "$SECRETS/swarm-admin.token")" \
    no_proxy=localhost NO_PROXY=localhost \
    git clone -q --branch integration "http://localhost:3000/$(active_owner)/$(active_repo).git" "$dir/base" \
    || { rm -rf "${dir:?}"; return 1; }
  base="$(git -C "$dir/base" rev-parse HEAD)"
  profile_text="$(git -C "$dir/base" show HEAD:.swarm/checks.toml 2> /dev/null)"
  services_of "$dir/base" || { rm -rf "${dir:?}"; return 1; } # lane D: what runs beside the checks
  git -C "$dir/base" bundle create -q "$dir/bundle" HEAD refs/heads/integration
  nonce="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  size="$(chosen SANDBOX_TMPFS_SIZE)" limit="$(chosen QUALITY_CHECK_TIMEOUT_S)"
  mkdir -p "$LOGS"
  # shellcheck disable=SC2016 # expanded inside the container
  { echo "$nonce"; cat "$dir/bundle"; } | "$RUNTIME" run --rm -i --init --network none --read-only \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs "/tmp:size=${size:-4g}" --tmpfs /home/swarm:size=1g \
    -e "QUALITY_CHECK_TIMEOUT_S=${limit:-300}" ${BESIDE[@]+"${BESIDE[@]}"} "$AGENT_IMAGE" bash -c '
      IFS= read -r nonce
      cat > /tmp/bundle && git clone -q --branch integration /tmp/bundle /tmp/repo && rm /tmp/bundle || exit 1
      exec python -m agent.gate_entry --repo /tmp/repo --base "$1" <<< "$nonce"' _ "$base" \
    > "$LOGS/base-gate.log" 2>&1
  ran="${PIPESTATUS[1]}"
  rm -rf "${dir:?}"
  # 125: the runtime could not start it, so nothing was checked
  [ "$ran" != 125 ] || { gate="$AGENT_IMAGE does not start: $(tail -1 "$LOGS/base-gate.log")"; return 1; }
  line="$(sed -n "s/^SWARM-GATE-RESULT $nonce //p" "$LOGS/base-gate.log" | tail -1)"
  gate="the checks did not end (a time limit?); $LOGS/base-gate.log" green=red
  if [ -n "$line" ]; then
    gate="$("$RUNTIME" run --rm -i --network none "$AGENT_TAG" python -c '
import json, sys
r = json.load(sys.stdin)
if r["green"]:
    print("green")
else:
    stage = "full" if r["stage2_ms"] is not None else "types" if r["types_ms"] is not None else "setup"
    print("red in the stage", stage)
    print("\n".join("  | " + x[:160] for x in r["output"].strip().splitlines()[-15:]))' <<< "$line")"
    [ "$gate" != green ] || green=green
  fi
}

# --- the model (PHC-fit round, A1; docs/MODELS.md) ------------------------------------------
OLLAMA_V1=http://ollama:11434/v1 # the model server for whoever speaks OpenAI's way
bare() { local v="${1#ollama_chat/}"; echo "${v#ollama/}"; } # the tag in an engine's name for it
model_now() { # $1 = architect | editor | review: the tag that works in that role now
  local v
  v="$(chosen AIDER_MODEL)" v="$(bare "${v:-$MODEL}")"
  case "$1" in
    editor) set -- "$(chosen AIDER_EDITOR_MODEL)" ;;
    review) set -- "$(chosen VERIFIER_MODEL)" ;;
    *) set -- "" ;;
  esac
  [ -z "$1" ] || v="$(bare "$1")"
  echo "$v"
}
served_here() { # $1 = architect | editor | review: does Ollama serve that role? openai/… is another
  # server's (vLLM), and a role that names no model asks where the engine does
  local v
  case "$1" in editor) v="$(chosen AIDER_EDITOR_MODEL)" ;; *) v="" ;; esac
  if [ "$1" = review ] && [ -n "$(chosen VERIFIER_API_BASE)" ]; then
    [ "$(chosen VERIFIER_API_BASE)" = "$OLLAMA_V1" ]
    return
  fi
  case "${v:-$(chosen AIDER_MODEL)}" in openai/*) return 1 ;; esac
}

# how fast it is here
time_limit() { # $1, $2 = tokens a second it reads and writes: seconds for one engine run
  local run
  # One engine run reads some 40,000 tokens and writes 8,000 (measured on small tasks,
  # 2026-12). The code's default of 1800 s holds where that fits; where it does not,
  # the limit is that time, in steps of ten minutes, two hours at most.
  run="$(awk -v p="$1" -v o="$2" 'BEGIN {
    if (p <= 0 || o <= 0) { print 7200; exit }
    s = 600 * int((40000 / p + 8000 / o) / 600 + 0.999); print (s > 7200 ? 7200 : s) }')"
  echo "$run"
}
write_limits() { # $1 = time_limit's answer: into deploy/.env, where nothing is chosen
  [ "$1" -gt 1800 ] || return 0
  [ -n "$(chosen TASK_TIMEOUT_S)" ] || add_setting TASK_TIMEOUT_S "$1"
  # two runs that hit the limit end the task; time spent waiting does not count
  [ -n "$(chosen MAX_TASK_WALL_S)" ] || add_setting MAX_TASK_WALL_S $((2 * $1))
  [ -n "$(chosen AIDER_TIMEOUT)" ] || add_setting AIDER_TIMEOUT "$1"
  # the checks share the processor with the model
  [ -n "$(chosen QUALITY_CHECK_TIMEOUT_S)" ] || add_setting QUALITY_CHECK_TIMEOUT_S 900
}
forget_limits() { # those that were written for the model $LOCAL/speed is of, and no others:
  # one given to make start stands there with the same mark
  local prompt output run one
  [ -s "$LOCAL/speed" ] || return 0
  read -r prompt output _ < "$LOCAL/speed"
  run="$(time_limit "$prompt" "$output")"
  [ "$run" -gt 1800 ] || return 0
  for one in "TASK_TIMEOUT_S $run" "MAX_TASK_WALL_S $((2 * run))" "AIDER_TIMEOUT $run" "QUALITY_CHECK_TIMEOUT_S 900"; do
    if in_env_file "${one% *}" && ours "${one% *}" && [ "$(env_value "${one% *}")" = "${one#* }" ]; then drop_setting "${one% *}"; fi
  done
}
drop_setting() { # $1 = name: its lines leave deploy/.env
  local rest
  rest="$(grep -vE "^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=" deploy/.env 2> /dev/null || true)"
  { [ -z "$rest" ] || printf '%s\n' "$rest"; } > deploy/.env
}
mode_key() { # $1 = mode: with the machine, where it can be another one
  case "$1" in remote) echo "remote=$(chosen MODEL_SSH)" ;; *) echo "$1" ;; esac
}
measured() { # $1 = mode_key, $2 = tag: $LOCAL/speed is of them ("<reads> <writes> <mode> [<tag>]")
  local mode tag
  [ -s "$LOCAL/speed" ] && read -r _ _ mode tag < "$LOCAL/speed" || return 1
  [ "$mode" = "$1" ] && [ "${tag:-$MODEL}" = "$2" ]
}
measure_model() { # $1 = mode, $2 = tag (else the engine's): how fast it is here, and time
  # limits that fit it
  local tag="${2:-}" url words answer prompt output
  if [ -z "$tag" ]; then
    served_here architect || { say "$(chosen AIDER_MODEL) is another server's: not measured"; return 0; }
    tag="$(model_now architect)"
  fi
  url="$(ollama_url)"
  set -- "$(mode_key "$1")"
  if ! measured "$1" "$tag"; then
    say "measuring the model (a minute or two on a processor)"
    words="$(for i in $(seq 120); do printf 'line %d of a text to read. ' "$i"; done)"
    answer="$(curl -sf --noproxy '*' -m 1200 "$url/api/generate" -d "{\"model\":\"$tag\",
      \"prompt\":\"$words Write a short story about it.\",\"stream\":false,\"options\":{\"num_predict\":48}}")" \
      || die "the model did not answer: $RUNTIME logs $(service ollama)"
    number() { sed -n "s/.*\"$1\":\([0-9]*\).*/\1/p" <<< "$answer"; }
    rate() { awk -v n="$(number "$1_count")" -v ns="$(number "$1_duration")" 'BEGIN { printf "%.1f", ns ? n * 1e9 / ns : 0 }'; }
    forget_limits
    # measured again when the mode or the model changes
    [ "$tag" != "$MODEL" ] || tag=""
    mkdir -p "$LOCAL"
    echo "$(rate prompt_eval) $(rate eval) $1${tag:+ $tag}" > "$LOCAL/speed"
  fi
  read -r prompt output _ < "$LOCAL/speed"
  say "the model reads $prompt and writes $output tokens a second"
  write_limits "$(time_limit "$prompt" "$output")"
}
if [ -f scripts/models_lib.sh ]; then
  # shellcheck source=scripts/models_lib.sh
  . scripts/models_lib.sh
fi

# Several repositories at once (lane C). Without the file, one at a time, as in 4.4:
# these are its answers then
REPO_ENV=()
several() { false; }
use_repo() { [ -z "${REPO:-}" ] || die "REPO=: scripts/repos_lib.sh is missing"; }
tasks_under_way() { # as 4.4: every task there is
  "$RUNTIME" exec "$(service postgres)" psql -U postgres -d swarm -tAc \
    "SELECT count(*) FROM tasks WHERE status IN ('pending', 'claimed', 'escalated')"
}
for nothing in repos_prepare repos_start repos_wait repos_line more_workers each_gate repo_key repo_env repos_map repos_compose become_first; do
  eval "$nothing() { :; }"
done
worker_of() { echo "agent-$2"; }
opt_ins() { # the engines and the chats that somebody turned on: anew where they run
  if running mini-engine; then logged engines make --no-print-directory engines; fi
  if running codex-engine; then logged codex make --no-print-directory codex-engine; fi
  # lane C: a chat's task names its repository
  if running chat-ingress; then logged chat compose "--profile chat up -d --no-deps chat-ingress"; fi
}
readers() { # what else reads the first repository's settings, started anew where it runs
  opt_ins
  local role
  for role in backend frontend review triage; do # lane B: the agents of the api tier
    ! running "api-agent-$role" || { ./scripts/api_tier.sh renew || exit 1; break; }
  done
  if running pack-runner; then env -u FORGEJO_REPO -u FORGEJO_OWNER ./scripts/pack.sh runner; fi
}
is_address() { case "$1" in http://* | https://*) ;; *) return 1 ;; esac }
own_git() { # as 4.4: a public address, without a login
  shift
  OWN_ERR="$(LC_ALL=C git -c credential.helper= "$@" 2>&1 > /dev/null)"
}
note_source() { printf '%s\n' "$2" > "$LOCAL/repos/$1"; }
note_commit() { :; }
no_login() { echo "(${OWN_ERR% })"; }
# without lane D's file there are no services beside the checks
BESIDE=() SERVICES_AT="$LOCAL/services" SERVICES_CHANGED=""
services_of() { :; }
services_for() { :; }
services_settle() { :; }
services_none() { :; }
# shellcheck source=scripts/services_lib.sh
if [ -f scripts/services_lib.sh ]; then . scripts/services_lib.sh; fi
# shellcheck source=scripts/repos_lib.sh
if [ -f scripts/repos_lib.sh ]; then . scripts/repos_lib.sh; fi
# shellcheck source=scripts/source_lib.sh
if [ -f scripts/source_lib.sh ]; then . scripts/source_lib.sh; fi
