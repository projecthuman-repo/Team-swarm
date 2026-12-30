#!/usr/bin/env bash
# The first container of every pod in which an agent's code can run: the agents, a skill, and
# PostgreSQL, whose superuser they are (COPY … FROM PROGRAM). Nothing else of the pod starts
# before the namespace's network policy holds for it.
#
# k3s puts a policy into force a moment after the pod has its address (seen: a new pod reached
# the world for about 50 ms), and a cluster whose network enforces no policies never does. So
# this asks three addresses, three times in a row. NATS, which the policy leaves open and which
# speaks first, has to answer; the API server and the cluster's name server, at the port where it
# counts its work, are closed by networkpolicy-default-deny.yaml and must not. Silence alone says
# nothing: while the mesh starts, after a restart of the node, it carries nobody. And one silent
# server is not enough: k3s's API server is away while k3s restarts, and the pods run on (seen:
# five of them passed without a policy). Only an answer counts, for the mesh takes every
# connection. All by number: a pod under gVisor resolves no name here.
set -uo pipefail
LIMIT="${NO_WAY_OUT_LIMIT:-120}" # seconds
NEIGHBOUR="${NO_WAY_OUT_NEIGHBOUR:-${NATS_SERVICE_HOST:-nats}:4222}"
server=""
while read -r key value _ || [ -n "$key" ]; do
  [ "$key" != nameserver ] || server="${server:-$value}"
done < /etc/resolv.conf
NAMES="${NO_WAY_OUT_NAMES:-$server:9153}" # CoreDNS's metrics: k3s's Service has them
answers() { # $1 = host, $2 = port, $3 = what is said to it
  # shellcheck disable=SC2016 # expanded by the bash it starts
  [ -n "$(timeout 3 bash -c 'exec 3<> "/dev/tcp/$1/$2"; printf "%b" "$3" >&3
    IFS= read -r line <&3; echo "$line"' _ "$@" 2> /dev/null)" ]
}
outside() { # who answers of those the policy closes
  local who="" page='GET / HTTP/1.0\r\n\r\n'
  ! answers "$KUBERNETES_SERVICE_HOST" "$KUBERNETES_SERVICE_PORT" "$page" || who="the API server"
  ! answers "${NAMES%:*}" "${NAMES##*:}" "$page" || who="${who:+$who and }the cluster's name server"
  echo "$who"
}
[ -n "${KUBERNETES_SERVICE_HOST:-}" ] && [ -n "${KUBERNETES_SERVICE_PORT:-}" ] \
  || { echo "no-way-out: the pod does not know the API server's address"; exit 1; }
[ "$NAMES" != :9153 ] || { echo "no-way-out: the pod does not know the cluster's name server"; exit 1; }
closed=0 heard=0
while [ "$closed" -lt 3 ]; do
  near=0
  ! answers "${NEIGHBOUR%:*}" "${NEIGHBOUR##*:}" "" || near=1
  far="$(outside)"
  if [ -n "$far" ]; then
    closed=0 heard=$((heard + 1))
    why="this pod still reaches $far: the cluster does not enforce the network policy of its namespace"
  elif [ "$near" = 1 ]; then
    closed=$((closed + 1))
  else
    closed=0
    why="$NEIGHBOUR does not answer this pod either, so the others' silence says nothing"
  fi
  [ "$closed" != 0 ] || [ "$SECONDS" -lt "$LIMIT" ] || { echo "no-way-out: after $SECONDS s $why"; exit 1; }
  sleep 0.3
done
echo "no-way-out: closed after $SECONDS s, $heard answer(s) before that"
