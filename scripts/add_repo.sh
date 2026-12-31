#!/usr/bin/env bash
# `make add-repo SRC=<path or address> [NAME=]` (product round P1): a copy of
# the repository for the swarm to work on, in the local Forgejo.
#   1. SRC is read and never written; no credential is asked for or stored. An address of
#      a private repository is read with this machine's own git or gh login (lane C)
#   2. the copy: `main` is SRC's current commit, `integration` the same plus the
#      checks profile (.swarm/checks.toml, proposed where the repository has none)
#   3. labels, branch rules, the bot's access, the local check of pull requests
#   4. the target image: the agents' image with the repository's toolchain and
#      dependencies
#   5. the repository's own checks, once, on the untouched integration
#   6. FORGEJO_OWNER, FORGEJO_REPO and AGENT_IMAGE in deploy/.env, and what reads
#      them restarted
# The first repository added takes the sample's place; each further one is served beside
# those that are there, by containers of its own on its own image (scripts/repos_lib.sh),
# and deploy/.env stays as it is. For a repository added before, 2 is what it was and the
# rest is made sure of. SWARM_REPOS_AT_ONCE=0: one is active at a time, and adding switches.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=add-repo
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
[ -n "${SRC:-}" ] || die "usage: make add-repo SRC=<a checkout, or an address> [NAME=<name>]"
own_addresses
need_started
mkdir -p "$LOGS" "$LOCAL/repos"
work="$(mktemp -d)"
again="" # lane C: the note that it was taken out goes back where this does not come to its end
# lane B: no prompt of a pack is released while the repository changes, and however this ends
# the pack runner goes on, with the repository deploy/.env names then
trap 'rm -rf "${work:?}"; [ -z "$again" ] || : > "$again"; env -u FORGEJO_REPO -u FORGEJO_OWNER ./scripts/pack.sh runner' EXIT
export GIT_TERMINAL_PROMPT=0 GIT_ASKPASS="" SSH_ASKPASS="" GIT_LFS_SKIP_SMUDGE=1
git() { command git -c core.hooksPath=/dev/null "$@"; } # lane C: no hook of this machine's or shell's

# --- 1. the source -------------------------------------------------------------------
kind=path
! is_address "$SRC" || kind=address
case "$kind $SRC" in
  *" http://"*@* | *" https://"*@* | *://*:*@*) die "SRC has a user or a password in it: none is taken. Clone it yourself and give the path" ;;
  address*)
    url="${SRC%/}" from="$SRC"
    name="${url##*[/:]}" name="${name%.git}"
    say "reading $SRC"
    own_git "$SRC" -c core.hooksPath=/dev/null clone -q -c core.hooksPath=/dev/null --no-tags -- "$SRC" "$work/repo" || die "cannot read $SRC with this machine's own git or gh login $(no_login "$SRC"). Sign in (gh auth login, or an SSH key), and run this again. Or: Clone it yourself and give the path"
    ;;
  *://* | *@*:*) die "SRC=$SRC: a path, or an http(s) or SSH address. Clone it yourself and give the path" ;;
  *)
    [ -d "$SRC" ] || die "SRC=$SRC: no such directory"
    from="$(cd "$SRC" && pwd -P)"
    case "$(LC_ALL=C git -C "$from" rev-parse 2>&1)" in
      *"dubious ownership"*) die "$from belongs to another user, and git reads it only when you say so, for both of these: for d in '$from' '$from/.git'; do git config --global --add safe.directory \"\$d\"; done" ;;
    esac
    prefix="$(git -C "$from" rev-parse --show-prefix 2> /dev/null)" || die "$from is not a git repository: git init, commit, and run this again"
    [ -z "$prefix" ] || die "$from is inside a repository: SRC=$(git -C "$from" rev-parse --show-toplevel)"
    git -C "$from" rev-parse -q --verify HEAD > /dev/null || die "$from has no commit yet"
    [ "$(git -C "$from" rev-parse --is-shallow-repository)" != true ] \
      || die "$from is a shallow clone: git -C '$from' fetch --unshallow, then run this again"
    name="$(basename "$from")"
    # status without its lock: it would write the index of SRC
    dirty="$(GIT_OPTIONAL_LOCKS=0 git -C "$from" status --porcelain | wc -l | tr -d ' ')"
    [ "$dirty" = 0 ] || say "note: $dirty uncommitted file(s) in $from stay there; the swarm gets the last commit"
    git clone -q -c core.hooksPath=/dev/null --no-local --no-tags "$from" "$work/repo" 2> "$work/err" || die "cannot read $from: $(tail -1 "$work/err")"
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
[ -z "$(git -C "$work/repo" ls-tree -r HEAD | sed -n '/^160000 /p')" ] \
  || say "warning: it has submodules; the swarm sees them as empty folders"
! git -C "$work/repo" grep -q 'filter=lfs' HEAD -- '*.gitattributes' .gitattributes 2> /dev/null \
  || say "warning: it uses git-lfs; the swarm sees those files as small pointers"

# a task runs on the repository that is active when an agent takes it. Lane C: only the
# tasks of whose worker is replaced have to have ended
active="$(env_value FORGEJO_REPO)" place=first
[ -z "${REGISTRY:-}" ] || name="$(known_as "$name")"
if several; then
  [ -s "$FIRST" ] || note_first "$(first_named)" # this shell's word is another one's below
  place="$(place_of "$name")" active="$(first_repo)"
  # one owner holds for all that are served, in every container
  [ "$place$(more_repos)" = first ] || [ "$(lower "$(active_owner)")" = "$(lower "$(its_owner)")" ] \
    || die "FORGEJO_OWNER=$(active_owner): the repositories served here are $(its_owner)'s, and all have the same owner: FORGEJO_OWNER=$(its_owner) make add-repo SRC='$SRC'${NAME:+ NAME=$NAME}"
  if [ "$place" = more ]; then
    images_know
    active="$name"
  fi
fi
./scripts/pack.sh runner-down # lane B: before the tasks are counted
whose="${active:-sandbox-repo}"
if [ "$place" = first ] && [ -n "${REGISTRY:-}" ]; then
  if [ -e "$REGISTRY/$name" ] && [ "$name" != "$(cat "$FIRST" 2> /dev/null)" ]; then
    # it was one of several: its tasks wait where only a worker of its own looks
    inflight="$(waiting its_own "$name")" || exit 1
    [ "$inflight" = 0 ] || die "$inflight task(s) on $name were given while it was served beside others: let them end first$(several || echo ", with SWARM_REPOS_AT_ONCE=1 in deploy/.env and make start")"
  fi
  [ ! -s "$FIRST" ] || whose="$(cat "$FIRST")" # the agents may have been started for another one
  inflight="$(waiting first_under_way)" || exit 1
elif [ -n "${REGISTRY:-}" ]; then inflight="$(waiting tasks_under_way "$whose")" || exit 1
else inflight="$(tasks_under_way "$whose")"; fi
export FORGEJO_REPO="$name" FORGEJO_OWNER
FORGEJO_OWNER="$(active_owner)"
[ "${inflight:-0}" = 0 ] || die "$inflight task(s) on $whose have not ended: make status, and run this again when they have"
if [ "$place" = first ] && [ "$whose" != "$name" ]; then # the check of its pull requests goes with it
  checking="$(FORGEJO_REPO="$whose" in_image "$AGENT_TAG" python scripts/swarm_status.py checking < /dev/null)" \
    || die "the pull requests of $whose cannot be read: make start"
  [ -z "$checking" ] || die "on $whose the check of $checking has not ended: make status, and run this again when it has"
fi

# --- 2. the copy -------------------------------------------------------------------------
root="$SECRETS/swarm-admin.token"
push() { # $@ = refspecs, as the administrator
  GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $(cat "$root")" \
    GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null no_proxy=localhost NO_PROXY=localhost \
    git -C "$work/repo" push -q "http://localhost:3000/$FORGEJO_OWNER/$name.git" "$@" 2> "$work/err" \
    || die "the copy could not be pushed: $(tail -3 "$work/err")"
}
# PROFILE_STACK, lane D: 0 = what 4.4 proposed
profile() { "$RUNTIME" run --rm -i --network none -e "PROFILE_STACK=$(chosen PROFILE_STACK)" "$AGENT_TAG" "$@"; }
if git -C "$work/repo" cat-file -e HEAD:.swarm/checks.toml 2> /dev/null; then
  proposed=""
else
  # shellcheck disable=SC2016 # expanded inside the container
  proposed="$(git -C "$work/repo" archive HEAD | profile sh -c \
    'mkdir /tmp/repo && tar -xf - -C /tmp/repo && python scripts/profile_init.py /tmp/repo' 2> "$work/err")" \
    || die "no checks profile could be proposed: $(tail -1 "$work/err")"
fi
copied="" made="" there="$(admin repo)" || exit 1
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
  [ "$there" != missing ] || { admin create && made=1; } || exit 1
  # main first and alone: the first branch pushed is the default one
  push "$commit:refs/heads/main"
  push "refs/heads/integration:refs/heads/integration"
  copied="$commit"
  say "copied $from at ${commit:0:9} to $FORGEJO_OWNER/$name"
else
  # the same repository, or another one of this name?
  # Its main may have gone on in Forgejo, where a human merged the swarm's work
  git -C "$work/repo" cat-file -e "${there#exists }^{commit}" 2> /dev/null \
    || [ "$(cat "$LOCAL/repos/$name" 2> /dev/null)" = "$from" ] \
    || die "$FORGEJO_OWNER/$name in Forgejo is a copy of something else: give this one another NAME="
  [ "${there#exists }" = "$commit" ] \
    || say "note: the copy stays as it is, main at ${there:7:9}; a new NAME= takes today's commit of $from (${commit:0:9})"
  # one that did not get to its end: its commit is still to be noted
  if several && [ ! -e "$SOURCE_AT/$name" ] && git -C "$work/repo" merge-base --is-ancestor "${there#exists }" "$commit" 2> /dev/null; then
    copied="${there#exists }"
  fi
  if [ "$place" = more ]; then say "$FORGEJO_OWNER/$name is there: served beside the others"
  else say "$FORGEJO_OWNER/$name is there: made the active repository again"; fi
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
# a note that it was taken out would make every command from here on look at another one
if several && [ -e "$TAKEN_OUT/$(lower "$name")" ]; then
  again="$TAKEN_OUT/$(lower "$name")"
  rm -f "${again:?}"
fi
./scripts/target_build.sh || {
  # a copy of just now is of no use without an image, and the mended commit would not come into it
  [ -z "$made" ] || ! admin delete > /dev/null \
    || say "the copy that was made is taken away again: mend what failed, commit it, and run this again"
  [ "$place" != more ] || die "the target image was not built: $name is not served"
  die "the target image was not built; ${active:-sandbox-repo} stays the active repository"
}

rm -f "${ELSEWHERE:-$LOCAL/image-of}/${name:?}" # it is of integration again (scripts/sync.sh)

# --- 5. where the swarm starts from ----------------------------------------------------------------
say "running the repository's own checks once, on integration, in that image"
check_base || die "$gate"

# --- 6. make it the active one, or one more --------------------------------------------------------------
if [ "$place" = more ]; then
  enter "$name"
  again=""
  note_source "$name" "$from"
  [ -z "$copied" ] || note_commit "$name" "$copied"
  rm -f "${HELD:?}/$name"
  repos_compose
  (logged gates ./scripts/forgejo_gates.sh) || {
    hold "$name" "its local check does not start"
    repos_compose
    die "make add-repo again when that is repaired, or make remove-repo NAME=$name"
  }
  logged swarm compose "--profile swarm up -d --no-deps $(worker_of "$name" backend)"
else
  put_setting FORGEJO_OWNER "$FORGEJO_OWNER"
  put_setting FORGEJO_REPO "$name"
  put_setting AGENT_IMAGE "$AGENT_IMAGE"
  note_source "$name" "$from"
  [ -z "$copied" ] || note_commit "$name" "$copied"
  become_first "$name"
  several || services_settle # else with the list of those that are served (repos_compose)
  again=""
  make_words "$name"
  logged gates ./scripts/forgejo_gates.sh
  # what reads the settings, and nothing it stands on
  logged swarm compose "--profile swarm up -d --no-deps --build relay agent-backend agent-frontend agent-review agent-triage"
  readers # the opt-in engines and the chats
fi
if several; then
  note_base "$name" "$green" "$base"
  echo "$name" > "$USED"
fi
[ ! -f scripts/github_issues.sh ] || ./scripts/github_issues.sh again < /dev/null # its issues too

echo
what="the active repository is"
[ "$place" != more ] || what="served beside the others:"
echo "$what $FORGEJO_OWNER/$name: http://localhost:3000/$FORGEJO_OWNER/$name"
echo "its checks (.swarm/checks.toml on integration${proposed:+, proposed by the swarm: read it}):"
sed 's/^/  | /' <<< "$profile_text"
grep -h ' has a gates job of its own' "$LOGS/gates.log" || true
if [ "$green" = green ]; then
  echo "the swarm starts from GREEN: these checks pass on integration as it is"
else
  echo "the swarm starts from RED: every task will be red until this is repaired — $gate"
fi
echo 'next: make task TITLE="…" [BODY=<file>]'
