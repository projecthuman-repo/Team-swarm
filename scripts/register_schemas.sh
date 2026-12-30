#!/usr/bin/env bash
# Register the Protobuf contracts with Apicurio Registry (runbook §3).
# Apicurio's compatibility rules then reject breaking schema changes.
set -euo pipefail
cd "$(dirname "$0")/.."

# shellcheck source=scripts/jq.sh
. scripts/jq.sh
APICURIO_URL="${APICURIO_URL:-http://localhost:8081}"

# up to a minute: the registry starts after its database, or finds it back. A
# read from the database tells; a refused schema below still fails at once
curl -sf --retry 12 --retry-delay 5 --retry-all-errors -o /dev/null \
  "$APICURIO_URL/apis/registry/v3/groups?limit=1" \
  || { echo "register-schemas: the registry at $APICURIO_URL does not answer" >&2; exit 1; }

register() {
  local artifact_id="$1" proto_file="$2"
  curl -sf -X POST \
    "$APICURIO_URL/apis/registry/v3/groups/swarm/artifacts?ifExists=FIND_OR_CREATE_VERSION" \
    -H "Content-Type: application/json" \
    -d "$(jq -n --arg id "$artifact_id" --rawfile content "$proto_file" \
      '{artifactId: $id, artifactType: "PROTOBUF",
        firstVersion: {content: {content: $content,
                                 contentType: "application/x-protobuf"}}}')" \
    >/dev/null
  echo "registered swarm/$artifact_id"
}

register Task proto/swarm/v1/task.proto
register AgentEvent proto/swarm/v1/event.proto

# Enforce backward compatibility on the group (breaking changes get rejected)
curl -sf -X POST "$APICURIO_URL/apis/registry/v3/groups/swarm/rules" \
  -H "Content-Type: application/json" \
  -d '{"ruleType":"COMPATIBILITY","config":"BACKWARD"}' >/dev/null 2>&1 \
  || true # already set
echo "compatibility rule: BACKWARD"
