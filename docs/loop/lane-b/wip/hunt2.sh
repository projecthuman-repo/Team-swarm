#!/bin/bash
S=/tmp/claude-0/s/187625299374/scratchpad; cd $S/tb7; mkdir -p $S/hunt2; rm -f $S/hunt2/*
one() { # $1 = name, $2 = -k
  for n in $(seq 60); do [ -e $S/hunt2/found ] && return; [ $SECONDS -lt 520 ] || return
    .venv/bin/python -m pytest -vv -p no:cacheprovider tests/test_lane_b_gateway.py tests/test_lane_b_packs_write.py tests/test_lane_b_runners.py -k "$2" > $S/hunt2/$1.$n 2>&1 || { touch $S/hunt2/found; echo "$1.$n"; }
  done; }
one a "desk or make_pack_write" & one b "litellm_smoke or node_test" & one c "go_test or reviewer or down_does" & one d "make_pack_write or desk or verifiers" & wait
ls $S/hunt2 | wc -l; echo "$SECONDS s"
