#!/bin/bash
# The proof of "B5 no image contains either tool": the tests read what images are built from, and
# this looks at the files of every image that this machine has. Images are not started. It goes by
# file names. One image may hold Codex: swarm-codex, the sealed engine of 4.4 (`make codex-engine`).
#   docs/loop/lane-b/proofs/images.sh
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." || exit 1
uv run --no-sync pytest -q -p no:cacheprovider tests/test_lane_b_engine_commands.py -k image || exit 1
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
claude='(^|/)claude(\.exe)?$|(^|/)@anthropic-ai/|(^|/)share/claude/versions/'
codex='(^|/)codex(\.exe)?$|(^|/)@openai/codex|(^|/)codex-(x86_64|aarch64|linux|darwin|win32)'
bad=0 seen=0 sealed=0
fail() { echo "FAIL $*"; bad=1; }
docker images -a --no-trunc --format '{{.ID}} {{.Repository}}:{{.Tag}}' | sort -u > "$T/images" || fail "no list of images"
cut -d ' ' -f 1 "$T/images" | sort -u > "$T/ids"
while read -r id; do
  names="$(sed -n "s/^$id //p" "$T/images" | tr '\n' ' ')" names="${names% }"
  c="$(docker create --network none "$id" x 2> /dev/null < /dev/null)" || { fail "$names: not read"; continue; }
  # GNU tar ends with 0 where a list breaks off between two files, and says so with this warning
  docker export "$c" < /dev/null 2> "$T/said" | tar -t --warning=missing-zero-blocks > "$T/files" 2>> "$T/said"
  whole=$?
  docker rm -v "$c" > /dev/null
  n="$(wc -l < "$T/files")"
  [ "$whole" = 0 ] && [ "$n" -gt 0 ] && [ ! -s "$T/said" ] || { fail "$names: its files were not read to the end"; continue; }
  seen=$((seen + 1)) said="neither tool"
  if grep -qE "$claude" "$T/files"; then said="CLAUDE CODE" bad=1; fi
  if grep -qE "$codex" "$T/files"; then
    if [ "$names" != swarm-codex:dev ]; then said="$said, CODEX" bad=1
    else said="$said but the Codex of 4.4's sealed engine" sealed=1; fi
  fi
  echo "$names ($n files): $said"
done < "$T/ids"
for own in agent ingest relay headroom engine-mini; do
  grep -q " swarm-$own:dev\$" "$T/images" || fail "swarm-$own:dev is not on this machine: nothing is known about it"
done
# a look that finds nothing where the tool is known to be would prove nothing
[ "$sealed" = 1 ] || fail "swarm-codex is not here or its Codex was not seen: nothing shows that the look works"
echo "$seen images read"
exit "$bad"
