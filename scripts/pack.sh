#!/usr/bin/env bash
# The commands of prompt packs (lane B; docs/PACKS.md): `pack.sh <command>` for
#   check     make pack-check FILE=<pack> [REPO=<checkout>] [STRICT=1]
#   start     make pack FILE=<pack> [FROM=] [TO=] [ENGINE=] [MODEL=] [REPO=<name>] [STRICT=1]
#   continue  make pack-continue PACK=<name> [ANYWAY=1]
#   status    make pack-status [PACK=<name>]
#   import    make pack-import FILE=<pdf or directory> [OUT=<file or directory>]
#   write     make pack-write SPEC=<plan or brief> [REPO=<checkout>] [OUT=] [ENGINE=]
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
# A README or an index.md in a directory is about the packs and is none. A PDF in it is one
# that waits for make pack-import, unless its Markdown is there already.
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
          *.[Pp][Dd][Ff])
            if [ -e "${name%.*}.md" ]; then echo "$ME: $name is left out: ${name%.*}.md is beside it" >&2
            else FILES+=("$name"); fi ;;
          *) FILES+=("$name") ;;
        esac
      done \
        < <(find -L "${name%/}/" -maxdepth 1 \( -type f -o -type l \) \( -iname '*.md' -o -iname '*.markdown' -o -iname '*.pdf' \) ! -name '.*' | LC_ALL=C sort)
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
repo_files() { # $1 = directory: what repo_archive has archived, as files; no link
  git --git-dir="$TMP/git" --work-tree="$1" read-tree "$(git -C "$REPO" rev-parse HEAD)" &&
    git --git-dir="$TMP/git" --work-tree="$1" -c core.symlinks=false checkout-index -a -q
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
  local FORGEJO_OWNER FORGEJO_REPO SWARM_REPOS
  FORGEJO_OWNER="$(active_owner)" FORGEJO_REPO="$(active_repo)"
  if several; then FORGEJO_REPO="$(first_repo)"; fi # lane C: it looks after all that are served
  export FORGEJO_OWNER FORGEJO_REPO SWARM_REPOS
  SWARM_REPOS="$(repos_map)"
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
# The hosted engine that writes a pack here: the one that is asked for, by any of its names
# (ingest/engine_route.py), else the first one HOSTED_ENGINES names. None: the writer runs in
# the image, which says so of one that is off
hosted_writer() {
  local name typed
  typed="$(tr '[:upper:]' '[:lower:]' <<< "${ENGINE_GIVEN:-}")"
  case "$typed" in
    'claude code' | claude-code) typed=claude ;;
    'openai codex' | 'codex cli' | codex-cli) typed=codex ;;
  esac
  for name in claude codex; do
    if [ "${typed:-$name}" = "$name" ] && engine_is_on "$name"; then
      echo "$name"
      return
    fi
  done
}
# An hour's work of the model ends with the command. A signal to make or to this script alone
# does not reach the container, and one that does is not heard by a Python that is the first
# process there: hence this, and --init
stop_writer() {
  local i=0 # one that is being made just now has no name yet
  while [ ! -s "$TMP/writer" ] && [ $i -lt 60 ] &&
    { [ $i -lt 3 ] || kill -0 "${WRITER:-none}" 2> /dev/null; }; do
    sleep 1
    i=$((i + 1))
  done
  [ ! -s "$TMP/writer" ] || "$RUNTIME" rm -f "$(cat "$TMP/writer")" > /dev/null 2>&1
  exit 143
}
# The writer of `make pack-write` -> $1; its status is that of `python -m agent.packs write`.
# In the image, with what the agents ask their model with; a hosted engine runs on this
# machine, and reads a copy of the repository's files that is made for it
writing() {
  local where=--active engine window=''
  if [ -n "${REPO:-}" ]; then
    where=''
    PACK_REPO_NAME="$(repo_name "$REPO")"
    export PACK_REPO_NAME
    { pack_archive; repo_archive "$REPO"; } > "$TMP/in" || exit 1
  else pack_archive > "$TMP/in" || exit 1; fi
  # shellcheck source=scripts/engine_env.sh
  . scripts/engine_env.sh
  engine="$(hosted_writer)"
  if [ -n "$engine" ]; then
    engine_env
    FORGEJO_OWNER="$(active_owner)" FORGEJO_REPO="$(active_repo)" FORGEJO_BASE_BRANCH="$(base_branch)"
    export FORGEJO_OWNER FORGEJO_REPO FORGEJO_BASE_BRANCH
    export DATABASE_URL=postgres://postgres:dev@localhost:5432/swarm
    if [ -z "$where" ]; then
      # without its links: one could lead out of the copy
      (umask 077 && mkdir "$TMP/checkout" && repo_files "$TMP/checkout") || die "REPO=$REPO cannot be copied"
    fi
    "$ENGINE_PYTHON" -m agent.packs write ${where:+"$where"} "--engine=$engine" \
      "--checkout=$TMP/checkout" < "$TMP/in" > "$1"
    return
  fi
  # an Ollama of this machine's own is not started with that setting
  [ "$(chosen MODEL_SERVER)" = host ] || window="$(chosen OLLAMA_CONTEXT_LENGTH)"
  trap stop_writer INT TERM HUP
  IN_ENV=(--init --cidfile "$TMP/writer" -e PACK_FILES -e PACK_REPO_NAME -e "AIDER_MODEL=$(agents_model)"
    -e OLLAMA_API_BASE=http://ollama:11434 -e "OLLAMA_CONTEXT_LENGTH=$window"
    -e GATEWAY_URL=http://litellm:4000/v1
    -e "HEADROOM_ENABLED=$(chosen HEADROOM_ENABLED)" -e "FORGEJO_BASE_BRANCH=$(base_branch)")
  in_image "$AGENT_TAG" python -m agent.packs write ${where:+"$where"} \
    "--engine=${ENGINE_GIVEN:-}" < "$TMP/in" > "$1" &
  WRITER=$!
  wait "$WRITER" # a signal is heard while it waits, not while a command runs
}

# lane C: the repository a pack is for, where several are served: REPO=, else the one used last.
# REPO= of the commands that only read is a checkout, and theirs is looked up by itself
case "$command" in
  start) # an owner on another host may differ
    if several && [ -n "${REPO:-}" ]; then REPO="${REPO##*/}"; fi
    use_repo ;;
  check | write | continue) checkout="${REPO:-}" REPO=""
    use_repo
    REPO="$checkout" ;;
esac
case "$command" in
  check)
    pack_files 'usage: make pack-check FILE=<pack, several of one program, or their directory> [REPO=<checkout>] [STRICT=1]'
    have_image
    PACK_FILES="$(names)"
    export PACK_FILES
    if [ -n "${REPO:-}" ]; then
      is_checkout "$REPO" || die "REPO=$REPO is no checkout"
      PACK_REPO_NAME="$(repo_name "$REPO")"
      export PACK_REPO_NAME
      { pack_archive; repo_archive "$REPO"; } > "$TMP/in" || exit 1
      "$RUNTIME" run --rm -i --network none --cap-drop ALL --security-opt no-new-privileges=true \
        -e PACK_FILES -e PACK_REPO_NAME -e "STRICT=${STRICT:-}" -e "SWARM_REPOS=$(repos_map)" \
        "$AGENT_TAG" python -m agent.packs check < "$TMP/in"
    else
      pack_archive > "$TMP/in" || exit 1
      IN_ENV=(-e PACK_FILES -e "STRICT=${STRICT:-}" -e "FORGEJO_BASE_BRANCH=$(base_branch)")
      if running openbao && running forgejo; then
        in_image "$AGENT_TAG" python -m agent.packs check --active < "$TMP/in"
      else
        echo "$ME: the swarm is not running and there is no REPO=<checkout>: IDs are looked up nowhere" >&2
        "$RUNTIME" run --rm -i --network none --cap-drop ALL --security-opt no-new-privileges=true \
          -e PACK_FILES -e "STRICT=${STRICT:-}" -e "SWARM_REPOS=$(repos_map)" \
          "$AGENT_TAG" python -m agent.packs check < "$TMP/in"
      fi
    fi
    ;;
  start)
    pack_files 'usage: make pack FILE=<pack, several of one program, or their directory> [FROM=<prompt>] [TO=<prompt>] [ENGINE=local|claude|codex] [MODEL=] [REPO=<owner/name>] [STRICT=1]'
    need_started
    PACK_FILES="$(names)"
    export PACK_FILES
    pack_archive > "$TMP/in" || exit 1
    IN_ENV=(-e PACK_FILES -e "STRICT=${STRICT:-}" -e "AIDER_MODEL=$(agents_model)"
      -e "FORGEJO_BASE_BRANCH=$(base_branch)")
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
  write)
    [ -n "${SPEC:-}" ] || die 'usage: make pack-write SPEC=<a plan or brief> [REPO=<checkout>] [OUT=<file or directory>] [ENGINE=local|claude|codex]'
    [ -f "$SPEC" ] && [ -r "$SPEC" ] || die "SPEC=$SPEC: no such file"
    # where the pack goes, and the packs that are there already: those of its program count.
    # An hour's draft is not to fail at its file: what can be known of that is known here
    OUT="${OUT:-$(dirname -- "$SPEC")}"
    if [ -d "$OUT" ]; then BESIDE="${OUT%/}"; else
      BESIDE="$(dirname -- "$OUT")"
      case "$OUT" in */) die "OUT=$OUT: no such directory" ;; esac
      [ -d "$BESIDE" ] || die "OUT=$OUT: no directory $BESIDE"
      [ ! -e "$OUT" ] && [ ! -L "$OUT" ] || die "OUT=$OUT is there already: nothing is written over"
    fi
    case "$BESIDE" in -*) BESIDE="./$BESIDE" ;; esac
    [ -w "$BESIDE/" ] || die "OUT=$OUT: $BESIDE cannot be written to"
    [ -z "${REPO:-}" ] || is_checkout "$REPO" || die "REPO=$REPO is no checkout"
    need_started
    FILES=("$SPEC")
    while IFS= read -r name; do
      [ "$name" -ef "$SPEC" ] || [ ! -r "$name" ] || FILES+=("$name")
    done < <(find -L "$BESIDE/" -maxdepth 1 -type f \( -name '*.md' -o -name '*.markdown' \) ! -name '.*' | LC_ALL=C sort)
    names > "$TMP/names"
    # Linux gives a program no longer variable than 128 KB
    [ "$(wc -c < "$TMP/names")" -lt 120000 ] ||
      die "$BESIDE holds ${#FILES[@]} Markdown files, too many: OUT=<a directory for the packs>"
    PACK_FILES="$(names)"
    export PACK_FILES
    writing "$TMP/pack.md"
    code=$?
    [ $code -le 1 ] && [ -s "$TMP/pack.md" ] || die "no pack was written"
    name=''
    if [ -d "$OUT" ]; then
      name="$(sed -n '/^pack: */{s///p;q;}' "$TMP/pack.md")"
      OUT="$BESIDE/$name.md"
    fi
    # noclobber makes the file only where there is none: one that came meanwhile stays, and in
    # a directory the next free name is taken. One that cannot be filled does not stay
    i=1
    until (set -C && : > "$OUT") 2> /dev/null; do
      if [ -z "$name" ] || { [ ! -e "$OUT" ] && [ ! -L "$OUT" ]; }; then
        trap - EXIT
        die "OUT=$OUT cannot be written, or came meanwhile. The draft is $TMP/pack.md"
      fi
      i=$((i + 1))
      OUT="$BESIDE/$name-draft-$i.md"
    done
    if ! cat "$TMP/pack.md" > "$OUT"; then
      trap - EXIT
      rm -f -- "$OUT"
      die "OUT=$OUT cannot be written whole, and is not there. The draft is $TMP/pack.md"
    fi
    [ $i = 1 ] || echo "$ME: $BESIDE/$name.md is there already." \
      "This one names itself $name too: keep one of them" >&2
    echo "$OUT"
    if [ $code = 0 ]; then echo "read it, then: make pack FILE=$OUT" >&2; fi
    exit $code
    ;;
  import)
    usage='usage: make pack-import FILE=<a PDF, or a directory of them> [OUT=<file or directory>]'
    [ -n "${FILE:-}" ] || die "$usage"
    FILES=()
    if [ -d "$FILE" ]; then
      while IFS= read -r name; do FILES+=("$name"); done \
        < <(find -L "${FILE%/}/" -maxdepth 1 -type f -iname '*.pdf' ! -name '.*' | LC_ALL=C sort)
      [ ${#FILES[@]} -gt 0 ] || die "FILE=$FILE: no PDF in it"
      [ -z "${OUT:-}" ] || [ -d "$OUT" ] || die "OUT=$OUT is no directory, and there are ${#FILES[@]} PDFs"
    elif [ -f "$FILE" ] && [ -r "$FILE" ]; then FILES=("$FILE")
    else die "FILE=$FILE: no such file"; fi
    have_image
    code=0
    for name in "${FILES[@]}"; do
      case "$name" in *.[Pp][Dd][Ff]) to="${name%.*}.md" ;; *) to="$name.md" ;; esac
      if [ -d "${OUT:-}" ]; then to="${OUT%/}/${to##*/}"; elif [ -n "${OUT:-}" ]; then to="$OUT"; fi
      case "$to" in -*) to="./$to" ;; esac
      if [ -e "$to" ] || [ -L "$to" ]; then
        echo "$ME: $to is there already, and nothing is written over: remove it, or OUT=<another name>" >&2
        code=2
        continue
      fi
      PACK_FILES="$name"
      export PACK_FILES
      "$RUNTIME" run --rm -i --network none --cap-drop ALL --security-opt no-new-privileges=true \
        -e PACK_FILES "$AGENT_TAG" python -m agent.packs import < "$name" > "$TMP/pack.md"
      one=$?
      if [ $one -gt 1 ] || [ ! -s "$TMP/pack.md" ]; then
        code=2
        continue
      fi
      # noclobber: one that came meanwhile stays
      if ! (set -C && cat "$TMP/pack.md" > "$to") 2> /dev/null; then
        echo "$ME: $to cannot be written, or came meanwhile" >&2
        code=2
        continue
      fi
      echo "$to"
      if [ $one = 0 ]; then echo "compare it with the PDF, then: make pack-check FILE=$to" >&2
      else
        echo "$ME: no prompt is found in $to: compare it with the PDF, and make pack-check FILE=$to says more" >&2
        [ $code -ne 0 ] || code=1
      fi
    done
    exit $code
    ;;
  runner) if runner_wanted; then runner_up; fi ;;
  runner-gone) if [ -n "$RUNTIME" ] && runner_there; then packs_compose rm -sf pack-runner > /dev/null 2>&1; fi ;;
  runner-down) if running pack-runner; then logged pack-runner packs_compose stop pack-runner; fi ;;
  *) die "no such command: ${command:-none}" ;;
esac
