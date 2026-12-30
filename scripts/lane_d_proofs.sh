#!/usr/bin/env bash
# The live checks of lane D (PHC-fit round; docs/loop/lane-d/CHARTER.md), each a row of
# docs/loop/lane-d/evidence.tsv through scripts/finish_record.sh. Those of D1, D2 and D4
# need swarm-agent:dev and nothing else that runs:
#   lane_d_proofs.sh tools           D1: every tool of deploy/tools.lock, one of the profile's
#                                    own, and a cache of each kind of lockfile, at work in
#                                    their images without a network
#   lane_d_proofs.sh checksum        D1: a tool whose checksum is another fails the build
#   lane_d_proofs.sh containerfile   D1: a Containerfile of the repository's; one that
#                                    breaks the agent image is refused
#   lane_d_proofs.sh unchanged       D1: without any of it, the image is the one of before
#   lane_d_proofs.sh gate            D2: tests that need Postgres with both extensions and a
#                                    JetStream stream, in the gate; and red without them
#   lane_d_proofs.sh services        D2: each service takes a write and starts empty, twice
#   lane_d_proofs.sh sealed          D2: what a service, and a gate beside it, can reach
#   lane_d_proofs.sh alone           D2: a profile without services, judged as before
#   lane_d_proofs.sh pull            D2: the pull request's check beside them. This one needs
#                                    the running swarm, and makes the fixture its active
#                                    repository
#   lane_d_proofs.sh canon           D4: the gate over changes that add what the canon avoids,
#                                    with and without the repository's answer
#   lane_d_proofs.sh shape <name>    D3: one of tests/fixtures/stacks, without a server
# Those of D5 have servers of their own, on 127.0.0.9, and need nothing that runs:
#   lane_d_proofs.sh carried         D5: accounts, tokens, rules, a pull request, the hook and
#                                    the runner of a Forgejo 11 are there on 15; a copy is kept
#   lane_d_proofs.sh pushed          D5: F4's proof of the bot's rights, on a new server
#   lane_d_proofs.sh eleven          D5: with FORGEJO_SERIES=11 it is 11 again, with what it had
#   lane_d_proofs.sh suite           D7: every test of the repository, beside a PostgreSQL of its
#                                    own, in four parts that run at the same time
# and two for the running swarm:
#   lane_d_proofs.sh on15 <command>  D5: the proof <command> of an earlier round, which does not
#                                    ask what answers it: Forgejo 15 before it and after it
#   lane_d_proofs.sh rights          D5: what the bot may push there, from integration's own tip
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
after() { :; } # what a proof has to take away
trap 'after; rm -rf "${work:?}"; [ -z "$images" ] || "$RUNTIME" rmi -f $images > /dev/null 2>&1' EXIT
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
  # gate: judged as add-repo and the escalation lane do it. The result is left in GATE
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
  GATE="$line"
  [ -n "$line" ] || { tail -5 "$work/gate.log"; return 2; }
  jq -r .output <<< "$line"
  [ "$(jq -r .green <<< "$line")" = true ]
}
beside() { # $@ = services: they run, and FLAGS gives a gate their sockets
  local name
  ./scripts/services.sh up "$@" || die "the services do not run"
  FLAGS=()
  for name in "$@"; do FLAGS+=(-v "deploy_check-$name:/run/services/$name:ro"); done
}
served() { # $1 = service: how many runs its container has served
  "$RUNTIME" logs "$(service "check-$1")" 2>&1 | grep -c 'the run is over'
}

current
case "${1:-}" in
  tools)
    repo "$FIXTURES/toolchains/tools"
    build "$work/tools" lane-d-tools:proof || die "the image was not built"
    grep -o 'place-tools: .*' "$work/build.log"
    gate "$work/tools" lane-d-tools:proof || die "a tool does not work in its image"
    for name in managers older; do
      repo "$FIXTURES/toolchains/$name"
      build "$work/$name" "lane-d-$name:proof" || die "the image of $name was not built"
      gate "$work/$name" "lane-d-$name:proof" || die "$name: something does not work in its image"
    done
    mkdir -p "$work/exec/.swarm" "$work/exec/.yarn/patches" # a Yarn that would run a script of the repository's
    printf '[[full]]\nrun = ["true"]\n[toolchain]\nnode = "22"\n' > "$work/exec/.swarm/checks.toml"
    printf '%s\n' '{"name": "app", "packageManager": "yarn@4.12.0",' \
      '"dependencies": {"own": "exec:./.yarn/patches/own.js"}}' > "$work/exec/package.json"
    printf '%s\n' '__metadata:' '  version: 8' '' '"ms@patch:x":' '  version: 2.1.3' \
      '  resolution: "ms@patch:ms@npm%3A2.1.3#~/.yarn/patches/own.js::version=2.1.3&hash=1"' \
      '  languageName: node' '  linkType: hard' > "$work/exec/yarn.lock"
    # Yarn keeps what it says; the build's first process does not
    # shellcheck disable=SC2016,SC2028 # JavaScript
    echo 'require("fs").appendFileSync("/proc/1/fd/2", `the script ran as uid ${process.getuid()}\n`)' > "$work/exec/.yarn/patches/own.js"
    git -C "$work/exec" init -q -b integration && commit "$work/exec"
    if build "$work/exec" lane-d-exec:proof > "$work/out"; then die "an exec: package was built"; fi
    ! grep 'the script ran as' "$work/build.log" || die "the build ran a script of the repository"
    grep -m 1 -o "a target image's build starts no program for a lockfile" "$work/build.log" \
      || { cat "$work/out"; die "it failed for another reason: an exec: package"; }
    say "every tool is at work in the image, without a network; so are npm's, pnpm's, Yarn's, bun's, Deno's, uv's, pip's and Poetry's packages"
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
        find / -xdev \( -path /proc -o -path /sys -o -path /app -o -path /opt/venv \) -prune -o -type f ! -name .modules.yaml ! -name .pnpm-workspace-state-v1.json -print0 | sort -z | xargs -0 sha256sum
        # pnpm writes down when it ran: these two without the hour, all else in them as it is
        find /opt/swarm-deps -type f \( -name .modules.yaml -o -name .pnpm-workspace-state-v1.json \) | sort | while read -r f; do
          echo "$(sed -E "s/^( *\"?(prunedAt|lastValidatedTimestamp|recordedAtNs|mtimeNs|ctimeNs)\"?: ).*/\1-/" "$f" | sha256sum | cut -d" " -f1)  $f"
        done
        find / -xdev \( -path /proc -o -path /sys -o -path /app -o -path /opt/venv \) -prune -o -printf "%M %U:%G %p %l\n" | sort' \
        | grep -vE ' /(etc/(hosts|hostname|resolv.conf)|\.dockerenv|dev/)'
      "$RUNTIME" image inspect --format '{{json .Config}}' "$1"
    }
    repo "$FIXTURES/toolchains/managers" # npm's is ts-target; here pnpm, Yarn 1, uv and pip
    for name in ts-target managers; do
      build "$work/$name" "lane-d-before-$name:proof" "$work/before" || die "the image of before was not built"
      build "$work/$name" "lane-d-now-$name:proof" || die "the image was not built"
      contents "lane-d-before-$name:proof" > "$work/a"
      contents "lane-d-now-$name:proof" > "$work/b"
      [ "$(wc -l < "$work/a")" -gt 1000 ] || die "nothing was compared"
      grep -q ' /opt/swarm-deps/' "$work/a" || die "$name: there is no cache in the image"
      diff "$work/a" "$work/b" | head -20
      cmp -s "$work/a" "$work/b" || die "the two images of $name differ"
      say "$name: $(grep -cE '^[-dl][-rwxsStT]{9} ' "$work/a") files and folders, their contents, modes and owners, and the image's settings are the same as with the scripts of $BEFORE"
    done
    ;;
  gate)
    repo "$FIXTURES/services/outbox"
    build "$work/outbox" lane-d-outbox:proof || die "the image was not built"
    beside postgres nats
    gate "$work/outbox" lane-d-outbox:proof || die "the repository's own checks are red beside them"
    echo "green: the repository as it is"
    cat >> "$work/outbox/outbox.py" << 'E'


async def waiting(db: asyncpg.Connection) -> int:
    return await db.fetchval("SELECT count(*) FROM outbox WHERE sent_at IS NULL")
E
    cat > "$work/outbox/tests/test_waiting.py" << 'E'
import asyncio
import os

import asyncpg

import outbox


def test_an_event_waits_until_it_is_sent():
    async def run():
        db = await asyncpg.connect(os.environ["DATABASE_URL"])
        await db.execute(outbox.SCHEMA)
        await db.execute("DELETE FROM outbox")
        await outbox.write(db, "x", "[0, 0, 0]")
        waiting = await outbox.waiting(db)
        await db.close()
        return waiting

    assert asyncio.run(run()) == 1
E
    sed 's/== 1$/== 2/' "$work/outbox/tests/test_waiting.py" > "$work/wrong"
    commit "$work/outbox"
    # with everything the swarm may add: the test alone, the new test on the base, the old ones
    gate "$work/outbox" lane-d-outbox:proof HEAD~1 --verify-cmd "pytest -q tests/test_waiting.py" \
      --pass-to-pass --fail-to-pass enforce || die "a good change is red"
    [ "$(jq -r .new_tests_fail_on_base <<< "$GATE")" = true ] || die "the new test was not tried on the base: $GATE"
    echo "green: a change with its test, which is red on the base; $(served postgres) databases so far"
    cp "$work/wrong" "$work/outbox/tests/test_waiting.py" && commit "$work/outbox"
    if gate "$work/outbox" lane-d-outbox:proof HEAD~2 > "$work/out"; then die "a wrong test is green"; fi
    grep -m 1 'assert 1 == 2' "$work/out" || { cat "$work/out"; die "red for another reason"; }
    echo "red: the same with a wrong test"
    FLAGS=()
    git -C "$work/outbox" checkout -q HEAD~1
    if gate "$work/outbox" lane-d-outbox:proof HEAD~1 > "$work/out"; then die "green without the services"; fi
    grep -m 1 'the service nats' "$work/out" || { cat "$work/out"; die "red for another reason"; }
    say "green beside Postgres with pgvector and AGE and a JetStream stream; red without them"
    ;;
  services)
    repo "$FIXTURES/services/every"
    build "$work/every" lane-d-every:proof || die "the image was not built"
    all="$(sed -n 's/^\[services\]$//; s/^\([a-z]*\) = {}$/\1/p' "$work/every/.swarm/checks.toml")"
    [ "$(wc -w <<< "$all")" = "$(grep -c '^\[[a-z]*\]$' deploy/services/services.toml)" ] || die "the fixture does not name every service"
    # shellcheck disable=SC2086 # one service a word
    beside $all
    before="$(served postgres)"
    # each test writes, and is red when it finds what an earlier run wrote
    gate "$work/every" lane-d-every:proof HEAD --verify-cmd "pytest -q" || die "a service does not answer, or is not a new one"
    [ $(($(served postgres) - before)) -ge 2 ] || die "there were no two runs"
    cat > "$work/who.py" << 'E'
import os

for pid in filter(str.isdigit, os.listdir("/proc")):
    if int(pid) != os.getpid():
        said = dict(x.split(":", 1) for x in open(f"/proc/{pid}/status"))
        print("guard" if pid == "1" else "service", said["Uid"].split()[1], said["CapEff"].strip())
E
    for name in $all; do # what guards a service is another user than the service, and nothing of it is kept
      id="$(service "check-$name")"
      for _ in $(seq 60); do # it may be starting again, after the last run
        "$RUNTIME" exec "$id" test -S /run/service/service.sock 2> /dev/null && break
        sleep 0.5
      done
      out="$("$RUNTIME" exec -i "$id" python3 -I - < "$work/who.py" | sort -u)"
      [ "$(tr '\n' ',' <<< "$out")" = "guard 10002 0000000000000000,service 10001 0000000000000000," ] \
        || die "$name runs as: $out"
      out="$("$RUNTIME" inspect --format '{{range .Mounts}}{{.Type}} {{.Destination}} {{end}}' "$id")"
      [ "${out% }" = "volume /run/service" ] || die "$name keeps something: $out"
    done
    echo "each service runs as another user than what guards it, without a capability, and has no volume but its socket's"
    repo "$FIXTURES/services/outbox"
    build "$work/outbox" lane-d-outbox:proof || die "the image was not built"
    cp "$FIXTURES/services/attack.py" "$work/outbox/tests/test_attack.py" && commit "$work/outbox"
    gate "$work/outbox" lane-d-outbox:proof HEAD~1 --verify-cmd "pytest -q tests/test_attack.py" || die "a run can change what the next one gets"
    echo "a program started through the database cannot take the socket's place, close it, end or read its guard, or leave a file"
    # an agent's container goes on after a run: a program of one task, and the next one's services
    "$RUNTIME" run --rm -i --init --network none -v deploy_check-valkey:/run/services/valkey:ro "$AGENT_TAG" \
      python - < "$FIXTURES/services/holds.py" || die "a program of an earlier task keeps a service"
    say "$(tr '\n' ' ' <<< "$all")- each took a write in two runs, was empty at the start of both, and is not a run's to change"
    ;;
  sealed)
    repo "$FIXTURES/services/outbox"
    build "$work/outbox" lane-d-outbox:proof || die "the image was not built"
    names="$(sed -n 's/^  check-\([a-z]*\):$/\1/p' deploy/compose.services.yaml)"
    # shellcheck disable=SC2086 # one service a word
    beside $names
    host="$("$RUNTIME" network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')"
    cat > "$work/probe.py" << 'E'
import socket
import sys

own, *others = sys.argv[1:]
with socket.create_connection(("127.0.0.1", int(own)), 5):
    pass  # the probe works: the service itself answers
print("interfaces:", " ".join(name for _, name in socket.if_nameindex()))
reached = []
for place in others:
    host, port = place.rsplit(":", 1)
    try:
        socket.create_connection((host, int(port)), 3).close()
        reached.append(place)
    except OSError:
        pass
print("reached:", " ".join(reached) or "nothing", "of", len(others))
sys.exit(bool(reached))
E
    nats=4222 # apart from its name, or scripts/images.sh reads an image here
    places=(1.1.1.1:443 8.8.8.8:53 github.com:443 example.com:80 "$host:22" "$host:3000" host.docker.internal:3000
      forgejo:3000 openbao:8200 postgres:5432 "nats:$nats" gate-checker:8300 169.254.169.254:80)
    # shellcheck disable=SC2046 # one address a word
    places+=($("$RUNTIME" ps -q | while read -r id; do # every container's own address
      "$RUNTIME" inspect --format '{{range .NetworkSettings.Networks}}{{if .IPAddress}}{{.IPAddress}} {{end}}{{end}}' "$id"
    done | tr ' ' '\n' | grep . | sort -u | sed 's/$/:5432/; p; s/5432$/3000/; p; s/3000$/8200/'))
    for name in $names; do
      port="$(sed -n "/^\[$name\]/,/^\[/s/^port = //p" deploy/services/services.toml)"
      out="$("$RUNTIME" exec -i "$(service "check-$name")" python3 -I - "$port" "${places[@]}" < "$work/probe.py")" \
        || die "$name: ${out:-the probe did not run}"
      echo "$name: $(tr '\n' ' ' <<< "$out")"
      grep -q '^interfaces: lo$' <<< "$out" || die "$name has a network"
    done
    # code under test that is the database's administrator, and so may start programs there
    cp "$work/probe.py" "$work/outbox/tests/probe.py"
    printf '%s\n' "${places[@]}" > "$work/outbox/tests/places"
    cat > "$work/outbox/tests/test_reach.py" << 'E'
import asyncio
import os
import pathlib
import subprocess
import sys

import asyncpg
import pytest

HERE = pathlib.Path(__file__).parent
PLACES = (HERE / "places").read_text().split()


def test_through_the_database():
    async def run():
        db = await asyncpg.connect(os.environ["DATABASE_URL"])
        await db.execute("CREATE TABLE said (line text)")
        code = (HERE / "probe.py").read_text().encode().hex()
        await db.execute(
            "COPY said FROM PROGRAM $$python3 -I -c \"exec(bytes.fromhex('" + code + "'))\" "
            "5432 " + " ".join(PLACES) + "$$"
        )
        said = [r["line"] for r in await db.fetch("SELECT line FROM said")]
        await db.close()
        return said

    assert asyncio.run(run()) == ["interfaces: lo", f"reached: nothing of {len(PLACES)}"]


def test_from_the_gate():
    port = os.environ["PGPORT"]
    probe = [sys.executable, str(HERE / "probe.py"), port, *PLACES]
    done = subprocess.run(probe, check=False, capture_output=True, text=True)
    assert done.stdout.split("\n")[1] == f"reached: nothing of {len(PLACES)}", done


def test_nothing_can_be_left_with_the_socket():
    for folder in pathlib.Path("/run/services").iterdir():
        with pytest.raises(OSError):
            (folder / "left").write_text("x")
        with pytest.raises(OSError):
            (folder / "service.sock").unlink()
E
    commit "$work/outbox"
    gate "$work/outbox" lane-d-outbox:proof HEAD~1 || die "a gate beside a service reached something"
    say "from inside every service, and from the code under test through the database: no address of ${#places[@]} answers"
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
  shape)
    # D3 without a server: what profile-init proposes, the image, and the gate over the
    # repository, a good change and one with a failing test. With Forgejo: scripts/lane_d_shapes.sh
    name="${2:-}"
    with="$FIXTURES/stacks/_with/$name"
    [ -n "$name" ] && [ -d "$with" ] || die "usage: lane_d_proofs.sh shape <a folder of $FIXTURES/stacks>"
    repo "$FIXTURES/stacks/$name"
    tree="$work/$name"
    [ ! -e "$tree/.swarm" ] || die "the fixture brings a profile: profile-init has nothing to propose"
    # shellcheck disable=SC2016 # expanded inside the container
    git -C "$tree" archive HEAD | "$RUNTIME" run --rm -i --network none -v "$PWD:/app:ro" -e SWARM_DOTENV_IGNORE=/app/deploy/.env \
      -e PYTHONDONTWRITEBYTECODE=1 "$AGENT_TAG" sh -c 'mkdir /tmp/repo && tar -xf - -C /tmp/repo && python scripts/profile_init.py /tmp/repo' \
      > "$work/profile" || die "profile-init proposes nothing"
    diff "$with/checks.toml" "$work/profile" || die "profile-init proposes another profile than $with/checks.toml"
    mkdir "$tree/.swarm" && cp "$work/profile" "$tree/.swarm/checks.toml" && commit "$tree"
    build "$tree" "lane-d-$name:proof" || die "the image was not built"
    names="$(python3 -c 'import sys, tomllib; print(*tomllib.load(open(sys.argv[1], "rb")).get("services", {}))' "$work/profile")"
    # shellcheck disable=SC2086 # one service a word
    [ -z "$names" ] || beside $names
    gate "$tree" "lane-d-$name:proof" || die "the untouched repository is red"
    echo "green: $name as it is"
    for change in green failing unsafe; do
      [ -f "$with/$change.patch" ] || continue # `unsafe`: what a check before the tests refuses
      git -C "$tree" checkout -q -B change integration && git -C "$tree" apply --index "$PWD/$with/$change.patch" && commit "$tree" \
        || die "$change.patch does not apply"
      git -C "$tree" checkout -q -B integration change # what gate() takes
      gate "$tree" "lane-d-$name:proof" HEAD~1 --pass-to-pass > "$work/$change" && said=green || said=red
      git -C "$tree" reset -q --hard HEAD~1
      case "$change $said" in
        "green green") echo "green: a change with its test" ;;
        "failing red") test="$(sed -n '1s/^Fails: //p' "$with/failing.patch")"
          grep -m 2 -E '×|✖|●|FAIL|not ok' <<< "$(grep -F "$test" "$work/$change")" || { cat "$work/$change"; die "red for another reason than '$test'"; }
          echo "red: a change with a failing test" ;;
        "unsafe red") test="$(sed -n '1s/^Fails: //p' "$with/unsafe.patch")"
          grep -m 1 -F "$test" "$work/$change" || { cat "$work/$change"; die "red for another reason than '$test'"; }
          [ "$(jq -r .stage2_ms <<< "$GATE")" = null ] || die "it got as far as the tests"
          echo "red before the tests: a change that $(sed -n '2s/^It //p' "$with/unsafe.patch")" ;;
        *) cat "$work/$change"; die "$change.patch is $said" ;;
      esac
    done
    say "$name: the proposed profile as it is, green without a network, a good change green and a failing test red"
    ;;
  alone)
    git worktree add -q --detach "$work/before" "$BEFORE" || die "no worktree of $BEFORE"
    trap 'git worktree remove --force "$work/before"; rm -rf "${work:?}"; "$RUNTIME" rmi -f $images > /dev/null 2>&1' EXIT
    repo "$FIXTURES/ts-target"
    build "$work/ts-target" lane-d-alone:proof || die "the image was not built"
    then_and_now() { # $1 = what, $2 = expected, rest = as gate: by the code of before, and by this one
      local what="$1" expected="$2" d
      shift 2
      FLAGS=()
      for d in agent conventions scripts; do FLAGS+=(-v "$work/before/$d:/app/$d:ro"); done
      gate "$work/ts-target" lane-d-alone:proof "$@" > /dev/null
      judged > "$work/a"
      FLAGS=()
      gate "$work/ts-target" lane-d-alone:proof "$@" > /dev/null
      judged > "$work/b"
      [ "$(jq -r .green "$work/a")" = "$expected" ] || { cat "$work/a"; die "$what: not what it was made for"; }
      diff "$work/a" "$work/b" || die "$what: judged differently"
      echo "$what: green=$expected, before and now"
    }
    judged() { # the result without what differs from run to run: times, and folders with a random name
      jq -S 'with_entries(if (.key | endswith("_ms")) then .value = (.value != null) else . end)' <<< "$GATE" \
        | sed -E 's/duration_ms:? [0-9.]+|[0-9.]+ ?ms/<t>/g; s#/tmp/[A-Za-z0-9_-]+-[a-z0-9_]{8}#/tmp/<d>#g' \
        | jq 'del(.canon_ms, .canon_red)'
    }
    tree="$work/ts-target"
    then_and_now "the repository as it is" true HEAD
    echo 'export const half = (n: number): number => n / 2;' > "$tree/src/half.ts" && commit "$tree"
    then_and_now "a good change, with a verify command" true HEAD~1 --verify-cmd "node --version"
    echo 'export const half = (n: number): string => n / 2;' > "$tree/src/half.ts" && commit "$tree"
    then_and_now "a change that breaks a type" false HEAD~1
    git -C "$tree" checkout -q HEAD~1 -- . && git -C "$tree" rm -qf --cached src/half.ts && rm "$tree/src/half.ts"
    printf '%s\n' 'import { test } from "node:test";' 'import assert from "node:assert";' \
      'test("wrong", () => { assert.equal(1, 2); });' > "$tree/test/wrong.test.ts" && commit "$tree"
    then_and_now "a change with a wrong test" false HEAD~1
    say "a profile without services: the same results by the code of $BEFORE and by this one"
    ;;
  pull)
    need_started
    repo "$FIXTURES/services/outbox"
    # a name of its own each time: add-repo takes a copy of something else for what it is
    nth=1
    while printf 'Authorization: token %s\n' "$(cat "$SECRETS/swarm-admin.token")" | curl -sf --noproxy '*' -o /dev/null \
      -H @- "http://localhost:3000/api/v1/repos/$(active_owner)/stack-services-$nth"; do nth=$((nth + 1)); done
    make --no-print-directory add-repo SRC="$work/outbox" NAME="stack-services-$nth" > "$work/out" 2>&1 || { tail -5 "$work/out"; die "add-repo failed"; }
    grep -E '^the swarm starts from GREEN' "$work/out" || { tail -20 "$work/out"; die "the base is not green"; }
    before="$(served postgres)"
    ./scripts/product_proofs.sh green || die "a green pull request was not merged"
    [ "$(served postgres)" -gt "$before" ] || die "the check never asked for the database"
    echo "the check had $(($(served postgres) - before)) new database(s)"
    ./scripts/product_proofs.sh red || die "a failing test did not stay open"
    ;;
  carried | eleven | pushed)
    # a copy of the tree of before and of this one, as a user has them before and after a
    # pull; the swarm's own Forgejo keeps running
    P=lane-d-forgejo at=127.0.0.9
    export COMPOSE_PROJECT_NAME="$P" SWARM_BIND_ADDR="$at" SWARM_LOCAL_CI=1 FORGEJO_URL="http://$at:3000"
    export OPENBAO_ADDR="http://$at:8200" FORGEJO_SERIES=
    nothing() { (cd "$work/new" && compose "--profile forgejo down --volumes") > /dev/null 2>&1; }
    after() {
      "$RUNTIME" rm -f "$P-bao" > /dev/null 2>&1
      nothing
    }
    mkdir "$work/old" "$work/new"
    git archive "$BEFORE" | tar -x -C "$work/old"
    git ls-files -z -co --exclude-standard | tar --null -T - -cf - | tar -xf - -C "$work/new"
    after # what a run that was cut off left
    "$RUNTIME" run -d --name "$P-bao" -p "$at:8200:8200" "$(awk -F '\t' '/^openbao\/openbao:/ { print $1 "@" $2 }' deploy/images.lock)" \
      server -dev -dev-root-token-id=dev-root -dev-listen-address=0.0.0.0:8200 > /dev/null || die "no OpenBao"
    provision() { # $1 = tree, $2 = the series it has to be
      (cd "$work/$1" && ./scripts/forgejo_provision.sh) > "$work/said" 2>&1 || { cat "$work/said"; die "provision: $1"; }
      server="$("$RUNTIME" ps -q --filter "label=com.docker.compose.project=$P" --filter label=com.docker.compose.service=forgejo)"
      "$RUNTIME" exec "$server" forgejo --version | tee "$work/version"
      grep -q "version $2\." "$work/version" || die "that is no Forgejo $2"
      printf 'user = "swarm-admin:%s"\n' "$(cat "$work/$1/deploy/.secrets/swarm-admin.password")" \
        | curl -sf --noproxy '*' -o /dev/null -K - "$FORGEJO_URL/api/v1/user" || die "the saved password is not this server's"
    }
    state() { python3 -I "$work/new/tests/fixtures/forgejo/state.py" "$@" "$FORGEJO_URL" "$work/new/deploy/.secrets"; }
    row() { "$RUNTIME" exec -u git "$server" sqlite3 -readonly /data/gitea/gitea.db "select $1"; }
    register() { # $1 = how the secret is asked for; the runner's scope afterwards
      printf %040d 7 | "$RUNTIME" exec -i -u git "$server" forgejo forgejo-cli actions register "$1" ${2:+"$2"} \
        --scope swarm/sandbox-repo --name local --labels swarm-gates > /dev/null || die "the runner is not registered"
      row "name || ' ' || owner_id || ' ' || repo_id from action_runner"
    }
    if [ "$1" = pushed ]; then
      # F4's own proof, unchanged: it pushes main's tip to `integration` too, so it is for a
      # server whose local check is not set up (that is a commit there). It asks localhost
      mkdir -p "$work/new/deploy/.secrets" "$work/home"
      provision new 15
      printf 'connect-to = "localhost:%s:'"$at"':%s"\n' 3000 3000 8200 8200 > "$work/home/.curlrc"
      git config -f "$work/home/git" "url.$FORGEJO_URL/.insteadOf" http://localhost:3000/
      CURL_HOME="$work/home" GIT_CONFIG_GLOBAL="$work/home/git" NO_PROXY="localhost,$at" no_proxy="localhost,$at" \
        "$work/new/scripts/finish_proofs.sh" forgejo-push || die "the bot's rights are not what they were"
      say "on 15 the bot pushes to a feature branch, and to main and integration it may not"
      exit 0
    fi
    mkdir -p "$work/old/deploy/.secrets"
    provision old 11
    cp -R "$work/old/deploy/.secrets" "$work/new/deploy/"
    ruled() { # $1 = tree: the checker's rights and the rule on `integration`, as its forgejo-gates sets them
      local what
      for what in access on; do
        "$RUNTIME" run --rm -i --network host -e "FORGEJO_URL=$FORGEJO_URL" -e FORGEJO_OWNER=swarm -e FORGEJO_REPO=sandbox-repo \
          -v "$work/$1/scripts/forgejo_admin.py:/app/scripts/forgejo_admin.py:ro" "$AGENT_TAG" \
          python scripts/forgejo_admin.py "$what" < "$work/new/deploy/.secrets/swarm-admin.token" || die "the rules cannot be set"
      done
    }
    ruled old
    state make || die "no data on 11"
    hook=/data/git/repositories/swarm/sandbox-repo.git/hooks/pre-receive.d/swarm-protect
    "$RUNTIME" exec -i -u git "$server" sh -c 'cat > "$1" && chmod 755 "$1"' _ "$hook" < "$work/new/deploy/forgejo/pre-receive-swarm-protect.sh"
    register --secret-stdin -
    state read > "$work/on11.json" || die "11 does not answer"

    provision new 15
    ! grep -E '^(forgejo-provision: (created|seeded|gave|installed)|changed: )' "$work/said" || die "15 did not have it all"
    grep '^forgejo-series: ' "$work/said" || die "the terminal does not say whose data these are"
    state read > "$work/on15.json" || die "15 does not answer"
    state same "$work/on11.json" "$work/on15.json" || die "15 does not have what 11 had"
    "$RUNTIME" exec -u git "$server" cat "$hook" | cmp - deploy/forgejo/pre-receive-swarm-protect.sh || die "the hook is another"
    ! ruled new | grep '^changed: ' || die "the rules were not all there"
    register --secret-stdin=true | tee "$work/runner"
    repo_id="$(row "id from repository where lower_name = 'sandbox-repo'")"
    [ "$(cat "$work/runner")" = "local 0 $repo_id" ] || die "the runner is not the repository's alone"
    state push after-15 || die "the bot cannot push on 15"
    if [ "$1" = carried ]; then
      say "what 11 had is there on 15"
      exit 0
    fi
    # chosen again: what 11 had, without what came later; then 15 again, with what it had
    FORGEJO_SERIES=11 provision new 11
    grep '^forgejo-series: ' "$work/said" || die "the terminal does not say whose data these are"
    state read > "$work/again.json" || die "11 does not answer"
    state same "$work/on11.json" "$work/again.json" && state same "$work/again.json" "$work/on11.json" \
      || die "11 does not have what it had, or more"
    register --secret-stdin=true
    state push after-11 || die "the bot cannot push on 11"
    provision new 15
    state read > "$work/last.json" || die "15 does not answer"
    grep -q after-15 "$work/last.json" || die "15 lost what was made on it"
    ! grep -q after-11 "$work/last.json" || die "what was made on 11 is mixed into 15's"
    FORGEJO_SERIES=11 provision new 11
    state read > "$work/last.json" || die "11 does not answer"
    grep -q after-11 "$work/last.json" || die "11 lost what was made on it"
    [ "$("$RUNTIME" exec "$server" ls /kept | tr '\n' ' ')" = "11 15 " ] || die "not both are kept"
    # and on a machine that began with 15: 11 is another server, with accounts of its own
    nothing
    provision new 15 > /dev/null
    FORGEJO_SERIES=11 provision new 11 > /dev/null
    grep 'it begins empty' "$work/said" || die "11 has something nobody made on it"
    provision new 15 > /dev/null
    grep 'the password of swarm-admin is' "$work/said" || die "the password is still 11's"
    say "11 can be chosen, with what it had and from nothing"
    ;;
  suite)
    image="$(awk -F '\t' '/^pgvector\/pgvector:/ { print $1 "@" $2 }' deploy/images.lock)"
    beside="lane-d-suite-$$"
    after() { "$RUNTIME" rm -f "$beside" > /dev/null 2>&1; }
    "$RUNTIME" run -d --name "$beside" -p 127.0.0.1::5432 -e POSTGRES_HOST_AUTH_METHOD=trust \
      --tmpfs /var/lib/postgresql/data "$image" > /dev/null || die "no PostgreSQL"
    port="$("$RUNTIME" port "$beside" 5432/tcp | head -1)" port="${port##*:}"
    # its first server, which makes the database, listens on the socket alone
    tries=60; until "$RUNTIME" exec "$beside" psql -h 127.0.0.1 -U postgres -qc 'select 1' > /dev/null 2>&1; do
      [ $((tries -= 1)) -gt 0 ] || die "PostgreSQL does not answer"; sleep 1; done
    parts=()
    for k in 0 1 2 3; do
      "$RUNTIME" exec "$beside" createdb -U postgres "swarm_$k" || die "no database"
      mapfile -t files < <(find tests -maxdepth 1 -name 'test_*.py' | sort | awk -v k="$k" 'NR % 4 == k')
      DATABASE_URL="postgres://postgres@127.0.0.1:$port/swarm_$k" REQUIRE_POSTGRES=1 \
        uv run --no-sync pytest -q -rsfE -p no:cacheprovider --basetemp="$work/bt$k" "${files[@]}" > "$work/part$k" 2>&1 &
      parts+=($!)
    done
    red=""
    for k in 0 1 2 3; do wait "${parts[$k]}" || red+=" $k"; done
    grep -hE '^(FAILED|ERROR|SKIPPED)|(passed|failed).* in ' "$work"/part? | cut -c1-300
    [ -z "$red" ] || { for k in $red; do
    sed -n '/^=* \(FAILURES\|ERRORS\) =*$/,/^=* \(warnings summary\|short test\)/p' "$work/part$k" | tail -150 | grep . \
      || tail -60 "$work/part$k" # it ended before it could say what failed
  done; die "red in part$red"; }
    ran=$(($(grep -hoE '[0-9]+ passed' "$work"/part? | cut -d' ' -f1 | paste -sd+)))
    say "$(find tests -maxdepth 1 -name 'test_*.py' | wc -l) test files beside PostgreSQL: $ran passed"
    ;;
  on15)
    shift
    [ $# -gt 0 ] || die "usage: lane_d_proofs.sh on15 <command>"
    answers() { curl -sSf --noproxy '*' http://localhost:3000/api/v1/version | jq -r .version; }
    was="$(answers)"
    case "$was" in 15.*) ;; *) die "the running server is Forgejo ${was:-that does not answer}" ;; esac
    "$@" || exit 1
    [ "$(answers)" = "$was" ] || die "another server answers now: $(answers)"
    say "on Forgejo $was"
    ;;
  rights)
    need_started
    repository="$(active_owner)/$(active_repo)"
    # a pushed branch needs a commit of its own; the header is no argument of git's
    header="Authorization: token $(cat "$SECRETS/swarm-bot.token")"
    as_bot() { GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="$header" \
      GIT_CONFIG_KEY_1=push.negotiate GIT_CONFIG_VALUE_1=false no_proxy=localhost NO_PROXY=localhost git "$@"; }
    as_bot clone -q --branch integration "http://localhost:3000/$repository.git" "$work/clone" || die "the repository cannot be read"
    git -C "$work/clone" -c user.name=x -c user.email=x@example.invalid commit -q --allow-empty -m "a probe"
    for branch in main integration; do # integration stands on main: neither is refused by git itself
      if as_bot -C "$work/clone" push -q origin "HEAD:$branch" 2> "$work/said"; then
        die "the bot pushed to $branch of $repository: take $(git -C "$work/clone" rev-parse HEAD), an empty commit, away again"; fi
      grep -m 1 -iE 'not allowed to push to protected branch' "$work/said" || { cat "$work/said"; die "$branch: refused for another reason"; }
    done
    branch="feature/proof-rights-$(date -u +%s)"
    as_bot -C "$work/clone" push -q origin "HEAD:$branch" 2> "$work/said" || { cat "$work/said"; die "the bot may not push to $branch"; }
    as_bot -C "$work/clone" push -q origin ":$branch" 2> "$work/said" || { cat "$work/said"; die "$branch is left on the server"; }
    may="$(curl -sSf --noproxy '*' -H @<(printf '%s\n' "$header") "http://localhost:3000/api/v1/repos/$repository" | jq -c .permissions)"
    [ "$(jq -r .admin <<< "$may")" = false ] || die "the bot's rights are ${may:-unknown}"
    say "$repository: main and integration refuse the bot by their rules, $branch took its push, and the bot is no administrator"
    ;;
  *) echo "usage: lane_d_proofs.sh tools|checksum|containerfile|unchanged|gate|services|sealed|canon|shape <name>|alone|pull|pushed|carried|eleven|suite|on15 <command>|rights" >&2; exit 2 ;;
esac
