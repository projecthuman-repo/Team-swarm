#!/bin/bash
# pg-part.sh DIR "db1 db2 …" PYTEST-ARGS: tests of a copy, one part and one database each
D=$1; read -ra DBS <<< "$2"; shift 2; N=${#DBS[@]}; o=$(mktemp -d)
for i in $(seq 0 $((N-1))); do
  env -C "$D" PYTHONPATH=/home/user/team-swarm/docs/loop/logs PYTHONDONTWRITEBYTECODE=1 SHARD=$i/$N REQUIRE_POSTGRES=1 DATABASE_URL=postgres://postgres:dev@127.0.0.1:55432/${DBS[$i]} .venv/bin/python -m pytest -q -p no:cacheprovider -p shard "$@" > $o/$i 2>&1 &
done; wait; grep -hE "^(FAILED|ERROR|E  )|passed|failed" $o/* | cut -c1-300
