#!/usr/bin/env bash
# `make repos [CHECK=1] [REPO=]` and `make remove-repo NAME= [DATA=delete]` (lane C, C1).
#   repos.sh list           the repositories the swarm serves and what each starts from;
#                           CHECK=1 runs the checks of integration again first
#   repos.sh remove         takes NAME out: its worker, its local check and its queues.
#                           The copy in Forgejo, its tasks and its image stay, and
#                           `make add-repo` takes it up again; DATA=delete deletes them
#   repos.sh map            "owner/name=key …" (mk/lane-c.mk)
#   repos.sh settings       "FORGEJO_REPO=… SWARM_REPO_KEY=… AGENT_IMAGE=…" of REPO=
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
what="${1:-list}"
# shellcheck disable=SC2034 # read by the library
case "$what" in list) ME=repos ;; *) ME=remove-repo ;; esac
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh

list() {
  local name mark place work state commit from only=""
  need_started
  [ -z "${REPO:-}" ] || { use_repo; only="$FORGEJO_REPO"; }
  if [ "${CHECK:-}" = 1 ]; then
    while IFS= read -r name; do
      [ -z "$only" ] || [ "$name" = "$only" ] || continue
      (on_repo "$name" && check_base && note_base "$name" "$green" "$base" \
        && { [ "$green" = green ] || echo "$name: $gate"; }) || say "$name could not be checked"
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

out() { mkdir -p "$OUT" && : > "$OUT/$(lower "$name")"; } # who still names it means no first place
remove() {
  local plain name key left from
  [ -n "${NAME:-}" ] || die "usage: make remove-repo NAME=<name> [DATA=delete]"
  case "${DATA:-}" in "" | keep | delete) ;; *) die "DATA=$DATA: delete, or nothing" ;; esac
  several || die "SWARM_REPOS_AT_ONCE=0: one repository at a time, make add-repo switches"
  need_started
  # a name alone, or owner/name as this Forgejo has it: a path or another address could
  # end in the name of a repository that nobody meant
  plain="${NAME#"$(active_owner)/"}"
  [[ "$plain" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$ ]] || die "NAME=$NAME is no name of a repository here: make repos"
  name="$(spelled "$plain")"
  if [ -z "$name" ]; then
    [ "${DATA:-}" = delete ] && [ -f "$LOCAL/repos/$plain" ] \
      || die "$NAME is not served here: $(all_repos | tr '\n' ' ')"
    delete_data "$plain" # it was taken out before
    return
  fi
  images_know
  key="$(key_of "$name")" from="$(cat "$LOCAL/repos/$name" 2> /dev/null)"
  [ "$name" != "$SAMPLE" ] || [ -n "$from" ] \
    || die "$SAMPLE is the swarm's own sample; it goes when you add a repository"
  left="$(tasks_under_way "$name")"
  case "$left" in
    0) ;;
    "" | *[!0-9]*) die "the tasks of $name could not be counted: nothing was changed" ;;
    *) die "$left task(s) on $name have not ended: make status REPO=$name, and run this again when they have" ;;
  esac
  if [ -z "$key" ]; then
    [ "$name" = "$(env_value FORGEJO_REPO)" ] \
      || die "$name has the first place only because FORGEJO_REPO is set in this shell, deploy/.env has $(env_value FORGEJO_REPO | grep . || echo "$SAMPLE"): unset it, and run this again"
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
    put_setting FORGEJO_REPO "$SAMPLE"
    put_setting AGENT_IMAGE "$AGENT_TAG"
    out
    on_repo "$SAMPLE"
    repos_compose
    (logged gates ./scripts/forgejo_gates.sh \
      && logged swarm compose "--profile swarm up -d --no-deps $(workers_of "$SAMPLE")" \
      && readers) || die "$name is out, and $SAMPLE in its place does not run yet: make start"
  else
    drop_containers "$key" || die "the containers of $name could not be taken away"
    IN_ENV=(-e NATS_URL=nats://nats:4222)
    in_image "$AGENT_TAG" python -m agent.repos forget "$key" < /dev/null > /dev/null \
      || die "its queues could not be taken away; run this again"
    rm -f "${REGISTRY:?}/${name:?}" "${HELD:?}/$name"
    out
    repos_compose
  fi
  [ "$(cat "$USED" 2> /dev/null)" != "$name" ] || rm -f "${USED:?}"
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
  "$RUNTIME" image rm "$(target_tag "$name")" > /dev/null 2>&1 \
    || say "note: the image $(target_tag "$name") could not be deleted"
  rm -f "${LOCAL:?}/repos/${name:?}" "${BASES:?}/${name:?}" "${SECRETS:?}/runner-${name:?}.secret"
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
    if [ -n "$key" ]; then given="$(repo_image "$(active_repo)")"; fi
    echo "FORGEJO_REPO=$(active_repo) SWARM_REPO_KEY=$key AGENT_IMAGE=${given:-$(env_value AGENT_IMAGE)}" ;;
  *) echo "usage: repos.sh list | remove | map | settings" >&2; exit 2 ;;
esac
