#!/usr/bin/env bash
# Print the value deploy/.env gives NAME ($1) — the last assignment, quotes
# and a trailing ` # comment` stripped, as compose does — or nothing. Compose reads deploy/.env for every ${VAR} the
# shell does not set; the Makefile and the smokes use this to see the same
# value when they decide which override files to add (review R19: the
# agent limits).
cd "$(dirname "$0")/.." || exit 0
[ -n "${1:-}" ] && [ -f deploy/.env ] || exit 0
[ "$(pwd -P)/deploy/.env" != "${SWARM_DOTENV_IGNORE:-}" ] || exit 0 # the test suite's own runs
v="$(sed -n "s/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}$1[[:space:]]*=[[:space:]]*//p" deploy/.env | tail -n 1)"
v="${v%"${v##*[![:space:]]}"}"
case "$v" in
  \"*\"*) v="${v#\"}"; v="${v%%\"*}" ;;
  \'*\'*) v="${v#\'}"; v="${v%%\'*}" ;;
  *) v="${v%%[[:space:]]#*}"; v="${v%"${v##*[![:space:]]}"}" ;;
esac
printf '%s' "$v"
