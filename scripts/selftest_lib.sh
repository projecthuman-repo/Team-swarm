#!/usr/bin/env bash
# The second swarm of `make selftest` (lane C, C5): what it is called, how a copy of this
# tree is made to mean it and nothing else, and how it is taken away. Sourced after
# scripts/product_lib.sh; bash 3.2 and BSD tools.
#
# Nothing in the product's own scripts knows of it. The copy's scripts have other names and
# ports written into them, so that what they do they do to the second swarm; the ones that
# the guide's commands never run and that mean this machine as a whole are not in the copy.
# A way to name the first swarm that `renamed` does not know stops the self-test before
# anything starts (`left_over`, which knows the ways that are written there and no others).
SECOND=swarm-selftest # the compose project; its containers, volumes and networks begin so
SECOND_TAG=selftest   # the tag of its images, where the first swarm's is `dev`
SELFTEST="$LOCAL/selftest"
# ports: 20000 more. 3000 is 23000, 5432 is 25432, 11434 is 31434

renamed_files() { # what runs on this machine or names a container, in the tree $1
  (cd "$1" && find Makefile mk scripts agent ingest deploy -type f \( -name Makefile -o -name '*.mk' \
    -o -name '*.sh' -o -name '*.py' -o -name '*.yaml' -o -name 'Containerfile*' \) \
    ! -path '*/k8s/*' ! -path '*/gen/*' 2> /dev/null | sort) || true
}
# clean up, prove or measure on this machine, whatever swarm it has
NOT_WALKED="clean.sh cloud_*.sh finish_*.* k8s_*.* lane_?_check.sh lane_?_proofs.sh lane_d_shapes.sh lite_smoke*.sh observability_smoke.sh product_check.sh product_proofs.sh selftest*.sh strix_*.sh walkthrough*.*"
renamed() { # $1 = the unpacked tree: every name and port of the first swarm in it
  local file new port="s/(for port in( [0-9]+)*) ([0-9]{4})([ ;]|\$)/\1 2\3\4/" # one of a list each time
  for file in $NOT_WALKED; do rm -f "$1/scripts"/$file; done
  new="$(mktemp)"
  while IFS= read -r file; do
    sed -E \
      -e "s/(com\.docker\.compose\.project=)deploy/\1$SECOND/g" \
      -e "s/(^|\\$\{[A-Za-z0-9_]+:?-|[^A-Za-z0-9_.\/-])deploy_/\1${SECOND}_/g" \
      -e "s/(\\$\{[A-Za-z0-9_]+:?-[\"']?)deploy([\"']?\})/\1$SECOND\2/g" \
      -e "s/logs deploy-/logs $SECOND-/g" \
      -e "s/compose -f deploy\//compose -p $SECOND -f deploy\//g" \
      -e "s/ps -qf \"?name=([a-z]+|\\\$1)\"?/ps -q --filter label=com.docker.compose.project=$SECOND --filter \"label=com.docker.compose.service=\1\"/g" \
      -e "s/swarm-host([^a-z]|\$)/$SECOND-host\1/g" \
      -e "s/(swarm-[^[:space:]\"'\`]*):dev([^@a-z]|\$)/\1:$SECOND_TAG\2/g" \
      -e "s/([%}]):dev([^@a-z]|\$)/\1:$SECOND_TAG\2/g" \
      -e "s#command -v podman \|\| command -v docker#echo '$RUNTIME'#g" \
      -e "s/(localhost):([0-9]{4})([^0-9]|\$)/\1:2\2\3/g" \
      -e "s/(localhost):1([0-9]{4})([^0-9]|\$)/\1:3\2\3/g" \
      -e "s/(SWARM_BIND_ADDR:-127\.0\.0\.1\}):([0-9]{4}):/\1:2\2:/g" \
      -e "s/(SWARM_BIND_ADDR:-127\.0\.0\.1\}):1([0-9]{4}):/\1:3\2:/g" \
      -e "s/((FORGEJO_SSH_PORT|ssh_port:)-)([0-9]{4})([^0-9])/\12\3\4/g" \
      -e "s/seq (2[0-9]{3}) (2[0-9]{3})\)/seq 2\1 2\2)/g" \
      -e "s/reach ([0-9]{4})([ ;]|\$)/reach 2\1\2/g" \
      -e "$port" -e "$port" -e "$port" -e "$port" -e "$port" -e "$port" -e "$port" -e "$port" \
      -e "s/^([0-9]{4}) ([a-z]+ [A-Z])/2\1 \2/" \
      -e "s/^1([0-9]{4}) ([a-z]+ [A-Z])/3\1 \2/" \
      "$1/$file" > "$new" || return 1
    cmp -s "$new" "$1/$file" || cat "$new" > "$1/$file" # it keeps its mode
  done <<< "$(renamed_files "$1")"
  rm -f "$new"
}
left_over() { # $1 = the tree after `renamed`: lines that would still mean the first swarm,
  # comments apart, or nothing
  local file here
  while IFS= read -r file; do
    # what runs on this machine; in a container 127.0.0.1 is that container
    case "$file" in Makefile | mk/* | scripts/*) here='://127\.0\.0\.1:(1?[0-9]{4})([^0-9]|$)' ;; *) here='^$ none' ;; esac
    # shellcheck disable=SC2016 # a pattern
    { sed -E "s/compose (-p $SECOND|version)/its-compose/g" "$1/$file" \
      | grep -nE -e '(project|name|-p)[= ]"?deploy([^/a-z]|$)' \
      -e '(^|\$\{[A-Za-z0-9_]+:?-|[^A-Za-z0-9_./-])deploy[_-][a-z$"]' \
      -e '\$\{[A-Za-z0-9_]+:?-["'\'']?deploy["'\'']?\}' -e '[A-Za-z0-9_]=["'\'']?deploy(["'\''; )]|$)' \
      -e 'swarm-host([^a-z]|$)' -e 'swarm-[^[:space:]]*:dev([^@a-z]|$)' -e '[%}]:dev([^@a-z]|$)' \
      -e 'command -v (podman|docker)' \
      -e "(-[a-z]*f|--filter)[= ]*[\"']?name=" \
      -e '(docker|podman|RUNTIME[})]?)"? compose( |$)' \
      -e '(docker|podman|RUNTIME[})]?)"? (system|volume|image|container|network|builder) prune' \
      -e 'localhost:([0-9]{4}|1[0-9]{4})([^0-9]|$)' -e '(127\.0\.0\.1\}|0\.0\.0\.0):[0-9]{4}:' -e "$here" \
      -e '(^|[^a-z])reach 1?[0-9]{4}([ ;]|$)' -e 'for [A-Za-z_]+ in.* 1?[0-9]{4}([ ;]|$)' -e '^1?[0-9]{4} [a-z]+ [A-Z]' \
      | grep -vE '^[0-9]+:[[:space:]]*#' | sed "s|^|$file:|"; } || true
  done <<< "$(renamed_files "$1")"
}

# --- where the model is --------------------------------------------------------------
model_of_the_first() { # GIVE = the settings that lead the second swarm to the model that is
  # here, MODEL_YAML = what its service `ollama` needs for it, MODEL_MODE = where it runs. A
  # second model does not fit most machines, and to load it twice proves nothing
  local id name
  GIVE=() MODEL_YAML=""
  id="$(service ollama)" MODEL_MODE="$(chosen MODEL_SERVER)"
  # nothing was started here yet: the machine's own Ollama, which `make start` would take. The
  # copy looks for it on another port
  [ -n "$id$MODEL_MODE" ] || MODEL_MODE="$(./scripts/doctor.sh 2> /dev/null | sed -n 's/^model: \([a-z-]*\) .*/\1/p')"
  if [ "$MODEL_MODE" = host ]; then
    GIVE=(MODEL_SERVER=host "MODEL_SERVER_HOST=$(chosen MODEL_SERVER_HOST)" "MODEL_SERVER_PORT=$(chosen MODEL_SERVER_PORT)" "OLLAMA_API_BASE=$(ollama_url)")
  elif [ -n "$id" ]; then # its service only forwards, to the container that has the model
    name="$("$RUNTIME" inspect --format '{{.Name}}' "$id")"
    GIVE=(MODEL_SERVER=host MODEL_SERVER_HOST=model-way MODEL_SERVER_PORT=11434 "OLLAMA_API_BASE=$(ollama_url)")
    # a service has its own name on every network that it is on: `ollama` there would be this
    # one too, for whoever asks the first swarm's. So one of another name stands between
    MODEL_YAML="  model-way:
    container_name: $SECOND-model-way
    image: $(sed -n 's/^    image: *//p' deploy/compose.ollama-host.yaml)
    entrypoint: [python, -I, /model_forward.py]
    environment: { MODEL_SERVER_HOST: ${name#/}, MODEL_SERVER_PORT: 11434 }
    volumes: [./model_forward.py:/model_forward.py:ro]
    networks: [first, egress]
    init: true
    read_only: true
    user: '65534:65534'
    cap_drop: [ALL]
    security_opt: [no-new-privileges=true]
networks:
  first: { external: true, name: deploy_egress }"
  else # one of its own, with the models that are on this machine, or will be
    [ -z "$(chosen MODEL_SERVER)" ] || GIVE=("MODEL_SERVER=$MODEL_MODE" "OLLAMA_CONTEXT_LENGTH=$(chosen OLLAMA_CONTEXT_LENGTH)")
    MODEL_YAML="volumes:
  ollama: { external: true, name: deploy_ollama }"
  fi
  # the first one's models, and no choice of its own (docs/MODELS.md)
  GIVE+=(MODEL_AUTO=0)
  for name in AIDER_MODEL AIDER_EDITOR_MODEL VERIFIER_MODEL VERIFIER_API_BASE MODEL_PROFILES; do
    [ -z "$(chosen "$name")" ] || GIVE+=("$name=$(chosen "$name")")
  done
}
needs_gb() { # the memory that has to be free: 3 for the second swarm, and 8 for the model
  # where nobody has loaded it yet; not on a GPU, nor beside a Mac's virtual machine
  case "$MODEL_MODE $(uname -s)" in container-nvidia* | remote* | "host Darwin") echo 3; return ;; esac
  if curl -sf --noproxy '*' -m 5 "$(ollama_url)/api/ps" 2> /dev/null | grep -q '"name"'; then echo 3; else echo 11; fi
}
second_compose() { # $1 = the tree, $2 = MODEL_YAML. Some commands of the first swarm look
  # for a service by a part of its container's name (scripts/bootstrap.sh): these have none
  local one n=0
  {
    echo "services:"
    while IFS= read -r one; do
      n=$((n + 1))
      echo "  $one:"
      echo "    container_name: $SECOND-$n"
      case "$one $2" in "ollama   model-way"*) echo "    depends_on: [model-way]" ;; esac
    done <<< "$(sed -n '/^services:/,/^[a-z]/s/^  \([a-z][a-z0-9-]*\):.*/\1/p' "$1/deploy/compose.yaml")"
    printf '%s\n' "$2"
  } > "$1/deploy/compose.selftest.yaml"
  echo 'COMPOSE += -f deploy/compose.selftest.yaml' > "$1/mk/selftest.mk"
  case "$2" in volumes*) # doctor counts what the models take where they are not here
    one="$(cat "$1/scripts/doctor.sh")" && printf '%s\n' "${one//${SECOND}_ollama/deploy_ollama}" > "$1/scripts/doctor.sh" ;;
  esac
}
foreign_env() { # the names in this shell that a new terminal would not have, but for those in
  # GIVE: they may mean something to the swarm's scripts. The rest says something of the user,
  # the runtime or the network
  local given
  given="$(printf '%s\n' "${GIVE[@]}" | sed 's/=.*//')"
  awk 'BEGIN { for (name in ENVIRON) print name }' | sort | grep -vxF -e "$given" | grep -vxE \
    'PATH|HOME|USER|LOGNAME|SHELL|TERM|LANG|LC_[A-Z_]+|TZ|TMPDIR|SSH_AUTH_SOCK|(DOCKER|BUILDX|BUILDKIT|CONTAINER|CONTAINERS|PODMAN|COLIMA|LIMA|XDG|WSL|DBUS)_[A-Z_]+|(HTTPS?|NO|ALL)_PROXY|(https?|no|all)_proxy|SSL_CERT_(FILE|DIR)|CURL_CA_BUNDLE|GIT_SSL_CAINFO|NIX_SSL_CERT_FILE'
}

# --- one at a time ------------------------------------------------------------------------
# on this machine, from whatever checkout: a volume, which the runtime makes once, and whose
# label says who has it
LOCK="$SECOND-lock" ME_HERE="$$ $(pwd -P)"
holder() { "$RUNTIME" volume inspect --format '{{index .Labels "swarm.selftest"}}' "$LOCK" 2> /dev/null; }
at_work() { kill -0 "$1" 2> /dev/null || ps -p "$1" > /dev/null 2>&1; } # ps: another user's too
lock() {
  "$RUNTIME" volume create --label "swarm.selftest=$ME_HERE" "$LOCK" > /dev/null 2>&1
  [ "$(holder)" = "$ME_HERE" ]
}
still_at_work() { # what a self-test began that was killed, and that goes on without it: its
  # `make start` builds images by commands of the runtime's. One line, or nothing
  local all
  all="$(ps -A -o args= 2> /dev/null)"
  grep -E "(docker|podman).*( -p $SECOND |:$SECOND_TAG( |\$))" <<< "$all" | head -1 | cut -c1-120
}
unlock() { [ "$(holder)" != "$ME_HERE" ] || "$RUNTIME" volume rm "$LOCK" > /dev/null; }

# --- before and after ---------------------------------------------------------------------
THE_SECOND="label=com.docker.compose.project=$SECOND"
second_ids() { "$RUNTIME" ps "$1" --filter "$THE_SECOND"; }
own() { # $1 = volume | network | image: what of these is the second swarm's, by the label that
  # compose gives, or by the names under which the product's own scripts make some: nothing
  # else that is called alike
  local all list known name
  case "$1" in
    volume) "$RUNTIME" volume ls -q --filter "$THE_SECOND" || return 1 ;;
    network)
      list="$("$RUNTIME" network ls --filter "$THE_SECOND" --format '{{.Name}}')" \
        && all="$("$RUNTIME" network ls --format '{{.Name}}')" || return 1
      { [ -z "$list" ] || echo "$list"; grep -x "$SECOND-host" <<< "$all"; } | sort -u ;;
    image)
      list="$("$RUNTIME" images --filter "$THE_SECOND" --format '{{.Repository}}:{{.Tag}}')" \
        && all="$("$RUNTIME" images --format '{{.Repository}}:{{.Tag}}')" || return 1
      known="$({ grep -rhoE 'swarm-[a-z0-9-]+:dev' Makefile mk scripts deploy --include '*.sh' --include '*.mk' \
        --include Makefile --include '*.yaml' --exclude-dir .local; echo swarm-target-numbers:dev; } | sort -u)"
      {
        grep -v '<none>' <<< "$list" | grep .
        while IFS= read -r name; do # podman has localhost/ or docker.io/library/ before it
          grep -E "^(localhost/|docker\.io/library/)?${name%:dev}:$SECOND_TAG\$" <<< "$all"
        done <<< "$known"
      } | sort -u ;;
  esac
  return 0
}
others() { # everything on this machine that is not the second swarm's, one a line, by name:
  # a `make start` meanwhile makes images and containers anew. And what runs of the swarm here
  local ids kind all mine
  ids="$("$RUNTIME" ps -aq)" || return 1
  # one that is made for a single command (--rm) goes by itself, also while this asks
  # shellcheck disable=SC2086 # one id a word
  [ -z "$ids" ] || "$RUNTIME" inspect --format \
    '{{.HostConfig.AutoRemove}} {{.State.Running}} {{.Name}} {{index .Config.Labels "com.docker.compose.project"}}' $ids 2> /dev/null \
    | awk -v own="$SECOND" '$1 != "true" && $4 != own { print "container " $3; if ($2 == "true" && $4 == "deploy") print "running " $3 }'
  for kind in volume network image; do
    case "$kind" in
      volume) all="$("$RUNTIME" volume ls -q)" ;;
      network) all="$("$RUNTIME" network ls --format '{{.Name}}')" ;;
      image) all="$("$RUNTIME" images --format '{{.Repository}}:{{.Tag}}')" ;;
    esac || return 1
    mine="$(own "$kind")" || return 1
    # nor the lock: somebody who tidies up may have taken it, and nothing is lost with it
    grep -vxF -e "${mine:- }" -e "$LOCK" <<< "$all" | grep -v '<none>' | grep . | sort -u | sed "s/^/$kind /"
  done
  return 0
}
free_gb() { # the memory that containers could still have, or nothing: on a Mac it is that of
  # a virtual machine, which only a container sees
  local seen
  if [ -r /proc/meminfo ]; then seen="$(cat /proc/meminfo)"
  else seen="$("$RUNTIME" run --rm --network none "$AGENT_TAG" cat /proc/meminfo 2> /dev/null)"; fi
  awk '$1 == "MemAvailable:" { print int($2 / 1000000) }' <<< "$seen"
}
take_away() { # the second swarm: its containers, volumes, networks and images
  local these kind
  these="$(second_ids -aq)" || return 1
  # shellcheck disable=SC2086 # one id a word
  [ -z "$these" ] || "$RUNTIME" rm -fv $these > /dev/null || return 1
  for kind in volume network image; do
    these="$(own "$kind")" || return 1
    # shellcheck disable=SC2086
    [ -z "$these" ] || "$RUNTIME" "$kind" rm $these > /dev/null || return 1
  done
}
