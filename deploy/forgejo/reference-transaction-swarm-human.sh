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
asks="${words[0]:-}"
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
# Over the API a branch goes and is renamed without a word of who asked, and the bot may ask
# (lane A, A5a). So there only a feature/* goes, or becomes another feature/*. Whoever may
# delete others does it with git, `git push --delete`, where pre-receive knows the name
own=1
if [ "@BOUNDED@" = 1 ]; then
  case " ${1:-} ${2:-} " in
    " branch -m " | " branch -M ")
      for word in "${@:3}"; do
        case "$word" in feature/* | -*) ;; *) own="" ;; esac
      done
      case "${3:-}" in main | integration) own=1 ;; esac ;; # they are refused below
    " receive-pack "*) ;;
    *) case "$asks" in *git-receive-pack) ;; *) own="deletes" ;; esac ;;
  esac
fi
[ -n "$own" ] || { echo "swarm: only a branch feature/* is renamed here, and to feature/*" >&2; exit 1; }
while read -r _ new ref; do
  case "$own $ref" in
    # A tag, and git's notes: Forgejo makes one for a changed release, whoever asks, and looks
    # at its own rule for tags only when the release is new. A mirror's fetch may
    "deletes refs/tags/"* | "deletes refs/notes/"*)
      case "${1:-}" in
        fetch | remote) ;;
        *)
          echo "swarm: $ref is made and deleted with git (git push), not here" >&2
          exit 1 ;;
      esac ;;
    "deletes refs/heads/feature/"* | "deletes refs/heads/sync/main" | "deletes refs/heads/sync/integration") ;;
    "deletes refs/heads/"*)
      case "$new ${ref#refs/heads/}" in
        *[!0]*" "*) ;;
        *" settle/"*) # what a human settled goes when it is merged, and nothing is lost then
          git merge-base --is-ancestor "$ref" refs/heads/main || git merge-base --is-ancestor "$ref" refs/heads/integration || {
            echo "swarm: ${ref#refs/heads/} stays until its commits are in main or integration" >&2
            exit 1
          } ;;
        *)
          echo "swarm: ${ref#refs/heads/} is deleted with git (git push --delete), not here" >&2
          exit 1 ;;
      esac ;;
  esac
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
