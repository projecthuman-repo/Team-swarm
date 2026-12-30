#!/bin/bash
# merge-row.sh PARENT ROW-COMMIT: the main tree as it stands, merged with a row's branch, in lanes/row
set -euo pipefail
R=/home/user/team-swarm S=/tmp/claude-0/s/187625299374/scratchpad D=/home/user/lanes/row
ix="$(mktemp -u)"; GIT_INDEX_FILE=$ix git -C $R read-tree HEAD; GIT_INDEX_FILE=$ix git -C $R add -A
t="$(GIT_INDEX_FILE=$ix git -C $R write-tree)"; rm -f $ix
x="$(git -C $R commit-tree "$t" -p "$1" -m "int: main")"; echo "$x" > $S/row-from
if [ -d $D ]; then git -C $D checkout -q --detach -f "$x"; git -C $D clean -fdq -e .venv; else git -C $R worktree add -q --detach $D "$x"; ln -sfn $R/.venv $D/.venv; fi
git -C $D merge --no-commit --no-ff "$2" 2>&1 | tail -20 || true
python3 $S/resolve.py $D || true
git -C $D diff --name-only --diff-filter=U
