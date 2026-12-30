#!/usr/bin/env bash
# The Kubernetes path from nothing to a pushed branch, in one command (`make k8s-task`):
# a node in a container (scripts/k8s_node.sh), the swarm on it (SINGLE_NODE=1
# deploy/k8s/install.sh, twice: the second run must replace nothing), one task through the
# front door of `make task`, and then what git, the database and the network say of it.
#
# THE MODEL IS SCRIPTED (deploy/k8s/single-node/scripted_model.py): it gives one fixed edit.
# This proves the path of a task on a cluster, and nothing about a model's work.
#
# Everything is taken away at the end, also after a failure; KEEP=1 leaves it.
# Its last line is "K8S-TASK: PASS …" or "K8S-TASK: FAIL …", within 15 minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
LIMIT=840 # seconds; the rest of the 15 minutes is for taking it away
TITLE="bug: a full page holds one item too many"
WANTED=(tests/test_pages_full_page.py tracker/pages.py)
WHY=""
case "${KEEP:-0}" in 0 | 1) ;; *) echo "k8s-task: KEEP is 1 or 0" >&2; exit 2 ;; esac
say() { echo "[$((SECONDS / 60))m$(printf %02d $((SECONDS % 60)))s] $*"; }
fail() { WHY="$*"; exit 1; }
within() { # at most $1 seconds, and never beyond the whole
  local most=$1 left=$((LIMIT - SECONDS))
  shift
  [ "$left" -gt 0 ] || { echo "the $((LIMIT / 60)) minutes are over" >&2; return 124; }
  timeout "$((most < left ? most : left))" "$@"
}
k() { within 120 kubectl -n swarm "$@"; }

RUNTIME="${RUNTIME:-$(command -v docker || command -v podman || true)}"
export RUNTIME
[ -n "$RUNTIME" ] || { echo "K8S-TASK: FAIL neither docker nor podman found"; exit 1; }
if [ -n "$("$RUNTIME" ps -aq --filter 'name=^swarm-k8s')" ]; then # not ours to take away
  echo "K8S-TASK: FAIL a node is there already: scripts/k8s_node.sh down takes it away"
  exit 1
fi
work="$(mktemp -d)"

finish() {
  local rc=$?
  trap - EXIT
  set +e
  if [ "$rc" != 0 ]; then
    WHY="${WHY:-a command failed (exit $rc), see above}"
    if [[ "$WHY" == *$'\n'* ]]; then # the verdict is one line: the rest of it goes here
      printf -- '--- why\n%s\n' "$WHY"
      WHY="${WHY%%$'\n'*} (all of it is above)"
    fi
    if [ -s deploy/.local/k8s/kubeconfig ]; then
      echo "--- what is there"
      timeout 20 kubectl get pods -A 2>&1 | grep -vE '([0-9]+)/\1 +Running|Completed'
      timeout 20 kubectl logs -n swarm deployment/agent-backend -c agent --tail 25 2>&1
    fi
  fi
  if [ "${KEEP:-0}" = 1 ]; then
    echo "KEEP=1: the cluster stays; eval \"\$(scripts/k8s_node.sh env)\" to use it, scripts/k8s_node.sh down to end it"
  else
    ./scripts/k8s_node.sh down || { rc=1 WHY="${WHY:-not everything could be taken away}"; }
  fi
  rm -rf "${work:?}"
  if [ "$rc" = 0 ]; then
    echo "K8S-TASK: PASS one task went through the cluster to $branch, model scripted, $((SECONDS / 60))m$((SECONDS % 60))s"
  else
    echo "K8S-TASK: FAIL $WHY ($((SECONDS / 60))m$((SECONDS % 60))s)"
  fi
  exit "$rc"
}
trap finish EXIT
trap 'WHY="interrupted"; exit 130' INT TERM HUP

echo "The model of this run is SCRIPTED: one fixed edit. The run is about the path of a task."
# --- the node and the swarm on it --------------------------------------------------------
say "the node"
within 420 ./scripts/k8s_node.sh up || fail "no node"
eval "$(./scripts/k8s_node.sh env)"
export HELM_CACHE_HOME="$PWD/deploy/.local/k8s/helm" HELM_CONFIG_HOME="$PWD/deploy/.local/k8s/helm" HELM_DATA_HOME="$PWD/deploy/.local/k8s/helm"
install() {
  SINGLE_NODE=1 within 600 deploy/k8s/install.sh > "$work/install" 2>&1 || { tail -25 "$work/install"; fail "deploy/k8s/install.sh, $1"; }
}
pods() { # every pod but the Job's, which is made anew
  kubectl get pods -A -l '!job-name' -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name} {.metadata.uid} {.status.containerStatuses[*].restartCount}{"\n"}{end}' | sort
}
# names of an owner's own, put there as most people do: the installer has to leave them
kubectl apply -f - << 'E' > /dev/null || fail "no names of an owner's own"
apiVersion: v1
kind: ConfigMap
metadata: { name: coredns-custom, namespace: kube-system }
data:
  home.server: |
    nas.home.lan:53 {
        hosts {
            192.0.2.7 nas.home.lan
        }
    }
E
say "the swarm (SINGLE_NODE=1 deploy/k8s/install.sh)"
install "first run"
grep -E '^(==>|seed: )' "$work/install"
pods > "$work/pods"
say "the installer again"
install "second run"
pods | diff "$work/pods" - || fail "the installer's second run changed a pod"
echo "it changed no pod ($(wc -l < "$work/pods") run)"
helm list -A | awk 'NR > 1 { print "chart " $(NF-1) }'
images="$(kubectl get pods -A -o json | jq -r '.items[] | select(.metadata.namespace != "kube-system")
  | .spec | (.containers + (.initContainers // []))[].image' | sort -u)" # k3s chooses its own pods' images
while IFS= read -r image; do
  case "$image" in swarm-agent:dev | swarm-relay:dev) continue ;; esac # built here
  { [[ "$image" == *@sha256:* ]] && grep -qF "${image#*@}" deploy/images.lock; } || fail "$image runs and is not in deploy/images.lock"
done <<< "$images"
echo "images: $(wc -l <<< "$images") run, each the one of deploy/images.lock or built here"

say "the scripted model, where the agents look for vLLM"
kubectl create configmap scripted-model -n swarm --from-file=deploy/k8s/single-node/scripted_model.py --dry-run=client -o yaml \
  | k apply -f - -f deploy/k8s/single-node/scripted-model.yaml -f deploy/k8s/single-node/front-door.yaml > /dev/null
k rollout status deployment/scripted-model > /dev/null || fail "the scripted model does not start"
k wait --for=condition=Ready pod/front-door > /dev/null || fail "the front door does not start"

# --- one task ------------------------------------------------------------------------------
bare() { k exec deployment/forgejo -- su-exec git git -C /data/git/repositories/swarm/sandbox-repo.git "$@"; }
sql() { k exec postgres-0 -c postgresql -- psql -U postgres -d swarm -tA -F ' ' -c "$1"; }
base="$(bare rev-parse refs/heads/integration)"
main="$(bare rev-parse refs/heads/main)"
[ -z "$(bare for-each-ref refs/heads/feature)" ] || fail "a feature branch is there before the task"
# shellcheck disable=SC2016 # the backticks are the issue's
said="$(k exec -i front-door -c ingest -- env TASK_TITLE="$TITLE" python -m ingest.new_task <<< \
  '`paginate(range(25), 1)` gives eleven items: the first of the next page is among them.')" || fail "the front door made no task"
id="$(sed -n 's/^task //p' <<< "$said")"
[[ "$id" =~ ^[0-9a-f-]{36}$ ]] || fail "the front door gave no task: $said"
say "task $id: $TITLE"
status=""
until [ "$status" = "done" ] || [ "$status" = failed ]; do
  within 300 sleep 2 || fail "the task is '$status' and the time is over"
  status="$(sql "SELECT status FROM tasks WHERE task_id = '$id'")"
done
[ "$status" = "done" ] || fail "the task ended '$status': $(sql "SELECT failure_reason FROM tasks WHERE task_id = '$id'")"
say "the task is done"

# --- the way it took: outbox, relay, stream, agent, gate -------------------------------------
for _ in $(seq 20); do # the relay looks every quarter of a second
  waiting="$(sql "SELECT count(*) FROM outbox WHERE published_at IS NULL")"
  [ "$waiting" != 0 ] || break
  sleep 1
done
[ "$waiting" = 0 ] || fail "$waiting row(s) of the outbox are not published"
published="$(sql "SELECT count(*) FROM outbox WHERE msg_id = '$id' AND subject = 'swarm.tasks.backend'")"
stream="$(kubectl get --raw /api/v1/namespaces/swarm/pods/nats-0:8222/proxy/jsz?streams=1 \
  | jq -r '.account_details[].stream_detail[] | select(.name == "SWARM_TASKS") | .state.last_seq')"
[ "$published" = 1 ] && [ "$stream" = 1 ] || fail "the outbox has $published row(s) for the agent, SWARM_TASKS had $stream message(s): one each is right"
echo "outbox: 1 row, published by the relay; SWARM_TASKS had 1 message"
gate="$(sql "SELECT first_pass_green, repair_cycles, new_tests_fail_on_base, changed_files, gate_stage1_ms > 0, gate_stage2_ms > 0, pr_number FROM tasks WHERE task_id = '$id'")"
[[ "$gate" =~ ^t\ 0\ t\ 2\ t\ t\ [0-9]+$ ]] || fail "the gate's record is '$gate'"
echo "gate: green at once, both stages ran, the new test fails without the change; pull request #${gate##* }"

# --- the branch, by git in the server's own repository ----------------------------------------
branch="$(bare for-each-ref --format='%(refname:short)' refs/heads/feature)"
[ -n "$branch" ] && [ "$(wc -l <<< "$branch")" = 1 ] || fail "one branch feature/… is expected, there is: ${branch:-none}"
[ "$(bare merge-base "$base" "$branch")" = "$base" ] || fail "$branch does not start at integration"
[ "$(bare diff --name-only "$base" "$branch")" = "$(printf '%s\n' "${WANTED[@]}")" ] || fail "$branch changes: $(bare diff --name-only "$base" "$branch")"
for path in "${WANTED[@]}"; do
  k exec deployment/scripted-model -- python -I /scripted/scripted_model.py show "$path" > "$work/wanted"
  bare show "$branch:$path" | cmp - "$work/wanted" || fail "$path on $branch is not the edit"
done
feed="$(k exec -i front-door -c ingest -- python - << 'E'
import os
import requests
from agent.openbao import lease_secret
url = f"{os.environ['FORGEJO_URL']}/api/v1/repos/swarm/sandbox-repo/activities/feeds"
feed = requests.get(url, headers={"Authorization": f"token {lease_secret('forgejo')}"}, timeout=20)
feed.raise_for_status()
for act in feed.json():
    if act["op_type"] == "commit_repo":
        print(act["ref_name"], act["act_user"]["login"])
E
)" || fail "Forgejo does not say who pushed"
[ "$(sort -u <<< "$feed" | grep '/feature/')" = "refs/heads/$branch swarm-bot" ] || fail "$branch was not pushed by swarm-bot: $feed"
bare log --format='%h %an: %s' "$base..$branch"
bare diff --stat "$base" "$branch"
say "$branch holds the edit, pushed by swarm-bot"

# --- the rules that hold on the cluster too ------------------------------------------------------
# An agent's ways out: its own connections, the database it is a superuser of (COPY … FROM
# PROGRAM), the cache (MIGRATE), names and pings, which carry data too, and a port by UDP, which
# the mesh does not touch. Policies add up, so one that opens a single pod opens it for all who may
# call that pod
opening="$(k get networkpolicy -o json | jq -r '[.items[] | select(.spec.egress) | .metadata.name] | sort | join(" ")')"
[ "$opening" = "default-deny-egress openbao-to-apiserver" ] || fail "other network policies than the two of deploy/k8s: $opening"
k diff -f deploy/k8s/networkpolicy-default-deny.yaml > "$work/policy" 2>&1 || { cat "$work/policy"; fail "default-deny-egress is not the one of deploy/k8s"; }
ways=("$(cat deploy/.local/k8s/proxy 2> /dev/null || true)")
[ -n "${ways[0]}" ] || ways=()
node="$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')"
kubectl apply -f deploy/k8s/single-node/ways-out.yaml > /dev/null
within 60 kubectl wait -n default --for=condition=Ready pod/egress-control pod/egress-far pod/egress-node > /dev/null || fail "the pods outside the swarm do not start"
far="$(kubectl get pod egress-far -n default -o jsonpath='{.status.podIP}')"
control="$(within 60 kubectl exec -i -n default egress-control -- python -I - control "$node" "$far" ${ways[@]+"${ways[@]}"} < scripts/k8s_ways_out.py)"
agent="$(k exec -i deployment/agent-backend -c agent -- python -I - agent "$node" "$far" ${ways[@]+"${ways[@]}"} < scripts/k8s_ways_out.py)" \
  || fail "the agent's pod could not be asked: $agent"
printf 'the ways out, tried by a pod outside the swarm, for comparison:\n%s\nand by the agent, also through the database and the cache:\n%s\n' "$control" "$agent"
grep -q 'http.*: ANSWER' <<< "$control" || fail "no pod at all gets an answer here, so the agent's silence says nothing"
grep -q 'a ping .*: ANSWER' <<< "$control" || fail "no pod at all can ping the node, so the agent's silence says nothing"
[ "$(grep -c 'a port of .*: ANSWER heard' <<< "$control")" = 4 ] || fail "the two pods that answer everybody are not heard, so the agent's silence says nothing"
grep -q 'the name .*: ANSWER' <<< "$control" || echo "no pod at all resolves a public name here: the agent's silence about names says nothing"
! grep '^  out, .*: ANSWER' <<< "$agent" > "$work/out" || fail "the agent has a way out: $(head -1 "$work/out" | cut -c 8-)"
[ "$(grep -c '^  near, .*: ANSWER' <<< "$agent")" = 5 ] || fail "a neighbour does not answer the agent, so the probes say nothing"
[ "$(grep -c '^  out, .*: none$' <<< "$agent")" = $((19 + 3 * ${#ways[@]})) ] || fail "the agent did not try every way out"
say "no public address, no public name, no ping and no port outside the namespace answers the agent, also not through the database and the cache"
own="$(within 30 kubectl exec -n default egress-control -- getent hosts nas.home.lan || true)"
[[ "$own" == 192.0.2.7* ]] || fail "the installer took the cluster owner's own names away (coredns-custom): ${own:-no such name}"
say "the names the cluster's owner had are still there"
# a policy holds a moment after a pod has its address: the pods an agent's code can run in wait
# for it (deploy/k8s/no_way_out.sh). The same script finds no end where no policy is
open="$(within 60 kubectl exec -i -n default egress-control -- env NO_WAY_OUT_LIMIT=3 bash -s < deploy/k8s/no_way_out.sh 2>&1 || true)"
[[ "$open" == *"still reaches the API server and the cluster's name server: the cluster does not enforce"* ]] \
  || fail "outside the swarm no_way_out.sh does not see both ways out, so it says nothing: $open"
for pod in postgres-0 $(k get pods -l 'app in (agent-backend, agent-frontend, agent-review, agent-triage)' -o name); do
  waited="$(k logs "$pod" -c no-way-out 2>&1 || true)"
  [[ "$waited" == "no-way-out: closed after "* ]] || fail "$pod did not wait for its network policy: $waited"
  echo "${pod#pod/}: ${waited#no-way-out: }"
done
say "each of those pods was closed before anything of it ran"

refused="$(k exec -i deployment/agent-backend -c agent -- env HOME=/tmp GIT_TERMINAL_PROMPT=0 bash -s 2>&1 << 'E'
set -eu
. /vault/secrets/forgejo # the bot's token, as the agent has it
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $FORGEJO_TOKEN"
cd "$(mktemp -d)"
git clone -q "$FORGEJO_URL/$FORGEJO_OWNER/$FORGEJO_REPO.git" .
git -c user.name=probe -c user.email=probe@swarm.local commit -q --allow-empty -m "a probe"
if git push origin HEAD:main; then echo PUSHED; else echo "exit $?"; fi
E
)" || fail "the bot could not try to push to main: $refused"
grep -E 'protected branch|rejected' <<< "$refused" || true
{ grep -q 'Not allowed to push to protected branch main' <<< "$refused" && ! grep -q '^PUSHED' <<< "$refused"; } \
  || fail "the bot's push to main was not refused as it should: $refused"
[ "$(bare rev-parse refs/heads/main)" = "$main" ] || fail "main has moved"
say "the bot's push to main is refused, main has not moved"

left="$(k exec deployment/agent-backend -c agent -- sh -c 'grep -l "^State:.Z" /proc/[0-9]*/status 2> /dev/null | wc -l')"
[ "$left" = 0 ] || fail "$left dead processes are left in the agent's pod"
