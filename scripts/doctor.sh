#!/usr/bin/env bash
# `make doctor` (product round P1): what this machine has, what is missing and
# the command that fixes it. Changes nothing: no file, no image, no container
# stays. One line per check — ok, missing or warn — then where the model can run
# and the settings `make start` would choose. Exit 0 only when nothing that is
# needed is missing.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=doctor
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
n_missing=0
ok() { printf 'ok       %s\n' "$*"; }
missing() { # $1 = what, $2 = the command or step that fixes it
  n_missing=$((n_missing + 1))
  printf 'missing  %s\n         -> %s\n' "$1" "$2"
}
warn() { printf 'warn     %s\n         -> %s\n' "$1" "$2"; }

# --- the tools ---------------------------------------------------------------------
case "$(uname -s)" in
  Darwin) how="brew install" ;;
  *) if command -v apt-get > /dev/null; then how="sudo apt-get install -y"; else how="install with your package manager:"; fi ;;
esac
for tool in git make curl; do
  if command -v "$tool" > /dev/null; then ok "$tool"; else missing "$tool" "$how $tool"; fi
done
# --fail-with-body, which the bring-up uses to show a refusal
version="$(curl --version 2> /dev/null | sed -n '1s/^curl \([0-9]*\)\.\([0-9]*\).*/\1 \2/p')"
read -r major minor <<< "${version:-0 0}"
[ $((major * 100 + minor)) -ge 776 ] || missing "curl 7.76 or newer (here: $major.$minor)" "$how curl"

up=0
if [ -z "$RUNTIME" ]; then
  missing "a container runtime" "install Docker (https://docs.docker.com/engine/install/) or Podman (https://podman.io/docs/installation)"
elif ! "$RUNTIME" info > /dev/null 2>&1; then
  missing "$(basename "$RUNTIME") is installed but does not answer" \
    "start it (Docker Desktop, or: sudo systemctl start docker); if it runs, let your user use it: sudo usermod -aG docker \$USER, then log in again"
else
  up=1
  ok "$("$RUNTIME" --version | head -1)"
  # lane G, A-9: Podman was never run here, and it is what every command takes where both are
  if [[ "$(basename "$RUNTIME")" = podman ]] && docker info > /dev/null 2>&1; then
    warn "Podman and Docker are both here, and Podman is taken" "for Docker, which this was tried with: export RUNTIME=docker"
  fi
  # compose files here use !reset and !override
  compose="$("$RUNTIME" compose version --short 2> /dev/null | tail -1 | tr -d v)"
  IFS=. read -r major minor _ <<< "$compose"
  major="${major//[!0-9]/}" minor="${minor//[!0-9]/}"
  if [ -z "$major" ]; then
    missing "compose" "install the compose plugin: https://docs.docker.com/compose/install/"
  elif [ "$major" -lt 2 ] || { [ "$major" -eq 2 ] && [ "${minor:-0}" -lt 24 ]; }; then
    missing "compose 2.24 or newer (here: $compose)" "update the compose plugin: https://docs.docker.com/compose/install/"
  else
    ok "compose $compose"
  fi
  case "$(basename "$RUNTIME")" in
    docker) "$RUNTIME" buildx version > /dev/null 2>&1 && ok "buildx" \
      || missing "the buildx plugin (the image builds use BuildKit)" "install docker-buildx-plugin: https://docs.docker.com/engine/install/" ;;
  esac
  other="$(other_checkout)"
  [ -z "$other" ] || missing "the swarm of another checkout uses this machine: $other" \
    "make -C '$(dirname "$other")' stop, then: make -C '$(dirname "$other")' compose ARGS=\"--profile '*' down\" (its data stays)"
fi

# --- where the model can run ----------------------------------------------------------
mode="$(chosen MODEL_SERVER)" why="you chose it" vram=0
gpu_in_container() { # by test, with an image that is here already; doctor pulls nothing
  local image
  for image in "$AGENT_TAG" "$("$RUNTIME" images -q 2> /dev/null | head -1)"; do
    [ -n "$image" ] && "$RUNTIME" image inspect "$image" > /dev/null 2>&1 || continue
    "$RUNTIME" run --rm --network none --gpus all --entrypoint nvidia-smi "$image" \
      --query-gpu=memory.free --format=csv,noheader,nounits 2> /dev/null | sort -rn | head -1
    return
  done
  # no image yet: what the runtime says of itself; `start` tries it for real
  "$RUNTIME" info 2> /dev/null | grep -qi nvidia \
    && nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2> /dev/null | sort -rn | head -1
}
own_ollama() { # the machine's own Ollama, and one a container can reach
  ! running ollama || return 1
  curl -sf --noproxy '*' -m 3 -o /dev/null http://localhost:11434/api/tags || return 1
  [ "$(uname -s)" != Darwin ] || return 0
  gateway="$("$RUNTIME" network inspect bridge 2> /dev/null | sed -n 's/.*"[Gg]ateway": *"\([0-9.]*\)".*/\1/p' | head -1)"
  gateway="${gateway:-172.17.0.1}"
  curl -sf --noproxy '*' -m 3 -o /dev/null "http://$gateway:11434/api/tags" && return 0
  deaf=1
  return 1
}
deaf=0
if [ "$up" = 1 ]; then
  if command -v nvidia-smi > /dev/null; then
    vram="$(gpu_in_container)" vram="${vram//[!0-9]/}"
    if [ "${vram:-0}" -gt 0 ]; then
      ok "an NVIDIA GPU a container can use, $vram MB free"
      [ -n "$mode" ] || { mode=container-nvidia why="a container can use the GPU"; }
    elif nvidia-smi -L 2> /dev/null | grep -q GPU; then
      warn "an NVIDIA GPU is here, but no container can use it" \
        "install the NVIDIA Container Toolkit: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"
    fi
  fi
  if [ -z "$mode" ] && own_ollama; then
    mode=host why="an Ollama runs on this machine"
    ok "an Ollama on this machine, reachable from containers"
  elif [ "$deaf" = 1 ]; then
    warn "an Ollama runs on this machine, but containers cannot reach it" \
      "stop it (port 11434 is needed), or let it listen where containers reach it: OLLAMA_HOST=$gateway in its service, and in deploy/.env MODEL_SERVER=host, MODEL_SERVER_HOST=$gateway, OLLAMA_API_BASE=http://$gateway:11434"
  fi
fi
[ -n "$mode" ] || { mode=container why="neither a usable GPU nor an Ollama here: the processor"; }
case "$mode" in
  container | container-nvidia | host) ;;
  remote)
    why="on $(chosen MODEL_SSH), by an SSH tunnel" vram=0
    if [ "$up" = 1 ]; then
      far="$(./scripts/model_remote.sh look 2>&1)" rc=$?
      case "$rc" in
        0) ok "the machine with the model lets the tunnel in"
          vram="$(awk -F '\t' '$1 == "gpu" { print $4 }' <<< "$far" | sort -rn | head -1)" vram="${vram//[!0-9]/}" vram="${vram:-0}"
          serves="$(curl -sf --noproxy '*' -m 10 "$(ollama_url)/v1/models" 2> /dev/null | tr ',{' '\n\n' | sed -n 's/.*"id" *: *"\([^"]*\)".*/\1/p' | printable | tr '\n' ' ')"
          [ -z "$serves" ] || ok "it serves: ${serves% }" ;;
        3) ok "the machine with the model: make start connects it first" ;;
        *) missing "the machine with the model does not answer: $(tail -1 <<< "$far")" "docs/MODELS.md, another machine; make start shows the line its authorized_keys needs" ;;
      esac
    fi ;;
  *) missing "MODEL_SERVER=$mode means nothing" "set it to container, container-nvidia, host or remote (deploy/.env or the shell)" ;;
esac

# --- which model ------------------------------------------------------------------------
KIND=processor ROOM=0 BEST="" NEXT="" choice="" picks="" more_disk=0
default_choice() { choice="$(field "$(model_row "$MODEL")" name) ($MODEL) — the product's default$1"; }
if [ "$up" = 1 ] && [ -f scripts/models_lib.sh ] && [ -f "$CATALOG" ]; then
  machine "$mode" "${vram:-0}"
  ok "this machine: $MACHINE"
  strongest
  best="$(field "$BEST" name)"
  if [ -n "$(chosen AIDER_MODEL)" ]; then
    now="$(model_now architect)" row="$(model_row "$(model_now architect)")"
    choice="$(field "$row" name)" choice="${choice:-$now} ($now)"
    if ours AIDER_MODEL && [ "$(env_value AIDER_MODEL)" = "$(chosen AIDER_MODEL)" ]; then choice="$choice — as chosen before (deploy/.env)"; else choice="$choice — you chose it"; fi
    # what the choice itself takes of a card is there for the next one
    if served_here architect && [ "$(field "$BEST" strength)" -gt "$(field "$row" strength | grep . || echo 0)" ] \
      && [ "$KIND" != processor ] && [ "$KIND" != elsewhere ]; then
      choice="$choice. A stronger one fits: make model-use NAME=$best"
    fi
  elif [ "$(chosen MODEL_AUTO)" = 0 ]; then default_choice "; MODEL_AUTO=0 switches the choosing off"
  elif [ "$KIND" = processor ]; then default_choice ", on the processor: a larger one is slower still"
  elif [ "$KIND" = elsewhere ]; then default_choice ": the machine with the model server was not measured"
  else
    picks=1
    if ! curl -sf --noproxy '*' -m 5 "$(ollama_url)/api/tags" 2> /dev/null | grep -qF "\"$(field "$BEST" tag)\""; then
      more_disk=$(($(field "$BEST" bytes) / 1000000000 + 1))
    fi
  fi
fi

# --- memory and disk -----------------------------------------------------------------------
if [ "$up" = 1 ]; then
  # what the runtime has: on a Mac that is its virtual machine
  bytes="$("$RUNTIME" info --format '{{.MemTotal}}' 2> /dev/null || "$RUNTIME" info --format '{{.Host.MemTotal}}' 2> /dev/null)"
  bytes="${bytes//[!0-9]/}"
  gb=$((${bytes:-0} / 1000000000))
  # measured here: the containers take about 3 GB, the 9B model with its window 7 to 8
  need=8
  [ "$mode" != container ] || need=12
  [ "$mode" != remote ] || need=4 # the model is not here
  if [ "$gb" -ge "$need" ]; then ok "memory: $gb GB for containers, $need needed"
  else missing "memory: $gb GB for containers, $need needed" "give the runtime more (Docker Desktop: Settings, Resources), or run the model elsewhere (MODEL_SERVER)"
  fi

  # what is not here yet, in GB unpacked with the layers it comes in; plus 5 to work in
  need=5
  absent() { # $1 = GB, $2 = an image of deploy/images.lock without its version, or of ours
    local ref
    ref="$(awk -F '\t' -v name="$2:" 'index($1, name) == 1 { print $1 "@" $2 }' deploy/images.lock | head -1)"
    "$RUNTIME" image inspect "${ref:-$2}" > /dev/null 2>&1 || need=$((need + $1))
  }
  absent 3 "$AGENT_TAG"
  absent 2 "$INGEST_TAG"
  absent 1 swarm-relay:dev
  absent 2 pgvector/pgvector
  absent 2 apicurio/apicurio-registry
  absent 2 chrislusf/seaweedfs
  absent 1 openbao/openbao
  absent 1 data.forgejo.org/forgejo/forgejo
  if [ "$mode" = remote ]; then absent 1 swarm-tunnel:dev
  elif [ "$mode" != host ]; then
    absent 13 ollama/ollama
    # with a card the weights are those of the choice, which are not here yet
    [ "$more_disk" -gt 0 ] || "$RUNTIME" volume inspect deploy_ollama > /dev/null 2>&1 || need=$((need + 6))
  fi
  free="$(disk_free)"
  small=6
  ! "$RUNTIME" volume inspect deploy_ollama > /dev/null 2>&1 || small=0 # the default, as 4.4 counts it
  case "$mode" in host | remote) more_disk=0 small=0 ;; esac # not on this disk, or that Ollama's own
  if [ -n "$picks" ] && [ "$(field "$BEST" tag)" != "$MODEL" ] && [ "$free" -lt $((need + more_disk)) ]; then
    warn "$best fits the graphics memory and not the disk: $free GB free, $((need + more_disk)) needed" \
      "free some and make model-use NAME=$best; until then it is the product's default"
    BEST="$(model_row "$MODEL")" best="$(field "$BEST" name)" more_disk="$small"
  elif [ -n "$picks" ] && [ "$(field "$BEST" tag)" = "$MODEL" ]; then more_disk="$small"; fi
  need=$((need + more_disk))
  if [ "$free" -ge "$need" ]; then ok "disk: $free GB free, about $need needed"
  else missing "disk: $free GB free, about $need needed" "free some: make disk-usage shows what containers take, make clean removes what nothing uses"
  fi
fi

# --- the ports -------------------------------------------------------------------------------
# Forgejo's SSH: the swarm itself never uses it, and 2222 is often a machine's own SSH
# server (every GitHub codespace's). Unless you chose the port, a taken one is not missing:
# the next free one is taken
[ -n "${FORGEJO_SSH_PORT:-}" ] || unset FORGEJO_SSH_PORT # empty is no choice
ssh_port="$(chosen FORGEJO_SSH_PORT)" ssh_moved="" busy=""
ssh_now="$("$RUNTIME" port "$(service forgejo)" 22 2> /dev/null | sed -n '1s/.*://p')" # where it is
taken() { [ "$1" != "$ssh_now" ] && reach "$1"; }
if [ -n "$ssh_port" ] && { [ -n "${FORGEJO_SSH_PORT:-}" ] || ! ours FORGEJO_SSH_PORT; }; then
  ! taken "$ssh_port" || busy="$ssh_port (Forgejo's SSH, FORGEJO_SSH_PORT)"
elif taken "${ssh_port:-2222}"; then
  for port in $(seq 2222 2242); do
    taken "$port" || { ssh_moved="$port"; break; }
  done
  if [ -n "$ssh_moved" ]; then ok "port ${ssh_port:-2222} is another program's: Forgejo's SSH goes to $ssh_moved"
  else busy="2222 to 2242 (Forgejo's SSH, FORGEJO_SSH_PORT)"
  fi
fi
while read -r port service what; do
  [ "$service $mode" != "ollama host" ] || continue # the machine's own Ollama has it
  reach "$port" || continue
  running "$service" || busy="$busy${busy:+, }$port ($what)"
done << 'E'
5432 postgres Postgres
4222 nats NATS
8222 nats NATS
8081 apicurio Apicurio
6379 valkey Valkey
8333 seaweedfs SeaweedFS
8200 openbao OpenBao
11434 ollama Ollama
3000 forgejo Forgejo
E
if [ -z "$busy" ]; then ok "ports: none that is needed is taken"
else missing "ports in use by another program: $busy" "stop that program (find it: sudo lsof -i :<port>; without sudo a program of root is not shown)"
fi

# --- the outside sources ----------------------------------------------------------------------
proxy="$(chosen FETCH_PROXY)" ca="$(chosen FETCH_CA)"
case "$proxy" in
  *@*) missing "FETCH_PROXY has a user or a password in it" "none is taken: it would show in process lists"; proxy="" ;;
esac
refused=()
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
sources="registry-1.docker.io/v2/ ghcr.io/v2/ gcr.io/v2/ data.forgejo.org/v2/ deb.debian.org/debian/dists/trixie/InRelease pypi.org/simple/pip/ files.pythonhosted.org/ registry.npmjs.org/npm/latest registry.ollama.ai/v2/"
for source in $sources; do # all at once
  { # as a build will ask: through FETCH_PROXY or directly, whatever this shell has.
    # Any answer will do: a registry says 401 to a stranger
    unset HTTPS_PROXY https_proxy HTTP_PROXY http_proxy ALL_PROXY all_proxy SSL_CERT_FILE SSL_CERT_DIR CURL_CA_BUNDLE
    if [ -n "$proxy" ]; then set -- -x "$proxy"; else set --; fi
    [ -z "$ca" ] || set -- "$@" --cacert "$ca"
    curl -s -o /dev/null -m 20 "$@" "https://$source" || touch "$tmp/${source%%/*}"
  } &
done
wait
for source in $sources; do [ ! -e "$tmp/${source%%/*}" ] || refused+=("${source%%/*}"); done
if [ ${#refused[@]} -eq 0 ]; then
  ok "outside sources: $(wc -w <<< "$sources" | tr -d ' ') of $(wc -w <<< "$sources" | tr -d ' ') answer${proxy:+ through $proxy}"
else
  fix="let this machine reach them (what each is for: docs/USER_GUIDE.md)"
  [ -n "$proxy" ] || [ -z "${HTTPS_PROXY:-${https_proxy:-}}" ] \
    || fix="this shell has a proxy; give it to the builds: make start FETCH_PROXY=\"\$HTTPS_PROXY\" (docs/USER_GUIDE.md, behind a proxy)"
  missing "outside sources that do not answer: ${refused[*]}" "$fix"
fi

# --- what it would choose -------------------------------------------------------------------------
if [ "$(uname -s)" = Darwin ] && [ "$mode" = host ]; then
  vram=$(($(sysctl -n hw.memsize 2> /dev/null || echo 0) / 1048576 * 2 / 3)) # shared with the processor
fi
fits=""
while read -r tier needs; do # agent/capacity.py's table
  [ "${vram:-0}" -lt "$((${needs//_/}))" ] || fits="$fits $tier"
done <<< "$(sed -n 's/^    "\([a-z0-9-]*\)": \([0-9_]*\),$/\1 \2/p' agent/capacity.py)"
echo
echo "model: $mode — $why; fits:${fits:- cpu-only (a 9B model on the processor: a small task takes 10 to 25 minutes)}"
[ -z "$picks" ] || choice="$best ($(field "$BEST" tag)) — the strongest that fits: it needs $(need_mb "$BEST") MiB of $ROOM"
if [ -n "$choice" ]; then
  echo "choice: $choice"
  echo "  fits here: $(fitting | cut -f 1 | tr '\n' ' ')(make models)"
  if [ -n "$NEXT" ]; then echo "  the next stronger one, $(field "$NEXT" name), needs $(need_mb "$NEXT") MiB; here are $ROOM"
  elif [ "$KIND" = gpu ] || [ "$KIND" = mac ]; then echo "  nothing in the catalogue is stronger"; fi
fi
echo "settings:"
[ -n "$(chosen MODEL_SERVER)" ] || echo "  MODEL_SERVER=$mode"
[ -n "$(chosen AGENT_IMAGE)" ] || echo "  AGENT_IMAGE=$AGENT_TAG"
if [ -n "$picks" ]; then # written down also when it is the default: the next start finds it chosen
  echo "  AIDER_MODEL=ollama/$(field "$BEST" tag)"
  # the numbers are for this window; Ollama's own choice depends on the card
  [ -n "$(chosen OLLAMA_CONTEXT_LENGTH)" ] || echo "  OLLAMA_CONTEXT_LENGTH=$(field "$BEST" window)"
fi
[ -z "$ssh_moved" ] || echo "  FORGEJO_SSH_PORT=$ssh_moved"
echo "  (make start writes these and its time limits to deploy/.env; what you set there stays)"
echo
if [ "$n_missing" -gt 0 ]; then
  echo "doctor: $n_missing thing(s) missing"
  exit 1
fi
echo "doctor: nothing missing — make start"
