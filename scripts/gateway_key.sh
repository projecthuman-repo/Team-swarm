#!/usr/bin/env bash
# The model gateway's master key (`make litellm`), which its clients send as
# their API key: LITELLM_MASTER_KEY from the environment, else from deploy/.env,
# else one generated here once, in deploy/.secrets/ (git-ignored, mode 600).
# LiteLLM does not start without one.
set -euo pipefail
cd "$(dirname "$0")/.."
key="${LITELLM_MASTER_KEY:-$(./scripts/dotenv_value.sh LITELLM_MASTER_KEY)}"
if [ -z "$key" ]; then
  file=deploy/.secrets/litellm-master.key
  if [ ! -s "$file" ]; then
    umask 077
    mkdir -p deploy/.secrets
    printf 'sk-%s\n' "$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')" > "$file"
  fi
  chmod go= deploy/.secrets "$file" # where a default ACL overrides the umask
  key="$(cat "$file")"
fi
printf '%s\n' "$key"
