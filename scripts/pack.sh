#!/usr/bin/env bash
# The commands of prompt packs (lane B; docs/PACKS.md): `pack.sh <command>` for
#   check     make pack-check FILE=<pack> [REPO=<checkout>]
#   start     make pack FILE=<pack> [FROM=] [TO=] [ENGINE=] [MODEL=] [REPO=<name>]
#   continue  make pack-continue PACK=<name> [ANYWAY=1]
#   status    make pack-status [PACK=<name>]
#   runner    the pack runner up, if a pack needs it (make start)
#   runner-down  stopped, for make stop and while make add-repo switches
#   runner-gone  its container removed, for make down
# The packs go into the agent image as an archive on standard input; Python runs only
# there. Works with bash 3.2, the one a Mac has.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
command="${1:-}"
# shellcheck disable=SC2034 # read by the library
ME="pack${command:+-$command}"
MODEL_TYPED="${MODEL:-}" # the library has a MODEL of its own: the agents'
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
MODEL_OF_AGENTS="$MODEL"
TMP="$(mktemp -d)" || exit 1
trap 'rm -rf "$TMP"' EXIT

# FILE= : one pack, a directory of them, or several separated by spaces or line breaks
# -> FILES. A link counts as what it points to; a broken one is an error, not left out.
# A README or an index.md in a directory is about the packs and is none.
pack_files() {
  local name words
  FILES=()
  [ -n "${FILE:-}" ] || die "$1"
  if [ -e "$FILE" ]; then words=("$FILE"); else read -r -d '' -a words <<< "$FILE"; fi
  for name in "${words[@]}"; do
    if [ -d "$name" ]; then
      while IFS= read -r name; do
        case "${name##*/}" in
          [Rr][Ee][Aa][Dd][Mm][Ee]* | [Ii][Nn][Dd][Ee][Xx].*)
            echo "$ME: $name is left out: no pack by its name (FILE=<the file> reads it)" >&2 ;;
          *) FILES+=("$name") ;;
        esac
      done \
        < <(find -L "${name%/}/" -maxdepth 1 \( -type f -o -type l \) \( -iname '*.md' -o -iname '*.markdown' \) ! -name '.*' | LC_ALL=C sort)
    elif [ -f "$name" ] && [ -r "$name" ]; then FILES+=("$name")
    else die "FILE=$name: no such file"; fi
  done
  [ ${#FILES[@]} -gt 0 ] || die "FILE=$FILE: no pack in it (a Markdown file)"
}
# the packs as one archive after the other, in the order of their names in PACK_FILES
pack_archive() {
  local i=10000 name # as many digits for each: the archive holds them in their order
  mkdir -p "$TMP/packs"
  for name in "${FILES[@]}"; do
    i=$((i + 1))
    cat < "$name" > "$TMP/packs/$i" || die "$name cannot be read"
  done
  (cd "$TMP/packs" && COPYFILE_DISABLE=1 tar -cf - ./*)
}
# the last commit of a checkout under @repo/. What .gitattributes keeps out of an archive
# (docs, often) belongs in here: the archive is made beside the checkout, with attributes
# of its own and the checkout's objects
repo_archive() { # $1 = checkout
  local objects sha format=''
  sha="$(git -C "$1" rev-parse -q --verify 'HEAD^{commit}')" || die "REPO=$1 has no commit"
  objects="$(cd "$1" && cd "$(git rev-parse --git-path objects)" && pwd -P)" || die "REPO=$1: no git objects"
  # an older git knows neither the question nor the option
  [ "$(git -C "$1" rev-parse --show-object-format 2> /dev/null)" != sha256 ] || format=--object-format=sha256
  git init -q --bare ${format:+"$format"} "$TMP/git" || exit 1
  mkdir -p "$TMP/git/objects/info" "$TMP/git/info"
  echo "$objects" > "$TMP/git/objects/info/alternates"
  echo '* -export-ignore -export-subst -filter -working-tree-encoding' > "$TMP/git/info/attributes"
  git --git-dir="$TMP/git" archive --format=tar --prefix=@repo/ "$sha" ||
    die "REPO=$1 cannot be archived. A partial clone? This fetches its files: git -C '$1' fetch --refetch --no-filter"
}
have_image() {
  [ -n "$RUNTIME" ] || die "neither podman nor docker found: make doctor"
  "$RUNTIME" info > /dev/null 2>&1 || die "$RUNTIME does not answer: make doctor"
  "$RUNTIME" image inspect "$AGENT_TAG" > /dev/null 2>&1 || die "$AGENT_TAG is not built: make start"
}
is_checkout() { git -C "$1" rev-parse --git-dir > /dev/null 2>&1; }
# what a checkout is a checkout of: a worktree's directory has another name
repo_name() { # $1 = checkout
  local name
  name="$(git -C "$1" remote get-url origin 2> /dev/null)"
  name="${name%/}"
  name="${name%.git}"
  name="${name##*[/:]}"
  echo "${name:-$(basename "$(git -C "$1" rev-parse --show-toplevel 2> /dev/null || (cd "$1" && pwd -P))")}"
}
# The pack runner (deploy/compose.packs.yaml), with the settings of now; --no-deps: only it
packs_compose() {
  COMPOSE_IGNORE_ORPHANS=1 "$RUNTIME" compose -f deploy/compose.yaml -f deploy/compose.packs.yaml "$@"
}
runner_up() {
  local FORGEJO_OWNER FORGEJO_REPO
  FORGEJO_OWNER="$(active_owner)" FORGEJO_REPO="$(active_repo)"
  export FORGEJO_OWNER FORGEJO_REPO
  logged pack-runner packs_compose up -d --no-deps pack-runner
}
# its container is there, running or not, or a pack goes on: `make clean` takes a stopped one
runner_wanted() {
  local pg
  runner_there && return 0
  pg="$(service postgres)"
  [ -n "$pg" ] && [ "$("$RUNTIME" exec "$pg" psql -U postgres -d swarm -tAc \
    "SELECT 1 FROM packs WHERE status='running' OR issue IS NOT NULL LIMIT 1" 2> /dev/null)" = 1 ]
}
runner_there() {
  [ -n "$("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy \
    --filter label=com.docker.compose.service=pack-runner 2> /dev/null)" ]
}
# what is written down is kept: the runner takes it up whenever it starts
runner_or_say() {
  (runner_up) || die "the pack is taken in, and its runner did not start: make start tries again"
}
base_branch() { local v; v="$(chosen FORGEJO_BASE_BRANCH)"; echo "${v:-integration}"; }
agents_model() { local v; v="$(chosen AIDER_MODEL)"; echo "${v:-ollama/$MODEL_OF_AGENTS}"; }
names() { printf '%s\n' "${FILES[@]}"; }
case "$command" in
  check)
    pack_files 'usage: make pack-check FILE=<pack, several of one program, or their directory> [REPO=<checkout>]'
    have_image
    PACK_FILES="$(names)"
    export PACK_FILES
    if [ -n "${REPO:-}" ]; then
      is_checkout "$REPO" || die "REPO=$REPO is no checkout"
      PACK_REPO_NAME="$(repo_name "$REPO")"
      export PACK_REPO_NAME
      { pack_archive; repo_archive "$REPO"; } > "$TMP/in" || exit 1
      "$RUNTIME" run --rm -i --network none --cap-drop ALL --security-opt no-new-privileges=true \
        -e PACK_FILES -e PACK_REPO_NAME "$AGENT_TAG" python -m agent.packs check < "$TMP/in"
    else
      pack_archive > "$TMP/in" || exit 1
      IN_ENV=(-e PACK_FILES -e "FORGEJO_BASE_BRANCH=$(base_branch)")
      if running openbao && running forgejo; then
        in_image "$AGENT_TAG" python -m agent.packs check --active < "$TMP/in"
      else
        echo "$ME: the swarm is not running and there is no REPO=<checkout>: IDs are looked up nowhere" >&2
        "$RUNTIME" run --rm -i --network none --cap-drop ALL --security-opt no-new-privileges=true \
          -e PACK_FILES "$AGENT_TAG" python -m agent.packs check < "$TMP/in"
      fi
    fi
    ;;
  start)
    pack_files 'usage: make pack FILE=<pack, several of one program, or their directory> [FROM=<prompt>] [TO=<prompt>] [ENGINE=local|claude|codex] [MODEL=] [REPO=<owner/name>]'
    need_started
    PACK_FILES="$(names)"
    export PACK_FILES
    pack_archive > "$TMP/in" || exit 1
    IN_ENV=(-e PACK_FILES -e "AIDER_MODEL=$(agents_model)" -e "FORGEJO_BASE_BRANCH=$(base_branch)")
    in_image "$AGENT_TAG" python -m agent.packs start "--repo-name=${REPO:-}" "--from=${FROM:-}" \
      "--to=${TO:-}" "--engine=${ENGINE_GIVEN:-}" "--model=$MODEL_TYPED" < "$TMP/in" || exit 1
    runner_or_say
    echo
    IN_ENV=()
    in_image "$AGENT_TAG" python -m agent.packs status --wait 60 < /dev/null
    ;;
  continue)
    [ -n "${PACK_GIVEN:-}" ] || die 'usage: make pack-continue PACK=<name> (make pack-status names them) [ANYWAY=1]'
    need_started
    set -- --pack "$PACK_GIVEN"
    [ "${ANYWAY:-}" != 1 ] || set -- "$@" --anyway
    IN_ENV=(-e "AIDER_MODEL=$(agents_model)" -e "FORGEJO_BASE_BRANCH=$(base_branch)")
    in_image "$AGENT_TAG" python -m agent.packs continue "$@" < /dev/null || exit 1
    runner_or_say
    echo
    IN_ENV=()
    in_image "$AGENT_TAG" python -m agent.packs status --wait 60 < /dev/null
    ;;
  status)
    need_started
    if running pack-runner; then IN_ENV=(-e PACK_RUNNER=1); else IN_ENV=(-e PACK_RUNNER=0); fi
    set -- ${PACK_GIVEN:+"$PACK_GIVEN"}
    in_image "$AGENT_TAG" python -m agent.packs status ${1+"$@"} < /dev/null
    ;;
  runner) if runner_wanted; then runner_up; fi ;;
  runner-gone) if [ -n "$RUNTIME" ] && runner_there; then packs_compose rm -sf pack-runner > /dev/null 2>&1; fi ;;
  runner-down) if running pack-runner; then logged pack-runner packs_compose stop pack-runner; fi ;;
  *) die "no such command: ${command:-none}" ;;
esac
