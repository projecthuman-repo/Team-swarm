#!/usr/bin/env bash
# The live checks of lane D (PHC-fit round; docs/loop/lane-d/CHARTER.md), each a row of
# docs/loop/lane-d/evidence.tsv through scripts/finish_record.sh. Those of D1 and D4
# need swarm-agent:dev and nothing else that runs:
#   lane_d_proofs.sh tools           D1: every tool of deploy/tools.lock, and one of the
#                                    profile's own, at work in its image without a network
#   lane_d_proofs.sh checksum        D1: a tool whose checksum is another fails the build
#   lane_d_proofs.sh containerfile   D1: a Containerfile of the repository's; one that
#                                    breaks the agent image is refused
#   lane_d_proofs.sh unchanged       D1: without any of it, the image is the one of before
#   lane_d_proofs.sh canon           D4: the gate over changes that add what the canon avoids,
#                                    with and without the repository's answer
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=lane-d-proofs
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
BEFORE=1a99134 # the commit this lane began at
FIXTURES=tests/fixtures
work="$(mktemp -d)"
images=""
trap 'rm -rf "${work:?}"; [ -z "$images" ] || "$RUNTIME" rmi -f $images > /dev/null 2>&1' EXIT
fetch_flags

# half of a build is done inside the agent image: a proof with an older one shows something else
current() {
  local other
  other="$("$RUNTIME" run --rm --network none "$AGENT_TAG" sh -c 'cd /app && find agent scripts conventions deploy -type f ! -path "*/__pycache__/*" ! -name "*.sh" -exec sha256sum {} +' \
    | sha256sum --quiet -c 2>&1 | grep -v '^sha256sum: WARNING' | head -3)"
  [ -z "$other" ] || die "$AGENT_TAG was built from another tree (make start builds it again): $other"
}
repo() { # $1 = folder: a repository of its files, in $work/<name>
  local to
  to="$work/$(basename "$1")"
  rm -rf "$to" && cp -R "$1" "$to" && git -C "$to" init -q -b integration && commit "$to"
}
commit() { git -C "$1" add -A && git -C "$1" -c user.name=x -c user.email=x@example.invalid commit -qm x; }
SPOIL=() # a file of the build's context, and the sed command that changes a checksum in it
build() { # $1 = repository, $2 = tag, $3 = the tree whose scripts do it (default: the ones in
  # the agent image, as add-repo does it)
  local tree="${3:-.}" args=() line context="$work/context" mount=()
  [ -z "${3:-}" ] || mount=(-v "$(cd "$3" && pwd):/app:ro" -e SWARM_DOTENV_IGNORE=/app/deploy/.env)
  rm -rf "$context" && mkdir "$context"
  # shellcheck disable=SC2016 # expanded inside the container
  tar -C "$1" -cf - . | "$RUNTIME" run --rm -i --network none ${mount[@]+"${mount[@]}"} "$AGENT_TAG" sh -c '
    set -e
    mkdir /tmp/repo /tmp/context && tar -xf - -C /tmp/repo
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH= python scripts/target_image.py /tmp/repo --tag "$1" --context-only /tmp/context \
      --args-file /tmp/context/args >&2
    tar -C /tmp/context -cf - .' _ "$2" 2> "$work/said" | tar -C "$context" -xf - || { tail -3 "$work/said"; return 1; }
  if [ ${#SPOIL[@]} = 2 ]; then
    sed "${SPOIL[1]}" "$context/${SPOIL[0]}" > "$work/spoiled"
    ! cmp -s "$work/spoiled" "$context/${SPOIL[0]}" || { echo "nothing was changed in ${SPOIL[0]}"; return 1; }
    cp "$work/spoiled" "$context/${SPOIL[0]}"
  fi
  while IFS= read -r line; do [ -z "$line" ] || args+=("$line"); done < "$context/args"
  images="$images $2"
  if [ -s "$context/containerfile" ]; then
    images="$images ${2%:*}-base:${2##*:}"
    ./scripts/target_base.sh "$1" "$(cat "$context/containerfile")" "$AGENT_TAG" "${2%:*}-base:${2##*:}" \
      > "$work/base.log" 2>&1 || { tail -3 "$work/base.log"; return 1; }
    tail -1 "$work/base.log"
  fi
  "$RUNTIME" build --progress plain -f "$tree/deploy/Containerfile.target" -t "$2" ${args[@]+"${args[@]}"} "$context" \
    ${FETCH[@]+"${FETCH[@]}"} > "$work/build.log" 2>&1 || { tail -40 "$work/build.log"; return 1; }
}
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
current
case "${1:-}" in
  tools)
    repo "$FIXTURES/toolchains/tools"
    build "$work/tools" lane-d-tools:proof || die "the image was not built"
    grep -o 'place-tools: .*' "$work/build.log"
    gate "$work/tools" lane-d-tools:proof || die "a tool does not work in its image"
    say "every tool is at work in the image, without a network"
    ;;
  checksum)
    ends() { # $1 = what, $2 = profile's tools, $3 = in the refusal, rest = SPOIL
      local what="$1" refusal="$3"
      rm -rf "$work/one" && mkdir -p "$work/one/.swarm"
      printf '[[full]]\nrun = ["true"]\n[toolchain]\n%b' "$2" > "$work/one/.swarm/checks.toml"
      git -C "$work/one" init -q -b integration && commit "$work/one"
      shift 3
      SPOIL=("$@")
      if build "$work/one" lane-d-checksum:proof > "$work/out"; then die "it was built: $what"; fi
      grep -m 1 -E "$refusal" "$work/out" || { cat "$work/out"; die "it failed for another reason: $what"; }
      ! "$RUNTIME" image inspect lane-d-checksum:proof > /dev/null 2>&1 || die "there is an image: $what"
      echo "the build ends: $what"
    }
    tools=deploy/target/tools
    ends "a recorded tool's file" 'squawk = "2"\n' 'WRONG CHECKSUM' "$tools/tools.json" 's/"sha256": "......../"sha256": "00000000/'
    ends "a wheel of a tool from PyPI" 'poetry = "2"\n' '[Hh]ash mismatch' "$tools/pypi/poetry.txt" 's/--hash=sha256:......../--hash=sha256:00000000/'
    ends "a package of a tool from npm" 'node = "22"\nwrangler = "4"\n' 'EINTEGRITY' "$tools/npm/wrangler/package-lock.json" '/node_modules\/youch-core"/,/integrity/s/sha512-......../sha512-AAAAAAAA/'
    SPOIL=()
    # and the profile's own tool, by what the profile says
    repo "$FIXTURES/toolchains/tools"
    f="$work/tools/.swarm/checks.toml"
    sed 's/375bf3d2/00000000/; s/adca0189/00000000/' "$f" > "$f.new" && mv "$f.new" "$f" && commit "$work/tools"
    if build "$work/tools" lane-d-checksum:proof > "$work/out"; then die "it was built"; fi
    grep -m 1 'WRONG CHECKSUM' "$work/out" || { cat "$work/out"; die "it failed for another reason"; }
    say "a file with another checksum ends the build, wherever it comes from"
    ;;
  containerfile)
    repo "$FIXTURES/toolchains/containerfile"
    build "$work/containerfile" lane-d-own:proof || die "the image was not built"
    gate "$work/containerfile" lane-d-own:proof || die "the gate is red in it"
    own="$work/containerfile/.swarm/Containerfile"
    cp "$own" "$work/good"
    refused() { # $1 = what, $2 = in the refusal; the Containerfile is on standard input
      cat > "$own" && commit "$work/containerfile"
      if build "$work/containerfile" lane-d-own:proof > "$work/out"; then die "accepted: $1"; fi
      grep -q "$2" "$work/out" || { cat "$work/out"; die "refused for another reason: $1"; }
      echo "refused: $1"
    }
    sed '$d' "$work/good" | refused "it ends as root" 'USER swarm'
    sed 's/^FROM.*/FROM python:3.12.16-slim/' "$work/good" | refused "it stands on another image" 'does not stand on'
    sed 's/^COPY.*/&\nRUN echo "# x" >> \/app\/agent\/sandbox.py/' "$work/good" | refused "it changes the agent's code" 'app/agent/sandbox.py is gone or another'
    sed 's/^COPY.*/&\nRUN ln -s \/tmp \/app\/tomllib/' "$work/good" | refused "it adds a module beside the agent's" 'app/tomllib was added'
    sed 's/^COPY.*/&\nRUN ln -s \/usr\/bin\/true \/usr\/local\/sbin\/git/' "$work/good" | refused "it puts another git before the agent's" 'another git'
    sed 's/^COPY.*/&\nRUN mkdir \/opt\/own \&\& ln -s \/tmp\/bin \/opt\/own\/bin\nENV PATH=\/opt\/own\/bin:$PATH/' "$work/good" | refused "a folder on its PATH is a link into /tmp" 'leads to /tmp/bin'
    sed 's/^COPY.*/&\nENV LD_PRELOAD=\/x.so/' "$work/good" | refused "it sets what the loader reads" 'sets LD_PRELOAD'
    sed 's/^COPY.*/&\nONBUILD USER root/' "$work/good" | refused "it acts in the build that follows" 'OnBuild is'
    say "built on the agent image and checked; eight that break it are refused"
    ;;
  unchanged)
    git worktree add -q --detach "$work/before" "$BEFORE" || die "no worktree of $BEFORE"
    trap 'git worktree remove --force "$work/before"; rm -rf "${work:?}"; "$RUNTIME" rmi -f $images > /dev/null 2>&1' EXIT
    repo "$FIXTURES/ts-target"
    contents() { # every file of the image that is not the agent's, and its settings
      "$RUNTIME" run --rm --network none --user 0 "$1" sh -c '
        find / -xdev \( -path /proc -o -path /sys -o -path /app -o -path /opt/venv \) -prune -o -type f -print0 | sort -z | xargs -0 sha256sum
        find / -xdev \( -path /proc -o -path /sys -o -path /app -o -path /opt/venv \) -prune -o \( -type d -o -type l \) -printf "%M %u %p %l\n" | sort' \
        | grep -vE ' /(etc/(hosts|hostname|resolv.conf)|\.dockerenv|dev/)'
      "$RUNTIME" image inspect --format '{{json .Config}}' "$1"
    }
    build "$work/ts-target" lane-d-before:proof "$work/before" || die "the image of before was not built"
    build "$work/ts-target" lane-d-now:proof || die "the image was not built"
    contents lane-d-before:proof > "$work/a"
    contents lane-d-now:proof > "$work/b"
    [ "$(wc -l < "$work/a")" -gt 1000 ] || die "nothing was compared"
    diff "$work/a" "$work/b" | head -20
    cmp -s "$work/a" "$work/b" || die "the two images differ"
    say "$(wc -l < "$work/a") files, folders and settings: the same as with the scripts of $BEFORE"
    ;;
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
  *) echo "usage: lane_d_proofs.sh tools|checksum|containerfile|unchanged|canon" >&2; exit 2 ;;
esac
