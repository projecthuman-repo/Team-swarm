#!/usr/bin/env bash
# The lines `make status` ends with (lane B): where every pack stands, what waits for an
# engine lane and what the hosted engines have spent. Nothing when there is nothing to say.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=status
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
IN_ENV=(-e PACK_RUNNER=1)
running pack-runner || IN_ENV=(-e PACK_RUNNER=0)
for name in HOSTED_ENGINES HOSTED_BUDGET_USD HOSTED_TASK_USD; do
  IN_ENV+=(-e "$name=$(chosen "$name")")
done
# the model gateway's hosted routes, and whether the api tier's agents run (row B6)
IN_ENV+=(-e GATEWAY_URL=http://litellm:4000/v1)
running api-agent-backend && IN_ENV+=(-e API_TIER_UP=1)
in_image "$AGENT_TAG" python scripts/lane_b_status.py < /dev/null
