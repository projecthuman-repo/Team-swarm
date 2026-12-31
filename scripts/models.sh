#!/usr/bin/env bash
# Models for this computer (PHC-fit round, A1; docs/MODELS.md):
#   models.sh list      make models         the catalogue against this machine
#   models.sh add       make model-add TAG=<a tag, or a GGUF file> [NAME=]
#   models.sh use       make model-use NAME= [ROLE=architect|editor|review]
#   models.sh qualify   make model-qualify NAME= [TASKS=<the first n>]
#   models.sh tags      what the roles name, for make models
# Works with bash 3.2; no Python and no jq on this machine.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
command="${1:-list}"
# shellcheck disable=SC2034 # read by the library
case "$command" in list | tags) ME=models ;; *) ME="model-$command" ;; esac
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
# make hands over what was typed, by name: WSL has a NAME in every shell
if [ -n "${TYPED+set}" ]; then
  for name in TAG NAME ROLE TASKS; do
    case " $TYPED " in *" $name "*) ;; *) unset "$name" ;; esac
  done
fi
[ -f "$CATALOG" ] || die "$CATALOG is not here"

mode_now() { local v; v="$(chosen MODEL_SERVER)"; echo "${v:-container}"; }
measured_machine() { # as doctor measures it, without the tests that need an image
  local mode
  mode="$(chosen MODEL_SERVER)"
  [ "$mode" = host ] || { [ -n "$RUNTIME" ] && "$RUNTIME" info > /dev/null 2>&1; } \
    || die "no container runtime answers: make doctor"
  if [ -z "$mode" ]; then # before the first start: what doctor would choose
    mode="$(./scripts/doctor.sh 2> /dev/null | sed -n 's/^model: \([a-z-]*\) .*/\1/p')"
  fi
  machine "${mode:-container}"
}
server_tags() { # tag<tab>digest of what the model server has; 1 = it does not answer
  local said
  said="$(curl -sf --noproxy '*' -m 20 "$(ollama_url)/api/tags")" || return 1
  tr '{,' '\n\n' <<< "$said" | awk -F '"' '$2 == "name" { name = $4 } $2 == "digest" { print name "\t" $4 }'
}
whole() { case "$1" in *:*) echo "$1" ;; *) echo "$1:latest" ;; esac; }
digest_here() { # $1 = tag; stdin: server_tags
  awk -F '\t' -v name="$(whole "$1")" '$1 == name { print $2 }'
}
roles_of() { # $1 = tag: the roles it has here now
  local role said=""
  for role in architect editor review; do
    [ "$(model_now "$role")" != "$1" ] || ! served_here "$role" || said="$said, $role"
  done
  echo "${said#, }"
}

list() {
  local row tag name need roles here tags verdict room
  measured_machine
  tags="$(server_tags)" || tags=""
  echo "this machine: $MACHINE"
  room="$ROOM MiB for a model"
  case "$KIND" in
    processor) room="$room, on the processor: slow, and slower with every step up" ;;
    elsewhere) room="what fits there is yours to know" ;;
  esac
  echo "              $room"
  echo
  printf '%-18s %8s %11s  %-9s %s\n' NAME DOWNLOAD NEEDS HERE TAG
  while IFS= read -r row; do
    name="$(field "$row" name)" tag="$(field "$row" tag)" need="$(need_mb "$row")"
    if [ "$KIND" = elsewhere ]; then verdict="?"; elif fits "$need"; then verdict=fits; else verdict="too large"; fi
    here="$(digest_here "$tag" <<< "$tags")" roles="$(roles_of "$tag")"
    printf '%-18s %5s GB %7s MiB  %-9s %s%s%s\n' "$name" "$(gb "$(field "$row" bytes)")" "$need" "$verdict" "$tag" \
      "${here:+, pulled}" "${roles:+, in use: $roles}"
  done <<< "$(catalog_rows)"
  for name in architect editor review; do
    tag="$(model_now "$name")"
    [ -n "$(model_row "$tag")" ] || ! served_here "$name" || echo "in use as $name, and not in the catalogue: $tag"
  done
  strongest
  echo
  echo "the strongest that make start would take here: $(field "$BEST" name)"
  [ -z "$NEXT" ] || echo "the next stronger one, $(field "$NEXT" name), needs $(need_mb "$NEXT") MiB; here are $ROOM"
  echo "make model-use NAME=<name> [ROLE=architect|editor|review] takes another; make model-add TAG=<tag> adds one"
}

too_large() { # $1 = its name, $2 = what it needs, $3 = with which window
  die "$1 does not fit: it needs $2 MiB with a window of $3 tokens, and this machine has $ROOM MiB for a model ($MACHINE)"
}
free_disk() { # $1 = bytes that will come: refused where the disk has not as much, and 5 GB
  local where free
  case "$(mode_now)" in host | remote) return 0 ;; esac # not on this disk, or not ours to count
  where="$("$RUNTIME" info --format '{{.DockerRootDir}}' 2> /dev/null)"
  [ -d "$where" ] || where=.
  free="$(df -Pk "$where" | awk 'NR == 2 { print int($4 / 1000000) }')"
  [ "$free" -ge $(($1 / 1000000000 + 5)) ] \
    || die "it takes $(gb "$1") GB on the disk and 5 to work in; $free GB are free: make disk-usage"
}
fetch_model() { # $1 = tag: into the model server
  say "pulling $1 ($LOGS/model-pull.log)"
  logged model-pull ./scripts/model_server.sh ollama pull "$1"
}
number_of() { sed -n "s/.*\"$1\" *: *\[\{0,1\}\([0-9.][0-9.]*\).*/\1/p" <<< "$2" | head -1; }

add() {
  local tag="${TAG:-}" name="${NAME:-}" bytes digest params="" license="" head window need per context file="" text was
  [ -n "$tag" ] || die "usage: make model-add TAG=<a tag of the model server, or a GGUF file> [NAME=]"
  [ -f "$tag" ] || [[ "$tag" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*(:[A-Za-z0-9._-]+)?$ ]] || die "TAG=$tag is no tag, and no file is there"
  if [ ! -f "$tag" ]; then tag="${tag#ollama/}" tag="${tag#library/}"; fi # as the server lists it
  measured_machine
  window="$(chosen OLLAMA_CONTEXT_LENGTH)" window="${window//[!0-9]/}" window="${window:-16384}"
  head="$(mktemp)" || exit 1
  # shellcheck disable=SC2064 # its name now
  trap "rm -f '$head'" EXIT
  if [ -f "$tag" ]; then
    file="$tag"
    bytes="$(wc -c < "$file" | tr -d ' ')"
    head -c 65536 "$file" > "$head"
    [ "$(head -c 4 "$head")" = GGUF ] || die "$file is no GGUF file"
    tag="$(basename "$file" | tr '[:upper:]' '[:lower:]' | sed 's/\.gguf$//; s/[^a-z0-9._-]/-/g')"
    tag="own/$tag:latest"
  else
    case "$tag" in *.gguf | /* | ./* | ../*) die "$tag: no such file" ;; esac
    tag="$(whole "$tag")"
    registry_of "$tag"
    text="$(outside "$REGISTRY_AT/manifests/$REGISTRY_TAG")" \
      || die "the model server's registry has no $tag, or does not answer: $REGISTRY_AT/manifests/$REGISTRY_TAG"
    read -r digest bytes <<< "$(layer model <<< "$text")"
    [ -n "${bytes:-}" ] || die "$tag has no weights that this model server can load"
    bytes="$(weights <<< "$text")"
    params="$(layer params <<< "$text")" params="${params%% *}"
    [ -z "$params" ] || params="$(outside "$REGISTRY_AT/blobs/$params")"
    license="$(layer license <<< "$text")" license="${license%% *}"
    [ -z "$license" ] || license="$(outside "$REGISTRY_AT/blobs/$license" | LC_ALL=C tr -cd ' -~\n' | grep . | head -1 | sed 's/^ *//; s/["\\]//g' | cut -c1-60)"
    outside -r 0-65535 -o "$head" "$REGISTRY_AT/blobs/$digest" || die "the first bytes of $tag could not be read"
    digest=""
  fi
  name="${name:-$(sed 's/^.*\///; s/:latest$//; s/[:_]/-/g' <<< "$tag" | tr '[:upper:]' '[:lower:]')}"
  [[ "$name" =~ ^[a-z0-9][a-z0-9.-]{0,59}$ ]] || die "NAME=$name: lower case, digits, '.' and '-' only, 60 at most"
  was="$(model_row "$name")"
  [ -z "$was" ] || [ "$(field "$was" tag)" = "$tag" ] || die "$name is $(field "$was" tag) already: give this one another NAME="
  was="$(model_row "$tag")"
  if [ -n "$was" ]; then
    name="$(field "$was" name)"
    # a file of one's own that the model server has lost is given to it again
    [ -n "$file" ] && [ -z "$(server_tags | digest_here "$tag")" ] \
      || die "$tag is in the catalogue already, as $name: make model-use NAME=$name"
    import "$file" "$bytes" "$tag"
    echo "$name is with the model server again"
    return
  fi
  read -r need per context <<< "$(gguf_header < "$head" | sums "$bytes" "$window")"
  if [ -z "${need:-}" ]; then # a file whose header says too little: the weights and a third more
    need=$((bytes / 1048576 * 4 / 3 + 1024)) per=64 context=""
    say "its header does not say how much its window takes; estimated from its size"
  fi
  if [ -n "$context" ] && [ "$context" -lt "$window" ]; then
    say "warning: it holds $context tokens, and the window here is $window"
  fi
  fits "$need" || too_large "$tag" "$need" "$window"
  if [ -n "$file" ]; then import "$file" "$bytes" "$tag"
  else
    [ -n "$(server_tags | digest_here "$tag")" ] || free_disk "$bytes"
    fetch_model "$tag"
  fi
  digest="$(server_tags | digest_here "$tag")"
  [ -n "$digest" ] || die "the model server does not list $tag after it was pulled"
  mkdir -p "$LOCAL"
  [ -s "$OWN_MODELS" ] || echo "# This machine's own models (make model-add). The keys are explained in $CATALOG" > "$OWN_MODELS"
  {
    printf '\n[[model]]\nname = "%s"\ntag = "%s"\ndigest = "%s"\n' "$name" "$tag" "$digest"
    [ -z "$license" ] || printf 'license = "%s"\n' "$license"
    printf 'bytes = %s\ngpu_mb = %s\nram_mb = %s\nwindow = %s\nper_1k_mb = %s\n' "$bytes" "$need" "$need" "$window" "$per"
    [ -z "$context" ] || printf 'context = %s\n' "$context"
    printf 'strength = 0\nauto = "none"\nroles = "architect editor review"\n'
    for one in temperature top_p top_k; do # as its maker packed it
      per="$(number_of "$one" "$params")"
      [ -z "$per" ] || printf '%s = %s\n' "$one" "$per"
    done
  } >> "$OWN_MODELS"
  echo "added $name ($tag, $(gb "$bytes") GB): it needs $need MiB with a window of $window tokens$([ "$KIND" = elsewhere ] || echo ", and $ROOM are here")"
  echo "its entry, to correct or complete: $OWN_MODELS"
  echo "next: make model-use NAME=$name [ROLE=review]; make model-qualify NAME=$name measures it"
}
import() { # $1 = a GGUF file, $2 = its bytes, $3 = the name it gets
  local sum url said
  url="$(ollama_url)"
  free_disk "$2"
  sum="$( (sha256sum "$1" 2> /dev/null || shasum -a 256 "$1") | cut -d' ' -f1)"
  [ -n "$sum" ] || die "neither sha256sum nor shasum is here"
  say "giving $1 to the model server"
  curl -sSf --noproxy '*' -T "$1" -X POST "$url/api/blobs/sha256:$sum" || die "the model server at $url did not take the file"
  said="$(curl -sS --noproxy '*' -m 600 "$url/api/create" \
    -d "{\"model\":\"$3\",\"stream\":false,\"files\":{\"model.gguf\":\"sha256:$sum\"}}")"
  grep -q '"status" *: *"success"' <<< "$said" || die "the model server cannot use the file: $said"
}

use() {
  local name="${NAME:-}" role="${ROLE:-}" row tag need window here digest was
  [ -n "$name" ] || die "usage: make model-use NAME=<name in make models> [ROLE=architect|editor|review]"
  case "$role" in "" | architect | editor | review) ;; *) die "ROLE=$role: architect, editor or review" ;; esac
  row="$(model_row "$name")"
  [ -n "$row" ] || die "no model $name here: make models lists them, make model-add TAG=<tag> adds one"
  name="$(field "$row" name)" tag="$(field "$row" tag)"
  case " $(field "$row" roles) " in
    *" ${role:-architect} "*) ;;
    *) die "$name is for: $(field "$row" roles). ROLE=${role:-architect} is not among them; its entry says so ($CATALOG, $OWN_MODELS)" ;;
  esac
  measured_machine
  need="$(need_mb "$row")" window="$(chosen OLLAMA_CONTEXT_LENGTH)"
  fits "$need" || too_large "$name" "$need" "${window:-$(field "$row" window)}"
  for was in AIDER_MODEL AIDER_EDITOR_MODEL VERIFIER_MODEL; do # the shell would win over deploy/.env
    case "$role $was" in " VERIFIER_MODEL" | "architect AIDER_E"* | "architect V"* | "editor AIDER_MODEL" | "editor V"* | "review A"*) continue ;; esac
    [ -z "${!was:-}" ] || [ "$(env_value "$was")" = "${!was}" ] || die "$was is set in this shell and would win over the choice: unset $was"
  done
  here="$(server_tags)" || die "no model server answers at $(ollama_url): make start"
  if [ -z "$(digest_here "$tag" <<< "$here")" ]; then
    # no registry has it, and one could have another of that name
    case "$tag" in own/*) die "$tag came from a file, and the model server does not have it any more: make model-add TAG=<the file>" ;; esac
    free_disk "$(field "$row" bytes)"
    fetch_model "$tag"
    here="$(server_tags)"
  fi
  digest="$(digest_here "$tag" <<< "$here")"
  [ -n "$digest" ] || die "the model server does not list $tag after it was pulled"
  [ "$digest" = "$(field "$row" digest)" ] \
    || say "warning: $tag is $digest, and the catalogue has $(field "$row" digest): other weights than those it speaks of"
  # before anything is written: a model that does not answer is no choice
  [ "$role" = review ] || [ "$role" = editor ] || measure_model "$(mode_now)" "$tag"
  unset AIDER_MODEL AIDER_EDITOR_MODEL VERIFIER_MODEL VERIFIER_API_BASE
  case "$role" in
    # its server is named with it: the writer's may be another one (vLLM, the api tier's gateway)
    review) put_setting VERIFIER_MODEL "$tag" && put_setting VERIFIER_API_BASE "$OLLAMA_V1" ;;
    editor) put_setting AIDER_EDITOR_MODEL "ollama/$tag" ;;
    architect)
      was="$(model_now editor)"
      # an editor that only followed keeps its model: the role that is named is the one that changes
      [ -n "$(chosen AIDER_EDITOR_MODEL)" ] || put_setting AIDER_EDITOR_MODEL "ollama/$was"
      put_setting AIDER_MODEL "ollama/$tag" ;;
    *)
      put_setting AIDER_MODEL "ollama/$tag"
      ! in_env_file AIDER_EDITOR_MODEL || put_setting AIDER_EDITOR_MODEL "" ;; # it follows
  esac
  case "$KIND" in processor | elsewhere) window="${window:-0}" ;; esac
  [ -n "$window" ] || put_setting OLLAMA_CONTEXT_LENGTH "$(field "$row" window)"
  profiles
  rm -f "$CHOSEN_FOR" # chosen by a person: it stays, wherever the model runs
  echo "$name ($tag) is this machine's choice${role:+ for $role}: deploy/.env"
  if [ "$role" = review ] && [ "$(chosen RUBRIC_ENABLED)" != 1 ] && [ "$(chosen CODEX_REVIEW)" != 1 ]; then
    echo "note: no review is switched on, so nobody asks it: RUBRIC_ENABLED=1 in deploy/.env has every task reviewed, CODEX_REVIEW=1 the swarm-hard ones; then make start"
  fi
  if running agent-backend; then
    # an agent that stops gives its task back
    repos_compose
    logged swarm compose "--profile swarm up -d --no-deps agent-backend agent-frontend agent-review agent-triage$(more_workers)"
    say "the agents work with it from now on"
  else echo "next: make start"; fi
}

tags() { # what the roles name and a registry has, one a line: for make models
  local role tag
  for role in architect editor review; do
    tag="$(model_now "$role")"
    ! served_here "$role" || case "$tag" in own/*) ;; *) echo "$tag" ;; esac
  done | sort -u
}

qualify() {
  local name="${NAME:-}" row tag now out="$LOCAL/qualify" one label role
  [ -n "$name" ] || die "usage: make model-qualify NAME=<name in make models> [TASKS=<the first n of the ten>]"
  case "${TASKS:=10}" in *[!0-9]* | 0) die "TASKS=$TASKS: a number from 1 to 10" ;; esac
  row="$(model_row "$name")"
  [ -n "$row" ] || die "no model $name here: make models"
  need_started
  tag="$(field "$row" tag)" now="$(model_now architect)"
  served_here architect || die "$(chosen AIDER_MODEL) is another server's: there is nothing on this one to set $name beside. make compare measures two configurations"
  [ -n "$(server_tags | digest_here "$tag")" ] || die "$tag is not pulled: make model-use NAME=$name pulls it, or make model-add"
  measured_machine
  fits "$(need_mb "$row")" || too_large "$name" "$(need_mb "$row")" "$(field "$row" window)"
  mkdir -p "$out"
  for one in "$now" "$tag"; do
    label="$(sed 's/[^A-Za-z0-9.-]/-/g' <<< "$one").$TASKS"
    if [ "$one" = "$now" ] && [ -s "$out/$label.json" ]; then
      say "$one was run on this machine before: $out/$label.json"
      continue
    fi
    say "$TASKS task(s) of the smoke pack on $one, one after the other (on a processor 10 to 25 minutes each; $LOGS/qualify.log)"
    role="$(profile_of "$(model_row "$one")")"
    # as an agent has it: its image, its network, its limits. The report comes on standard output
    IN_ENV=(--read-only --tmpfs /tmp:size=4g --tmpfs /home/swarm:size=1g --init
      -v "$(pwd -P)/eval/golden:/app/eval/golden:ro"
      -e VALKEY_URL=valkey://valkey:6379 -e OLLAMA_API_BASE=http://ollama:11434 -e HEADROOM_ENABLED=0
      -e "AIDER_MODEL=ollama/$one" -e AIDER_EDITOR_MODEL= -e "MODEL_PROFILES=$role"
      -e "OLLAMA_CONTEXT_LENGTH=$(chosen OLLAMA_CONTEXT_LENGTH)" -e "TASK_TIMEOUT_S=$(chosen TASK_TIMEOUT_S | grep . || echo 1800)"
      -e "AIDER_TIMEOUT=$(chosen AIDER_TIMEOUT | grep . || echo 600)" -e "MAX_TASK_WALL_S=$(chosen MAX_TASK_WALL_S | grep . || echo 14400)"
      -e MODEL_TURNS=1)
    FORGEJO_REPO=sandbox-repo in_image "$AGENT_TAG" python scripts/model_qualify.py run "$label" "$TASKS" \
      < /dev/null > "$out/$label.new" 2> "$LOGS/qualify.log" && [ -s "$out/$label.new" ] \
      || die "the run did not end: $LOGS/qualify.log"
    mv "$out/$label.new" "$out/$label.json"
  done
  echo
  one="$(sed 's/[^A-Za-z0-9.-]/-/g' <<< "$now").$TASKS"
  "$RUNTIME" run --rm -i --network none -v "$(cd "$out" && pwd -P):/reports:ro" "$AGENT_TAG" \
    python scripts/model_qualify.py report "/reports/$one.json" "/reports/$label.json" < /dev/null
  echo
  echo "one run each on this machine, $TASKS task(s): it says what to expect here, and decides nothing about"
  echo "the product's default (conventions/evaluation.md). To take it: make model-use NAME=$name"
}

case "$command" in
  list | add | use | qualify | tags) "$command" ;;
  *) die "no such command: $command" ;;
esac
