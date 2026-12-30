#!/bin/bash
# images.sh: looks for Claude Code and Codex in the file system of every image that is on this machine
look() { # the container's files as a list; the container is created and never started
  local c; c="$(docker create --network none "$1" x 2> /dev/null)" || { echo "?? cannot be created"; return; }
  docker export "$c" | tar -t 2> /dev/null > "$T/list"; docker rm "$c" > /dev/null
  echo "$(wc -l < "$T/list") files"
  grep -iE '(^|/)(claude|codex)(\.exe|\.js)?$|@anthropic-ai/|@openai/codex|/claude-code|codex-(linux|x86_64|aarch64)' "$T/list" | grep -v '/$' | head -"${MAX:-6}"
}
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
docker images --format '{{.Repository}}:{{.Tag}}' | grep -v '<none>' | sort -u | while read -r image; do
  echo "== $image: $(look "$image" < /dev/null)"
done
