#!/bin/bash
# commit-row.sh STAGE MESSAGE-FILE: the stage's tree as the next commit of feature/packs, pushed
set -euo pipefail
R=/home/user/team-swarm; W=$1; M=$2
[ "$(git -C $R symbolic-ref --short HEAD)" = feature/packs ]
ix="$(mktemp -u)"; export GIT_INDEX_FILE=$ix
git --git-dir=$R/.git --work-tree=$W read-tree HEAD
git --git-dir=$R/.git --work-tree=$W add -A -- . ':!.venv'
t="$(git --git-dir=$R/.git write-tree)"; unset GIT_INDEX_FILE; rm -f "$ix"
git -C $R diff --stat HEAD "$t" | tail -60
[ -n "${DRY:-}" ] && exit
printf '\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_013DXNqZnA2g5VV2WJN6CKh6\n' > "$M.t"
c="$(cat "$M" "$M.t" | git -C $R commit-tree "$t" -p HEAD)"
git -C $R update-ref refs/heads/feature/packs "$c" HEAD
git -C $R reset -q  # the index follows; the files stay
for i in 0 2 4 8 16; do sleep $i; git -C $R push -u origin feature/packs && break; done
git -C $R log --oneline -2
