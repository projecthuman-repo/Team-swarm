#!/bin/bash
S=/tmp/claude-0/s/187625299374/scratchpad; D=$S/tb7; DBS=(swarm_a swarm_b swarm_e swarm_f)
for n in $(seq 10); do
  o=$S/hunt/$n; mkdir -p $o
  for i in 0 1 2 3; do
    env -C $D PYTHONPATH=/home/user/team-swarm/docs/loop/logs PYTHONDONTWRITEBYTECODE=1 SHARD=$i/4 REQUIRE_POSTGRES=1 DATABASE_URL=postgres://postgres:dev@127.0.0.1:55432/${DBS[$i]} .venv/bin/python -m pytest -vv --durations=0 -p no:cacheprovider -p shard tests/test_lane_b_acceptance.py tests/test_lane_b_runners.py tests/test_lane_b_gateway.py tests/test_lane_b_packs_write.py > $o/$i 2>&1 &
  done; wait
  grep -hE "[0-9]+ passed" $o/*
  grep -lE "[0-9]+ failed" $o/* && { echo "found in round $n"; exit 0; }
done
echo "ten rounds green"
