#!/usr/bin/env bash
# MODEL_SERVER=remote (PHC-fit round, A2; docs/MODELS.md): the model on another machine that
# this one reaches by SSH.
#   model_remote.sh prepare  the tunnel's image, its key, and a first look; make start
#   model_remote.sh look     what that machine has and serves; make doctor. Changes nothing
#   model_remote.sh state    how the tunnel stands now; make status
#   model_remote.sh forget   the other machine's host key, when you know why it changed
# The key: MODEL_SSH_KEY names yours, once, and it is copied; without it one is made for this
# purpose alone, and what the other machine must be told is printed. It lives in
# deploy/.secrets/model-ssh (git ignores it) and in the volume of the tunnel's container.
# Works with bash 3.2.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME="${ME:-model}"
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
KEYS="$SECRETS/model-ssh" TUNNEL_TAG=swarm-tunnel:dev
target="$(chosen MODEL_SSH)" port="$(chosen MODEL_SERVER_PORT)"
port="${port:-11434}"
# what the key may do there, when it is one of ours: show the machine, and reach that port
# (sh, because the account's own shell may be another; no quote of its kind within)
LOOK="sh -c 'nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv,noheader,nounits 2>/dev/null; uname -s; sed -n \"s/^MemTotal: *//p\" /proc/meminfo 2>/dev/null || sysctl -n hw.memsize; getconf _NPROCESSORS_ONLN'"

named() {
  [ -n "$target" ] || die "MODEL_SERVER=remote needs MODEL_SSH=<user>@<machine>[:<port>] (deploy/.env)"
  [[ "$target" =~ ^[A-Za-z0-9_][A-Za-z0-9._-]*@[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]{1,5})?$ ]] \
    || die "MODEL_SSH=$target: <user>@<machine>, or <user>@<machine>:<port>, and nothing else"
  case "$port" in *[!0-9]*) die "MODEL_SERVER_PORT=$port: a number" ;; esac
}
in_tunnel() { # rest = a command in the tunnel's image, with the key
  "$RUNTIME" run --rm -i --cap-drop ALL --security-opt no-new-privileges=true \
    -v deploy_model-ssh:/ssh --entrypoint "$1" "$TUNNEL_TAG" "${@:2}"
}
over_ssh() { # one command there; $2 = a file for its standard input
  local machine="${target%:*}" at=22
  case "$target" in *:*) at="${target##*:}" ;; esac
  in_tunnel ssh -F /dev/null -T -i /ssh/key -p "$at" -o BatchMode=yes -o IdentitiesOnly=yes \
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/ssh/known_hosts \
    -o ConnectTimeout=15 -- "$machine" "$1" < "${2:-/dev/null}"
}
key() { # -> $KEYS/key, given or made; its copy in the volume
  local given
  mkdir -p "$KEYS" && chmod 700 "$SECRETS" "$KEYS"
  given="$(chosen MODEL_SSH_KEY)"
  if [ -n "$given" ]; then
    case "$given" in "~/"*) given="$HOME/${given#\~/}" ;; esac
    [ -f "$given" ] || die "MODEL_SSH_KEY=$given: no such file"
    cmp -s "$given" "$KEYS/key" || (umask 077 && cat "$given" > "$KEYS/key") || exit 1
    rm -f "$KEYS/ours"
  elif [ ! -s "$KEYS/key" ] || [ ! -e "$KEYS/ours" ]; then # none, or one that was the user's
    # made in the image: this machine may have no ssh-keygen
    (umask 077 && "$RUNTIME" run --rm --network none --tmpfs /tmp:mode=1777 --entrypoint sh "$TUNNEL_TAG" -c \
      'ssh-keygen -q -t ed25519 -N "" -C swarm-model -f /tmp/key && cat /tmp/key' > "$KEYS/key") \
      || { rm -f "$KEYS/key"; die "no key could be made"; }
    : > "$KEYS/ours"
  fi
  chmod 600 "$KEYS/key"
  # with compose's own labels, so that it is compose's and goes with the others
  "$RUNTIME" volume inspect deploy_model-ssh > /dev/null 2>&1 \
    || "$RUNTIME" volume create --label com.docker.compose.project=deploy --label com.docker.compose.volume=model-ssh \
      deploy_model-ssh > /dev/null || die "no volume for the key"
  "$RUNTIME" run --rm -i --network none --user 0 --entrypoint sh -v deploy_model-ssh:/ssh "$TUNNEL_TAG" -c \
    'cat > /ssh/new && { cmp -s /ssh/new /ssh/key && rm /ssh/new || mv /ssh/new /ssh/key; } \
     && chown -R 65534:65534 /ssh && chmod 700 /ssh && chmod 600 /ssh/key' < "$KEYS/key" \
    || die "the key could not be given to the tunnel"
}
public() { in_tunnel ssh-keygen -y -f /ssh/key < /dev/null; }
told() { # what to do there, once
  local made
  made="$(public)" || return 0
  echo "On $target, once, add this line to ~/.ssh/authorized_keys:"
  echo
  if [ -e "$KEYS/ours" ]; then
    printf 'restrict,port-forwarding,permitopen="127.0.0.1:%s",permitlisten="127.0.0.1:1",command="%s" %s swarm-model\n' \
      "$port" "${LOOK//\"/\\\"}" "${made% swarm-model}"
    echo
    echo "The key can then do two things there: reach the model server's port, and show what the machine has. (OpenSSH 7.8 or newer there.)"
  else echo "$made"; fi
}

image() {
  if [ -z "$("$RUNTIME" images -q "$TUNNEL_TAG" 2> /dev/null)" ] || [ -n "${REBUILD:-}" ]; then
    fetch_flags
    logged build-tunnel "$RUNTIME" build -f deploy/Containerfile.tunnel -t "$TUNNEL_TAG" . ${FETCH[@]+"${FETCH[@]}"}
  fi
}
public_key() { # for a machine that is made with it (scripts/cloud_model.sh): its file
  image
  key
  public > "$KEYS/key.pub" && [ -s "$KEYS/key.pub" ] && echo "$KEYS/key.pub"
}
run() { # $1 = one command there, $2 = the file for its standard input
  named
  over_ssh "$1" "${2:-/dev/null}"
}
drop() { # that machine's host key alone: a cloud gives its address to another one
  named
  local machine="${target##*@}"
  case "$machine" in *:22) machine="${machine%:22}" ;; *:*) machine="[${machine%:*}]:${machine##*:}" ;; esac
  in_tunnel ssh-keygen -q -f /ssh/known_hosts -R "$machine"
}
prepare() {
  named
  image
  key
  over_ssh "$LOOK" > /dev/null 2> "$LOGS/model-ssh.log" || {
    local why
    why="$(printable < "$LOGS/model-ssh.log" | tail -1)"
    echo "$ME: $target does not let the tunnel in: $why" >&2
    case "$why" in
      *"ermission denied"*) told >&2 ;;
      *erification\ failed*) echo "It shows another host key than before. If you know why: ./scripts/model_remote.sh forget, then again" >&2 ;;
    esac
    exit 1
  }
}
look() { # lines: "gpu <tab> name <tab> MiB <tab> free", "memory <MiB>", "processors <n>"
  named
  "$RUNTIME" image inspect "$TUNNEL_TAG" > /dev/null 2>&1 && [ -s "$KEYS/key" ] || return 3 # before the first start
  local said
  said="$(over_ssh "$LOOK" 2>&1)" || { printable <<< "$said" | tail -1; return 1; }
  # what that machine says is text of a stranger's: printable, and numbers only where one is due
  printable <<< "$said" | awk -F ', *' '
    NF == 4 && $3 ~ /^[0-9]+$/ && $4 ~ /^[0-9]+$/ { printf "gpu\t%s\t%d\t%d\n", substr($2, 1, 60), $3, $4; next }
    /^[0-9]+ kB$/ { printf "memory\t%d\n", $1 / 1024; next }
    /^Darwin$/ { print "mac\t1"; next }
    /^[0-9]+$/ { if (length($1) > 7) printf "memory\t%d\n", $1 / 1048576; else printf "processors\t%d\n", $1 }'
}
state() {
  local id said
  id="$(service ollama)"
  [ -n "$id" ] || { echo "does not run"; return 1; }
  said="$("$RUNTIME" exec "$id" cat /tmp/tunnel 2> /dev/null < /dev/null)" || said="says nothing"
  printable <<< "$said"
  [ "$said" = up ]
}
forget() { # the other machine's host key: the next answer is remembered instead
  "$RUNTIME" run --rm --network none --user 0 --entrypoint rm -v deploy_model-ssh:/ssh "$TUNNEL_TAG" -f /ssh/known_hosts \
    && echo "the host key of ${target:-the other machine} is forgotten: make start remembers the one it shows then"
}
case "${1:-}" in
  prepare | look | state | forget) "$1" ;;
  key) public_key ;;
  run) shift && run "$@" ;;
  drop) drop ;;
  *) die "usage: scripts/model_remote.sh prepare | look | state | forget" ;;
esac
