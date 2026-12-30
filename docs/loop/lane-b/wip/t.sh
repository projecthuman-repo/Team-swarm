cd /home/user/team-swarm
timeout 300 uv run --no-sync pytest -q -p no:cacheprovider --tb=short tests/test_lane_b_packs_exact.py tests/test_lane_b_packs_read.py "$@" 2>&1 | grep -v UV_ | grep -E "^(FAILED|ERROR|E  |____)|passed|failed" | cut -c1-330
