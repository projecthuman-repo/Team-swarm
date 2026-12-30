#!/usr/bin/env bash
# `make results [REPO=]` (product round P1): what was merged into `integration`, and that
# branch brought home: for a repository given as a path, fetched into that checkout
# as `swarm-integration` — the one thing the product ever writes there. No other
# branch is made or moved, nothing is checked out, nothing is pushed.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=results
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
use_repo # lane C: REPO=, else the one used last
need_started
in_image "$AGENT_TAG" python scripts/swarm_status.py results < /dev/null || exit 1
repo="$(active_owner)/$(active_repo)" url="http://localhost:3000"
src="$(cat "$LOCAL/repos/$(active_repo)" 2> /dev/null || true)"
case "$src" in
  "") echo "$repo is the swarm's own sample; add yours: make add-repo SRC=<path or URL>"; exit 0 ;;
  http://* | https://* | ssh://* | [!/]*@*:*) # an address; a folder is noted from its root
    echo "it came from $src; in a checkout of it (Forgejo asks for the user swarm-admin and"
    echo "the password in $(pwd -P)/$SECRETS/swarm-admin.password):"
    echo "  git fetch $url/$repo.git integration:swarm-integration"
    echo "  git diff HEAD...swarm-integration"
    exit 0 ;;
esac
# itself, not a repository around it
[ -z "$(git -C "$src" rev-parse --show-prefix 2> /dev/null || echo none)" ] || die "$src is no checkout any more"
before="$(git -C "$src" rev-parse -q --verify refs/heads/swarm-integration || true)"
# where this command left the branch: still there, nobody has worked on it, and it may
# follow another copy of the repository (add-repo with a new NAME=)
left="$LOCAL/results/$(cksum <<< "$src" | cut -d' ' -f1)" ours=yes force=""
[ -z "$before" ] || [ "$(cat "$left" 2> /dev/null)" = "$before" ] || ours=no
[ -z "$before" ] || [ "$ours" = no ] || force=+
# the token goes in through the environment. A branch the user has committed to or
# has checked out is refused by git itself, not overwritten
if ! said="$(GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader \
  GIT_CONFIG_VALUE_0="Authorization: token $(cat "$SECRETS/swarm-bot.token")" \
  no_proxy=localhost NO_PROXY=localhost GIT_TERMINAL_PROMPT=0 \
  git -C "$src" fetch --no-tags --no-write-fetch-head --no-auto-gc \
  --no-recurse-submodules --refmap= "$url/$repo.git" \
  "${force}refs/heads/integration:refs/heads/swarm-integration" 2>&1)"; then
  case "$said" in
    *non-fast-forward*) die "swarm-integration in $src has commits of its own, or another copy's; rename it (git branch -m swarm-integration mine) and run this again" ;;
    *"refusing to fetch into"*) die "swarm-integration is checked out in $src; switch to another branch and run this again" ;;
    *) die "git could not fetch into $src: $said" ;;
  esac
fi
after="$(git -C "$src" rev-parse refs/heads/swarm-integration)"
if [ "$ours" = yes ]; then # else a commit of the user's may be on it, for good
  mkdir -p "$LOCAL/results"
  echo "$after" > "$left"
fi
[ -z "$before" ] || git -C "$src" merge-base --is-ancestor "$before" "$after" \
  || echo "swarm-integration in $src was an earlier copy's, at ${before:0:9}"
if [ "$before" = "$after" ]; then echo "swarm-integration in $src is up to date (${after:0:9})"
else echo "swarm-integration in $src is now ${after:0:9}"; fi
echo "look:  git -C '$src' diff HEAD...swarm-integration"
echo "take:  git -C '$src' merge swarm-integration"
