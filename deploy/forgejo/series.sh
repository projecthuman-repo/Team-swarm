#!/bin/sh
# Forgejo's start, with its data in step with its version (PHC-fit round, D5). A newer
# series of Forgejo changes its database for good, and an older one refuses it. So each
# series has data of its own: /data is the running one's, /kept/<series> what another had
# when it was left. When another series is chosen:
#   it ran here before     it goes on with its own data, as it was left
#   it is new here, newer  it begins with the data of the series left, and carries them over
#   it is new here, older  it begins empty
# So nothing is lost by going to and fro, and nobody's later work is mixed into another's.
# SERIES is the version compose starts (FORGEJO_SERIES, docs/STACKS.md). Runs as root in
# Forgejo's own container, before the server: nothing else has the data open. Whatever
# is interrupted here is done again at the next start.
set -eu
DATA="${DATA:-/data}" KEPT="${KEPT:-/kept}"
say() { echo "forgejo-series: $*"; }
stop() { say "$*" >&2; exit 1; }
size() { du -sk "$1" | awk '{ print $1 }'; }
write() { # $1 = file, $2 = its one word: there as a whole, or not at all
  echo "$2" > "$1.new"
  sync
  mv "$1.new" "$1"
}
take() { # /data becomes what was kept of the series $KEPT/.taking names
  to="$(cat "$KEPT/.taking")"
  find "$DATA" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
  if [ -d "$KEPT/$to" ]; then
    cp -a "$KEPT/$to/." "$DATA/"
    say "Forgejo $to goes on with its own data, as it was left"
  else
    say "Forgejo $to was never here: it begins empty"
  fi
  write "$DATA/.series" "$to"
  rm "$KEPT/.taking"
}

case "$SERIES" in "" | *[!0-9]*) stop "SERIES is '$SERIES', not a number" ;; esac
rm -rf "$KEPT/.new" "$DATA/.series.new" # of a start that was cut off
[ ! -e "$KEPT/.taking" ] || take
if [ -e "$DATA/.series" ]; then
  was="$(cat "$DATA/.series")"
  case "$was" in
    "" | *[!0-9]*) stop "$DATA/.series does not say which series its data are of: write the number there" ;;
  esac
elif [ -e "$DATA/gitea/gitea.db" ]; then
  was=11 # the swarm's releases before this script ran 11
else
  was=""
fi
if [ -n "$was" ] && [ "$was" != "$SERIES" ]; then
  needed="$(size "$DATA")" back=0
  [ ! -d "$KEPT/$SERIES" ] || back="$(size "$KEPT/$SERIES")"
  room="$(df -Pk "$KEPT" | awk 'NR == 2 { print $4 }')"
  [ $((needed + back)) -lt "$room" ] || stop "no room to keep the data of $was: $((needed + back)) kB, and $room are free"
  say "keeping the data of $was ($needed kB)"
  cp -a "$DATA" "$KEPT/.new" || { rm -rf "$KEPT/.new"; stop "the data of $was could not be kept"; }
  sync
  rm -rf "${KEPT:?}/$was" # what $was had when it was left the last time, and went on from
  mv "$KEPT/.new" "$KEPT/$was"
  say "the data of $was are kept: $KEPT/$was in the volume forgejo-kept"
  if [ -d "$KEPT/$SERIES" ] || [ "$SERIES" -lt "$was" ]; then
    write "$KEPT/.taking" "$SERIES"
    take
  else
    say "Forgejo $SERIES is new here: it begins with the data of $was"
  fi
fi
[ "$was" = "$SERIES" ] || write "$DATA/.series" "$SERIES"
exec "$@"
