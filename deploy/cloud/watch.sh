#!/bin/sh
# Runs on a machine that `make cloud-model up` made (PHC-fit round, A3): starts the model
# server there and stops the machine by itself, so that a lost laptop cannot leave it running.
#   watch.sh <hours at most> <minutes without a request> <codespace | machine> <seconds that are over>
# `up` trusts it when its log says "watching". Ollama listens on this machine's loopback
# alone. A model stays loaded for five minutes after its last request, so "no model is loaded"
# means that nobody has asked for that long; a model that is being fetched counts as a request.
set -u
asked="$(date +%s)" hours="$1" idle="$2" kind="$3" every="${WATCH_EVERY_S:-30}"
begun=$((asked - ${4:-0})) # its hours began when it was asked for, not when it came up
dir="$HOME/.swarm-model"
mkdir -p "$dir" && cd "$dir" || exit 1
log() { echo "$(date -u) $1" >> watch.log; }
root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo -n "$@"; fi; }
stop_machine() {
  log "stopping: $1"
  touch stopped # a tunnel that is still open ends with it, and none comes again
  while :; do # until it is over: a refusal now may be none later
    pkill -x ollama
    if [ "$kind" = codespace ]; then
      # its own tool where it may; else nothing is left that keeps it awake, and GitHub's idle
      # stop, which it was created with, ends it
      sleep "$every"
      gh codespace stop -c "${CODESPACE_NAME:-}" >> watch.log 2>&1
      pkill -u "$(id -u)" sshd
    else
      root shutdown -h now >> watch.log 2>&1 || root poweroff >> watch.log 2>&1
    fi
    sleep "$((every * 2))"
  done
}
used() { df -Pk "$HOME" / 2> /dev/null | awk '{ n += $3 } END { print n + 0 }'; }

if [ "$kind" != codespace ] && ! root true 2>> watch.log; then
  log "this user cannot stop the machine: it needs to be root, or sudo without a password"
  exit 1
fi
log "watching: $hours hours at most, $idle minutes without a request"
( # beside the clock, not before it: a download can hang
  command -v ollama > /dev/null 2>&1 || curl -fsSL -m 1800 https://ollama.com/install.sh | sh > install.log 2>&1
  if ! curl -sf -m 5 -o /dev/null http://127.0.0.1:11434/api/version; then
    OLLAMA_HOST=127.0.0.1:11434 exec ollama serve > ollama.log 2>&1
  fi
) &
had="$(used)"
while :; do
  sleep "$every"
  now="$(date +%s)" has="$(used)"
  if curl -sf -m 10 http://127.0.0.1:11434/api/ps | grep -q '"name"'; then asked="$now"; fi
  if [ "$has" -gt $((had + 10240)) ]; then asked="$now"; fi # ten MiB more on the disk
  had="$has"
  [ $((now - begun)) -lt $((hours * ${HOUR_S:-3600})) ] || stop_machine "its $hours hours are over"
  [ $((now - asked)) -lt $((idle * ${MINUTE_S:-60})) ] || stop_machine "nobody asked for $idle minutes"
done
