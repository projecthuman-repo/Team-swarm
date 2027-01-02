#!/usr/bin/env bash
# Tier B bring-up (docs/RUNBOOK.md §14): k3s, the Istio ambient mesh, the platform
# services, the swarm. Run it again at any time: what is there stays as it is.
#   ./install.sh                  the cluster of vLLM on a GPU, three NATS servers, two
#                                 pods where work is shared; the swarm's images come from
#                                 the registry at localhost:5000
#   SINGLE_NODE=1 ./install.sh    one machine: one pod of each, small requests, the images
#                                 of this machine, a Forgejo and an OpenBao in development
#                                 mode, both ready to use (deploy/k8s/single-node/). No
#                                 model server: the agents ask for one at http://vllm:8000
#   AGENT_IMAGE=<image>           a target image for the agents (Q8); with SINGLE_NODE=1 it
#                                 must be on the node already: nothing is pulled for them
#   IPV6=0                        the kernel of the machines has IPv6 switched off: Istio's
#                                 ztunnel does not start there unless it is told
#   KUBECONFIG=<file>             a k3s cluster that is there already; unset, k3s is
#                                 installed on this machine when it has none
# Needs kubectl (k3s brings it), helm (4.3.3 is what ran here), curl; SINGLE_NODE=1 also git
# and jq. Every version is written here once: charts at their line, images just below.
set -euo pipefail
cd "$(dirname "$0")"
K3S_VERSION=v1.36.8+k3s1
K3S_INSTALLER_SHA=46177d4c99440b4c0311b67233823a8e8a2fc09693f6c89af1a7161e152fbfad # its install.sh of that tag
PILOT_IMAGE=istio/pilot:1.32.2-distroless@sha256:7cb5829019fb2deca57842492375d535e8b1167a2885e9de56c63b061f7d1e5c
CNI_IMAGE=istio/install-cni:1.32.2-distroless@sha256:b0bd3cd19a21eddb8c776d7a7f79d00eec00c71a78e4b996d7f6147f4e01e419
ZTUNNEL_IMAGE=istio/ztunnel:1.32.2@sha256:eb7b0c68a2697bf5f95736e3a08271b26d56469e6116f47ebd3a4c4b85b5d114
NATS_IMAGE=nats:2.12.15@sha256:0764f1952d72e92e35ad8b152da0f9652a49cb1186b6445fdd45131d81ad6d7e
NATS_RELOADER_IMAGE=natsio/nats-server-config-reloader:0.25.0@sha256:24bacde6b844f8875f93424ed153d33b3d9e9367fcccc14b683eb71fab3a4d8c
NATS_BOX_IMAGE=natsio/nats-box:0.20.2@sha256:5162fca0f56ebe6f78e612e1ded143ce978e088393476033020e6251358dba6f
OPENBAO_IMAGE=openbao/openbao:2.5.0@sha256:d24890f589bc57658a43c18faab2afc4fbedaadad3806d5a638e1adaed2dff8d
INJECTOR_IMAGE=hashicorp/vault-k8s:1.7.6@sha256:55e27b080c9b0469fd420dfb3631243488c6319504b779423caa46c529a95490
OPENSEARCH_IMAGE=opensearchproject/opensearch:3.10.1@sha256:e4376b22e50c281676aba06a35eefcb28c6481d956ac751c71f2a4551eb4a108
ISTIO=oci://ghcr.io/istio/release/charts # Istio's own; its other addresses were shut down on 2026-12-16
BITNAMI=oci://registry-1.docker.io/bitnamicharts

single=0
case "${SINGLE_NODE:-0}" in 0) ;; 1) single=1 ;; *) echo "install: SINGLE_NODE is 1 or 0" >&2; exit 2 ;; esac
case "${IPV6:-1}" in 0 | 1) ;; *) echo "install: IPV6 is 1 or 0" >&2; exit 2 ;; esac
say() { echo "==> $*"; }
die() { echo "install: $*" >&2; exit 1; }

# --- the cluster ---------------------------------------------------------------------
for tool in helm curl; do
  command -v "$tool" > /dev/null || die "$tool is not on this machine"
done
K3S_CONFIG=/etc/rancher/k3s/k3s.yaml K3S_SETTINGS=/etc/rancher/k3s/config.yaml
if [ -z "${KUBECONFIG:-}" ]; then # without it helm would ask a server at localhost:8080
  if [ ! -e "$K3S_CONFIG" ]; then
    if ! { [ -d /run/systemd/system ] || command -v openrc-run > /dev/null; }; then
      die "this machine has neither systemd nor openrc to run k3s: scripts/k8s_node.sh up makes a
  node in a container, and KUBECONFIG=<file> takes a cluster that is there"
    fi
    say "k3s $K3S_VERSION, without Traefik (Istio fronts ingress)"
    installer="$(mktemp)"
    curl -sSfL "https://raw.githubusercontent.com/k3s-io/k3s/${K3S_VERSION/+/%2B}/install.sh" > "$installer"
    echo "$K3S_INSTALLER_SHA  $installer" | sha256sum -c --quiet - || die "k3s's installer is another than the one recorded"
    # k3s reads config.yaml, then the folder by name, and the last word counts: ours is written
    # where none of them names a range (they can be root's to read), and first, for later ones
    sudo=()
    [ "$(id -u)" = 0 ] || sudo=(sudo) # as k3s's installer does
    if ! ${sudo[@]+"${sudo[@]}"} grep -Eqs '^[^#]*service-node-port-range' \
      "$K3S_SETTINGS" "$K3S_SETTINGS".d/*.yaml "$K3S_SETTINGS".d/*.yml; then
      ${sudo[@]+"${sudo[@]}"} mkdir -p "$K3S_SETTINGS.d"
      ${sudo[@]+"${sudo[@]}"} cp node/k3s.yaml "$K3S_SETTINGS.d/00-swarm.yaml"
    fi
    INSTALL_K3S_VERSION="$K3S_VERSION" INSTALL_K3S_EXEC="--disable=traefik" sh "$installer"
    rm -f "$installer"
  fi
  [ -r "$K3S_CONFIG" ] || die "$K3S_CONFIG is not yours to read: run this as root, or set KUBECONFIG"
  export KUBECONFIG="$K3S_CONFIG"
  [ -e /proc/net/if_inet6 ] || IPV6="${IPV6:-0}" # the node is this machine
fi
command -v kubectl > /dev/null || die "kubectl is not on this machine"
kubectl version > /dev/null || die "no cluster answers through $KUBECONFIG"
say "the cluster: $(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
# a new k3s answers before its node is registered, and `wait` gives up at once where there is none
for _ in $(seq 60); do
  [ -z "$(kubectl get nodes -o name)" ] || break
  sleep 2
done
kubectl wait --for=condition=Ready node --all --timeout=180s

# values of a chart: what the swarm needs, then what one machine needs -> VALUES
VALUES=()
values() {
  VALUES=()
  [ ! -f "values/$1.yaml" ] || VALUES+=(-f "values/$1.yaml")
  [ "$single" = 0 ] || [ ! -f "single-node/values/$1.yaml" ] || VALUES+=(-f "single-node/values/$1.yaml")
}
once() { # $1 = Secret, $2 = its key, the value on standard input: made when it is not there
  if kubectl get secret "$1" -n swarm > /dev/null 2>&1; then
    cat > /dev/null
  else
    kubectl create secret generic "$1" -n swarm --from-file="$2=/dev/stdin"
  fi
}
random() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }

# --- the mesh --------------------------------------------------------------------------
say "Istio, ambient mode"
HELM=(--hide-notes --wait --timeout 10m)
helm upgrade --install istio-base "$ISTIO/base" --version 1.32.2 -n istio-system --create-namespace "${HELM[@]}"
values istiod
helm upgrade --install istiod "$ISTIO/istiod" --version 1.32.2 -n istio-system --set profile=ambient \
  --set global.platform=k3s --set "image=$PILOT_IMAGE" ${VALUES[@]+"${VALUES[@]}"} "${HELM[@]}"
ipv6_cni=() ipv6_ztunnel=()
if [ "${IPV6:-1}" = 0 ]; then
  ipv6_cni=(--set ambient.ipv6=false)
  ipv6_ztunnel=(--set-string env.IPV6_ENABLED=false)
fi
values istio-cni
# the platform sets k3s's own paths of the CNI (cniConfDir, cniBinDir)
helm upgrade --install istio-cni "$ISTIO/cni" --version 1.32.2 -n istio-system --set profile=ambient \
  --set global.platform=k3s --set "image=$CNI_IMAGE" ${ipv6_cni[@]+"${ipv6_cni[@]}"} ${VALUES[@]+"${VALUES[@]}"} "${HELM[@]}"
# the name server of the swarm's pods, whom ztunnel asks for them (coredns-custom.yaml)
file="$(kubectl get configmap coredns -n kube-system -o jsonpath='{.data.Corefile}')"
[[ "$file" == *'/etc/coredns/custom/*.server'* ]] \
  || die "this cluster's CoreDNS takes no server from the ConfigMap coredns-custom, as k3s's does (coredns-custom.yaml)"
dns() { kubectl get configmap coredns-custom -n kube-system --ignore-not-found -o jsonpath='{.data.swarm\.server}'; }
before="$(dns)"
kubectl apply -f swarm-dns.yaml
# the ConfigMap is the whole cluster's: our key is merged into what is there, never applied
[ -n "$(kubectl get configmap coredns-custom -n kube-system --ignore-not-found -o name)" ] \
  || kubectl create configmap coredns-custom -n kube-system
kubectl patch configmap coredns-custom -n kube-system --type=merge --patch-file coredns-custom.yaml
if [ "$(dns)" != "$before" ]; then # CoreDNS would find it by itself, minutes later
  kubectl rollout restart deployment/coredns -n kube-system
  kubectl rollout status deployment/coredns -n kube-system --timeout=180s
fi
names="$(kubectl get service swarm-dns -n kube-system -o jsonpath='{.spec.clusterIP}')"
values ztunnel
helm upgrade --install ztunnel "$ISTIO/ztunnel" --version 1.32.2 -n istio-system \
  --set "image=$ZTUNNEL_IMAGE" --set "dnsConfig.nameservers={$names}" ${ipv6_ztunnel[@]+"${ipv6_ztunnel[@]}"} ${VALUES[@]+"${VALUES[@]}"} "${HELM[@]}" \
  || die "ztunnel does not start: kubectl logs -n istio-system ds/ztunnel. Where the kernel has IPv6 switched off, IPV6=0 is needed"

# the namespace is in the mesh and has no way out before the first pod is in it
kubectl apply -f namespace.yaml
kubectl label namespace swarm istio.io/dataplane-mode=ambient --overwrite
kubectl apply -f networkpolicy-default-deny.yaml
# the pods an agent's code can run in wait until that holds for them
kubectl create configmap no-way-out -n swarm --from-file=no_way_out.sh --dry-run=client -o yaml | kubectl apply -f -
api="$(kubectl get endpointslices -n default -l kubernetes.io/service-name=kubernetes \
  -o jsonpath='{range .items[*]}{range .endpoints[*]}{.addresses[0]}{" "}{end}{end}')"
port="$(kubectl get endpointslices -n default -l kubernetes.io/service-name=kubernetes -o jsonpath='{.items[0].ports[0].port}')"
[ -n "$api" ] && [ -n "$port" ] || die "the cluster does not say where its API server is"
awk -v addresses="$api" -v port="$port" '
  /^ *- ipBlock:.*APISERVER/ {
    n = split(addresses, a, " ")
    for (i = 1; i <= n; i++) { line = $0; sub(/APISERVER/, a[i] (a[i] ~ /:/ ? "/128" : "/32"), line); print line }
    next
  }
  { sub(/APISERVER_PORT/, port); print }' networkpolicy-apiserver.yaml | kubectl apply -f -

# --- the platform services ---------------------------------------------------------------
say "NATS, PostgreSQL, Valkey, OpenBao"
values nats
helm upgrade --install nats nats --repo https://nats-io.github.io/k8s/helm/charts/ --version 2.15.4 -n swarm \
  --set "container.image.fullImageName=$NATS_IMAGE" --set "reloader.image.fullImageName=$NATS_RELOADER_IMAGE" \
  --set "natsBox.container.image.fullImageName=$NATS_BOX_IMAGE" ${VALUES[@]+"${VALUES[@]}"} "${HELM[@]}"
values postgres
helm upgrade --install postgres "$BITNAMI/postgresql" --version 18.12.34 -n swarm \
  --set image.repository=pgvector/pgvector --set image.tag=1.0.0-pg16 --set image.digest=sha256:e6d8e5e37ceb25639628e11ca011b90ff6f2b7beb9c2698b2575f3b0038a4c30 \
  ${VALUES[@]+"${VALUES[@]}"} "${HELM[@]}"
values valkey
helm upgrade --install valkey "$BITNAMI/valkey" --version 7.0.2 -n swarm \
  --set image.repository=valkey/valkey --set image.tag=9.0.9 --set image.digest=sha256:81b77c3a752eb99f0f7dcf8a3d02597417746bda602a8ecf07d0f156c956b1fa \
  ${VALUES[@]+"${VALUES[@]}"} "${HELM[@]}"
values openbao
if [ "$single" = 1 ]; then # its token is on no command line and in no file
  random | once openbao-dev token
  dev() { kubectl get secret openbao-dev -n swarm -o jsonpath='{.data.token}' | base64 -d; }
  VALUES+=(-f -)
fi
# the injector writes its certificate into the webhook the chart made. Helm 4 applies on the
# server and stops at that field in a second run; helm 3 has no such flag
client=()
[[ "$(helm version --template '{{.Version}}')" == v3.* ]] || client=(--server-side=false)
{ [ "$single" = 0 ] || printf 'server: { dev: { devRootToken: "%s" } }\n' "$(dev)"; } \
  | helm upgrade --install openbao openbao --repo https://openbao.github.io/openbao-helm --version 0.30.9 -n swarm --hide-notes \
    --set "server.image.tag=${OPENBAO_IMAGE#*:}" --set "injector.agentImage.tag=${OPENBAO_IMAGE#*:}" \
    --set "injector.image.tag=${INJECTOR_IMAGE#*:}" ${client[@]+"${client[@]}"} "${VALUES[@]}"
# OpenBao itself is not ready before a person has unsealed it; its injector is, and a pod
# made before that has no token: the webhook lets it pass
kubectl rollout status deployment/openbao-agent-injector -n swarm --timeout=600s
for _ in $(seq 60); do
  webhook="$(kubectl get mutatingwebhookconfiguration openbao-agent-injector-cfg -o jsonpath='{.webhooks[0].clientConfig.caBundle}')"
  [ -z "$webhook" ] || break
  sleep 2
done
[ -n "$webhook" ] || die "OpenBao's injector has not registered its certificate"

if [ "$single" = 1 ]; then
  say "the login of the agents in OpenBao"
  kubectl wait --for=condition=Ready pod/openbao-0 -n swarm --timeout=300s
  { dev; echo; } | ./openbao.sh
else
  values opensearch
  helm upgrade --install opensearch opensearch --repo https://opensearch-project.github.io/helm-charts --version 3.11.0 -n swarm --hide-notes \
    --set "image.tag=${OPENSEARCH_IMAGE#*:}" ${VALUES[@]+"${VALUES[@]}"}
fi

# network policies add up: one that a chart brings opens what default-deny-egress closes, for a
# pod the agents may call. It is switched off in the chart's values
brought="$(kubectl get networkpolicy -n swarm -l app.kubernetes.io/managed-by=Helm \
  -o jsonpath='{range .items[?(@.spec.egress)]}{.metadata.name}{" "}{end}')"
[ -z "$brought" ] || die "a chart brought a network policy with a way out: ${brought% } (deploy/k8s/values)"

say "the schema (db/schema.sql)"
kubectl exec -i -n swarm postgres-0 -c postgresql -- env PGOPTIONS='-c client_min_messages=warning' \
  psql -U postgres -d swarm -q -v ON_ERROR_STOP=1 < ../../db/schema.sql > /dev/null
kubectl create configmap jetstream-bootstrap -n swarm --from-file=../../scripts/bootstrap_jetstream.sh \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl delete job jetstream-bootstrap -n swarm --ignore-not-found # a Job cannot be changed

# --- the swarm ------------------------------------------------------------------------------
streams() {
  say "the streams (scripts/bootstrap_jetstream.sh)"
  kubectl wait --for=condition=complete job/jetstream-bootstrap -n swarm --timeout=120s
}
if [ "$single" = 1 ]; then
  random | once forgejo-keys secret-key
  kubectl kustomize --load-restrictor LoadRestrictionsNone single-node | kubectl apply -f -
  streams
  say "Forgejo"
  kubectl rollout status deployment/forgejo -n swarm --timeout=300s
  ./single-node/seed.sh
else
  kubectl apply -f streams.yaml
  # its image is in a registry only a person can fill; the Job goes on by itself after that
  streams || say "the streams are not made yet: kubectl describe job/jetstream-bootstrap -n swarm"
  kubectl apply -f runtimeclass-gvisor.yaml
  kubectl apply -f relay.yaml
  kubectl apply -f vllm.yaml
  kubectl apply -f embeddings.yaml # R4: /v1/embeddings for the lessons memory; pull all-minilm once — see its header (embeddings-model-pull.yaml)
  kubectl apply -f agent-settings.yaml # Q1: the agents' settings (envFrom)
  kubectl apply -f agent-backend.yaml
  kubectl apply -f agent-roles.yaml # frontend / review / triage
fi
# Q8: run a target image (make target-image, pushed to your registry) instead
if [ -n "${AGENT_IMAGE:-}" ]; then
  for role in backend frontend review triage; do
    kubectl -n swarm set image "deployment/agent-$role" agent="$AGENT_IMAGE" no-way-out="$AGENT_IMAGE"
  done
fi
if [ "$single" = 1 ]; then
  say "the relay and the agents"
  for name in outbox-relay agent-backend agent-frontend agent-review agent-triage; do
    kubectl rollout status "deployment/$name" -n swarm --timeout=300s
  done
  exit
fi
kubectl create configmap litellm-config -n swarm \
  --from-file=config.yaml=../litellm/config.yaml \
  --from-file=entrypoint.sh=../litellm/entrypoint.sh \
  --dry-run=client -o yaml | kubectl apply -f -
# the gateway's key, which its clients send as their API key
if ! kubectl get secret litellm-master-key -n swarm > /dev/null 2>&1; then
  key="$(../../scripts/gateway_key.sh)"
  printf '%s' "$key" \
    | kubectl create secret generic litellm-master-key -n swarm --from-file=key=/dev/stdin
fi
kubectl apply -f litellm.yaml  # v4.1 T4.3 (local-primary gateway)
kubectl apply -f headroom.yaml # v4.1 T1.2 (seed the assets PVC first)
# v4.2 T8.1 — Strix security lane: not a cluster workload (review R10). It
# runs the Strix CLI from the locked `security` group on the security-lane
# host (`make strix`) and in the Forgejo `security` workflow; the v4.2 Job
# manifest named an image upstream does not publish and needed a privileged
# Docker-in-Docker sidecar.

cat << 'END'

Left for a person (docs/RUNBOOK.md §14); until it is done the pods named do not start:
  a registry   swarm-relay, swarm-agent and swarm-headroom at localhost:5000, which every
               node resolves (k3s: /etc/rancher/k3s/registries.yaml). Until the agent's is
               there no stream is made either (job/jetstream-bootstrap)
  OpenBao      bao operator init and unseal; then deploy/k8s/openbao.sh < <the root token>,
               and the bot's token at secret/swarm/forgejo. The agents wait for it
  Forgejo      an http service `forgejo` on port 3000 in the namespace swarm, or another
               FORGEJO_URL in the agents' manifests, with a policy that lets them reach it
               and a ServiceEntry that gives them its name
  a GPU        vLLM asks for one (nvidia.com/gpu)
  models       all-minilm (deploy/k8s/embeddings.yaml), headroom's assets (scripts/seed_headroom_assets.sh)
Verify:  istioctl ztunnel-config workloads   # agents in ambient, mTLS
Verify:  no public address answers an agent (the mesh takes the connection, so ask for a page;
         by its number, because no public name resolves there either):
  kubectl exec deploy/agent-backend -n swarm -c agent -- python -c 'import urllib.request as u; u.urlopen("http://1.1.1.1", timeout=5)'
END
