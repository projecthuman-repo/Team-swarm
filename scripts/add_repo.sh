#!/usr/bin/env bash
# `make add-repo SRC=<path or public URL> [NAME=]` (product round P1): a copy of
# the repository for the swarm to work on, in the local Forgejo.
#   1. SRC is read and never written; no credential is asked for or stored
#   2. the copy: `main` is SRC's current commit, `integration` the same plus the
#      checks profile (.swarm/checks.toml, proposed where the repository has none)
#   3. labels, branch rules, the bot's access, the local check of pull requests
#   4. the target image: the agents' image with the repository's toolchain and
#      dependencies
#   5. the repository's own checks, once, on the untouched integration
#   6. FORGEJO_OWNER, FORGEJO_REPO and AGENT_IMAGE in deploy/.env, and what reads
#      them restarted
# One repository is active at a time. For a repository added before, 2 is what it
# was and the rest is made sure of: running this again switches.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=add-repo
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
[ -n "${SRC:-}" ] || die "usage: make add-repo SRC=<a checkout, or a public URL> [NAME=<name>]"
need_started
mkdir -p "$LOGS" "$LOCAL/repos"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
# lane B: no prompt of a pack is released while the repository changes, and however this ends
# the pack runner goes on, with the repository deploy/.env names then
trap 'rm -rf "${work:?}"; env -u FORGEJO_REPO -u FORGEJO_OWNER ./scripts/pack.sh runner' EXIT
export GIT_TERMINAL_PROMPT=0 GIT_LFS_SKIP_SMUDGE=1

# --- 1. the source -------------------------------------------------------------------
case "$SRC" in
  http://*@* | https://*@*) die "SRC has a user or a password in it: none is taken. Clone it yourself and give the path" ;;
  http://* | https://*)
    url="${SRC%/}" from="$SRC"
    name="${url##*/}" name="${name%.git}"
    git -c credential.helper= clone -q --no-tags "$SRC" "$work/repo" 2> "$work/err" \
      || die "cannot clone $SRC without a credential ($(tail -1 "$work/err")). A private repository is given as a path"
    ;;
  *://* | *@*:*) die "SRC=$SRC: a path or a public http(s) URL. Clone it yourself and give the path" ;;
  *)
    [ -d "$SRC" ] || die "SRC=$SRC: no such directory"
    from="$(cd "$SRC" && pwd -P)"
    prefix="$(git -C "$from" rev-parse --show-prefix 2> /dev/null)" || die "$from is not a git repository: git init, commit, and run this again"
    [ -z "$prefix" ] || die "$from is inside a repository: SRC=$(git -C "$from" rev-parse --show-toplevel)"
    git -C "$from" rev-parse -q --verify HEAD > /dev/null || die "$from has no commit yet"
    [ "$(git -C "$from" rev-parse --is-shallow-repository)" != true ] \
      || die "$from is a shallow clone: git -C '$from' fetch --unshallow, then run this again"
    name="$(basename "$from")"
    # status without its lock: it would write the index of SRC
    dirty="$(GIT_OPTIONAL_LOCKS=0 git -C "$from" status --porcelain | wc -l | tr -d ' ')"
    [ "$dirty" = 0 ] || say "note: $dirty uncommitted file(s) in $from stay there; the swarm gets the last commit"
    git clone -q --no-local --no-tags "$from" "$work/repo" 2> "$work/err" || die "cannot read $from: $(tail -1 "$work/err")"
    # what is checked out there, be it a branch or a commit alone
    git -C "$work/repo" checkout -q --detach "$(git -C "$from" rev-parse HEAD)" 2> /dev/null \
      || { git -C "$work/repo" fetch -q "$from" HEAD && git -C "$work/repo" checkout -q --detach FETCH_HEAD; } \
      || die "cannot read the current commit of $from"
    ;;
esac
name="${NAME:-$name}"
[[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$ ]] || die "NAME=$name: letters, digits, '.', '_' and '-' only, 100 at most"
case "$name" in *.git | *.wiki | *.rss | *.atom) die "NAME=$name: Forgejo reserves that ending; give another NAME=" ;; esac
commit="$(git -C "$work/repo" rev-parse HEAD)" || die "$SRC has no commit"
! git -C "$work/repo" ls-tree -r HEAD | grep -q '^160000 ' \
  || say "warning: it has submodules; the swarm sees them as empty folders"
! git -C "$work/repo" grep -q 'filter=lfs' HEAD -- '*.gitattributes' .gitattributes 2> /dev/null \
  || say "warning: it uses git-lfs; the swarm sees those files as small pointers"

# a task runs on the repository that is active when an agent takes it
export FORGEJO_REPO="$name" FORGEJO_OWNER
FORGEJO_OWNER="$(active_owner)"
active="$(env_value FORGEJO_REPO)"
./scripts/pack.sh runner-down # lane B
inflight="$("$RUNTIME" exec "$(service postgres)" psql -U postgres -d swarm -tAc \
  "SELECT count(*) FROM tasks WHERE status IN ('pending', 'claimed', 'escalated')")"
[ "${inflight:-0}" = 0 ] || die "$inflight task(s) on ${active:-sandbox-repo} have not ended: make status, and run this again when they have"

# --- 2. the copy -------------------------------------------------------------------------
root="$SECRETS/swarm-admin.token"
push() { # $@ = refspecs, as the administrator
  GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $(cat "$root")" \
    GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null no_proxy=localhost NO_PROXY=localhost \
    git -C "$work/repo" push -q "http://localhost:3000/$FORGEJO_OWNER/$name.git" "$@" 2> "$work/err" \
    || die "the copy could not be pushed: $(tail -3 "$work/err")"
}
profile() { "$RUNTIME" run --rm -i --network none "$AGENT_TAG" "$@"; }
if git -C "$work/repo" cat-file -e HEAD:.swarm/checks.toml 2> /dev/null; then
  proposed=""
else
  # shellcheck disable=SC2016 # expanded inside the container
  proposed="$(git -C "$work/repo" archive HEAD | profile sh -c \
    'mkdir /tmp/repo && tar -xf - -C /tmp/repo && python scripts/profile_init.py /tmp/repo' 2> "$work/err")" \
    || die "no checks profile could be proposed: $(tail -1 "$work/err")"
fi
there="$(admin repo)" || exit 1
if [ "$there" = missing ] || [ "$there" = "exists -" ]; then
  if [ -n "$proposed" ] && ! grep -qE '^\[\[(fast|types|full)\]\]' <<< "$proposed"; then
    die "no checks were found in $name (no tests, no linter, in Python or Node). Write .swarm/checks.toml — conventions/checks-profile.md says how — commit it, and run this again"
  fi
  git -C "$work/repo" checkout -q -B main "$commit"
  git -C "$work/repo" checkout -q -B integration
  if [ -n "$proposed" ]; then
    mkdir -p "$work/repo/.swarm"
    { echo "# Proposed by the swarm from this repository's manifests (make add-repo)."
      echo "# Format: conventions/checks-profile.md of the swarm."
      sed '1,/^$/d' <<< "$proposed"; } > "$work/repo/.swarm/checks.toml"
    git -C "$work/repo" add -f .swarm/checks.toml
    git -C "$work/repo" -c user.name=swarm-admin -c user.email=swarm-admin@swarm.local \
      -c commit.gpgsign=false -c core.hooksPath=/dev/null \
      commit -qm "The swarm's checks profile" || die "the profile could not be committed"
  fi
  [ "$there" != missing ] || admin create || exit 1
  # main first and alone: the first branch pushed is the default one
  push "$commit:refs/heads/main"
  push "refs/heads/integration:refs/heads/integration"
  say "copied $from at ${commit:0:9} to $FORGEJO_OWNER/$name"
else
  # the same repository, or another one of this name?
  # Its main may have gone on in Forgejo, where a human merged the swarm's work
  git -C "$work/repo" cat-file -e "${there#exists }^{commit}" 2> /dev/null \
    || [ "$(cat "$LOCAL/repos/$name" 2> /dev/null)" = "$from" ] \
    || die "$FORGEJO_OWNER/$name in Forgejo is a copy of something else: give this one another NAME="
  [ "${there#exists }" = "$commit" ] \
    || say "note: the copy stays as it is, main at ${there:7:9}; a new NAME= takes today's commit of $from (${commit:0:9})"
  say "$FORGEJO_OWNER/$name is there: made the active repository again"
fi

# --- 3. labels, rules, access, the local check -------------------------------------------------
for _ in $(seq 30); do # the API knows a pushed branch a moment later
  case "$(admin repo)" in "exists -") sleep 1 ;; *) break ;; esac
done
FORGEJO_TOKEN="$(cat "$root")" ./scripts/forgejo_setup.sh > "$LOGS/setup.log" 2>&1 || { tail -3 "$LOGS/setup.log" >&2; die "labels and branch rules could not be set"; }
admin access > /dev/null || exit 1
AGENT_IMAGE="$(target_tag "$name")"
export AGENT_IMAGE

# --- 4. the target image --------------------------------------------------------------------------
./scripts/target_build.sh || die "the target image was not built; ${active:-sandbox-repo} stays the active repository"

# --- 5. where the swarm starts from ----------------------------------------------------------------
say "running the repository's own checks once, on integration, in that image"
rm -rf "${work:?}/base"
GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $(cat "$root")" \
  no_proxy=localhost NO_PROXY=localhost \
  git clone -q --branch integration "http://localhost:3000/$FORGEJO_OWNER/$name.git" "$work/base" \
  || die "the copy could not be read back"
base="$(git -C "$work/base" rev-parse HEAD)"
git -C "$work/base" bundle create -q "$work/bundle" HEAD refs/heads/integration
nonce="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
size="$(chosen SANDBOX_TMPFS_SIZE)" limit="$(chosen QUALITY_CHECK_TIMEOUT_S)"
# shellcheck disable=SC2016 # expanded inside the container
{ echo "$nonce"; cat "$work/bundle"; } | "$RUNTIME" run --rm -i --init --network none --read-only \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs "/tmp:size=${size:-4g}" --tmpfs /home/swarm:size=1g \
  -e "QUALITY_CHECK_TIMEOUT_S=${limit:-300}" "$AGENT_IMAGE" bash -c '
    IFS= read -r nonce
    cat > /tmp/bundle && git clone -q --branch integration /tmp/bundle /tmp/repo && rm /tmp/bundle || exit 1
    exec python -m agent.gate_entry --repo /tmp/repo --base "$1" <<< "$nonce"' _ "$base" \
  > "$LOGS/base-gate.log" 2>&1
line="$(sed -n "s/^SWARM-GATE-RESULT $nonce //p" "$LOGS/base-gate.log" | tail -1)"
gate="the checks did not end (a time limit?); $LOGS/base-gate.log" green=no
if [ -n "$line" ]; then
  gate="$(profile python -c '
import json, sys
r = json.load(sys.stdin)
if r["green"]:
    print("green")
else:
    stage = "full" if r["stage2_ms"] is not None else "types" if r["types_ms"] is not None else "setup"
    print("red in the stage", stage)
    print("\n".join("  | " + x[:160] for x in r["output"].strip().splitlines()[-15:]))' <<< "$line")"
  [ "$gate" != green ] || green=yes
fi

# --- 6. make it the active one --------------------------------------------------------------------------
put_setting FORGEJO_OWNER "$FORGEJO_OWNER"
put_setting FORGEJO_REPO "$name"
put_setting AGENT_IMAGE "$AGENT_IMAGE"
printf '%s\n' "$from" > "$LOCAL/repos/$name"
logged gates ./scripts/forgejo_gates.sh
# what reads the settings, and nothing it stands on
logged swarm compose "--profile swarm up -d --no-deps --build relay agent-backend agent-frontend agent-review agent-triage"
# the opt-in engines read the same settings
if running mini-engine; then logged engines make --no-print-directory engines; fi
if running codex-engine; then logged codex make --no-print-directory codex-engine; fi
for role in backend frontend review triage; do # lane B: the agents of the api tier
  ! running "api-agent-$role" || { ./scripts/api_tier.sh renew || exit 1; break; }
done

echo
echo "the active repository is $FORGEJO_OWNER/$name: http://localhost:3000/$FORGEJO_OWNER/$name"
echo "its checks (.swarm/checks.toml on integration${proposed:+, proposed by the swarm: read it}):"
git -C "$work/base" show HEAD:.swarm/checks.toml | sed 's/^/  | /'
grep -h ' has a gates job of its own' "$LOGS/gates.log" || true
if [ "$green" = yes ]; then
  echo "the swarm starts from GREEN: these checks pass on integration as it is"
else
  echo "the swarm starts from RED: every task will be red until this is repaired — $gate"
fi
echo 'next: make task TITLE="…" [BODY=<file>]'
