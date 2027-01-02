#!/usr/bin/env bash
# A Kubernetes node of one container, for a machine that cannot run k3s itself (no systemd,
# a cloud session, a try-out): `make k8s-node`, and `make k8s-node DOWN=1` takes it away.
#   k8s_node.sh up     k3s in the privileged container swarm-k8s, with the swarm's images of
#                      this machine in it; kubectl, helm and the kubeconfig in deploy/.local/k8s
#   k8s_node.sh down   removes the container, its volumes, its network and that folder
#   k8s_node.sh env    the lines a shell needs to use it
# Then: SINGLE_NODE=1 deploy/k8s/install.sh. All it makes is named swarm-k8s*; it never
# touches the swarm that runs here through compose. For a real cluster use the installer
# alone.
#
# The container is privileged: it is root on this machine. The pods in it are not.
# Behind a proxy (HTTPS_PROXY or FETCH_PROXY, and FETCH_CA or SSL_CERT_FILE for its CA) the
# node pulls through it; one that listens on this machine's loopback is handed on by
# scripts/k8s_forward.py, to the node's network alone. That network is also the one address
# through which a pod could reach the internet, were it not for the namespace's policy.
set -euo pipefail
cd "$(dirname "$0")/.."
RUNTIME="${RUNTIME:-$(command -v docker || command -v podman || true)}"
NODE=swarm-k8s
STATE="$PWD/deploy/.local/k8s"
K3S_IMAGE=rancher/k3s:v1.36.8-k3s1@sha256:be6b5f16c4979560eb7a6450470bff646e84e7c1f00d6cfc473c6c0894b2a834
HELM_IMAGE=alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba
OWN=(swarm-agent:dev swarm-relay:dev swarm-ingest:dev) # built here; no registry has them
VOLUMES=(/var/lib/rancher/k3s /var/lib/kubelet /var/lib/cni /var/log) # the ones k3s's image declares
NEED_MEMORY=5 NEED_DISK="${K8S_NEED_DISK:-10}" # GiB
say() { echo "k8s-node: $*"; }
die() { echo "k8s-node: $*" >&2; exit 1; }
volume() { echo "$NODE${1//\//-}"; }
node() { "$RUNTIME" exec -i "$NODE" "$@"; }

there() { # all that is ours
  "$RUNTIME" ps -aq --filter "name=^$NODE"
  "$RUNTIME" volume ls -q --filter "name=^$NODE"
  "$RUNTIME" network ls -q --filter "name=^$NODE\$"
}

down() {
  local path left
  "$RUNTIME" rm -f -v "$NODE" "$NODE-proxy" "$NODE-tools" > /dev/null 2>&1 || true
  for path in "${VOLUMES[@]}"; do "$RUNTIME" volume rm -f "$(volume "$path")" > /dev/null 2>&1 || true; done
  "$RUNTIME" network rm "$NODE" > /dev/null 2>&1 || true
  rm -rf "${STATE:?}"
  left="$(there)"
  [ -z "$left" ] || die "still there: $left"
  say "the node is gone, with all that was in it"
}

settings() { # what the node needs to reach the registries: PROXY, CA
  local name
  for name in FETCH_PROXY FETCH_CA; do
    [ -n "${!name+set}" ] || printf -v "$name" '%s' "$(./scripts/dotenv_value.sh "$name")"
  done
  PROXY="${FETCH_PROXY:-${HTTPS_PROXY:-${https_proxy:-}}}"
  CA="${FETCH_CA:-${SSL_CERT_FILE:-}}"
  PROXY="${PROXY%/}"
  case "$PROXY" in
    *@*) die "the proxy's address has a user or a password in it: it would show in the node's settings" ;;
    "" | http://*:*) ;;
    *) die "HTTPS_PROXY=$PROXY: http://<host>:<port> is needed" ;;
  esac
  [ -z "$CA" ] || [ -s "$CA" ] || die "$CA (FETCH_CA, SSL_CERT_FILE): no such file"
}

needs() { # says all that is missing, then stops
  local image missing=() info memory disk
  say "needs: a rootful container runtime, ${NEED_MEMORY} GiB of memory and $NEED_DISK GiB of disk free, jq, git, and the images ${OWN[*]} (make start builds them)"
  [ -n "$RUNTIME" ] || die "neither docker nor podman found"
  info="$("$RUNTIME" info 2> /dev/null < /dev/null)" || die "$RUNTIME does not answer"
  ! grep -Eqi 'rootless: true|^ *rootless$' <<< "$info" || missing+=("$RUNTIME runs rootless: k3s needs a privileged container of a rootful one")
  for image in jq git curl; do command -v "$image" > /dev/null || missing+=("$image is not on this machine"); done
  for image in "${OWN[@]}"; do
    "$RUNTIME" image inspect "$image" > /dev/null 2>&1 || missing+=("the image $image is not built")
  done
  if [ "$(uname -s)" != Linux ]; then # the node's own are Linux programs
    for image in kubectl helm; do command -v "$image" > /dev/null || missing+=("$image is not on this machine"); done
  fi
  if "$RUNTIME" image inspect "${OWN[0]}" > /dev/null 2>&1; then # as containers see it: a VM on a Mac
    # shellcheck disable=SC2016 # expanded in the container
    read -r memory disk CGROUPS <<< "$("$RUNTIME" run --rm --network none "${OWN[0]}" sh -c '
      echo $(($(sed -n "s/^MemAvailable: *\([0-9]*\).*/\1/p" /proc/meminfo) / 1048576)) \
        $(($(df -Pk / | awk "END { print \$4 }") / 1048576)) \
        $(if [ -e /sys/fs/cgroup/cgroup.controllers ]; then echo v2; else echo v1; fi)')"
    [ "$memory" -ge "$NEED_MEMORY" ] || missing+=("$memory GiB of memory are free, $NEED_MEMORY are needed")
    [ "$disk" -ge "$NEED_DISK" ] || missing+=("$disk GiB of disk are free, $NEED_DISK are needed")
  fi
  [ ${#missing[@]} = 0 ] || { printf 'k8s-node: missing: %s\n' "${missing[@]}" >&2; exit 1; }
}

wait_for() { # $1 = seconds, $2 = what, rest = the command that says so
  local end=$((SECONDS + $1)) what="$2"
  shift 2
  until "$@" > /dev/null 2>&1; do
    [ -n "$("$RUNTIME" ps -q --filter "name=^$NODE\$")" ] || break
    [ "$SECONDS" -lt "$end" ] || break
    sleep 1
  done
  "$@" > /dev/null 2>&1 || {
    "$RUNTIME" logs --tail 300 "$NODE" 2>&1 | grep -E 'level=(fatal|error)|^[EF][0-9]{4}|^Error' | tail -8 >&2 || true
    die "$what"
  }
}
ready() { [ "$(node kubectl get nodes -o jsonpath='{.items[0].status.conditions[?(@.type=="Ready")].status}')" = True ]; }
resolves() { node kubectl rollout status deployment/coredns -n kube-system --timeout=5s; }

references() { # every image the installer and the manifests of one machine name
  grep -hoE '[a-z0-9./_-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}' deploy/k8s/install.sh deploy/k8s/streams.yaml deploy/k8s/single-node/*.yaml
  sed -n 's/.*image\.repository=\([^ ]*\) --set image\.tag=\([^ ]*\) --set image\.digest=\([^ ]*\).*/\1:\2@\3/p' deploy/k8s/install.sh
}

hand_over() { # the images of this machine; the node pulls the rest by the same digest
  local image ref name digest long had=()
  for image in "${OWN[@]}"; do
    "$RUNTIME" save "$image" | node ctr -n k8s.io images import - > /dev/null 2> "$STATE/import" \
      || { cat "$STATE/import" >&2; die "$image did not get into the node"; }
    # podman's name for an image without a registry; a pod's is docker.io/library/…
    node ctr -n k8s.io images tag "localhost/$image" "docker.io/library/$image" > /dev/null 2>&1 || true
    had+=("$image")
  done
  while IFS= read -r ref; do
    name="${ref%@*}" digest="${ref#*@}"
    name="${name%:*}"
    "$RUNTIME" image inspect "$name@$digest" > /dev/null 2>&1 || continue
    case "$name" in *.*/*) long="$name" ;; */*) long="docker.io/$name" ;; *) long="docker.io/library/$name" ;; esac
    "$RUNTIME" save "$name@$digest" 2> /dev/null \
      | node ctr -n k8s.io images import --digests --base-name "$long" - > /dev/null 2>&1 || continue
    # a runtime that keeps images in another form gives them another digest: the node pulls those
    [ -z "$(node ctr -n k8s.io images ls -q "name==$long@$digest" < /dev/null 2> /dev/null)" ] || had+=("${ref%@*}")
  done < <(references | sort -u)
  say "from this machine: ${had[*]}"
}

up() {
  local gateway subnet port flags=() path
  # k3s counts in percent of the whole disk: below 5 % free it evicts every pod, and above
  # 85 % used it deletes images no pod uses, which are the ones no registry has. On a large
  # disk that is a lot of room; here it is 1 GiB, and no image goes
  local args=(server --disable=traefik --disable=metrics-server
    "--kubelet-arg=eviction-hard=imagefs.available<1Gi,nodefs.available<1Gi"
    "--kubelet-arg=eviction-minimum-reclaim=imagefs.available=0,nodefs.available=0"
    --kubelet-arg=image-gc-high-threshold=100)
  [ -n "$RUNTIME" ] || die "neither docker nor podman found"
  settings
  if [ -n "$(there)" ]; then
    { ready 2> /dev/null && [ -s "$STATE/kubeconfig" ]; } || die "an earlier node, or what is left of one, is there: k8s_node.sh down takes it away"
    say "is up already"
    environment
    return
  fi
  needs
  umask 077
  mkdir -p "$STATE/bin"
  "$RUNTIME" network create "$NODE" > /dev/null
  read -r gateway subnet <<< "$("$RUNTIME" network inspect "$NODE" \
    | jq -r '.[0] | (.IPAM.Config // .subnets)[0] | "\(.Gateway // .gateway) \(.Subnet // .subnet)"')" # docker's words, or podman's
  # the kubelet refuses cgroup v1 unless it is told; Kubernetes will drop it
  [ "$CGROUPS" != v1 ] || args+=(--kubelet-arg=fail-cgroupv1=false)
  if [ -n "$PROXY" ]; then
    path="${PROXY#http://}"
    case "${path%:*}" in
      localhost | 127.*)
        "$RUNTIME" run -d --name "$NODE-proxy" --network host --read-only --cap-drop ALL \
          --security-opt no-new-privileges=true -v "$PWD/scripts/k8s_forward.py:/forward.py:ro" "${OWN[0]}" \
          python -I /forward.py "$gateway" 3128 "$subnet" "${path%:*}" "${path##*:}" > /dev/null
        PROXY="http://$gateway:3128"
        ;;
    esac
    flags+=(-e "CONTAINERD_HTTPS_PROXY=$PROXY" -e "CONTAINERD_HTTP_PROXY=$PROXY"
      -e "CONTAINERD_NO_PROXY=127.0.0.0/8,localhost,$subnet,10.42.0.0/16,10.43.0.0/16,.svc,.cluster.local")
    echo "$PROXY" > "$STATE/proxy"
  fi
  "$RUNTIME" create --name "$NODE-tools" "$K3S_IMAGE" > /dev/null
  if [ -n "$CA" ]; then # besides the public roots
    "$RUNTIME" cp "$NODE-tools:/etc/ssl/certs/ca-certificates.crt" "$STATE/ca.crt" > /dev/null
    cat "$CA" >> "$STATE/ca.crt"
    flags+=(-v "$STATE/ca.crt:/etc/ssl/certs/ca-certificates.crt:ro")
  fi
  if [ "$(uname -s)" = Linux ]; then
    "$RUNTIME" cp "$NODE-tools:/bin/k3s" "$STATE/bin/kubectl" > /dev/null # it is kubectl under this name
    "$RUNTIME" rm -v "$NODE-tools" > /dev/null # and the volumes its image declares
    "$RUNTIME" create --name "$NODE-tools" "$HELM_IMAGE" > /dev/null
    "$RUNTIME" cp "$NODE-tools:/usr/bin/helm" "$STATE/bin/helm" > /dev/null
  fi
  "$RUNTIME" rm -v "$NODE-tools" > /dev/null
  for path in "${VOLUMES[@]}"; do flags+=(-v "$(volume "$path"):$path"); done
  say "k3s ${K3S_IMAGE#*:} starts"
  "$RUNTIME" run -d --name "$NODE" --hostname "$NODE" --network "$NODE" --privileged --cgroupns private \
    --tmpfs /run --tmpfs /var/run -p 127.0.0.1::6443 \
    -v "$PWD/deploy/k8s/node/containerd.toml:/var/lib/rancher/k3s/agent/etc/containerd/config-v3.toml.d/10-swarm.toml:ro" \
    -v "$PWD/deploy/k8s/node/k3s.yaml:/etc/rancher/k3s/config.yaml.d/00-swarm.yaml:ro" \
    "${flags[@]}" "$K3S_IMAGE" "${args[@]}" > /dev/null
  node mount --make-rshared / # Istio's CNI hands mounts of /var/run on
  wait_for 120 "the node is not ready after 2 minutes" ready
  hand_over
  port="$("$RUNTIME" port "$NODE" 6443/tcp | head -1)"
  node cat /etc/rancher/k3s/k3s.yaml | sed "s/127\.0\.0\.1:6443/127.0.0.1:${port##*:}/" > "$STATE/kubeconfig"
  wait_for 240 "the cluster's name server is not up after 4 minutes: does the node reach its registry?" resolves
  say "up: $(node kubectl get nodes --no-headers | awk '{ print $1, $2, $5 }')"
  environment
}

environment() {
  echo "export KUBECONFIG='$STATE/kubeconfig'"
  # shellcheck disable=SC2016 # for the shell that reads it
  echo "export PATH='$STATE/bin':\"\$PATH\""
  node test -e /proc/net/if_inet6 || echo "export IPV6=0" # this kernel has none
}

case "${1:-}" in
  up | down) "$1" ;;
  env) [ -s "$STATE/kubeconfig" ] || die "no node is up"; environment ;;
  *) echo "usage: k8s_node.sh up | down | env" >&2; exit 2 ;;
esac
