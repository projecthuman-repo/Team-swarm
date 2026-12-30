#!/usr/bin/env bash
# What the swarm needs in its OpenBao, once that is initialised and unsealed: a key-value
# store at secret/, and a login that gives the service account swarm-agent of the
# namespace swarm the right to read secret/swarm/forgejo and nothing else, for 15 minutes.
# The token of an administrator comes on standard input, never as an argument:
#   deploy/k8s/openbao.sh < <file with the root token>
# Idempotent. install.sh runs it itself where OpenBao is in development mode.
set -euo pipefail
# shellcheck disable=SC2016 # expanded inside the pod
kubectl exec -i -n swarm openbao-0 -c openbao -- sh -c '
  set -eu
  read -r BAO_TOKEN && export BAO_TOKEN
  bao token lookup > /dev/null || { echo "openbao: that token is refused" >&2; exit 1; }
  bao secrets list -format=json | grep -q "\"secret/\"" || bao secrets enable -path=secret kv-v2
  bao auth list -format=json | grep -q "\"kubernetes/\"" || bao auth enable kubernetes
  bao write auth/kubernetes/config kubernetes_host=https://kubernetes.default.svc
  echo "path \"secret/data/swarm/forgejo\" { capabilities = [\"read\"] }" | bao policy write swarm-agent -
  bao write auth/kubernetes/role/swarm-agent \
    bound_service_account_names=swarm-agent bound_service_account_namespaces=swarm \
    policies=swarm-agent ttl=15m
' > /dev/null
echo "openbao: secret/ and the login of swarm-agent are there"
