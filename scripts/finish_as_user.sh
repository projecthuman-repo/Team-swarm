#!/usr/bin/env bash
# Run a command as an ordinary user of this machine who may use the container
# runtime (finish loop F5):
#   finish_as_user.sh <command...>
# The escalation lane's sealed gate refuses to run as root, and a cloud VM has
# only root. Not root already: the command runs as it is. Otherwise: the user
# with uid 1000 (made when there is none), in the runtime socket's group, with
# a clean environment that keeps the proxy settings. Of deploy/.secrets it sees the escalation
# lane's own token for the secret store (LA-12) and nothing else, in a place that is there for
# the command alone: neither that token nor its rights ever change on the disk.
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -gt 0 ] || { echo "usage: finish_as_user.sh <command...>" >&2; exit 2; }
[ "$(id -u)" = 0 ] || exec "$@"
getent passwd 1000 > /dev/null || useradd --create-home --uid 1000 swarm-lane
home="$(getent passwd 1000 | cut -d: -f6)"
[ -x /usr/local/bin/uv ] || install -m 0755 "$(command -v uv)" /usr/local/bin/uv # root's is private
socket=/var/run/docker.sock
keep=()
for name in HTTPS_PROXY https_proxy NO_PROXY no_proxy UV_PYTHON UV_NATIVE_TLS; do
  [ -z "${!name:-}" ] || keep+=("$name=${!name}")
done
export SWARM_LANE_TOKEN=""
[ ! -d deploy/.secrets/openbao ] || SWARM_LANE_TOKEN="$(./scripts/openbao_access.sh token lane)"
# shellcheck disable=SC2016 # the inner shell's words
exec unshare --mount bash -c '
  set -euo pipefail
  if [ -n "$SWARM_LANE_TOKEN" ]; then
    mount -t tmpfs -o mode=700,uid=1000,gid=1000 none deploy/.secrets
    mkdir deploy/.secrets/openbao
    printf "OPENBAO_TOKEN=%s\n" "$SWARM_LANE_TOKEN" > deploy/.secrets/openbao/lane.env
    chown -R 1000:1000 deploy/.secrets/openbao
  fi
  exec "$@"' _ setpriv --reuid 1000 --regid 1000 --groups "$(stat -c %g "$socket")" \
  env -i HOME="$home" PATH=/usr/local/bin:/usr/bin:/bin TMPDIR=/tmp \
  SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt "${keep[@]}" "$@"
