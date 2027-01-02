#!/usr/bin/env bash
# A stand-in for a cloud's command line (deploy/cloud/example.toml, the tests): its machines
# are files in $CLOUD_STANDIN, and it makes nothing else.
set -u
at="${CLOUD_STANDIN:-${TMPDIR:-/tmp}/swarm-cloud-standin}"
mkdir -p "$at"
case "${1:-}" in
  create) # <name> <type> <hours> <file with the public key>
    [ -s "$5" ] || { echo "no key in $5" >&2; exit 2; }
    id="vm-$(cksum <<< "$2" | cut -d' ' -f1)"
    printf '%s %s %s\n' "$2" "$3" "$4" > "$at/$id"
    echo "made $2, a $3 for $4 hours"
    echo "$id" ;;
  address) if [ -e "$at/$2" ]; then echo "${CLOUD_STANDIN_ADDRESS:-swarm@127.0.0.1}"; else exit 1; fi ;;
  delete) [ -e "$at/$2" ] && rm -f "${at:?}/${2:?}" ;;
  list) (cd "$at" && for id in *; do [ ! -e "$id" ] || echo "$id $(cat "$id")"; done) ;;
  *) echo "usage: cloud_standin.sh create|address|delete|list" >&2; exit 2 ;;
esac
