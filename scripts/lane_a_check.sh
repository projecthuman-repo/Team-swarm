#!/usr/bin/env bash
# `make lane-a-check` (PHC-fit round, lane A): decides every row of
# docs/loop/lane-a/CHARTER.md, and the rows the owner added since (A5a to A5d,
# STATE.md), from artifacts — files, recorded results, git — and never from what
# STATE.md says about a row.
#
# One line per row — ok, open or owner, with the reason — then exactly one of
#   LANE-A: READY       every row is proven on this code         exit 0
#   LANE-A: OWNER <n>   nothing left to do here, <n> rows wait    exit 3
#   LANE-A: OPEN <n>    <n> rows have work left here              exit 1
# That line is the last on standard output.
#
# What it reads:
#   docs/loop/lane-a/evidence.tsv  one row per check, written by finish_record.sh. A row
#     counts while no code has changed since: everything but docs/ and eval/reports/.
#   docs/loop/lane-a/blocked.tsv   what cannot be done here: key, kind, argument, reason,
#     as the rounds before (finish_lib.sh `holds`); the owner's page names each.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=scripts/finish_lib.sh
. scripts/finish_lib.sh
LOOP="docs/loop/lane-a"
EVIDENCE="$LOOP/evidence.tsv"
# shellcheck disable=SC2034 # read by finish_lib.sh
BLOCKED="$LOOP/blocked.tsv"
OWNER="docs/loop/OWNER_STOP.md"
CODE=("${PRODUCT_CODE[@]}")
VERSION=4.5.0
# branch:letter — what is merged at A5. M's place is held by G (the owner, 2026-12-30)
LANES=(codespace:g packs:b repos:c stack:d)

there() { local f; for f in "$@"; do tracked "$f" || todo "$f is not committed"; done; }
shown() { # $1 = the evidence's name, $2 = the key of blocked.tsv that may cover it, if any
  judge "$EVIDENCE" "$1" && return
  if [ -n "${2:-}" ]; then gated "$1: $WHY" "$2"; else todo "$1: $WHY"; fi
}
target() { says "mk/lane-a.mk" "^$1:" || todo "make $1 does not exist"; }

row A0
there "$LOOP"/{CHARTER,STATE,JOURNAL,HANDOFF}.md scripts/lane_a_check.sh scripts/release_check.sh \
  mk/lane-a.mk conventions/extensions.d/lane-a.toml tests/test_lane_a_check.py
says Makefile '^-include mk/\*\.mk$' || todo "the Makefile does not include mk/*.mk"
target lane-a-check
target release-check
shown "A0 tests"
close_row

row A1
there deploy/models.catalog.toml
for t in model-add model-use model-qualify; do target "$t"; done
shown "A1 tests"
shown "A1 a second model is added and used for the review role, one task merged" A1:live
close_row

row A2
shown "A2 tests"
shown "A2 a task on a model server behind a tunnel" A2:live
shown "A2 a broken tunnel: status says so and tasks wait" A2:live
close_row

row A3
there docs/CLOUD.md docs/MODELS.md
target cloud-model
shown "A3 tests"
close_row

# a lane is ready when it says so on its own branch
row A4
for lane in "${LANES[@]}"; do
  branch="origin/feature/${lane%:*}" letter="${lane#*:}"
  first="$(git show "$branch:docs/loop/lane-$letter/HANDOFF.md" 2>/dev/null | head -1)"
  second="$(git show "$branch:docs/loop/lane-$letter/HANDOFF.md" 2>/dev/null | sed -n 2p)"
  # lane G hands over in two parts; the second needs this release
  grep -qxE "LANE-${letter^^}: (READY|OWNER [0-9]+)" <<< "$first" || [ "$letter:$second" = "g:part one of two" ] \
    || todo "lane ${letter^^} is not ready (${first:-no handoff on $branch})"
done
close_row

row A5
for lane in "${LANES[@]}"; do
  branch="origin/feature/${lane%:*}"
  git merge-base --is-ancestor "$branch" HEAD 2>/dev/null || todo "$branch is not merged as it stands"
done
says pyproject.toml "^version = \"$VERSION\"$" || todo "the version is not $VERSION"
there "docs/RELEASE_NOTES-$VERSION.md"
says "docs/RELEASE_NOTES-$VERSION.md" '^## Proven and not proven$' \
  || todo "the release notes have no table of what is proven and what is not"
says CHANGELOG.md "^## $VERSION\b" || todo "CHANGELOG.md does not begin $VERSION"
shown "A5 every registered extension passes its own check"
close_row

row A5a # the server bounds the bot
shown "A5a the server refuses the bot a branch outside feature/*, a tag and the deletion of another's branch, by git and by the API"
shown "A5a a forced push to its own feature/* branch still works"
shown "A5a the rules are on every registered repository"
close_row

row A5b # an agent reads only what it needs
shown "A5b from inside an agent the hosted key and the GitHub token cannot be read, the bot's lease can"
shown "A5b no engine holds the store's root token"
close_row

row A5c # the engine writes only in its clone
shown "A5c tests"
close_row

row A5d # make start takes no address from the user's shell
shown "A5d tests"
close_row

row A6
for check in "ci-local" "postgres suite" "every step of verify-integration that can run here" \
  "walkthrough" "start from empty pulls the recorded digests"; do
  shown "A6 $check"
done
# what lane M waits for: the commit, and the last line of every check
READY="docs/loop/phc-fit/READY"
there "$READY"
ran="$(grep -oE -m1 '\b[0-9a-f]{40}\b' "$READY" 2>/dev/null || true)"
in_history "$ran" && git diff --quiet "$ran" HEAD -- "${CODE[@]}" || todo "$READY names no commit with this code"
for last in LANE-A LANE-B LANE-C LANE-D LANE-G PRODUCT-CHECK FINISH-CHECK; do
  says "$READY" "^$last: [A-Z]+" || todo "$READY has no last line of $last"
done
close_row

row A7
there docs/loop/PR_BODY.md
for word in "v$VERSION" "RELEASE_NOTES-$VERSION\.md" 'Create a merge commit' 'Change visibility'; do
  says "$OWNER" "$word" || todo "OWNER_STOP.md does not say: $word"
done
says "$LOOP/STATE.md" '^\*\*The PHC-fit round is closed\*\*' || todo "STATE.md: the round is not closed"
[ -z "$(git status --porcelain)" ] || todo "the working tree has uncommitted changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse -q --verify "origin/$(git branch --show-current)")" ] \
  || todo "the last commit is not pushed"
close_row

if [ "$n_open" -gt 0 ]; then echo "LANE-A: OPEN $n_open"; exit 1; fi
if [ "$n_owner" -gt 0 ]; then echo "LANE-A: OWNER $n_owner"; exit 3; fi
echo "LANE-A: READY"
