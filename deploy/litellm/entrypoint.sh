#!/usr/bin/env sh
# LiteLLM entrypoint (v4.1 T4.3): the hosted-API fallback route is added
# ONLY when ROUTE_API_FALLBACK=1 — an explicit opt-in. With it off, the
# gateway knows no external route at all (fails closed to JetStream retry).
set -eu

CFG=/config/config.yaml
RUNTIME_CFG=/tmp/litellm-config.yaml
# without them LiteLLM fetches lists from GitHub: its prices at every start, headers of
# Anthropic's with the first request to them. It has a copy of each in the image
export LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_OFFLINE_MODE=true

if [ "${ROUTE_API_FALLBACK:-0}" = "1" ] && [ -n "${FALLBACK_API_BASE:-}" ]; then
  cp "$CFG" "$RUNTIME_CFG"
  cat >> "$RUNTIME_CFG" <<'EOF'
  # --- appended by entrypoint: explicit opt-in API fallback ---
  fallbacks:
    - swarm-local: [swarm-api-fallback]
    - swarm-local-35b: [swarm-api-fallback]
EOF
  echo "litellm: hosted API fallback ENABLED (ROUTE_API_FALLBACK=1)"
else
  sed '/# BEGIN fallback/,/# END fallback/d' "$CFG" > "$RUNTIME_CFG"
  [ "${HOSTED_ROUTES:-0}" = "1" ] \
    || echo "litellm: local-only routing (fails closed; set ROUTE_API_FALLBACK=1 to opt in)"
fi

# The hosted routes of routes.toml, each with a spending cap (deploy/compose.routes.yaml)
if [ "${HOSTED_ROUTES:-0}" = "1" ]; then
  export PYTHONPATH="/config${PYTHONPATH:+:$PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1
  exec python -m swarm_gateway.start --config "$RUNTIME_CFG" --port 4000 --host 0.0.0.0
fi
exec litellm --config "$RUNTIME_CFG" --port 4000 --host 0.0.0.0
