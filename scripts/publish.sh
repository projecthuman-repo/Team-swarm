#!/usr/bin/env bash
# `make publish [REPO=] [BRANCH=swarm/…] [UNPUSHED=yes]` (lane C, C3): what the swarm merged, brought to
# the source's own home as the branch `swarm/integration`, with this machine's own git
# login, and a pull request there against its default branch: opened with `gh` where that
# is installed and signed in, else the address that opens it is printed.
#   home           an address: SRC itself; a folder: the remote `origin` of that checkout
#   the branch     the swarm's `integration`, commit for commit. It is only ever carried
#                  forward: one that has commits of its own there is left alone
#   never          a push to the default branch, a forced push, a merge
#   the text       task by task, each with its checks; kept in deploy/.local/publish/
# Safe to repeat: the branch goes on, and the pull request's text with it.
# BRANCH=: another branch than swarm/integration; it has to begin with swarm/.
# UNPUSHED=yes: also where commits that are not the swarm's, and that the home has on no branch,
# would go out with its work: a developer's own, or some that were taken back there.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=publish
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
use_repo
need_started
image_has scripts/swarm_publish.py
name="$(active_repo)"
from="$(source_of "$name")"
[ -n "$from" ] || die "$name is the swarm's own sample and has no home; add yours: make add-repo SRC=<path or address>"
branch="${BRANCH:-swarm/integration}"
case "$branch" in
  swarm/?*) git check-ref-format "refs/heads/$branch" || die "BRANCH=$branch is no name of a branch" ;;
  *) die "BRANCH=$branch: the swarm publishes to a branch that begins with swarm/, and to no other" ;;
esac

# --- the home ----------------------------------------------------------------------------
home="$(home_of "$name")" || exit 1
at_home "$home"
there="$(goes_to "$home")" # which an address of a mirror may stand for
at="$(shown "$there")"
is_address "$from" || OWN_GIT_IN="$from" # the logins that this checkout is set up with
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
g() { plain_git -C "$work/repo" "$@"; }
say "reading $at"
# asked from outside the swarm's own checkout, as everything below: a rule of git's for that
# folder (insteadOf, includeIf) would have another server looked at than the one pushed to.
# Only this protocol tells that a branch is another name for one (gitprotocol-v2, ls-refs),
# and a server may answer in an older one
GIT_TRACE_PACKET="$work/packets" own_git "$home" -C "$work" "${AT_HOME[@]}" -c protocol.version=2 ls-remote --symref -- swarm-home HEAD "refs/heads/$branch" > "$work/there" \
  || die "cannot read $at with this machine's own git or gh login $(no_login "$home")"
default="$(sed -n 's/^ref: refs\/heads\/\(.*\)[[:space:]]HEAD$/\1/p' "$work/there")"
[ -n "$default" ] || die "$at does not say which its default branch is: is it empty?"
[ "$default" != "$branch" ] || die "$branch is the default branch of $at: nothing is pushed to that"
! grep -q "^ref: .*[[:space:]]refs/heads/$branch\$" "$work/there" \
  || die "$branch at $at is another name for a branch there: nothing is pushed to that"
if ! grep -q 'ls-remote< version 2$' "$work/packets" && grep -q "refs/heads/$branch\$" "$work/there"; then
  own_git "$home" -C "$work" "${AT_HOME[@]}" ls-remote --heads -- swarm-home > "$work/heads" || die "cannot read $at $(no_login "$home")"
  same="$(awk -v b="refs/heads/$branch" '{ at[$2] = $1 } END { for (r in at) if (r != b && at[r] == at[b]) print substr(r, 12) }' "$work/heads" | head -1)"
  [ -z "$same" ] || die "$branch at $at is where $same is, and that server does not say whether it is another name for it: nothing is pushed to that. Delete $branch there, or publish to another one: make publish REPO=$name BRANCH=swarm/<name>"
fi

# --- what is new for it --------------------------------------------------------------------
clone_copy "$work/repo" 2> "$work/err" || die "the copy could not be read: $(tail -1 "$work/err")"
mine="$(g rev-parse -q --verify refs/remotes/origin/integration)" || die "the copy has no integration"
fetch_home() { own_git "$home" -C "$work/repo" "${AT_HOME[@]}" -c core.hooksPath=/dev/null fetch -q --no-tags -- swarm-home "$@" || die "cannot read $at $(no_login "$home")"; }
refs=("+refs/heads/$default:refs/home/default")
! grep -q "refs/heads/$branch\$" "$work/there" || refs+=("+refs/heads/$branch:refs/home/branch")
fetch_home "${refs[@]}"
g merge-base refs/home/default "$mine" > /dev/null || die "$at shares no commit with the copy: it is not where $name comes from"
if g diff --quiet refs/home/default "$mine" || g merge-base --is-ancestor "$mine" refs/home/default; then
  say "nothing to publish: $default at $at has everything that is on integration"
  exit 0
fi
behind="$(g rev-list --count --no-merges "$mine..refs/home/default")"
[ "$behind" = 0 ] || say "note: $default there has $behind commit(s) that the copy does not: make sync REPO=$name brings them in"
if g rev-parse -q --verify refs/home/branch > /dev/null && ! g merge-base --is-ancestor refs/home/branch "$mine"; then
  die "$branch at $at has commits of its own, which a push would lose. Take them into $default there; if they are in it already, delete that branch there; or publish to another one: make publish REPO=$name BRANCH=swarm/<name>"
fi

# --- whose the commits are, and the text -------------------------------------------------------
# Every commit that would go out is looked at, not what was noted of the source: a developer's
# own may have come with any `make add-repo` or `make sync`, and what the home has dropped
# since is on integration still
follows="$(cat "$BRANCHES/$name" 2> /dev/null || true)"
others="$(g log --format=%ce "$mine" --not refs/home/default | grep -vcE "$OURS" || true)"
[ "$others" = 0 ] || fetch_home "+refs/heads/*:refs/home/heads/*"
web="$(web_of "$there")" slug=""
[ -z "$web" ] || slug="${web#*://*/}"
{
  g rev-list "$mine" --not --glob='refs/home/*' # on no branch there
  printf '\035'
  g rev-list "$mine" --not refs/home/default --exclude="refs/home/heads/$branch" --glob='refs/home/heads/*' # but this one
  printf '\035'
  cat "$SETTLED_BY_HAND/$name" 2> /dev/null
  printf '\035'
  g log -z --format='%H %P%x1f%ce%x1f%B' "$mine" --not refs/home/default
} | in_image "$AGENT_TAG" python scripts/swarm_publish.py "${slug:-$name}" > "$work/said" \
  || die "what was merged could not be read"
ON_SCREEN='s/\\_/_/g; s/&amp;/\&/g' # the text is Markdown, and what is said here is not
unpushed="$(sed -n 1p "$work/said")"
[ "$unpushed" != nothing ] || { say "nothing to publish yet: on integration is only what the swarm set up for itself"; exit 0; }
[[ "$unpushed" =~ ^[0-9]+$ ]] || die "what was merged could not be read: $unpushed"
if [ "$unpushed" != 0 ]; then
  say "$unpushed commit(s) are not the swarm's, and on no branch of $at:"
  sed -n "2,$((unpushed + 1))p" "$work/said" | sed -e "$ON_SCREEN" -e 's/^/  /' -e 10q
  [ "$unpushed" -le 10 ] || echo "  … and $((unpushed - 10)) more"
  [ "${UNPUSHED:-}" = yes ] \
    || die "they would go out with the swarm's work, and nothing was pushed. Are they yours, and not pushed yet? Push them there first. Were they taken back there? Then begin anew without them: make add-repo SRC='$from' NAME=<another name>. Or say that you mean it: make publish REPO=$name UNPUSHED=yes"
fi
[ -z "$follows" ] || [ "$follows" = "$default" ] \
  || say "note: the copy follows the branch $follows, and the pull request goes into $default"

title="$(sed -n "$((unpushed + 2))p" "$work/said")"
mkdir -p "$LOCAL/publish"
sed "1,$((unpushed + 3))d" "$work/said" > "$LOCAL/publish/$name.md"

# --- the branch, and its pull request ------------------------------------------------------------
# what this machine asks before anything is pushed from it (a hook that looks for secrets,
# say) is asked here too, also where its settings are for a folder of checkouts (includeIf;
# of one added by its address, the swarm's stands for it) or in the environment (command);
# a repository's own are not
hooks="$(git -C "${OWN_GIT_IN:-.}" config --show-scope --type=path --get-all core.hooksPath 2> /dev/null \
  | sed -n -e 's/^global[[:space:]]//p' -e 's/^system[[:space:]]//p' -e 's/^command[[:space:]]//p' | tail -1)"
own_git "$home" -C "$work/repo" "${AT_HOME[@]}" -c core.hooksPath="${hooks:-/dev/null}" \
  push -q swarm-home "$mine:refs/heads/$branch" \
  || {
    [ -x "$hooks/pre-push" ] || die "$at did not take $branch $(no_login "$home")"
    say "$hooks/pre-push, which this machine's git asks before a push, was asked too. This was said:"
    sed 's/^/  /' <<< "$OWN_SAID"
    die "$branch was not pushed to $at"
  }
if [ "$(g rev-parse -q --verify refs/home/branch || true)" = "$mine" ]; then say "$branch at $at is up to date (${mine:0:9})"
else say "$branch at $at is now ${mine:0:9}: $title"; fi
sed -n -e "$ON_SCREEN" -e "s/^- in the message of /$ME: note: once merged it closes an issue there, by the message of /p" \
  "$LOCAL/publish/$name.md"
host="${web#*://}" host="${host%%/*}"
only_for "$web"
if [ -n "$web" ] && command -v gh > /dev/null && gh auth token --hostname "$host" > /dev/null 2>&1; then
  export GH_PROMPT_DISABLED=1
  # a fork's branch of the same name is somebody else's
  number="$(gh pr list --repo "$host/$slug" --head "$branch" --base "$default" --state open \
    --json number,isCrossRepository --jq 'map(select(.isCrossRepository | not))[0].number // empty' 2> "$work/err")" || number=""
  if [ -n "$number" ]; then
    if gh pr edit "$number" --repo "$host/$slug" --title "$title" --body-file "$LOCAL/publish/$name.md" > /dev/null 2> "$work/err"; then
      say "pull request #$number says what is new: $web/pull/$number"
      exit 0
    fi
    say "gh did not change its text: $(tail -1 "$work/err")"
    say "the pull request is $web/pull/$number"
    web=""
  else
    url="$(gh pr create --repo "$host/$slug" --base "$default" --head "$branch" --title "$title" \
      --body-file "$LOCAL/publish/$name.md" 2> "$work/err")" && { say "opened $url; you merge it"; exit 0; }
    say "gh did not do it: $(tail -1 "$work/err")"
  fi
fi
in_address() { sed -e 's/%/%25/g' -e 's/#/%23/g' -e 's/?/%3F/g' -e 's/&/%26/g' -e 's/+/%2B/g' <<< "$1"; }
[ -z "$web" ] || say "open its pull request into $default: $web/compare/$(in_address "$default")...$(in_address "$branch")?expand=1"
say "its text: $(pwd -P)/$LOCAL/publish/$name.md"
