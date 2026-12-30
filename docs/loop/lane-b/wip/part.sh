#!/bin/bash
# part.sh DIR N PYTEST-ARGS…: tests of a copy, in N parts
D=$1 N=$2; shift 2
for i in $(seq 0 $((N-1))); do
  env -C "$D" PYTHONPATH=/home/user/team-swarm/docs/loop/logs PYTHONDONTWRITEBYTECODE=1 SHARD=$i/$N .venv/bin/python -m pytest -q -p no:cacheprovider -p shard "$@" > /tmp/claude-0/s/187625299374/scratchpad/part.$i.out 2>&1 &
done; wait; grep -hE "^(FAILED|ERROR|E  )|passed|failed" /tmp/claude-0/s/187625299374/scratchpad/part.?.out | cut -c1-300
