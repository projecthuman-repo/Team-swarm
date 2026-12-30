#!/usr/bin/env bash
# Several repositories at once (lane C, C1). Sourced by scripts/product_lib.sh; works
# with bash 3.2. docs/REPOSITORIES.md is the user's side of it.
#
# The first repository is what it was with one: FORGEJO_REPO and AGENT_IMAGE in
# deploy/.env, the four agents, the services of the profile `gates`. Each further one
# has a file in deploy/.local/registry/ and containers of its own, repo-<key>-…, which
# repos_compose writes into deploy/.local/compose.repos.yaml (mk/lane-c.mk adds it to
# every compose command).
#   SWARM_REPOS_AT_ONCE=1 (default)  0 = one at a time: add-repo switches, as in 4.4
#   SWARM_REPO_WORKERS=1 (default)   workers for each further repository
REGISTRY="$LOCAL/registry"
BASES="$LOCAL/base"            # <name>: "green|red <commit>" of the last check of integration
USED="$LOCAL/used-repo"        # the repository a command named last
REPOS_YAML="$LOCAL/compose.repos.yaml"
SAMPLE=sandbox-repo            # what `make start` makes when there is no other

several() { [ "$(chosen SWARM_REPOS_AT_ONCE)" != 0 ]; }
lower() { tr '[:upper:]' '[:lower:]' <<< "$1"; }
registered() { # the names in the registry, whether they are served or not
  [ ! -d "$REGISTRY" ] || (cd "$REGISTRY" && ls -1)
}
OUT="$LOCAL/removed" # <name in lower case>: make remove-repo took it out
first_repo() { # deploy/.env's. The shell's wins, as in 4.4, unless it is one of the further
  # ones or one that was taken out: somebody who starts everything with it set
  local v s="${FORGEJO_REPO:-}"
  v="$(env_value FORGEJO_REPO)"
  if [ -n "$s" ] && { ! several \
    || { [ ! -e "$OUT/$(lower "$s")" ] && ! grep -qixF -- "$s" <<< "$(registered)"; }; }; then v="$s"; fi
  echo "${v:-$SAMPLE}"
}
more_repos() { # the further repositories, one a line
  ! several || grep -vxF -e "$(first_repo)" -e "" <<< "$(registered)" || true
}
all_repos() { first_repo; more_repos; }
spelled() { # $1 = a name, or owner/name: as the swarm has it, or nothing. Forgejo's names
  # do not differ by case, and neither does a Mac's file system
  local one name="${1#"$(active_owner)/"}"
  while IFS= read -r one; do
    if [ "$(lower "$one")" = "$(lower "$name")" ]; then echo "$one"; return 0; fi
  done <<< "$(all_repos)"
}
new_key() { # $1 = name: what its queues and containers are called; 40 characters at most,
  # because a container's name is a host name, and those end at 63
  local key
  key="$(target_tag "$1")" key="${key#swarm-target-}" key="${key%:dev}"
  # some commands find a service by a part of its container's name (docker ps -f name=)
  case "$key" in
    *forgejo* | *postgres* | *ollama* | *nats* | *valkey* | *openbao*) key="r$(cksum <<< "$1" | cut -d' ' -f1)" ;;
  esac
  [ "${#key}" -le 40 ] || key="$(cut -c1-29 <<< "$key" | sed 's/-$//')-$(cksum <<< "$1" | cut -d' ' -f1)"
  echo "$key"
}
key_of() { # $1 = name: empty for the first one
  [ "$1" != "$(first_repo)" ] || return 0
  ! several || cat "$REGISTRY/$1" 2> /dev/null || true
}
repo_key() { key_of "$(active_repo)"; }
prefix_of() { local key; key="$(key_of "$1")"; echo "${key:+repo-$key-}"; }
repo_image() { # $1 = name: the image its tasks and its checks run on
  local v
  if [ "$1" = "$(first_repo)" ]; then v="$(env_value AGENT_IMAGE)"; echo "${v:-$AGENT_TAG}"
  else target_tag "$1"; fi
}
repos_map() { # "owner/name=key …", for what writes tasks (agent/repos.py) and reads issues.
  # $1 = replay: with the one deploy/.env has where the shell names another in its place, so
  # that a task of it can be given back; new ones are for who works now
  local name map="" owner here
  owner="$(active_owner)" here="$(env_value FORGEJO_REPO)"
  while IFS= read -r name; do map="$map $owner/$name=$(key_of "$name")"; done <<< "$(all_repos)"
  [ "${1:-}" != replay ] || [ -z "$here" ] || [ -n "$(spelled "$here")" ] || map="$map $owner/$here="
  echo "${map# }"
}
workers_of() { # $1 = name: the services that work on its tasks
  local p
  p="$(prefix_of "$1")"
  if [ -n "$p" ]; then echo "${p}agent"; else echo "agent-backend agent-frontend agent-review agent-triage"; fi
}
worker_of() { # $1 = name, $2 = role
  local p
  p="$(prefix_of "$1")"
  if [ -n "$p" ]; then echo "${p}agent"; else echo "agent-$2"; fi
}

# --- which repository a command means -------------------------------------------------
# REPO= on the make command line, else the shell's FORGEJO_REPO, else the one used last,
# else the first
use_repo() {
  local name=""
  if [ -n "${REPO:-}" ]; then
    name="$(spelled "$REPO")"
    [ -n "$name" ] || die "REPO=$REPO is not served here: $(all_repos | tr '\n' ' ')— make repos"
    mkdir -p "$LOCAL"
    echo "$name" > "$USED"
  elif [ -n "${FORGEJO_REPO:-}" ]; then
    name="$(spelled "$FORGEJO_REPO")"
    [ -n "$name" ] && [ -n "$(key_of "$name")" ] || return 0 # as 4.4: with the shell's AGENT_IMAGE
  elif [ -s "$USED" ]; then
    name="$(spelled "$(cat "$USED")")"
  fi
  [ -z "$name" ] || on_repo "$name"
}
repo_env() { REPO_ENV=(-e "SWARM_REPO_KEY=$(repo_key)" -e "SWARM_REPOS=$(repos_map)"); } # for in_image
on_repo() { # $1 = name: what every command after this one works on
  FORGEJO_REPO="$1" FORGEJO_OWNER="$(active_owner)" AGENT_IMAGE="$(repo_image "$1")"
  export FORGEJO_REPO FORGEJO_OWNER AGENT_IMAGE
  # words of make's command line go before the environment in every make called from here
  case " ${MAKEFLAGS:-}" in *" FORGEJO_REPO="* | *" FORGEJO_OWNER="* | *" AGENT_IMAGE="*)
    MAKEFLAGS="$MAKEFLAGS FORGEJO_REPO=$1 FORGEJO_OWNER=$FORGEJO_OWNER AGENT_IMAGE=$AGENT_IMAGE" ;;
  esac
}
tasks_under_way() { # $1 = name: how many of its tasks have not ended; one without a note
  # of its repository is the first one's
  local mine
  mine="lower(coalesce(repo, '$(active_owner)/$(first_repo)')) = lower('$(active_owner)/$1')"
  "$RUNTIME" exec "$(service postgres)" psql -U postgres -d swarm -tAc \
    "SELECT count(*) FROM tasks WHERE status IN ('pending', 'claimed', 'escalated') AND $mine"
}

# --- where a repository goes when it is added ---------------------------------------------
place_of() { # $1 = name: first | more. The sample gives its place up, nothing else does
  local first
  first="$(env_value FORGEJO_REPO)" first="${first:-$SAMPLE}"
  if [ "$1" = "$first" ]; then echo first
  elif [ -e "$REGISTRY/$1" ]; then echo more
  elif [ "$first" = "$SAMPLE" ] && [ ! -e "$LOCAL/repos/$SAMPLE" ]; then echo first
  else echo more; fi
}
enter() { # $1 = name: a further repository from now on
  local key other
  key="$(new_key "$1")"
  mkdir -p "$REGISTRY"
  for other in "$REGISTRY"/*; do
    [ ! -e "$other" ] || [ "$other" = "$REGISTRY/$1" ] || [ "$(cat "$other")" != "$key" ] \
      || die "$1 and ${other##*/} would share the name $key: give this one another NAME="
  done
  echo "$key" > "$REGISTRY/$1"
  rm -f "${OUT:?}/$(lower "$1")"
}
images_know() { # the workers of a further one, and what writes its tasks, have to know of
  # several: with 4.4's images they would take the first one's tasks
  local image
  for image in "$AGENT_TAG" "$INGEST_TAG"; do
    "$RUNTIME" run --rm --network none "$image" test -f agent/repos.py < /dev/null > /dev/null 2>&1 \
      || die "the image $image is of an earlier version: make start, and run this again"
  done
}
become_first() { # $1 = name, which deploy/.env has now
  rm -f "${OUT:?}/$(lower "$1")"
  [ ! -e "$REGISTRY/$1" ] || rm -f "${REGISTRY:?}/${1:?}"
  drop_unserved || die "the containers of a repository that is not served any more could not be taken away"
  repos_compose
}
# One that cannot be served now keeps nobody else waiting: it has no containers until
# `make start` or `make add-repo` tries again
HELD="$LOCAL/held" # <name>: why
held() { cat "$HELD/$1" 2> /dev/null; }
hold() { # $1 = name, $2 = why
  mkdir -p "$HELD"
  echo "$2" > "$HELD/$1"
  drop_containers "$(key_of "$1")" || say "warning: the containers of $1 could not be taken away"
  say "warning: $1 is not served: $2. make start tries again"
}
note_base() { mkdir -p "$BASES"; echo "$2 $3" > "$BASES/$1"; } # $1 = name, $2 = green|red, $3 = commit

# --- the containers of the further ones ------------------------------------------------------
repos_compose() { # writes deploy/.local/compose.repos.yaml. One whose image is not here has none
  local name key image owner workers yaml volumes="" new
  owner="$(active_owner)" workers="$(chosen SWARM_REPO_WORKERS)"
  case "${workers:=1}" in *[!0-9]* | 0) die "SWARM_REPO_WORKERS=$workers: a number from 1" ;; esac
  # the container that reads issues and chats has to know whose they are
  yaml="# Written by scripts/repos_lib.sh; make start writes it anew.
services:
  chat-ingress:
    environment: { FORGEJO_OWNER: \"$owner\", FORGEJO_REPO: \"$(first_repo)\", SWARM_REPOS: \"$(repos_map)\" }
"
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    key="$(key_of "$name")" image="$(repo_image "$name")"
    [ -z "$(held "$name")" ] && "$RUNTIME" image inspect "$image" > /dev/null 2>&1 || continue
    yaml="$yaml
  repo-$key-agent: # $owner/$name: one worker, the four roles
    extends: { file: compose.yaml, service: agent-backend }
    image: $image
    build: !reset null
    pull_policy: never
    scale: $workers
    mem_limit: \${AGENT_MEM_LIMIT:-0} # as the first one's (R19); 0 is none
    pids_limit: \${AGENT_PIDS_LIMIT:-0}
    environment: { FORGEJO_OWNER: \"$owner\", FORGEJO_REPO: \"$name\", SWARM_REPO_KEY: \"$key\" }
  repo-$key-actions-runner:
    extends: { file: compose.yaml, service: actions-runner }
    volumes: !override [\"repo-$key-gates-runner:/config:ro\"]
  repo-$key-gate-checker:
    extends: { file: compose.yaml, service: gate-checker }
    environment: { FORGEJO_OWNER: \"$owner\", FORGEJO_REPO: \"$name\" }
    volumes: !override [\"repo-$key-gates-checker:/run/secrets/checker:ro\", \"repo-$key-gates-socket:/run/gates\"]
  repo-$key-gate-sandbox:
    extends: { file: compose.yaml, service: gate-sandbox }
    image: $image
    volumes: !override [\"repo-$key-gates-socket:/run/gates\"]
"
    volumes="$volumes
  repo-$key-gates-runner: {}
  repo-$key-gates-checker: {}
  repo-$key-gates-socket: # as gates-socket
    driver_opts: { type: tmpfs, device: tmpfs, o: \"size=1m,mode=0770,uid=10001,gid=10001\" }"
  done <<< "$(more_repos)"
  new="$yaml${volumes:+
volumes:$volumes}"
  mkdir -p "$LOCAL"
  [ "$(cat "$REPOS_YAML" 2> /dev/null)" = "$new" ] || printf '%s\n' "$new" > "$REPOS_YAML"
}
drop_containers() { # $1 = key: its containers and the volumes that hold copies of secrets
  local ids part key="${1:?a key}"
  # by compose's own labels, so that nothing depends on the file that names them
  for part in agent actions-runner gate-checker gate-sandbox; do
    ids="$("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy \
      --filter "label=com.docker.compose.service=repo-$key-$part")"
    # shellcheck disable=SC2086 # one id a word
    [ -z "$ids" ] || { "$RUNTIME" stop -t 30 $ids && "$RUNTIME" rm $ids; } > /dev/null || return 1
  done
  for part in runner checker socket; do
    ! "$RUNTIME" volume inspect "deploy_repo-$key-gates-$part" > /dev/null 2>&1 \
      || "$RUNTIME" volume rm "deploy_repo-$key-gates-$part" > /dev/null || return 1
  done
}

drop_unserved() { # what is left of further repositories that are none any more
  local ids name key keep=" "
  while IFS= read -r name; do keep="$keep$(key_of "$name") "; done <<< "$(more_repos)"
  ids="$("$RUNTIME" ps -aq --filter label=com.docker.compose.project=deploy)"
  [ -n "$ids" ] || return 0
  # shellcheck disable=SC2086 # one id a word
  ids="$("$RUNTIME" inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' $ids | sort -u)"
  while IFS= read -r name; do
    case "$name" in
      repo-*-actions-runner) key="${name%-actions-runner}" ;;
      repo-*-gate-checker) key="${name%-gate-checker}" ;;
      repo-*-gate-sandbox) key="${name%-gate-sandbox}" ;;
      repo-*-agent) key="${name%-agent}" ;;
      *) continue ;;
    esac
    key="${key#repo-}"
    case "$keep" in *" $key "*) ;; *) drop_containers "$key" || return 1 ;; esac
  done <<< "$ids"
}

# --- what start, stop and status do for the further ones -------------------------------------------
repos_prepare() { # before the first compose command of `make start`
  local name
  for name in SWARM_REPOS_AT_ONCE SWARM_REPO_WORKERS; do keep_setting "$name"; done
  # the shell may name a further one; the four agents and all else here are the first one's
  name="$(first_repo)"
  [ "$(active_repo)" = "$name" ] || on_repo "$name"
  if ! several; then
    while IFS= read -r name; do
      [ -z "$name" ] || [ "$name" = "$(first_repo)" ] \
        || say "SWARM_REPOS_AT_ONCE=0: $name is not served; its tasks wait"
    done <<< "$(registered)"
  fi
  drop_unserved || die "the containers of a repository that is not served could not be taken away"
  repos_compose
}
repos_start() { # images and local checks; `make swarm` after this starts the workers
  local name
  rm -rf "${HELD:?}"
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    (on_repo "$name" && ./scripts/target_build.sh --if-older) || hold "$name" "its image does not build"
  done <<< "$(more_repos)"
  repos_compose
  each_gate hold || repos_compose
}
each_gate() { # scripts/forgejo_gates.sh for each further one that has containers. $1 = hold:
  # one whose check does not start is not served, so that no pull request waits unjudged
  local name failed=0
  while IFS= read -r name; do
    [ -n "$name" ] && has_containers "$name" || continue
    (on_repo "$name" && logged "gates-$(key_of "$name")" ./scripts/forgejo_gates.sh) || {
      failed=1
      [ "${1:-}" != hold ] || hold "$name" "its local check does not start"
    }
  done <<< "$(more_repos)"
  return "$failed"
}
has_containers() { grep -q "^  $(prefix_of "$1")agent:" "$REPOS_YAML" 2> /dev/null; }
repos_wait() { # after `make swarm`
  local name
  while IFS= read -r name; do
    [ -n "$name" ] && has_containers "$name" || continue
    running "$(prefix_of "$name")agent" || die "the worker of $name does not run — $LOGS/swarm.log"
    say "$name is served too, by a worker on its own image"
  done <<< "$(more_repos)"
}
more_workers() { # the services of the further ones' workers, one line
  local name
  while IFS= read -r name; do
    [ -z "$name" ] || ! has_containers "$name" || printf ' %sagent' "$(prefix_of "$name")"
  done <<< "$(more_repos)"
}
OWN_GATES="$LOCAL/own-gates" # <name>: it has a gates job of its own (scripts/forgejo_gates.sh)
unserved() { # $1 = name of a further one: why its tasks or its pull requests wait, or nothing
  local p part why
  why="$(held "$1")" p="$(prefix_of "$1")"
  if [ -n "$why" ]; then echo "not served, $why"; return 0; fi
  running "${p}agent" || { echo "no worker"; return 0; }
  [ "$(chosen SWARM_LOCAL_CI)" != 0 ] && [ ! -e "$OWN_GATES/$1" ] || return 0
  for part in actions-runner gate-checker gate-sandbox; do
    running "$p$part" || { echo "its local check does not run"; return 0; }
  done
}
repos_line() { # a line of `make status`, where there is more than one
  local name why rest=""
  [ -n "$(more_repos)" ] || return 0
  while IFS= read -r name; do [ "$name" = "$(active_repo)" ] || rest="$rest, $name"; done <<< "$(all_repos)"
  echo "         served too: ${rest#, }  (make status REPO=<name>, make repos)"
  while IFS= read -r name; do
    why="$(unserved "$name")"
    [ -z "$why" ] || echo "         $name: $why — make start"
  done <<< "$(more_repos)"
}

# Forgejo's names do not differ by case: from here on the shell's is spelled as the swarm has it
if [ -n "${FORGEJO_REPO:-}" ] && [ -n "$(spelled "$FORGEJO_REPO")" ]; then
  FORGEJO_REPO="$(spelled "$FORGEJO_REPO")"
fi
