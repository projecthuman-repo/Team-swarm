#!/usr/bin/env bash
# A server-side hook of the local Forgejo (lane C), installed by scripts/forgejo_gates.sh
# into <repository>.git/hooks/pre-receive.d/, with the local check or without it: only a
# human promotes to `main`. The rule of the branch refuses everybody's push; this refuses
# the swarm's bot a merge too, for which Forgejo asks the hooks as whoever merges.
[ "${GITEA_PUSHER_NAME:-}" = "@BOT@" ] || exit 0
while read -r _ _ ref; do
  case "$ref" in
    refs/heads/main)
      echo "swarm: ${ref#refs/heads/} is a human's to change, @BOT@ is not allowed to push or merge there" >&2
      exit 1 ;;
  esac
done
