#!/bin/bash
# walks.sh [walks per part] [walk options]: the random walks on the main tree, in four parts
S=/tmp/claude-0/s/187625299374/scratchpad; n=${1:-120}; shift
for i in 0 1 2 3; do
  db=(swarm_a swarm_b swarm_c swarm_d)
  DATABASE_URL=postgres://postgres:dev@127.0.0.1:55432/${db[i]} PYTHONDONTWRITEBYTECODE=1 timeout 280 \
    /home/user/team-swarm/.venv/bin/python $S/walk3.py /home/user/team-swarm --walks $n --seed $((1 + i * 1000)) "$@" > $S/walk.$i.out 2>&1 &
done; wait; grep -hE "walks, |^== |shortest| s$" $S/walk.?.out | cut -c1-330
