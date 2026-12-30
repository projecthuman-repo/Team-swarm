#!/bin/bash
# Pushes every tree as it stands to feature/packs-wip: the merged one as the tip, the others as its parents.
set -euo pipefail
R=/home/user/team-swarm S=/tmp/claude-0/s/187625299374/scratchpad L=/home/user/lanes
TRAIL=$'\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_013DXNqZnA2g5VV2WJN6CKh6'
BASE="$(git -C $R rev-parse feature/packs)"
tree() { # $1 = worktree -> the tree of all its files, its own index untouched
  local ix; ix="$(mktemp -u)"
  GIT_INDEX_FILE=$ix git -C "$1" read-tree HEAD
  GIT_INDEX_FILE=$ix git -C "$1" add -A
  GIT_INDEX_FILE=$ix git -C "$1" rm -q -r --cached --ignore-unmatch .venv > /dev/null
  if [ -n "${2:-}" ]; then # the notes that exist only on this machine
    for f in $S/wf-*.md $S/findings-r3-*.md $S/records/*.md $S/*.py $S/*.sh; do
      [ -f "$f" ] || continue
      sha="$(git -C $R hash-object -w "$f")"
      GIT_INDEX_FILE=$ix git -C "$1" update-index --add --cacheinfo "100644,$sha,docs/loop/lane-b/wip/$(basename "$f")"
    done
  fi
  GIT_INDEX_FILE=$ix git -C "$1" write-tree
  rm -f "$ix"
}
parents=()
if git -C $R rev-parse -q --verify refs/lane-b/wip > /dev/null; then parents+=(-p "$(git -C $R rev-parse refs/lane-b/wip)"); fi
for w in "$R" $L/b5 $L/r3-reader $L/r3-runner $L/r3-writer; do
  [ -d "$w" ] || continue
  t="$(tree "$w")"
  parents+=(-p "$(git -C $R commit-tree "$t" -p "$BASE" -m "wip: $(basename "$w") as it stands$TRAIL")")
done
t="$(tree ${TIP:-$L/int} notes)"
c="$(git -C $R commit-tree "$t" "${parents[@]}" -m "wip: lane B, the rows merged, work in progress $(date -u +%FT%RZ)

Not for merging: feature/packs gets one commit for each row. The parents of this commit are
the trees the repairs are made in.$TRAIL")"
if [ -n "${DRY:-}" ]; then echo "$c"; exit; fi
for i in 0 2 4 8 16; do sleep $i; git -C $R push origin "$c:refs/heads/feature/packs-wip" && { git -C $R update-ref refs/lane-b/wip "$c"; date -u +%FT%TZ > $S/wip-pushed; exit 0; }; done
exit 1
