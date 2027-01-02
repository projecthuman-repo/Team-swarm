#!/usr/bin/env bash
# The checks of the finish loop that `make finish-check` reads from
# docs/loop/finish-evidence.tsv: one per name, each exits 0 only when what it
# names is true on this machine now. Record one with
#   scripts/finish_record.sh docs/loop/finish-evidence.tsv "F3 embed" -- \
#     scripts/finish_proofs.sh embed
# They need the runtime `make finish-up` brings up.
set -euo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v podman || command -v docker)}"
BASE="${FINISH_BASE:-c738766}" # the tree before the finish loop
PY=(uv run --no-sync python)
export UV_PYTHON="${UV_PYTHON:-3.12}"
FETCH=() inputs="$(./scripts/runtime_inputs.sh build)"
[ -z "$inputs" ] || mapfile -t FETCH <<< "$inputs"
FILES=() inputs="$(./scripts/runtime_inputs.sh compose)"
[ -z "$inputs" ] || mapfile -t FILES <<< "$inputs"
fail() { echo "FAIL: $*" >&2; exit 1; }
agent() { # python in the backend agent's own container: compose's network, limits, environment
  "$RUNTIME" compose -f deploy/compose.yaml ${FILES[@]+"${FILES[@]}"} --profile swarm \
    --progress quiet run --rm -T --no-deps agent-backend python - < "$1"
}

images() { # F3: every image the tree builds, through the documented inputs
  local name
  for name in agent ingest relay headroom codex; do
    "$RUNTIME" build -q -f "deploy/Containerfile.$name" -t "swarm-$name:dev" . ${FETCH[@]+"${FETCH[@]}"}
  done
  make --no-print-directory engine-image ENGINE=mini
  "${PY[@]}" scripts/target_image.py tests/fixtures/ts-target --tag swarm-target-proof:dev
  # neither the proxy nor the certificate stays in a runtime image
  local image leak=0
  for image in agent ingest relay headroom codex engine-mini target-proof; do
    if { "$RUNTIME" history --no-trunc --format '{{.CreatedBy}}' "swarm-$image:dev"
         "$RUNTIME" image inspect --format '{{json .Config}}' "swarm-$image:dev"
       } | grep -iE "fetch_ca=/|$(./scripts/dotenv_value.sh FETCH_PROXY | sed 's/^$/no-proxy-set/')"; then
      echo "swarm-$image:dev keeps a build input" >&2
      leak=1
    fi
  done
  [ "$leak" = 0 ] || fail "a build input stayed in an image"
  echo "seven images built; none keeps the proxy or the certificate"
}

rendered() { # $1 = tree; every compose file and profile with no input set
  local over
  for over in "" compose.hostports.yaml compose.codex-egress.yaml; do
    (cd "$1" && env -u FETCH_PROXY -u FETCH_CA -u FETCH_NETWORK -u MODEL_SERVER \
      "$RUNTIME" compose --env-file /dev/null -p deploy -f deploy/compose.yaml ${over:+-f "deploy/$over"} \
      --profile '*' config --format json)
  done
  (cd "$1" && "$RUNTIME" compose --env-file /dev/null -p deploy -f deploy/compose.lite.yaml config --format json)
}

unchanged() { # F3: with no input set, the configuration and the images are what they were
  local old work name
  work="$(mktemp -d)"
  old="$work/old"
  mkdir "$old"
  git archive "$BASE" | tar -x -C "$old"
  # the deliberate differences since then, each with its decision (D-091)
  sed -i -e 's#apicurio-registry:3\.3\.0#apicurio-registry:3.3.1#' \
    -e 's#jdbc:postgresql://postgres/swarm$#jdbc:postgresql://postgres/apicurio#' \
    -e '/^  apicurio:$/,/^  valkey:$/ s#^    networks: \[swarm-internal\]$#&\n    restart: unless-stopped#' \
    "$old/deploy/compose.yaml"
  # D-095: an init for the agents and the two engine lanes
  sed -i -e '/^x-agent-base:/,/^  read_only: true/ s#^  read_only: true#  init: true\n&#' \
    -e 's#^    profiles: \[\(engines\|codex\)\]$#&\n    init: true#' "$old/deploy/compose.yaml"
  # P3: the model server asks ollama.com for nothing
  sed -i '/^  ollama:$/,/^    volumes:/ s#^    volumes:#    environment:\n      OLLAMA_NO_CLOUD: "1"\n&#' \
    "$old/deploy/compose.yaml"
  # D-097: the gateway's key
  sed -i 's#^      FALLBACK_API_KEY: .*#&\n      LITELLM_MASTER_KEY: "${LITELLM_MASTER_KEY:-}"#' "$old/deploy/compose.yaml"
  # P4: the same images, each as the lock fixes it
  local ref digest python="" node=""
  sed -i 's#codeberg.org/forgejo/forgejo:#data.forgejo.org/forgejo/forgejo:#' "$old/deploy/compose.yaml"
  while IFS=$'\t' read -r ref digest; do
    grep -rqF --include='compose*.yaml' --include='Containerfile.*' "$ref@$digest" deploy || continue
    case "$ref" in python:*) python="$ref@$digest" ;; node:*) node="$ref@$digest" ;; esac
    sed -i -E "s#(image: |FROM |--from=)${ref%:*}:[^ ]+#\1$ref@$digest#" \
      "$old"/deploy/compose*.yaml "$old"/deploy/Containerfile.*
  done < <(grep -v '^#' deploy/images.lock | grep .)
  sed -i 's#^RUN useradd --create-home --uid 10001 swarm$#& \&\& chmod 1777 /home/swarm#' \
    "$old/deploy/Containerfile.agent" "$old/deploy/Containerfile.codex" # D-095
  rendered "$PWD" | sed "s#$PWD#TREE#g" > "$work/new.json"
  rendered "$old" | sed "s#$old#TREE#g" > "$work/old.json"
  cmp "$work/old.json" "$work/new.json" || fail "the rendered compose configuration changed"
  [ "$(wc -c < "$work/new.json")" -gt 10000 ] || fail "nothing was rendered"
  echo "compose: identical to $BASE for the full, host-ports, codex-egress and lite files"

  # The Containerfiles as they were at $BASE, on this tree's sources. They take
  # no certificate, so behind a proxy that needs one their base images get it.
  local bases=()
  if [ -n "$(./scripts/dotenv_value.sh FETCH_CA)" ]; then
    mkdir "$work/ca"
    cp "$(./scripts/dotenv_value.sh FETCH_CA)" "$work/ca/ca.pem"
    printf 'FROM %s\nCOPY ca.pem /etc/ssl/certs/ca-certificates.crt\nRUN mkdir -p /etc/uv && echo "native-tls = true" > /etc/uv/uv.toml\n' "$python" \
      | "$RUNTIME" build -q -t finish-python-ca:dev -f - "$work/ca" > /dev/null
    printf 'FROM %s\nCOPY ca.pem /etc/fetch_ca.pem\nRUN npm config set -g cafile /etc/fetch_ca.pem\n' "$node" \
      | "$RUNTIME" build -q -t finish-node-ca:dev -f - "$work/ca" > /dev/null
    bases=(--build-context "$python=docker-image://finish-python-ca:dev"
      --build-context "$node=docker-image://finish-node-ca:dev")
  fi
  "${PY[@]}" scripts/target_image.py tests/fixtures/ts-target --context-only "$work/target" > /dev/null
  local context args
  for name in agent ingest relay headroom codex engine target; do
    context=. args=()
    [ "$name" != engine ] || args=(--build-arg ENGINE=mini)
    [ "$name" != target ] || { context="$work/target" args=(--build-arg WITH_NODE=1 --build-arg NODE_VERSION=22); }
    "$RUNTIME" build -q -f "deploy/Containerfile.$name" -t "swarm-$name:dev" "$context" \
      ${args[@]+"${args[@]}"} ${FETCH[@]+"${FETCH[@]}"} > /dev/null
    "$RUNTIME" build -q -f "$old/deploy/Containerfile.$name" -t "finish-old-$name:dev" "$context" \
      ${args[@]+"${args[@]}"} ${FETCH[@]+"${FETCH[@]}"} ${bases[@]+"${bases[@]}"} > /dev/null
    "${PY[@]}" scripts/finish_image_diff.py "$RUNTIME" "finish-old-$name:dev" "swarm-$name:dev" \
      "$(./scripts/dotenv_value.sh FETCH_CA)" || fail "the $name image's contents changed"
    "$RUNTIME" image rm "finish-old-$name:dev" > /dev/null
  done
  rm -rf "${work:?}"
}

embed() { # F3: the api embedder through the spine
  EMBEDDING_BACKEND=api EMBEDDING_API_BASE=http://localhost:11434/v1 EMBEDDING_MODEL=all-minilm \
    "${PY[@]}" -c "from agent.lessons import embed; v = embed('hello'); assert v and len(v) == 384, v; print('384-dim ok')"
}

generation() { # F3: one generation from an agent container, with the swarm's own settings
  local since
  since="$(date -u +%FT%TZ)"
  agent scripts/finish_generation.py
  # what the model server's sampler was given
  local ollama log
  ollama="$("$RUNTIME" ps -qf name=ollama | head -1)"
  log="$("$RUNTIME" logs --since "$since" "$ollama" 2>&1)"
  grep -qE 'top_k = 20\b' <<< "$log" || fail "the server's log shows no top_k = 20"
  grep -qE 'top_p = 0\.950' <<< "$log" || fail "the server's log shows no top_p = 0.95"
  grep -qE '\btemp = 0\.600' <<< "$log" || fail "the server's log shows no temperature 0.6"
  echo "the server sampled with top_k 20, top_p 0.95, temperature 0.6"
}

agent_network() { # F3: an agent container reaches the model, not the internet
  agent /dev/stdin <<'EOF'
import socket, urllib.request, json
tags = json.load(urllib.request.urlopen("http://ollama:11434/api/tags", timeout=20))
print("model server:", sorted(m["name"] for m in tags["models"]))
assert any("ornith-9b" in m["name"] for m in tags["models"])
for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
    try:
        socket.create_connection((host, port), 5).close()
    except OSError as err:
        print(f"{host}:{port} refused: {err}")
    else:
        raise SystemExit(f"the agent container reached {host}:{port}")
EOF
}

forgejo_state() { # everything make forgejo-provision sets, as the admin sees it
  local path repo=/repos/swarm/sandbox-repo
  for path in /admin/users /orgs/swarm $repo $repo/collaborators $repo/labels $repo/branches \
    $repo/branch_protections /users/swarm-admin/tokens /users/swarm-bot/tokens; do
    echo "$path"
    # a user's token list wants the password; it goes on standard input
    if [[ "$path" == */tokens ]]; then
      local user="${path#/users/}"
      user="${user%/tokens}"
      printf 'user = "%s:%s"\n' "$user" "$(cat "deploy/.secrets/$user.password")" \
        | curl -sSf -K - "http://localhost:3000/api/v1$path"
    else
      printf 'Authorization: token %s\n' "$(cat deploy/.secrets/swarm-admin.token)" \
        | curl -sSf -H @- "http://localhost:3000/api/v1$path"
    fi | jq -S 'walk(if type == "object" then del(.last_login) else . end)' || return 1
  done
  sha256sum deploy/.secrets/*
  "$RUNTIME" inspect --format '{{.Id}} {{.State.StartedAt}}' "$("$RUNTIME" ps -qf name=forgejo | head -1)"
}

forgejo_again() { # F4: a second provisioning run changes nothing
  local before after out
  before="$(forgejo_state)" || fail "cannot read Forgejo's state"
  out="$(./scripts/forgejo_provision.sh 2>&1)" || fail "$out"
  after="$(forgejo_state)" || fail "cannot read Forgejo's state"
  diff <(echo "$before") <(echo "$after") || fail "the second run changed something"
  grep -E 'created|changed:|seeded|gave|stored|installed' <<< "$out" && fail "the second run says it changed something"
  echo "$(wc -l <<< "$after") lines of accounts, tokens, repository, labels and protection: identical"
}

forgejo_push() { # F4: the bot's token from OpenBao works, and may push feature/* but not main
  local bot work url=http://localhost:3000/swarm/sandbox-repo.git
  bot="$(printf 'X-Vault-Token: %s\n' "${OPENBAO_TOKEN:-$(sed -n 's/^OPENBAO_TOKEN=//p' deploy/.secrets/openbao/root.env 2> /dev/null | grep . || echo dev-root)}" \
    | curl -sSf -H @- http://localhost:8200/v1/secret/data/swarm/forgejo | jq -r '"Authorization: token " + .data.data.token')"
  [ "$(curl -s -o /dev/null -w '%{http_code}' -H @- http://localhost:3000/api/v1/user <<< "$bot")" = 200 ] || fail "/user is not 200"
  curl -sSf -H @- http://localhost:3000/api/v1/repos/swarm/sandbox-repo <<< "$bot" \
    | jq -e '.permissions.push == true and .permissions.admin == false' > /dev/null || fail "push is not true, or the bot is an admin"
  work="$(mktemp -d)"
  export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="$bot" \
    GIT_CONFIG_KEY_1=push.negotiate GIT_CONFIG_VALUE_1=false
  git clone -q "$url" "$work/repo"
  cd "$work/repo"
  git -c user.name=swarm-bot -c user.email=swarm-bot@swarm.local commit -q --allow-empty -m "a probe"
  local branch probe
  probe="feature/x-$(date -u +%s)"
  for branch in main integration; do
    if git push -q origin "HEAD:$branch" 2> "$work/err"; then fail "the bot pushed to $branch"; fi
    grep -qiE 'protected branch|not allowed to push' "$work/err" || fail "$branch: refused for another reason: $(cat "$work/err")"
    echo "push to $branch refused: $(grep -iom1 -E '.*(protected branch|not allowed to push).*' "$work/err")"
  done
  git push -q origin "HEAD:$probe" 2> "$work/err" || fail "the bot may not push to $probe: $(cat "$work/err")"
  echo "push to $probe accepted"
  git push -q origin ":$probe" # and gone again
  cd - > /dev/null
  rm -rf "${work:?}"
}

target_gate() { # F6: this repository's own gate, on its committed tree, in its target image, sealed
  local image nonce out size
  image="$(./scripts/dotenv_value.sh AGENT_IMAGE)"
  [ -n "$image" ] || fail "deploy/.env has no AGENT_IMAGE"
  work="$(mktemp -d)"
  git bundle create -q "$work/tree" HEAD
  chmod -R a+rX "$work"
  nonce="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  # as the agents run (compose.yaml), without their network. The profile is read
  # at the base; the committed one must parse there too
  size="${SANDBOX_TMPFS_SIZE:-$(./scripts/dotenv_value.sh SANDBOX_TMPFS_SIZE)}"
  out="$("$RUNTIME" run --rm -i --init --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges --tmpfs "/tmp:size=${size:-4g}" --tmpfs /home/swarm:size=1g \
    -v "$work/tree:/tree:ro" --entrypoint sh "$image" -c '
      git clone -q /tree /tmp/repo 2> /dev/null || exit 1
      python -c "from agent import checks_profile as c; c.parse(open(\"/tmp/repo/\" + c.PATH).read())" || exit 1
      exec python -m agent.gate_entry --repo /tmp/repo --base "$1"' _ "$(git rev-parse "$BASE")" \
    <<< "$nonce" | sed -n "s/^SWARM-GATE-RESULT $nonce //p")"
  rm -rf "${work:?}"
  jq -r '.output[-1500:], "green: \(.green); fast \(.stage1_ms) ms, types \(.types_ms) ms, full \(.stage2_ms) ms"' <<< "$out"
  jq -e '.green and ([.stage1_ms, .types_ms, .stage2_ms] | all(. != null))' <<< "$out" > /dev/null \
    || fail "the gate is not green in $image"
}

case "${1:-}" in
  forgejo-again) forgejo_again ;;
  forgejo-push) forgejo_push ;;
  images | unchanged | embed | generation) "$1" ;;
  agent-network) agent_network ;;
  target-gate) target_gate ;;
  *) echo "usage: finish_proofs.sh images | unchanged | embed | generation | agent-network | forgejo-again | forgejo-push | target-gate" >&2; exit 2 ;;
esac
