#!/usr/bin/env bash
# Run a command as on a user's machine (product round P1, P7): a PATH that holds a
# container runtime, git, make, bash, curl and what every Linux and macOS has —
# no Python, Node, jq, psql, uv — and an environment without this shell's variables.
#   bare_path.sh [NAME=value…] <command…>
# HOME stays: a runtime may keep its compose plugin there.
set -euo pipefail
TOOLS="git make bash curl sh env cat cp mv rm mkdir rmdir ln chmod ls touch head tail wc sort uniq tr
cut tee seq sleep date dirname basename mktemp od printf test true false expr id uname pwd df du cmp
diff comm paste stat cksum sed awk grep find xargs tar gzip ps kill"
bin="$(mktemp -d)"
trap 'rm -rf "${bin:?}"' EXIT
for tool in podman docker $TOOLS; do
  # the system's own: a login shell may have wrappers in front of them
  for dir in /usr/bin /bin /usr/local/bin /opt/homebrew/bin; do
    if [ -x "$dir/$tool" ]; then ln -s "$dir/$tool" "$bin/$tool"; break; fi
  done
done
for tool in python python3 node jq psql uv syft nats; do
  [ ! -e "$bin/$tool" ] || { echo "bare_path: $tool is on the PATH" >&2; exit 1; }
done
env -i HOME="$HOME" PATH="$bin" LANG=C.UTF-8 "$@"
