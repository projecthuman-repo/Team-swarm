#!/usr/bin/env bash
# The services beside the checks, for the scripts that add, check and serve repositories
# (PHC-fit round, lane D, D2; several repositories at once: lane A, A5). Sourced by
# scripts/product_lib.sh, not run. Works with bash 3.2.
#
# A service serves one run at a time, whoever's it is (agent/services.py), so the
# repositories share them: CHECK_SERVICES is what the profiles of all that are served name.
BESIDE=()                      # what gives a gate's container the sockets of its services
SERVICES_AT="$LOCAL/services"  # a file a repository: what its checks profile names; .yours:
# what a line of the user's own in deploy/.env does
SERVICES_YAML="$LOCAL/compose.first.yaml"
SERVICES_CHANGED="" # 1 = services_of read another list than the one before

services_joined() { # $@ = lists: every name once, "nats,postgres"
  tr -s ', ' '\n' <<< "$*" | sort -u | grep . | tr '\n' ',' | sed 's/,$//' || true
}
services_for() { # $1 = a repository: what its profile names runs. Another one's that does not is
  # that one's matter: said, and no failure here
  local said down name
  if said="$(./scripts/services.sh up 2>&1)"; then
    [ -z "$said" ] || printf '%s\n' "$said"
    return 0
  fi
  printf '%s\n' "$said" >&2
  down="$(sed -n 's/^services: not up: //p' <<< "$said")"
  [ -n "$down" ] && [ -e "$SERVICES_AT/$1" ] || return 1
  for name in $(cat "$SERVICES_AT/$1" "$SERVICES_AT/.yours" 2> /dev/null | tr ',' ' '); do
    case " $down " in *" $name "*) return 1 ;; esac
  done
}
services_of() { # $1 = checkout of the active repository: its profile's services run, beside
  # those that are there. 1 = they do not, and `gate` says why
  local its name at
  BESIDE=()
  at="$SERVICES_AT/$(active_repo)"
  its="$(./scripts/services.sh of "$1")" || { gate="the profile's [services] cannot be read"; return 1; }
  [ "$(cat "$at" 2> /dev/null)" = "$its" ] || SERVICES_CHANGED=1
  mkdir -p "$SERVICES_AT" && printf '%s\n' "$its" > "$at"
  CHECK_SERVICES="$(services_joined "$(chosen CHECK_SERVICES)" "$its")"
  export CHECK_SERVICES
  services_for "$(active_repo)" || { gate="the services the profile names do not run"; return 1; }
  # shellcheck disable=SC2034 # read by product_lib.sh
  for name in $(tr ',' ' ' <<< "$its"); do
    BESIDE+=(-v "deploy_check-$name:/run/services/$name:ro")
  done
}
keep_services() { # for every later command; a machine that never had any gets no line
  if [ -n "$CHECK_SERVICES" ] || in_env_file CHECK_SERVICES; then
    [ "$(env_value CHECK_SERVICES)" = "$CHECK_SERVICES" ] || put_setting CHECK_SERVICES "$CHECK_SERVICES"
  fi
}
services_settle() { # CHECK_SERVICES is what the repositories served now name, and what a line
  # of the user's own in deploy/.env names, and no more
  local name first line all="" mounts="" yaml
  if several; then first="$(first_repo)"; else first="$(active_repo)"; fi
  line="$(env_value CHECK_SERVICES)"
  if in_env_file CHECK_SERVICES && ! ours CHECK_SERVICES; then
    mkdir -p "$SERVICES_AT" && printf '%s\n' "$line" > "$SERVICES_AT/.yours"
  else
    in_env_file CHECK_SERVICES || rm -f "$SERVICES_AT/.yours" # the user took the line away
    # written before there were these files, when one repository was served: its list. And once
    # another one has a list, the line is no longer the first one's alone
    if [ ! -e "$SERVICES_AT/$first" ] && { [ -n "$line" ] || [ -d "$SERVICES_AT" ]; }; then
      mkdir -p "$SERVICES_AT" && printf '%s\n' "$line" > "$SERVICES_AT/$first"
    fi
  fi
  while IFS= read -r name; do
    [ -z "$name" ] || all="$all $(cat "$SERVICES_AT/$name" 2> /dev/null)"
  done <<< "$(echo .yours; if several; then all_repos; else echo "$first"; fi)"
  CHECK_SERVICES="$(services_joined "$all")"
  export CHECK_SERVICES
  [ "$(services_joined "$line")" = "$CHECK_SERVICES" ] || keep_services
  # deploy/compose.services.yaml gives the first repository's containers every socket; this
  # leaves it those of its own profile, whatever the others name (mk/lane-d.mk)
  for name in $(services_joined "$(cat "$SERVICES_AT/.yours" "$SERVICES_AT/$first" 2> /dev/null)" | tr ',' ' '); do
    mounts="$mounts, \"check-$name:/run/services/$name:ro\""
  done
  yaml="# for: $CHECK_SERVICES
# Written by scripts/services_lib.sh; make start writes it anew.
services:
  gate-sandbox: { volumes: !override [\"gates-socket:/run/gates\"$mounts] }"
  for name in agent-backend agent-frontend agent-review agent-triage mini-engine codex-engine; do
    yaml="$yaml
  $name: { volumes: !override [${mounts#, }] }"
  done
  if [ -n "$CHECK_SERVICES" ] || [ -e "$SERVICES_YAML" ]; then
    [ "$(cat "$SERVICES_YAML" 2> /dev/null)" = "$yaml" ] || printf '%s\n' "$yaml" > "$SERVICES_YAML"
  fi
}
services_none() { # $1 = a repository without a profile of its own (the sample): none, for certain
  [ ! -d "$SERVICES_AT" ] || : > "$SERVICES_AT/$1"
}
