#!/bin/bash
# whole.sh DIR OUT DB…: the whole suite of a tree, one part for each database
D=$1 O=$2; shift 2; n=$#; i=0; mkdir -p $O; rm -f $O/*
for db in "$@"; do
  env -C "$D" PYTHONPATH=/home/user/team-swarm/docs/loop/logs PYTHONDONTWRITEBYTECODE=1 SHARD=$i/$n REQUIRE_POSTGRES=1 \
    DATABASE_URL=postgres://postgres:dev@127.0.0.1:55432/$db timeout 3000 .venv/bin/python -m pytest -q -p no:cacheprovider -p shard tests > $O/$i 2>&1 &
  i=$((i+1))
done; wait
grep -hE "^(FAILED|ERROR)|passed|failed" $O/* | cut -c1-250
