#!/usr/bin/env bash
# One or some steps of `make verify-integration`, by the target's own commands,
# each recorded in docs/loop/verify-integration.tsv (finish loop F5):
#   STEPS='^Q8 ' make verify-integration VI=./scripts/finish_step.sh
# STEPS is an extended regular expression on the step's name; the target's own
# summary at the end speaks of its own log and does not matter here.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
[ "${1:-}" != --reset ] || exit 0
# under `make -n` a recipe line with $(MAKE) still runs, and its make only prints
flags="${MAKEFLAGS:-}"
case "${flags%% *}" in
  -* | *=*) ;;
  *n*) echo "dry run: nothing recorded" >&2; exit 0 ;;
esac
in_a_worktree() ( # the command, in a throwaway checkout of this commit
  git worktree prune
  tree="$(mktemp -d)" || exit 1
  trap 'cd / && git -C "$OLDPWD" worktree remove --force "$tree" 2>/dev/null || rmdir "$tree" 2>/dev/null' EXIT
  trap 'exit 143' TERM INT
  git worktree add -q --detach "$tree" HEAD || exit 1
  (cd "$tree" && "$@")
)
export -f in_a_worktree
name="$1"
shift
if [ -n "${STEPS:-}" ] && grep -qE -- "$STEPS" <<< "$name"; then
  echo "==> [$name]"
  case "$name" in
    "R15 "*) set -- scripts/finish_as_user.sh "$@" ;; # its gate refuses root
    "L1.1 "*) set -- bash -c 'in_a_worktree "$@"' _ "$@" ;; # it rewrites pyproject.toml and the lock files
  esac
  scripts/finish_record.sh docs/loop/verify-integration.tsv "$name" -- "$@"
fi
exit 0
