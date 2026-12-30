#!/bin/bash
# record.sh <key…>: the evidence of lane B on the commit that is checked out, one after the other
cd /home/user/team-swarm || exit 1
export PATH=/root/.local/bin:$PATH UV_PYTHON=3.12 T=docs/loop/lane-b/evidence.tsv
PY="uv run --no-sync pytest -q -p no:cacheprovider"
PG="env REQUIRE_POSTGRES=1 DATABASE_URL=postgres://postgres:dev@127.0.0.1:55432/swarm_e"
rec() { local n=$1; shift; scripts/finish_record.sh $T "$n" -- "$@" > "$OUT/${n// /-}.log" 2>&1; tail -n 3 "$OUT/${n// /-}.log" | cut -c1-300; }
OUT=/tmp/claude-0/s/187625299374/scratchpad/evidence; mkdir -p $OUT
for k in "$@"; do case $k in
  B0) rec "B0 tests" $PY tests/test_lane_b_check.py ;;
  B1) rec "B1 tests" $PY tests/test_lane_b_packs_{read,exact,registry,good,again}.py ;;
  B2) rec "B2 tests" $PG $PY tests/test_lane_b_packs_run.py tests/test_lane_b_contract.py ;;
  B3) rec "B3 tests" $PG $PY tests/test_lane_b_acceptance.py tests/test_lane_b_acceptance_graph.py tests/test_lane_b_runners.py ;;
  B4) rec "B4 tests" $PG $PY tests/test_lane_b_packs_write.py ;;
  B5) docker run -d --rm --name swarm-lane-b-nats -p 127.0.0.1:14222:4222 nats:2.12.15 -js > /dev/null; sleep 2
    rec "B5 tests" $PG NATS_TEST_URL=nats://127.0.0.1:14222 $PY tests/test_lane_b_engine_commands.py tests/test_lane_b_engine_tools.py tests/test_lane_b_engines.py tests/test_lane_b_engines_nats.py
    docker rm -f swarm-lane-b-nats > /dev/null ;;
  B5i) rec "B5 no image contains either tool" $PY tests/test_lane_b_engine_commands.py -k image ;;
  B6) rec "B6 tests" $PG $PY tests/test_lane_b_gateway.py tests/test_lane_b_gateway_real.py ;;
  ci) rec "B7 ci-local" make ci-local ;;
  pg) rec "B7 postgres suite" bash docs/loop/logs/suite.sh ;;
  route) rec "B6 the local route answers through the pinned gateway" scripts/lane_b_proofs.sh route ;;
  draft) rec "B4 a pack drafted by the local model" scripts/lane_b_proofs.sh draft ;;
  merge) make add-repo SRC=/tmp/claude-0/s/187625299374/scratchpad/samples/lane-b-merge NAME=lane-b-merge > $OUT/add-merge.log 2>&1 || { echo add-repo failed; exit 1; }
    rec "B2 three prompts merge three pull requests in order" scripts/lane_b_proofs.sh merge ;;
  red) make add-repo SRC=/tmp/claude-0/s/187625299374/scratchpad/samples/lane-b-red NAME=lane-b-red > $OUT/add-red.log 2>&1 || { echo add-repo failed; exit 1; }
    rec "B2 a red second prompt stops the pack" scripts/lane_b_proofs.sh red ;;
esac; done
