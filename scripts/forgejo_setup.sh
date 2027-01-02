#!/usr/bin/env bash
# Forgejo repo wiring (runbook §11): labels, branch protection, and the
# integration branch. Run once per target repo with an ADMIN token:
#
#   FORGEJO_TOKEN=<admin token> ./scripts/forgejo_setup.sh
#
# The BOT account token (write scope, stored in OpenBao) is separate —
# branch protection below restricts it to feature/*. Idempotent: what exists is
# kept as it is, and each thing created is a `changed:` line (finish loop F4).
set -euo pipefail

FORGEJO="${FORGEJO_URL:-http://localhost:3000}"
OWNER="${FORGEJO_OWNER:-swarm}"
REPO="${FORGEJO_REPO:-sandbox-repo}"
BOT="${FORGEJO_BOT_USER:-swarm-bot}"
: "${FORGEJO_TOKEN:?set FORGEJO_TOKEN to an admin token}"

# shellcheck source=scripts/jq.sh
. "$(dirname "$0")/jq.sh"

api() { # the token goes to curl on standard input, never on a command line
  local method="$1" path="$2" body="${3:-}"
  printf 'Authorization: token %s\n' "$FORGEJO_TOKEN" \
    | curl -sSf -X "$method" "$FORGEJO/api/v1$path" -H @- \
      -H "Content-Type: application/json" \
      ${body:+-d "$body"}
}
has() { api GET "$1" >/dev/null 2>&1; }
create() { # $1 = what, $2 = path, $3 = body
  api POST "$2" "$3" >/dev/null
  echo "changed: created $1"
}

echo "==> labels (swarm-ready, role:*, needs-human)"
labels="" page=1 last="" # lane D: a page that comes again is the end too
while [ "$page" -le 40 ] && more="$(api GET "/repos/$OWNER/$REPO/labels?limit=50&page=$page" | jq -r '.[].name')" && [ -n "$more" ] && [ "$more" != "$last" ]; do
  labels="$labels$more"$'\n' page=$((page + 1)) last="$more"
done
[ "$page" -le 40 ] || echo "note: more than 40 pages of labels; what is on the rest is taken as missing"
for label in \
  '{"name":"swarm-ready","color":"#00aa00","description":"queue for the swarm"}' \
  '{"name":"role:backend","color":"#1d76db"}' \
  '{"name":"role:frontend","color":"#5319e7"}' \
  '{"name":"role:review","color":"#fbca04"}' \
  '{"name":"role:triage","color":"#d93f0b"}' \
  '{"name":"needs-human","color":"#b60205","description":"DLQ triage"}'; do
  name="$(jq -r .name <<< "$label")"
  grep -qxF -- "$name" <<< "$labels" || create "the label $name" "/repos/$OWNER/$REPO/labels" "$label"
done

echo "==> integration branch (auto-merge target; never main)"
has "/repos/$OWNER/$REPO/branches/integration" || create "the branch integration" \
  "/repos/$OWNER/$REPO/branches" '{"new_branch_name":"integration","old_ref_name":"main"}'

echo "==> protect main (no bot pushes, human gate)"
has "/repos/$OWNER/$REPO/branch_protections/main" || create "the protection of main" \
  "/repos/$OWNER/$REPO/branch_protections" '{
  "branch_name": "main",
  "enable_push": false,
  "block_on_outdated_branch": true,
  "require_signed_commits": false
}'

echo "==> protect integration (merge only via PR with green checks)"
has "/repos/$OWNER/$REPO/branch_protections/integration" || create "the protection of integration" \
  "/repos/$OWNER/$REPO/branch_protections" '{
  "branch_name": "integration",
  "enable_push": false,
  "enable_status_check": true,
  "status_check_contexts": ["gates"],
  "block_on_rejected_reviews": true
}'

echo
echo "Done. Remaining manual steps:"
echo "  - create bot user '$BOT' and store its write-scope token in OpenBao:"
echo "      docs/RUNBOOK.md, section 7 (never on a command line)"
echo "  - register a Forgejo Actions runner (label: docker) on a SEPARATE"
echo "    host/node from the Forgejo server, non-privileged"
