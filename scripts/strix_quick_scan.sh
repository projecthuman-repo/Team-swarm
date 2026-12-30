#!/usr/bin/env bash
# The Strix security lane (v4.2 Workstream 8; review R10): the Strix CLI from
# the locked `security` dependency group — what upstream ships. Shared by
# `make strix`, `make strix-scan`, the advisory `security` workflow and
# `make verify-integration`.
#
# Strix is offensive tooling: it runs only on the security lane against the
# swarm's own repos (conventions/security-scope.md), never inside an agent
# container, and it is in no image the swarm builds.
#
#   STRIX_SCAN_MODE  quick (default) | standard | deep          -> strix -m
#   STRIX_TARGET     URL, repository or directory -> strix -t. Default: a clean
#                    copy of the committed tree with its history, so that no
#                    ignored or uncommitted file (deploy/.env, deploy/.secrets)
#                    enters the sandbox. ./ = this directory as it is, secrets too
#   STRIX_IMAGE      the sandbox image the CLI starts; pinned to the default
#                    the locked strix-agent declares
#   STRIX_LLM        default openai/swarm-local
#   LLM_API_BASE     default http://localhost:4000/v1 (the LiteLLM gateway, `make litellm`)
#   LLM_API_KEY      default the key of this machine's gateway
#                    (scripts/gateway_key.sh); set it for any other server
#   STRIX_TELEMETRY  false (default) — no usage callout
#   STRIX_ROUTE      1 (default): turn validated findings into lessons (tag
#                    'strix', no issues opened; needs the swarm's Postgres);
#                    0 = scan and print the findings only
#   STRIX_FAIL_ON    unset (default): the lane is advisory — a completed scan
#                    is exit 0 whatever it found. Set to critical|high|medium|
#                    low|info to pass `--fail-on` and exit 2 when a finding
#                    is at or above it (how the workflow becomes blocking).
# Extra arguments go to strix (e.g. --scope-mode diff --diff-base origin/integration).
#
# Its first request has about 62,000 tokens: with Ollama behind the gateway, set
# OLLAMA_CONTEXT_LENGTH=131072 (deploy/.env) and use a GPU.
#
# Needs a Docker-compatible runtime on this host: the CLI runs the target in
# its sandbox container.
#
# Exit codes of strix-agent 1.7.0 in headless mode (strix/interface/main.py):
# 0 = completed, nothing at or above the threshold; 2 = completed with
# findings (any finding when no --fail-on) — but also a usage error; anything
# else = the scan did not complete. A report, strix_runs/<run>/vulnerabilities.json,
# is written only when there are findings. So: a new report decides whether
# an exit 2 was a scan with findings.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_PYTHON="${UV_PYTHON:-3.12}"
ENV_DIR="${STRIX_ENV:-${TMPDIR:-/tmp}/strix-env}"
MODE="${STRIX_SCAN_MODE:-quick}"
TARGET="${STRIX_TARGET:-./}"
export STRIX_IMAGE="${STRIX_IMAGE:-ghcr.io/usestrix/strix-sandbox:1.3.0}"
export LLM_API_BASE="${LLM_API_BASE:-http://localhost:4000/v1}"
# this machine's gateway asks for its key; another server's is yours to set
case "$LLM_API_BASE" in
  http://localhost:4000/* | http://127.0.0.1:4000/* | http://litellm:4000/*)
    if [ -z "${LLM_API_KEY:-}${OPENAI_API_KEY:-}" ] && [ -x scripts/gateway_key.sh ]; then
      LLM_API_KEY="$(./scripts/gateway_key.sh)"
      export LLM_API_KEY
    fi
    ;;
esac
export STRIX_LLM="${STRIX_LLM:-openai/swarm-local}"
export STRIX_TELEMETRY="${STRIX_TELEMETRY:-false}"

UV_PROJECT_ENVIRONMENT="$ENV_DIR" uv sync -q --frozen --no-install-project --only-group security

mkdir -p strix_runs
if [ -z "${STRIX_TARGET:-}" ]; then
  copy="$(mktemp -d)"
  trap 'rm -rf "${copy:?}"' EXIT
  TARGET="$copy/$(basename "$PWD")"
  if [ -e .git ]; then
    # a clone takes no configuration and no credential of this checkout, and through
    # git's own transport (--no-local) only what its branches hold: not a stash, not what
    # was once staged. The remote's branches are what --diff-base names
    git clone -q --no-local . "$TARGET"
    git -C "$TARGET" fetch -q "$PWD" '+refs/remotes/origin/*:refs/remotes/origin/*'
  elif find . \( -name .env -o -name '.env.*' -o -name .secrets \) ! -name .env.example \
    -print > "$copy/secret" && [ -s "$copy/secret" ]; then # an unpacked archive
    mkdir "$TARGET"
    tar -cf - -X "$copy/secret" . | tar -xf - -C "$TARGET"
  else
    TARGET=./
  fi
fi
echo "strix: mode $MODE, target $TARGET, sandbox $STRIX_IMAGE, model $STRIX_LLM at $LLM_API_BASE"
reports() { find strix_runs -mindepth 2 -maxdepth 2 -name vulnerabilities.json | sort; }
before="$(reports)"
gate=()
if [ -n "${STRIX_FAIL_ON:-}" ]; then gate=(--fail-on "$STRIX_FAIL_ON"); fi

rc=0
"$ENV_DIR/bin/strix" -n -t "$TARGET" -m "$MODE" ${gate[@]+"${gate[@]}"} "$@" || rc=$?

# the report of the run just made: one that was not there before the scan
report="$(comm -13 <(printf '%s\n' "$before") <(reports) | head -1)"

if [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ]; then
  echo "strix: the scan did not complete (exit $rc)" >&2
  exit "$rc"
fi
if [ -z "$report" ]; then
  if [ "$rc" -eq 2 ]; then
    echo "strix: exit 2 and no report — a usage error, not a scan" >&2
    exit 2
  fi
  echo "strix: scan completed, no findings"
  exit 0
fi

echo "strix: scan completed with findings — $report"
python3 - "$report" <<'PY'
import json
import sys

with open(sys.argv[1]) as f:
    findings = json.load(f)
for item in findings if isinstance(findings, list) else []:
    print(f"  [{item.get('severity', '?')}] {item.get('title', '(untitled)')}")
PY
if [ "${STRIX_ROUTE:-1}" = 1 ]; then
  uv run --no-sync python scripts/strix_findings.py --report "$report" --no-issues
fi
if [ -n "${STRIX_FAIL_ON:-}" ] && [ "$rc" -eq 2 ]; then
  echo "strix: a finding is at or above STRIX_FAIL_ON=$STRIX_FAIL_ON" >&2
  exit 2
fi
exit 0
