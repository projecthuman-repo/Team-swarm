#!/usr/bin/env bash
# `make help`: the user's commands first, then every other target with its line.
cd "$(dirname "$0")/.." || exit 1
USER_COMMANDS="doctor start add-repo task status results stop"
echo "The commands of a user, in the order they are needed (docs/USER_GUIDE.md):"
for name in $USER_COMMANDS; do
  sed -n "s/^$name:.*## \(.*\)/\1/p" Makefile | head -1 | sed "s|^|  make $(printf '%-10s' "$name")|"
done
echo
echo "For operators and developers of the swarm (docs/RUNBOOK.md):"
files=Makefile
for file in mk/*.mk; do [ ! -f "$file" ] || files="$files $file"; done # what the Makefile includes
# shellcheck disable=SC2086 # one file a word
sed -n 's/^\([a-z][a-z0-9-]*\):.*## \(.*\)/\1\t\2/p' $files | while IFS="$(printf '\t')" read -r name what; do
  case " help $USER_COMMANDS " in *" $name "*) continue ;; esac
  printf '  %-22s%s\n' "$name" "$what" | cut -c1-150
done
