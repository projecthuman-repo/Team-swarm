#!/usr/bin/env bash
# `make lane-d-check` (PHC-fit round, lane D): decides every row D0-D7 of
# docs/loop/lane-d/CHARTER.md from artifacts — files, recorded results, git —
# and never from what docs/loop/lane-d/STATE.md says about a row.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   LANE-D: READY       every row is proven on this code         exit 0
#   LANE-D: OWNER <n>   nothing left to do here, <n> rows wait    exit 3
#   LANE-D: OPEN <n>    <n> rows have work left here              exit 1
# That line is the last on standard output.
#
# What it reads:
#   docs/loop/lane-d/evidence.tsv   one row per check ("D2 …"), written by
#     scripts/finish_record.sh: name, result, commit, …
#       "<row> tests"    counts once it passed on a commit of this history: D7
#                        asks for the whole suite on the last code
#       a live proof     counts while the files it proves (the row's scope, below)
#                        have not changed since
#       D7's two         count while nothing outside docs/ and eval/reports/ has
#   docs/loop/lane-d/blocked.tsv    what cannot be done here, after three different
#     attempts: key, `attempts`, a committed file of this folder that tells them, the
#     reason. A key covers one proof, the one it stands beside below; what has none
#     cannot be blocked. The owner's action is a line "- <key> — …" of HANDOFF.md.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
LOOP="docs/loop/lane-d"
EVIDENCE="$LOOP/evidence.tsv"
# shellcheck disable=SC2034 # read by finish_lib.sh
BLOCKED="$LOOP/blocked.tsv"
OWNER="$LOOP/HANDOFF.md"
CHARTER_SHA=4493cb98e662c91546667ff2ca990fa496badaffa78f0701f673214209a8d9ed
TOOLS=(bun deno buf protoc opa semgrep supabase wrangler kyverno poetry)
SERVICES=(postgres valkey nats seaweedfs apicurio openbao)
SHAPES=(nest-postgres-buf fastapi-pgvector vite-react-bun worker-supabase
  express-jsonschema expo-jest python-scientific policy-opa-semgrep)
# the proofs of the finish round's F4 and the product round's P2, on the new server,
# each with its key; what a rule of the swarm stands on has none
FORGEJO=("D5:provision Forgejo is provisioned again without a change"
  "D5:push a bot's push to a feature branch" "D5:merge a green pull request is merged by Forgejo"
  "D5:failing a failing test stays open and status names the stage"
  "- on the running server too the bot may push feature branches alone"
  "- a weakened workflow or profile is not merged" "- the bot's push to main is refused"
  "- no public address answers from inside a job"
  "- a job reads no token and leaves nothing to the next"
  "D5:data data made on 11 is carried over" "D5:choice 11 can still be chosen")

# what a row's live proofs prove, the code they run through included: a change there
# makes them stale. A path that is not there would never change: `scope` asks for each
GATE=(agent/sandbox.py agent/stack_gate.py agent/toolchain.py agent/checks_profile.py agent/gate_entry.py agent/ci_sandbox.py
  agent/sealed_gate.py agent/canon.py agent/manifests.py agent/services.py agent/strays.py
  conventions/canon.toml)
BUILD=(deploy/Containerfile.target deploy/Containerfile.agent deploy/target deploy/tools.lock
  deploy/tools scripts/target_image.py scripts/target_build.sh scripts/target_base.sh
  scripts/target_conformance.py agent/toolchain.py)
BESIDE=(deploy/Containerfile.services deploy/compose.services.yaml deploy/services deploy/images.lock
  scripts/services.sh scripts/services_lib.sh agent/services.py agent/strays.py)
SERVER=(deploy/compose.yaml mk/lane-d.mk deploy/images.lock deploy/forgejo agent/ci_checker.py agent/ci_sandbox.py
  scripts/forgejo_admin.py scripts/forgejo_gates.sh scripts/forgejo_provision.sh
  scripts/forgejo_setup.sh scripts/product_lib.sh scripts/product_proofs.sh scripts/finish_proofs.sh)
CANON=(conventions/canon.toml agent/canon.py agent/manifests.py)
SHAPED=(scripts/profile_init.py scripts/profile_stack.py scripts/profile_gpu.py scripts/add_repo.sh scripts/lane_d_shapes.sh
  scripts/status.sh)
# how D1 to D5 are shown: the scripts, what a build is given, and the settings it reads
PROOFS=(scripts/lane_d_proofs.sh scripts/product_lib.sh scripts/runtime_inputs.sh deploy/agent-settings.toml)
STACKS=tests/fixtures/stacks
SCOPE=()

there() { local f; for f in "$@"; do tracked "$f" || todo "$f is not committed"; done; }
scope() { SCOPE=("$@"); there "$@"; }
attempted() { # $1 = key: its three attempts are told in a file of this folder; sets REASON
  local key kind arg reason
  while IFS=$'\t' read -r key kind arg reason || [ -n "$key" ]; do
    [ "$key" = "$1" ] && [ "$kind" = attempts ] && [ -n "$reason" ] || continue
    case "$arg" in
      "$LOOP"/CHARTER.md | "$LOOP"/STATE.md | "$LOOP"/JOURNAL.md | "$LOOP"/HANDOFF.md) continue ;;
      "$LOOP"/DECISIONS.md | "$LOOP"/LEDGER.md | "$LOOP"/*.tsv) continue ;;
    esac
    if holds attempts "$arg"; then REASON="$reason"; return 0; fi
  done 2> /dev/null < "$BLOCKED"
  return 1
}
# $1 = the evidence's name, $2 = the key that may cover it, if any. A stale result,
# be it a pass or a failure, is work here whatever is blocked.
shown() {
  local CODE=("${SCOPE[@]}") why
  judge "$EVIDENCE" "$1" && return
  why="$WHY"
  case "$why" in FAIL | SKIP) judge "$EVIDENCE" "$1" "$why" || why="$why, $WHY" ;; esac
  case "$why" in
    "never run" | FAIL | SKIP)
      if [ -n "${2:-}" ] && attempted "$2"; then
        WAITS+=("$1: $why: $REASON")
        says "$OWNER" "^- $2 — .+" || todo "HANDOFF.md has no line \"- $2 — <the action>\""
        return
      fi ;;
  esac
  todo "$1: $why"
}
# the proofs of earlier rounds do not say which Forgejo answered them; `on15` asks it
on15() {
  local CODE=("${SCOPE[@]}")
  shown "$@"
  judge "$EVIDENCE" "$1" || return 0
  awk -F '\t' -v n="$1" '$1 == n && $6 ~ /lane_d_proofs\.sh on15 / { found = 1 } END { exit !found }' "$EVIDENCE" \
    || todo "$1: not recorded through lane_d_proofs.sh on15"
}
tests_of() { judge "$EVIDENCE" "$1 tests" PASS any || todo "$1 tests: $WHY"; }

row D0
there "$LOOP"/{CHARTER,STATE,JOURNAL,HANDOFF,DECISIONS,LEDGER}.md "$EVIDENCE" \
  scripts/lane_d_check.sh mk/lane-d.mk conventions/extensions.d/lane-d.toml \
  tests/test_lane_d_check.py
[ "$(sha256sum "$LOOP/CHARTER.md" 2>/dev/null | cut -d' ' -f1)" = "$CHARTER_SHA" ] \
  || todo "CHARTER.md is not the post, unchanged"
says Makefile '^-include mk/\*\.mk$' || todo "the Makefile does not include mk/*.mk"
says mk/lane-d.mk '^lane-d-check:' || todo "make lane-d-check does not exist"
says "$LOOP/JOURNAL.md" '· D0 ·' || todo "the journal has no line for D0"
tests_of D0
close_row

row D1
scope "${BUILD[@]}" "${GATE[@]}" "${PROOFS[@]}" deploy/images.lock \
  tests/fixtures/{toolchains,ts-target}
for t in "${TOOLS[@]}"; do
  says deploy/tools.lock "^name = \"$t\"$" || todo "deploy/tools.lock has no entry for $t"
done
for f in tools/yarn4/yarn.lock tools/{js/bun.lock,deno/deno.lock,poetry.lock} older/requirements.txt \
  managers/{npm/package-lock.json,pnpm/pnpm-lock.yaml,yarn/yarn.lock,uv/uv.lock,pip/requirements.txt}; do
  tracked "tests/fixtures/toolchains/$f" || todo "no fixture has tests/fixtures/toolchains/$f"
done
for t in "${TOOLS[@]}" pnpm yarn; do # the last two come with Node's own corepack
  grep -qiE "^\| *\`?$t\`? *\|" conventions/licensing.md || todo "conventions/licensing.md has no row for $t"
done
tests_of D1
shown "D1 every tool answers in its image" D1:tools
shown "D1 a tool with a wrong checksum fails the build"
shown "D1 a containerfile is built on the agent image and checked" D1:containerfile
shown "D1 an image built with none of this is what it was"
close_row

row D2
# the check of a pull request comes from the server's own runner
scope "${BUILD[@]}" "${BESIDE[@]}" "${GATE[@]}" "${SERVER[@]}" "${PROOFS[@]}" \
  scripts/add_repo.sh tests/fixtures/{services,ts-target}
for s in "${SERVICES[@]}"; do
  says deploy/compose.services.yaml "^  check-$s:" || todo "no service beside the checks for $s"
done
says deploy/images.lock '^([a-z.]+/)*apache/age:' || todo "deploy/images.lock has no Apache AGE"
tests_of D2
shown "D2 the gate is green beside Postgres and a stream" D2:gate
shown "D2 the pull request's check is green beside them" D2:pull
shown "D2 every service answers and starts fresh for each run" D2:services
shown "D2 no public address answers from inside a service"
shown "D2 a profile without services is judged as before"
close_row

row D3
tests_of D3
there "${SHAPED[@]}" "${PROOFS[@]}"
for s in "${SHAPES[@]}"; do
  SCOPE=("${BUILD[@]}" "${BESIDE[@]}" "${GATE[@]}" "${SERVER[@]}" "${CANON[@]}" \
    "${SHAPED[@]}" "${PROOFS[@]}" "$STACKS/$s" "$STACKS/_with/$s")
  there "$STACKS/$s" "$STACKS/_with/$s"
  shown "D3 $s" "D3:$s"
done
close_row

row D4
scope "${CANON[@]}" "${GATE[@]}" "${PROOFS[@]}"
tests_of D4
shown "D4 the canon turns a real gate red and an override turns it green"
close_row

row D5
scope "${SERVER[@]}" "${GATE[@]}" "${PROOFS[@]}" scripts/status.sh tests/fixtures/forgejo
servers="$(sed 's/#.*//' deploy/images.lock | grep -oE '(^|/)forgejo/forgejo:[0-9]+' | grep -oE '[0-9]+$' | sort -u)"
grep -qx 11 <<< "$servers" || todo "deploy/images.lock does not keep a Forgejo 11"
[ -n "$(grep -vx 11 <<< "$servers")" ] || todo "deploy/images.lock has no newer Forgejo"
default="$(sed 's/#.*//' deploy/compose.yaml | grep -oE '^ +image:.*forgejo/forgejo:[0-9]+' | grep -oE '[0-9]+$')"
case "$default" in "" | *11*) todo "deploy/compose.yaml still starts Forgejo ${default:-of no version}" ;; esac
tests_of D5
for p in "${FORGEJO[@]}"; do
  key="${p%% *}" p="${p#* }"
  case "$p" in # these three start servers of their own, whose version they choose
    "a bot's push to a feature branch" | *"carried over" | *"still be chosen") shown "D5 $p" "${key#-}" ;;
    *) on15 "D5 $p" "${key#-}" ;;
  esac
done
close_row

row D6
scope deploy/k8s deploy/k8s/install.sh deploy/images.lock scripts/k8s_{task.sh,node.sh,forward.py,ways_out.py}
# a chart that floats: an install or an upgrade without one full version. Comments go
# first, then lines that go on are joined, then each command stands alone
floats="$(git ls-files -z 'deploy/k8s/*.sh' | xargs -0 cat -- /dev/null | sed -E 's/(^|[[:space:]])#.*//' \
  | sed -e ':a' -e '/\\$/N; s/\\\n//; ta' | sed -E 's/(&&|\|\||[;|])/\n/g' \
  | grep -E '(^|[[:space:]("])helm[[:space:]]([^#]*[[:space:]])?(install|upgrade)([[:space:]]|$)' \
  | grep -vcE -- '--version[ =]["'"'"']?v?[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?["'"'"']?([[:space:]]|$)')"
[ "$floats" = 0 ] || todo "$floats charts of deploy/k8s have no fixed version"
tests_of D6
shown "D6 one task went through the cluster to a pushed branch" D6:cluster
close_row

row D7
there docs/STACKS.md
for word in '\[toolchain\]' '\[services\]' '\[canon\]' "${SHAPES[@]}"; do
  says docs/STACKS.md "$word" || todo "docs/STACKS.md does not tell $word"
done
SCOPE=("${PRODUCT_CODE[@]}") # everything but documents and reports
shown "D7 ci-local"
shown "D7 postgres suite"
[ -z "$(git status --porcelain)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify "origin/$(git branch --show-current)")" ] \
  || todo "the last commit is not pushed"
if [ $((n_open + ${#TODO[@]})) = 0 ]; then # the line this run is about to end with
  line="LANE-D: READY"
  [ "$n_owner" = 0 ] || line="LANE-D: OWNER $n_owner"
  [ "$(head -1 "$OWNER")" = "$line" ] || todo "HANDOFF.md does not begin with \"$line\""
fi
close_row

if [ "$n_open" -gt 0 ]; then
  echo "LANE-D: OPEN $n_open"
  exit 1
elif [ "$n_owner" -gt 0 ]; then
  echo "LANE-D: OWNER $n_owner"
  exit 3
fi
echo "LANE-D: READY"
