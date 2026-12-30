#!/usr/bin/env bash
# The active repository's target image, built from the copy in the local Forgejo
# (product round P1; `make add-repo` and `make start` run it):
#   target_build.sh              build it
#   target_build.sh --if-older   only when it is missing or does not stand on
#                                today's swarm-agent:dev, whose agent code it carries
# The context is written inside the agent image (scripts/target_image.py) and
# comes out as a tar stream: no Python here, and no folder shared with a container.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2034 # read by the library
ME=target-image
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
tag="$(chosen AGENT_IMAGE)"
repo="$(active_repo)"
if [ "$tag" != "$(target_tag "$repo")" ]; then
  [ "${1:-}" = --if-older ] || die "AGENT_IMAGE=$tag is an image of your own"
  say "AGENT_IMAGE=$tag is an image of your own: not rebuilt"
  exit 0
fi
layers() { "$RUNTIME" image inspect --format '{{range .RootFS.Layers}}{{.}} {{end}}' "$1" 2> /dev/null || true; }
if [ "${1:-}" = --if-older ]; then
  have="$(layers "$tag")" base="$(layers "$AGENT_TAG")"
  case "$have" in "$base"*) exit 0 ;; esac
fi
where="$("$RUNTIME" info --format '{{.DockerRootDir}}' 2> /dev/null || true)"
[ -d "$where" ] || where=. # Docker Desktop: inside its virtual machine (as scripts/doctor.sh)
free="$(df -Pk "$where" 2> /dev/null | awk 'NR == 2 { print int($4 / 1000000) }' || true)"
[ "${free:-9}" -ge 5 ] || die "only $free GB of disk are free, 5 are needed: make disk-usage, make clean"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader \
  GIT_CONFIG_VALUE_0="Authorization: token $(cat "$SECRETS/swarm-bot.token")" \
  no_proxy=localhost NO_PROXY=localhost GIT_LFS_SKIP_SMUDGE=1 \
  git clone -q --depth 1 --branch "${TARGET_BRANCH:-integration}" \
  "http://localhost:3000/$(active_owner)/$repo.git" "$work/repo"
trees=repo
if [ -n "${TARGET_COMMIT:-}" ]; then # lane C, make sync: exactly that commit
  [ "$(git -C "$work/repo" rev-parse HEAD)" = "$TARGET_COMMIT" ] \
    || die "$TARGET_BRANCH is not at $TARGET_COMMIT any more"
  # and the dependencies of integration beside its own, for the pull requests that are open
  as_admin clone -q --depth 1 --branch integration "$(copy_url)" "$work/also"
  trees="repo also"
fi
mkdir "$work/context"
# shellcheck disable=SC2016,SC2086 # expanded inside the container; one tree a word
tar -C "$work" -cf - $trees | "$RUNTIME" run --rm -i --network none "$AGENT_TAG" sh -c '
  set -e
  mkdir /tmp/context && tar -xf - -C /tmp
  python scripts/target_image.py /tmp/repo --tag "$1" --context-only /tmp/context --args-file /tmp/context/args >&2
  if [ -d /tmp/also ]; then
    mkdir /tmp/more
    # a help for others, and nothing to end this for
    python scripts/target_image.py /tmp/also --tag "$1" --context-only /tmp/more > /dev/null 2> /tmp/why \
      || echo "note: without the dependencies that integration has now: $(tail -1 /tmp/why)" >&2
    for one in /tmp/more/deploy/target/deps/*/; do # each named by its content
      to=/tmp/context/deploy/target/deps/"$(basename "$one")"
      if [ -d "$one" ] && [ ! -e "$to" ]; then cp -r "$one" "$to"; fi
    done
  fi
  tar -C /tmp/context -cf - .' _ "$tag" 2> "$work/said" > "$work/context.tar" || {
  grep -v '^  ' "$work/said" | tail -3 >&2
  exit 1
}
grep -e 'is not in deploy/images.lock' -e '^note: ' "$work/said" || true # a Node nobody proved here
tar -C "$work/context" -xf "$work/context.tar"
args=()
while IFS= read -r line; do [ -z "$line" ] || args+=("$line"); done < "$work/context/args"
fetch_flags
if [ -s "$work/context/containerfile" ]; then # lane D: the repository's own, on the agent image
  say "building the repository's $(cat "$work/context/containerfile") ($LOGS/build-base.log)"
  logged build-base ./scripts/target_base.sh "$work/repo" "$(cat "$work/context/containerfile")" \
    "$AGENT_TAG" "${tag%:*}-base:${tag##*:}"
fi
say "building $tag (the first time takes some minutes; $LOGS/build-target.log)"
logged build-target "$RUNTIME" build -f deploy/Containerfile.target -t "$tag" ${args[@]+"${args[@]}"} \
  "$work/context" ${FETCH[@]+"${FETCH[@]}"}
say "built $tag"
