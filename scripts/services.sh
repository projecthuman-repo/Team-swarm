#!/usr/bin/env bash
# The services beside the checks (PHC-fit round, lane D, D2; docs/STACKS.md):
#   services.sh of <checkout>   what its checks profile names: postgres,nats
#   services.sh up [<name>…]    build, start and wait for them (default: CHECK_SERVICES),
#                               and take away those that are not named. 4 = some do not
#                               run, which it names; the others do
#   services.sh down            take them all away; nothing in them is kept, ever
# `make add-repo` and `make start` run it; deploy/compose.services.yaml says what they are.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2034 # read by the library
ME=services
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
[ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
all="$(sed -n 's/^  check-\([a-z]*\):$/\1/p' deploy/compose.services.yaml | sort -u | tr '\n' ' ')"

containers() { # $1 = name: its containers' ids, running or not
  "$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy \
    --filter "label=com.docker.compose.service=check-$1"
}
away() { # $1 = name
  local ids
  ids="$(containers "$1")"
  # shellcheck disable=SC2086 # one id a word
  [ -z "$ids" ] || "$RUNTIME" rm -f -v $ids > /dev/null
}

case "${1:-}" in
  of)
    grep -q services "${2:-}/.swarm/checks.toml" 2> /dev/null || exit 0 # it names none
    "$RUNTIME" run --rm --network none "$AGENT_TAG" test -f agent/services.py \
      || die "$AGENT_TAG was built before the services were there: run make start, then this again"
    "$RUNTIME" run --rm -i --network none "$AGENT_TAG" sh -c \
      'mkdir -p /tmp/r/.swarm && cat > /tmp/r/.swarm/checks.toml && python -m agent.services /tmp/r' \
      < "$2/.swarm/checks.toml" | tr '\n' ',' | sed 's/,*$//'
    ;;
  down) for name in $all; do away "$name"; done ;;
  up)
    shift
    wanted="${*:-$(chosen CHECK_SERVICES)}"
    wanted="$(tr -s ', ' '\n' <<< "$wanted" | sort -u | grep . | tr '\n' ' ' || true)"
    for name in $wanted; do
      case " $all" in *" $name "*) ;; *) die "CHECK_SERVICES names $name: there are $all" ;; esac
    done
    others() { for name in $all; do case " $wanted" in *" $name "*) ;; *) away "$name" ;; esac; done; }
    [ -n "${wanted// /}" ] || { others; exit 0; }
    fetch_flags
    # one that fails does not keep the others away: another repository may need them
    built="" failed=""
    for name in $wanted; do
      # whoever mounts a new volume first decides whose it is
      if (logged "build-check-$name" "$RUNTIME" build -f deploy/Containerfile.services --target "$name" \
        -t "swarm-check-$name:dev" . ${FETCH[@]+"${FETCH[@]}"}) \
        && "$RUNTIME" run --rm --network none --user 0 --entrypoint sh -v "deploy_check-$name:/v" \
          "swarm-check-$name:dev" -c 'chown -R 10002:10002 /v && chmod 755 /v'; then built="$built $name"
      else failed="$failed $name"; fi
    done
    [ -n "$failed" ] || others # only now: a build that fails takes nothing away
    # shellcheck disable=SC2086 # one service a word
    [ -z "$built" ] || (CHECK_SERVICES="$wanted" logged services compose \
      "--profile checks up -d --no-deps $(printf 'check-%s ' $built)") || failed="$wanted" built=""
    for name in $built; do
      for _ in $(seq 120); do
        id="$("$RUNTIME" ps -q --filter label=com.docker.compose.project=deploy \
          --filter "label=com.docker.compose.service=check-$name")"
        [ -z "$id" ] || ! "$RUNTIME" exec "$id" test -S /run/service/service.sock 2> /dev/null || continue 2
        sleep 0.5
      done
      echo "services: check-$name is not ready: $(basename "$RUNTIME") logs deploy-check-$name-1" >&2
      failed="$failed $name"
    done
    # scripts/services_lib.sh reads this line
    [ -z "$failed" ] || { echo "services: not up: $(echo $failed)" >&2; exit 4; }
    say "beside the checks: ${wanted% }"
    ;;
  *) echo "usage: services.sh of <checkout> | up [<name>…] | down" >&2; exit 2 ;;
esac
