#!/usr/bin/env bash
# The live checks of lane D (PHC-fit round; docs/loop/lane-d/CHARTER.md), each a row of
# docs/loop/lane-d/evidence.tsv through scripts/finish_record.sh. They need swarm-agent:dev
# and nothing else that runs:
#   lane_d_proofs.sh canon           D4: the gate over changes that add what the canon avoids,
#                                    with and without the repository's answer
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=lane-d-proofs
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT

commit() { git -C "$1" add -A && git -C "$1" -c user.name=x -c user.email=x@example.invalid commit -qm x; }
FLAGS=() # more for the container of a gate
gate() { # $1 = repository, $2 = image, $3 = base (default: its own commit), rest = for the
  # gate: judged as add-repo and the escalation lane do it.
  local nonce line repo="$1" image="$2" base
  base="$(git -C "$1" rev-parse "${3:-HEAD}")"
  shift 2 && [ $# = 0 ] || shift
  nonce="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  git -C "$repo" bundle create -q "$work/bundle" HEAD integration
  # shellcheck disable=SC2016 # expanded inside the container
  { echo "$nonce"; cat "$work/bundle"; } | "$RUNTIME" run --rm -i --init --network none --read-only \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:size=4g --tmpfs /home/swarm:size=1g ${FLAGS[@]+"${FLAGS[@]}"} "$image" bash -c '
      IFS= read -r nonce
      cat > /tmp/bundle && git clone -q --branch integration /tmp/bundle /tmp/repo || exit 1
      exec python -m agent.gate_entry --repo /tmp/repo --base "$@" <<< "$nonce"' _ "$base" "$@" \
    > "$work/gate.log" 2>&1
  line="$(sed -n "s/^SWARM-GATE-RESULT $nonce //p" "$work/gate.log" | tail -1)"
  [ -n "$line" ] || { tail -5 "$work/gate.log"; return 2; }
  jq -r .output <<< "$line"
  [ "$(jq -r .green <<< "$line")" = true ]
}
case "${1:-}" in
  canon)
    FLAGS=()
    for d in agent conventions scripts; do FLAGS+=(-v "$PWD/$d:/app/$d:ro"); done # this tree's, whatever the image has
    tree="$work/shop"
    mkdir -p "$tree/.swarm" "$tree/tests"
    printf '%s\n' '[[full]]' 'run = ["pytest", "-q"]' > "$tree/.swarm/checks.toml"
    printf '%s\n' 'services:' '  web:' '    image: python' > "$tree/compose.yaml"
    echo 'def test_it(): assert True' > "$tree/tests/test_it.py"
    git -C "$tree" init -q -b integration && commit "$tree"
    red() { # $1 = what was done, $2 = what the gate has to say
      if gate "$tree" "$AGENT_TAG" HEAD~1 > "$work/out"; then cat "$work/out"; die "$1: green"; fi
      grep -q '^\$ pytest' "$work/out" && die "$1: the tests ran after a red canon"
      grep -m 1 -F "$2" "$work/out" || { cat "$work/out"; die "$1: red for another reason"; }
      echo "red: $1"
    }
    green() {
      gate "$tree" "$AGENT_TAG" HEAD~1 > "$work/out" || { cat "$work/out"; die "$1: red"; }
      grep -q '^\$ pytest' "$work/out" || die "$1: the tests did not run"
      echo "green: $1"
    }
    add() { printf '  cache:\n    image: %s:%s\n' "$1" "$2" >> "$tree/compose.yaml" && commit "$tree"; }
    back() { git -C "$tree" reset -q --hard HEAD~1; }
    add valkey/valkey 9 && green "a service the canon names is added" && back
    add redis 7 && red "Redis is added to compose.yaml" "Use Valkey" && back
    # the repository's own answer, on its base branch
    printf '%s\n' '[canon]' 'allow = ["Redis"]' >> "$tree/.swarm/checks.toml" && commit "$tree"
    add redis 7 && green "the same in a repository that allows it" && back && back
    # and not in the change itself
    printf '%s\n' '[canon]' 'allow = ["Redis"]' >> "$tree/.swarm/checks.toml"
    add redis 7 && red "a change that allows it for itself" "Use Valkey" && back
    # an entry more in the file, and no code
    cp -R conventions "$work/conventions"
    printf '\n%s\n' '[[entry]]' 'name = "mail"' 'use = "the mail gateway"' '[entry.avoid.Mailhog]' 'images = ["mailhog/*"]' >> "$work/conventions/canon.toml"
    add mailhog/mailhog v1.0.1 && green "something the canon does not know"
    FLAGS+=(-v "$work/conventions/canon.toml:/app/conventions/canon.toml:ro")
    red "the same once canon.toml has an entry for it" "Use the mail gateway"
    say "the canon turns the gate red, the repository's answer turns it green, and an entry in the file is enough"
    ;;
  *) echo "usage: lane_d_proofs.sh canon" >&2; exit 2 ;;
esac
