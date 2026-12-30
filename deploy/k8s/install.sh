#!/usr/bin/env bash
# Tier B bring-up (runbook §14): k3s + Istio ambient mesh.
# Pin compatible k3s/Istio versions — some k3s versions (>1.31.6, esp.
# with k3d) broke Istio-CNI default paths; the overrides below handle it.
set -euo pipefail

# k3s without Traefik (Istio fronts ingress)
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="--disable=traefik" sh -

helm repo add istio https://istio-release.storage.googleapis.com/charts
helm repo update

# Istio ambient — note the k3s CNI path overrides
helm install istio-base istio/base -n istio-system --create-namespace --wait
helm install istio-cni istio/cni -n istio-system --set profile=ambient \
  --set global.platform=k3s \
  --set cniConfDir=/var/lib/rancher/k3s/agent/etc/cni/net.d \
  --wait
helm install istiod istio/istiod -n istio-system --set profile=ambient \
  --set global.platform=k3s --wait
helm install ztunnel istio/ztunnel -n istio-system --wait

kubectl apply -f namespace.yaml
kubectl label namespace swarm istio.io/dataplane-mode=ambient --overwrite

# Platform services (JetStream HA: Replicas=3)
helm repo add nats https://nats-io.github.io/k8s/helm/charts/
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo add openbao https://openbao.github.io/openbao-helm
helm repo add opensearch https://opensearch-project.github.io/helm-charts

helm install nats nats/nats -n swarm \
  --set config.jetstream.enabled=true \
  --set config.cluster.enabled=true --set config.cluster.replicas=3
helm install postgres bitnami/postgresql --version 18.12.34 -n swarm \
  --set image.repository=pgvector/pgvector --set image.tag=1.0.0-pg16 --set image.digest=sha256:e6d8e5e37ceb25639628e11ca011b90ff6f2b7beb9c2698b2575f3b0038a4c30 \
  --set auth.database=swarm
helm install valkey bitnami/valkey --version 7.0.2 -n swarm
helm install openbao openbao/openbao --version 0.30.9 -n swarm --set injector.enabled=true
helm install opensearch opensearch/opensearch -n swarm --set singleNode=true

kubectl apply -f runtimeclass-gvisor.yaml
kubectl apply -f networkpolicy-default-deny.yaml
kubectl apply -f relay.yaml
kubectl apply -f vllm.yaml
kubectl apply -f embeddings.yaml # R4: /v1/embeddings for the lessons memory; pull all-minilm once — see its header (embeddings-model-pull.yaml)
kubectl apply -f agent-settings.yaml # Q1: the agents' settings (envFrom)
kubectl apply -f agent-backend.yaml
kubectl apply -f agent-roles.yaml # frontend / review / triage
# Q8: run a target image (make target-image, pushed to your registry) instead
if [ -n "${AGENT_IMAGE:-}" ]; then
  for role in backend frontend review triage; do
    kubectl -n swarm set image "deployment/agent-$role" agent="$AGENT_IMAGE"
  done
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

echo "Verify:  istioctl ztunnel-config workloads   # agents in ambient, mTLS"
echo "Verify:  kubectl exec deploy/agent-backend -n swarm -- curl -m5 https://example.com  # must time out"
