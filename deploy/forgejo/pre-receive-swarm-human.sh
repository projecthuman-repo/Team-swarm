#!/usr/bin/env bash
# A server-side hook of the local Forgejo (lane C), installed by scripts/forgejo_gates.sh
# into <repository>.git/hooks/pre-receive.d/, with the local check or without it: only a
# human promotes to `main`. The rule of the branch refuses everybody's push; this refuses
# the swarm's bot a merge too, for which Forgejo asks the hooks as whoever merges, and the
# checker, whom the bot could have merge there by changing what a pull request goes into. The
# branches `sync/…` are how `make sync` brings the source's commits in, `settle/…` what a human
# made of a conflict; a branch called `sync` alone would keep git from making one of them.
# (That the bot does not delete the two that are to be merged, over the API, is the other hook's:
# reference-transaction. `make sync` never reads one of them as anybody's word.)
at() { git rev-parse -q --verify "refs/heads/$1^{commit}" 2> /dev/null; }
while read -r _ new ref; do
  # `make sync` merges as the administrator, and the bot can turn that pull request to the
  # other branch in the moment before: what is for the one does not go into the other
  case "$ref" in
    refs/heads/main)
      if [ "$new" = "$(at sync/integration)" ] && ! git merge-base --is-ancestor "$new" refs/heads/integration; then
        echo "swarm: these commits are for integration, and are not there yet: main does not take them" >&2
        exit 1
      fi ;;
    refs/heads/integration)
      if [ "$new" = "$(at sync/main)" ] && [ "$new" != "$(at sync/integration)" ]; then
        echo "swarm: these commits are for main: integration takes them from sync/integration, checked" >&2
        exit 1
      fi ;;
  esac
  # A human's merge into main can be one that they allowed for something else: whoever may
  # write turns a pull request to another branch. So what a feature/* has goes into main by
  # way of integration, where it was checked (lane A, A5a). What `make sync` brings is the
  # source's own, also where a person finished one of these branches at home
  if [ "@BOUNDED@" = 1 ] && [ "$ref" = refs/heads/main ] && [ "$new" != "$(at sync/main)" ]; then
    case "$new" in
      *[!0]*)
        in=()
        for name in main integration; do
          [ -z "$(at "$name")" ] || in+=(--no-merged "refs/heads/$name")
        done
        name="$(git for-each-ref --count=1 --merged "$new" ${in[@]+"${in[@]}"} --format='%(refname:short)' refs/heads/feature/)"
        [ -z "$name" ] || {
          echo "swarm: $name is not in integration: merge it there, then integration into main. Or delete the branch" >&2
          exit 1
        } ;;
    esac
  fi
  case "${GITEA_PUSHER_NAME:-}" in "@BOT@" | swarm-checker | forgejo-actions | gitea-actions) ;; *) continue ;; esac
  # The bot's token opens its own branches and nothing else (lane A, A5a): no other branch, no
  # tag. What it merges into integration comes by here too; the branch's rule asks for the
  # checks and refuses a push. The checker merges there and nowhere else, or the bot could turn
  # a pull request to another branch while it does; and a job that Forgejo runs for a feature/*
  # has no more rights than who pushed that. SWARM_BOT_BOUNDED=0 in deploy/.env: as in 4.4
  if [ "@BOUNDED@" = 1 ]; then
    case "$GITEA_PUSHER_NAME $ref" in
      *" refs/heads/integration" | *" refs/heads/main") ;; # judged by the rule, and below
      "swarm-checker "*)
        echo "swarm: swarm-checker merges into integration and nowhere else, not into $ref" >&2
        exit 1 ;;
      *" refs/heads/feature/"*) ;;
      *)
        echo "swarm: $GITEA_PUSHER_NAME pushes only branches feature/*, not $ref" >&2
        exit 1 ;;
    esac
  fi
  case "$GITEA_PUSHER_NAME" in forgejo-actions | gitea-actions) continue ;; esac
  case "$ref" in
    refs/heads/main | refs/heads/sync | refs/heads/sync/* | refs/heads/settle | refs/heads/settle/*)
      echo "swarm: ${ref#refs/heads/} is a human's to change, $GITEA_PUSHER_NAME is not allowed to push or merge there" >&2
      exit 1 ;;
  esac
done
exit 0
