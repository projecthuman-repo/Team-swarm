#!/usr/bin/env bash
# `make repos [CHECK=1] [REPO=]` and `make remove-repo NAME= [DATA=delete]` (lane C, C1).
#   repos.sh list           the repositories the swarm serves and what each starts from;
#                           CHECK=1 runs the checks of integration again first
#   repos.sh remove         takes NAME out: its worker, its local check and its queues.
#                           The copy in Forgejo, its tasks and its image stay, and
#                           `make add-repo` takes it up again; DATA=delete deletes them
#   repos.sh map            "owner/name=key …" (mk/lane-c.mk)
#   repos.sh settings       "FORGEJO_REPO=… FORGEJO_OWNER=… SWARM_REPO_KEY=… AGENT_IMAGE=…" of REPO=
#   repos.sh first swarm    `make swarm` starts the four agents: for whom, or not at all
#   repos.sh first <target> <target> starts what works beside them, for the same one
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
what="${1:-list}"
# shellcheck disable=SC2034 # read by the library
case "$what" in list) ME=repos ;; first) ME="${2:-swarm}" ;; *) ME=remove-repo ;; esac
given="${FORGEJO_REPO:-}"
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
own_addresses

list() {
  local name mark place work state commit from only=""
  need_started
  [ -z "${REPO:-}" ] || { use_repo; only="$FORGEJO_REPO"; }
  if [ "${CHECK:-}" = 1 ]; then
    while IFS= read -r name; do
      [ -z "$only" ] || [ "$name" = "$only" ] || continue
      (on_repo "$name" && check_base && note_base "$name" "$green" "$base" \
        && { [ "$green" = green ] || echo "$name: $gate"; } \
        && { [ -z "$SERVICES_CHANGED" ] || say "the checks of $name name other services than before: make start gives them to its containers"; }) \
        || say "$name could not be checked"
    done <<< "$(all_repos)"
  fi
  use_repo
  while IFS= read -r name; do
    mark=" "
    [ "$name" != "$(active_repo)" ] || mark="*"
    place="a worker of its own"
    [ "$name" != "$(first_repo)" ] || place="the four agents"
    if [ "$name" = "$(first_repo)" ]; then running agent-backend || place="no worker (make start)"
    else work="$(unserved "$name")"; [ -z "$work" ] || place="$work (make start)"; fi
    state="" commit=""
    [ ! -s "$BASES/$name" ] || read -r state commit < "$BASES/$name"
    from="$(cat "$LOCAL/repos/$name" 2> /dev/null || echo "the swarm's own sample")"
    printf '%s %-24s starts from %-21s %s, %s task(s) under way\n' "$mark" "$name" \
      "${state:-unknown (CHECK=1)}${commit:+ at ${commit:0:9}}" "$place" "$(tasks_under_way "$name")"
    printf '    %s, from %s\n' "$(repo_image "$name")" "$from"
  done <<< "$(all_repos)"
  echo "* is the one that task, status and results mean without REPO="
}

none_left() { # $1 = name, $2 = how many of its tasks have not ended
  case "$2" in
    0) ;;
    "" | *[!0-9]*) die "the tasks of $1 could not be counted: nothing was changed" ;;
    *) die "$2 task(s) on $1 have not ended: make status REPO=$1, and run this again when they have" ;;
  esac
}
own_gone() { # $1 = key: what ran for it beside the others
  drop_containers "$1" || die "the containers of $name could not be taken away"
  IN_ENV=(-e NATS_URL=nats://nats:4222)
  in_image "$AGENT_TAG" python -m agent.repos forget "$1" < /dev/null > /dev/null \
    || die "its queues could not be taken away; run this again"
}
out() { mkdir -p "$TAKEN_OUT" && : > "$TAKEN_OUT/$(lower "$name")"; } # who still names it means no first place
remove() {
  local plain name key left from its # $TAKEN_OUT, $FIRST: scripts/repos_lib.sh
  [ -n "${NAME:-}" ] || die "usage: make remove-repo NAME=<name> [DATA=delete]"
  case "${DATA:-}" in "" | keep | delete) ;; *) die "DATA=$DATA: delete, or nothing" ;; esac
  several || die "SWARM_REPOS_AT_ONCE=0: one repository at a time, make add-repo switches"
  need_started
  if [ -f scripts/pack.sh ]; then # lane B: no prompt is released meanwhile, however this ends
    ./scripts/pack.sh runner-down < /dev/null
    trap 'env -u FORGEJO_REPO -u FORGEJO_OWNER ./scripts/pack.sh runner < /dev/null' EXIT
  fi
  # a name alone, or owner/name as this Forgejo has it: a path or another address could
  # end in the name of a repository that nobody meant
  plain="${NAME#"$(active_owner)/"}"
  [[ "$plain" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$ ]] || die "NAME=$NAME is no name of a repository here: make repos"
  name="$(spelled "$plain")" its="$(in_settings)"
  if [ -z "$name" ]; then
    [ "${DATA:-}" = delete ] && [ -f "$LOCAL/repos/$plain" ] \
      || die "$NAME is not served here: $(all_repos | tr '\n' ' ')"
    # deploy/.env's own, while the agents were started with another in the shell
    [ "$(lower "$plain")" != "$(lower "${its:-$SAMPLE}")" ] \
      || die "$plain has the first place in deploy/.env, which $(first_repo) took by FORGEJO_REPO in the shell that started it: make start without that, and run this again"
    none_left "$plain" "$(tasks_under_way "$plain")"
    name="$plain"
    out
    delete_data "$name" # it was taken out before
    return
  fi
  images_know
  key="$(key_of "$name")" from="$(cat "$LOCAL/repos/$name" 2> /dev/null)"
  [ "$name" != "$SAMPLE" ] || [ -n "$from" ] \
    || die "$SAMPLE is the swarm's own sample; it goes when you add a repository"
  left="$(if [ -n "$key" ]; then tasks_under_way "$name"; else first_under_way; fi)"
  none_left "$name" "$left"
  if [ -z "$key" ]; then
    [ "$(lower "$name")" = "$(lower "$its")" ] \
      || die "$name has the first place only because FORGEJO_REPO was set in the shell that started it, deploy/.env has ${its:-$SAMPLE}: unset it, make start, and run this again"
    [ "$name" != "$SAMPLE" ] \
      || die "$name has the name of the swarm's own sample, which would take its place: SWARM_REPOS_AT_ONCE=0 make add-repo SRC=<another> puts another one there; further ones stand still from then until make start"
    [ ! -e "$LOCAL/repos/$SAMPLE" ] \
      || die "your $SAMPLE has the name of the swarm's own sample, which would take the place of $name: make remove-repo NAME=$SAMPLE DATA=delete first, which deletes its copy in Forgejo and not $(cat "$LOCAL/repos/$SAMPLE")"
    # there is always a first one: the sample, as before any was added. The settings
    # change last, and from then on `make start` is the way on
    (export FORGEJO_REPO="$SAMPLE" AGENT_IMAGE="$AGENT_TAG" FORGEJO_OWNER SWARM_LOCAL_CI
      FORGEJO_OWNER="$(active_owner)" SWARM_LOCAL_CI="$(chosen SWARM_LOCAL_CI)"
      logged forgejo ./scripts/forgejo_provision.sh) || exit 1
    # no worker of it may be left when its data goes
    logged swarm compose "--profile '*' stop $(workers_of "$name")"
    # it was a further one before, and `make swarm` alone took none of that away
    [ ! -s "$REGISTRY/$name" ] || own_gone "$(cat "$REGISTRY/$name")"
    put_setting FORGEJO_REPO "$SAMPLE"
    put_setting AGENT_IMAGE "$AGENT_TAG"
    note_first "$SAMPLE"
    rm -f "${REGISTRY:?}/${name:?}" "${HELD:?}/$name"
    out
    services_none "$SAMPLE"
    on_repo "$SAMPLE"
    repos_compose
    (logged gates ./scripts/forgejo_gates.sh \
      && logged swarm compose "--profile swarm up -d --no-deps $(workers_of "$SAMPLE")" \
      && readers) || die "$name is out, and $SAMPLE in its place does not run yet: make start"
  else
    own_gone "$key"
    if [ "$(lower "$name")" = "$(lower "$its")" ]; then # to be the first one after the next make start
      its="$(repo_image "$(first_repo)")"
      [ "$its" != "$(target_tag "$name")" ] || its="$AGENT_TAG" # the first one has none of its own
      put_setting FORGEJO_REPO "$(first_repo)"
      put_setting AGENT_IMAGE "$its"
      say "deploy/.env named it: it has $(first_repo) again, which the agents work on"
    fi
    rm -f "${REGISTRY:?}/${name:?}" "${HELD:?}/$name" "${ELSEWHERE:?}/$name"
    out
    repos_compose
    services_for "$(first_repo)" || say "warning: a service beside the checks does not run: make start"
  fi
  [ "$(cat "$USED" 2> /dev/null)" != "$name" ] || rm -f "${USED:?}"
  [ ! -f scripts/github_issues.sh ] || ./scripts/github_issues.sh again < /dev/null
  if [ "${DATA:-}" = delete ]; then
    delete_data "$name"
  else
    say "$name is out. Its copy in Forgejo, its tasks and its image are kept"
    echo "back again:   make add-repo SRC='$from' NAME=$name"
    echo "for good:     make remove-repo NAME=$name DATA=delete"
  fi
}

delete_data() { # $1 = name: the copy in Forgejo, the image, what is noted here
  local name="${1:?a name}" from
  from="$(cat "$LOCAL/repos/$name" 2> /dev/null)"
  (export FORGEJO_REPO="$name" && admin delete) || exit 1
  # a new repository of this name must not meet them; as history they stay
  "$RUNTIME" exec -i "$(service postgres)" psql -q -v ON_ERROR_STOP=1 -U postgres -d swarm \
    -v "repo=$(active_owner)/$name" > /dev/null << 'S' || die "its tasks could not be marked"
UPDATE tasks SET repo = repo || ' (deleted)', ext_id = 'deleted:' || task_id || ':' || ext_id,
  triaged_at = coalesce(triaged_at, now()) -- no issue can be opened there any more
  WHERE lower(repo) = lower(:'repo');
S
  # lane B: a pack would take the new one's pull requests for its own. Its file is the user's
  "$RUNTIME" exec -i "$(service postgres)" psql -q -v ON_ERROR_STOP=1 -U postgres -d swarm \
    -v "repo=$(active_owner)/$name" > /dev/null << 'P' || die "its packs could not be taken away: make start, and run this again"
DELETE FROM packs WHERE lower(repo) = lower(:'repo');
P
  "$RUNTIME" image rm "$(target_tag "$name")" > /dev/null 2>&1 \
    || say "note: the image $(target_tag "$name") could not be deleted"
  rm -f "${LOCAL:?}/repos/${name:?}" "${BASES:?}/${name:?}" "${SECRETS:?}/runner-${name:?}.secret" \
    "${SECRETS:?}/runner-${name:?}.server" "${LOCAL:?}/services/${name:?}" \
    "${LOCAL:?}/branch/${name:?}" "${LOCAL:?}/source-at/${name:?}" "${LOCAL:?}/settled/${name:?}" "${LOCAL:?}/offered/${name:?}" "${ELSEWHERE:?}/${name:?}" "${OWN_GATES:?}/${name:?}"
  say "$name is out and its copy in Forgejo is deleted${from:+; $from was not touched}"
}

case "$what" in
  list) list ;;
  remove) remove ;;
  map) repos_map "${2:-}" ;;
  settings)
    given="${AGENT_IMAGE:-}"
    use_repo
    key="$(repo_key)"
    # its own, the first one's too: deploy/.env may have another one's
    if [ -n "$key" ] || { [ -z "$given" ] && [ -n "$(env_value AGENT_IMAGE)" ]; }; then given="$(repo_image "$(active_repo)")"; fi
    echo "FORGEJO_REPO=$(active_repo) FORGEJO_OWNER=$(active_owner) SWARM_REPO_KEY=$key AGENT_IMAGE=$given" ;;
  first)
    # compose takes the shell's name as it is, for containers that read the first one's queues
    if several && [ -n "$given" ] && [ "$(lower "$given")" != "$(lower "$(first_named)")" ]; then
      die "FORGEJO_REPO=$given is not whose agents these are, $(first_named) is: make start sees to every repository, or run this without FORGEJO_REPO"
    fi
    if [ "$ME" = swarm ]; then give_first
    elif several && [ -s "$FIRST" ] && [ "$(first_named)" != "$(first_repo)" ]; then
      die "the four agents work on $(first_repo), and this would be for $(first_named): FORGEJO_REPO=$(first_repo) make $ME, or make start first"
    fi ;;
  *) echo "usage: repos.sh list | remove | map | settings | first" >&2; exit 2 ;;
esac
