#!/usr/bin/env bash
# A server-side hook of the local Forgejo (product round P2), installed by
# scripts/forgejo_gates.sh into <repository>.git/hooks/pre-receive.d/: a push by the
# swarm's bot may not change what defines the checks — to any branch, tag or
# review ref. Forgejo runs a workflow from the branch that brings it, so without
# this the bot's own branch could put its commands on the runner.
[ "${GITEA_PUSHER_NAME:-}" = "@BOT@" ] || exit 0
nothing=0000000000000000000000000000000000000000
none="$(git hash-object -t tree /dev/null)"
tree() { git rev-parse -q --verify "$1:$2" 2> /dev/null || echo "$none"; }
while read -r _ new ref; do
  [ "$new" != "$nothing" ] || continue # a branch goes
  commit="$(git rev-parse -q --verify "$new^{commit}")" || {
    echo "swarm: $ref is no commit: refused" >&2
    exit 1
  }
  from="$(git merge-base "$commit" refs/heads/integration 2> /dev/null || true)"
  for path in .forgejo .github .gitea .swarm; do
    was="$none"
    [ -z "$from" ] || was="$(tree "$from" "$path")"
    if [ "$(tree "$commit" "$path")" != "$was" ]; then
      echo "swarm: $ref changes $path, which defines the checks: only a human may push that" >&2
      exit 1
    fi
  done
done
