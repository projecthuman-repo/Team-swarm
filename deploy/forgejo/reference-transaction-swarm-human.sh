#!/usr/bin/env bash
# A server-side hook of the local Forgejo (lane C), installed by scripts/forgejo_gates.sh
# as <repository>.git/hooks/reference-transaction: `main` and `integration` do not go, and
# so are not renamed. Forgejo renames a branch for whoever may write, by `git branch -m` in
# the repository, which asks no pre-receive hook: the bot could put a branch of its own
# where `main` was. Nor does a branch become one of those `make sync` works with, or stop
# being one; and the two that it offers for a merge stay until they are merged, because the
# hook that keeps the one's commits out of the other knows them by these branches, and the bot
# may delete a branch. Who asks is not said here: this holds for everybody.
[ "${1:-}" = prepared ] || exit 0
# The git command that asks, and what it was given. Names in it are the caller's choice (a
# branch may be called `gc`), so the command is the first word that is no option of git's.
words=()
{ while IFS= read -r -d '' word; do words+=("$word"); done < "/proc/$PPID/cmdline"; } 2> /dev/null \
  || read -r -a words <<< "$(ps -o args= -p "$PPID")"
set -- "${words[@]:1}"
while [ $# -gt 0 ]; do
  case "$1" in
    -c | -C | --git-dir | --work-tree | --namespace) shift ;; # and its value, below
    -*) ;;
    *) break ;;
  esac
  shift
done
# git's tidying up moves a branch from a file of its own into one with all of them, and
# calls that a deletion too
case "${1:-}" in pack-refs | gc | maintenance) exit 0 ;; esac
case " ${1:-} ${2:-} " in
  " branch -m " | " branch -M ")
    for word in "$@"; do
      case "$word" in
        sync | sync/* | settle | settle/*)
          echo "swarm: no branch is renamed to or from $word" >&2
          exit 1 ;;
      esac
    done ;;
esac
while read -r _ new ref; do
  case "$ref" in
    refs/heads/main | refs/heads/integration)
      case "$new" in
        *[!0]*) ;; # it goes on
        *)
          echo "swarm: ${ref#refs/heads/} is neither deleted nor renamed here" >&2
          exit 1 ;;
      esac ;;
    refs/heads/sync/main | refs/heads/sync/integration)
      case "$new" in
        *[!0]*) ;;
        *)
          ! at="$(git rev-parse -q --verify "$ref^{commit}")" \
            || git merge-base --is-ancestor "$at" "refs/heads/${ref##*/}" || {
            echo "swarm: ${ref#refs/heads/} stays until its commits are in ${ref##*/}" >&2
            exit 1
          } ;;
      esac ;;
  esac
done
