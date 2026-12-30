#!/usr/bin/env bash
# The image of a repository's own Containerfile (`[toolchain] containerfile`; PHC-fit
# round, D1), and the check that it still is an image of the agents:
#   target_base.sh <checkout> <containerfile> <agent image> <tag>    build, then check
#   target_base.sh --check <image> <agent image>                     check alone
# The build context is the checkout's .swarm/ and nothing else: no pull request of the
# swarm can change what is in it. The Containerfile begins with
#   ARG AGENT_IMAGE
#   FROM ${AGENT_IMAGE}
# and ends as the user it began with (USER swarm). Read by scripts/target_build.sh and
# scripts/target_image.py; the dependency caches are then built on top of it.
# What is checked, in this order, the first two by the agent image's own Python with the
# other image as data (scripts/target_conformance.py):
#   1. it stands on the agent image's layers, and its settings are the agent's: user,
#      command, working directory, triggers, volumes, …; there may be more on PATH, and
#      variables that steer nothing the gate stands on
#   2. what the gate stands on is there unchanged and nothing was added to it: the agent's
#      code, its environment, Python, git, the shells, and what is read before them
#   3. the gate finds those programs first, no folder on PATH leads to where a run can
#      write, and the gate gives a green and a red result in it
# Works with bash 3.2.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker || true)}"
die() { echo "target-base: $*" >&2; exit 1; }
FILES=(/app /opt/venv /usr/local/bin /usr/local/lib/python3.12 /usr/local/lib/python312.zip
  /usr/local/lib/libpython3.12.so.1.0 /usr/bin/git /usr/lib/git-core /usr/share/git-core
  /usr/bin/sh /usr/bin/dash /usr/bin/bash /usr/bin/env /etc/passwd /etc/group /etc/gitconfig
  /etc/ld.so.preload /etc/ssl/openssl.cnf /usr/lib/ssl)

layers() { "$RUNTIME" image inspect --format '{{range .RootFS.Layers}}{{.}} {{end}}' "$1"; }
sealed() { # $1 = image, rest = command; as the gates run an image
  local image="$1"
  shift
  "$RUNTIME" run --rm -i --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges --tmpfs /tmp:size=512m --tmpfs /home/swarm:size=64m "$image" "$@"
}
asked() { # the agent image's Python; $@ = what of the module, standard input = the data
  sealed "$agent" python -I -c "$(cat scripts/target_conformance.py)" "$@"
}
files() { # $1 = image: a line for each file of FILES, without running anything of it
  local id path
  id="$("$RUNTIME" create --network none "$1")" || return 1
  for path in "${FILES[@]}"; do # some are in no agent image: then in none of these either
    "$RUNTIME" cp "$id:$path" - 2> /dev/null
  done | asked files
  "$RUNTIME" rm "$id" > /dev/null
}
check() { # $1 = image, $2 = agent image
  local image="$1" agent="$2" nonce said name
  case "$(layers "$image")" in
    "$(layers "$agent")"*) ;;
    *) die "$image does not stand on $agent: it begins with ARG AGENT_IMAGE and FROM \${AGENT_IMAGE}" ;;
  esac
  # shellcheck disable=SC2046 # one name a word
  said="$("$RUNTIME" image inspect --format '{{json .Config}}' "$agent" "$image" \
    | asked config $(sed -n 's/^name = "\([A-Z0-9_]*\)"$/\1/p' deploy/agent-settings.toml))" \
    || die "the settings of $image are not the agent's: $said"
  said="$({ files "$agent"; echo; files "$image"; } | asked compare)" \
    || die "the agent's own files are not what they were: $said"
  # only now does anything of it run
  nonce="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  # shellcheck disable=SC2016 # expanded inside the container
  said="$(echo "$nonce" | sealed "$image" /usr/bin/bash -c '
    IFS= read -r nonce
    set -e
    for name in python git sh bash env; do echo "$name $(command -v "$name") $nonce"; done
    tr ":" "\n" <<< "$PATH" | while IFS= read -r folder; do # where a link leads, too
      echo "folder $nonce $(/usr/bin/readlink -m -- "$folder")"
    done
    for want in true false; do
      mkdir -p "/tmp/$want/.swarm" && cd "/tmp/$want" && git init -q .
      printf "[[full]]\nrun = [\"%s\"]\n" "$want" > .swarm/checks.toml
      git add -A
      git -c user.name=x -c user.email=x@example.invalid commit -qm x
      cd /app
      PYTHONPATH=/app python -P -m agent.gate_entry --repo "/tmp/$want" --base "$(git -C "/tmp/$want" rev-parse HEAD)" <<< "$nonce"
    done' 2>&1)"
  for name in python:/opt/venv/bin git:/usr/bin sh:/usr/bin bash:/usr/bin env:/usr/bin; do
    grep -qxF "${name%%:*} ${name#*:}/${name%%:*} $nonce" <<< "$said" \
      || die "another ${name%%:*} is before the agent's own on PATH: $(grep "^${name%%:*} .* $nonce$" <<< "$said" | cut -d' ' -f2)"
  done
  name="$(sed -n "s/^folder $nonce //p" <<< "$said")"
  [ -n "$name" ] || die "it does not tell where the folders on PATH lead: $(tail -3 <<< "$said")"
  name="$(asked folders <<< "$name")" \
    || die "a folder on PATH leads to $name, where the code under test could put a program"
  [ "$(grep -c "^SWARM-GATE-RESULT $nonce {\"green\": true" <<< "$said")" = 1 ] \
    && [ "$(grep -c "^SWARM-GATE-RESULT $nonce {\"green\": false" <<< "$said")" = 1 ] \
    || die "the gate does not work in it: $(tail -3 <<< "$said")"
  echo "target-base: $image is an image of the agents: layers, settings, files and gate"
}
inside() { # $1 = checkout, $2 = path: a file, and no link anywhere on the way to it
  local path="$1" part
  for part in $(tr '/' ' ' <<< "$2"); do
    path="$path/$part"
    [ ! -L "$path" ] || return 1
  done
  [ -f "$path" ]
}

[ -n "$RUNTIME" ] || die "neither podman nor docker found"
if [ "${1:-}" = --check ]; then
  [ $# = 3 ] || die "usage: target_base.sh --check <image> <agent image>"
  check "$2" "$3"
  exit
fi
[ $# = 4 ] || die "usage: target_base.sh <checkout> <containerfile> <agent image> <tag>"
inside "$1" "$2" || die "there is no file $2 in the repository (a link is none: what it leads to is not protected)"
fetch=() inputs="$(./scripts/runtime_inputs.sh build)" || exit 1
while IFS= read -r line; do [ -z "$line" ] || fetch+=("$line"); done <<< "$inputs"
"$RUNTIME" build -f "$1/$2" --build-arg "AGENT_IMAGE=$3" -t "$4" "$1/.swarm" \
  ${fetch[@]+"${fetch[@]}"} || die "$2 does not build"
check "$4" "$3"
