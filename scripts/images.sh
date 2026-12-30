#!/usr/bin/env bash
# What is pulled is what was proven (product round P4). deploy/images.lock has one
# line per image the tree names, deploy/models.lock one per model.
#   images.sh check    every image named in deploy/ (compose files, Containerfiles,
#                      Kubernetes), .forgejo/workflows, the scripts and the Makefile
#                      is in the lock with that digest, and none floats. Offline
#   images.sh verify   the images and the models this machine has are the recorded ones;
#                      exit 1 when one is not
#   images.sh models   the models alone, after a pull: says so, never fails
#   images.sh update   ask the registries again and rewrite the lock, every reference
#                      and the Zone A table; the models as the model server has them now
#   images.sh update nats:2.12.15 2.12.16    one image, to another tag
# A reference is name:tag@sha256:<index digest>. Where a test pins the bare string
# (observability, Strix) it is name:tag with an exact version, and `verify` compares
# what was pulled. Exempt: what the swarm builds (swarm-*), and ${VARIABLES} — a
# Containerfile's ARG …IMAGE= default is read instead.
# Runs on a user's machine: bash 3.2 and any sed, awk, grep and find.
set -euo pipefail
cd "$(dirname "$0")/.."
LOCK=deploy/images.lock
MODELS=deploy/models.lock
TAB="$(printf '\t')"
die() { echo "images: $*" >&2; exit 1; }

files() { # what may name an image
  find deploy .forgejo scripts skills \
    \( -name .secrets -o -name .local -o -name headroom-assets -o -name antidoom-src -o -name work -o -name node_modules \) -prune \
    -o -type f \( -name '*.yaml' -o -name '*.yml' -o -name '*.sh' -o -name '*.py' -o -name 'Containerfile*' -o -name 'Dockerfile*' -o -name run \) -print
  echo Makefile
}

check() {
  # shellcheck disable=SC2046  # no file of the tree has a space in its name
  awk -v lock="$LOCK" '
    function bad(what) { print FILENAME ":" FNR ": " what; failed = 1 }
    function judge(ref,   at, digest) {
      gsub(/["\047]/, "", ref)
      if (ref ~ /^\$\{[A-Za-z_]+:?-/) { sub(/^\$\{[A-Za-z_]+:?-/, "", ref); sub(/\}$/, "", ref) } # its default
      if (ref == "" || ref ~ /^\$/ || ref ~ /^(localhost:5000\/)?swarm-/) return
      seen++
      at = index(ref, "@")
      digest = at ? substr(ref, at + 1) : ""
      if (at) ref = substr(ref, 1, at - 1)
      if (ref !~ /:[^\/]+$/ || ref ~ /latest/) bad(ref " floats: name a version")
      else if (!(ref in locked)) bad(ref " is not in " lock)
      else if (at && digest != locked[ref]) bad(ref " has another digest than " lock)
      else if (!at && ref !~ /:[^\/]*[0-9]+\.[0-9]+\.[0-9]+[^\/]*$/) bad(ref " floats: add its digest")
    }
    FILENAME == lock {
      if ($0 ~ /^(#|$)/) next
      if (split($0, f, "\t") != 2 || length(f[2]) != 71 || f[2] !~ /^sha256:[0-9a-f]+$/) bad("not name:tag<tab>sha256:…")
      if (f[1] in locked) bad(f[1] " is there twice")
      locked[f[1]] = f[2]
      sub(/:[^:]*$/, "", f[1])
      names[f[1]] = 1
      next
    }
    FNR == 1 { split("", stage) }
    /^[ \t]*#[ \t]*syntax=/ { sub(/.*syntax=/, ""); judge($1); next }
    /^[ \t]*#/ { next }
    FILENAME ~ /(Container|Docker)file/ {
      if (toupper($1) == "FROM") {
        i = 2
        while ($i ~ /^--/) i++
        if (!($i in stage) && $i != "scratch") judge($i)
        stage[$(i + 2)] = 1
      } else if (toupper($1) == "ARG" && $2 ~ /(IMAGE=|=[a-z0-9.\/_-]+:[A-Za-z0-9._@:-]+$)/ && $2 !~ /:\/\//) judge(substr($2, index($2, "=") + 1))
      line = $0
      while (match(line, /from=[^ ,]+/)) {
        ref = substr(line, RSTART + 5, RLENGTH - 5)
        if (!(ref in stage)) judge(ref)
        line = substr(line, RSTART + RLENGTH)
      }
      next
    }
    { sub(/[ \t]#[ \t].*$/, "") }
    FILENAME ~ /\.ya?ml$/ {
      if (match($0, /(^|[ \t{,])(image|container):[ \t]*["\047]?(\$\{[^}]*\}|[^ \t,{}])+/)) {
        ref = substr($0, RSTART, RLENGTH)
        $0 = substr($0, 1, RSTART - 1) substr($0, RSTART + RLENGTH)
        sub(/^.*(image|container):[ \t]*/, "", ref)
        judge(ref)
      }
      if (match($0, /docker:\/\/[^ \t"]+/)) judge(substr($0, RSTART + 9, RLENGTH - 9))
    }
    { # a script, or a step in a workflow: what looks like an image, or has the name of a locked one
      gsub(/\$\(VI\) "[^"]*"/, "") # titles
      if (match($0, /image\.repository=[^ ]+ --set image\.tag=[^ ]+/)) { # helm
        ref = substr($0, RSTART + 17, RLENGTH - 17)
        sub(/ --set image\.tag=/, ":", ref)
        judge(match($0, /image\.digest=[^ ]+/) ? ref "@" substr($0, RSTART + 13, RLENGTH - 13) : ref)
      }
      gsub(/[^A-Za-z0-9._\/:@-]+/, " ")
      n = split($0, word, " ")
      runs = / (run|pull|create) / && !/ollama pull/ # that one pulls models
      for (i = 1; i <= n; i++) {
        ref = word[i]
        sub(/[.:]+$/, "", ref)
        name = ref
        sub(/@.*$/, "", name)
        if (sub(/:[A-Za-z0-9_][A-Za-z0-9._-]*$/, "", name) && name in names && ref ~ /:.*([0-9]|latest|slim|alpine)/) judge(ref)
        else if (word[i - 1] == "FROM" && ref ~ /:/) judge(ref)
        else if (runs && word[i - 1] == "pull" && i == n && ref !~ /^\// && ref ~ /^[a-z0-9.\/_-]*[\/:][A-Za-z0-9.\/_:-]*$/) judge(ref)
        # after run, pull or create a name with a tag; four digits and more are a port
        else if (runs && ref ~ /^[a-z0-9]+([._\/-]+[a-z0-9]+)*:((latest|stable|edge|main|master|nightly|nonroot|slim|alpine)([.-][A-Za-z0-9.-]+)?|v?[0-9][0-9]?[0-9]?([.-][A-Za-z0-9.-]+)?)$/ && ref !~ /^(localhost|[0-9.]+):/) judge(ref)
        else if (ref ~ /^([a-z0-9-]+\.)+[a-z]+\/[a-z0-9._\/-]+(:v?[0-9]|:latest|@sha256)/) judge(ref)
        else if (ref !~ /^ollama\// && ref ~ /^[a-z0-9][a-z0-9._-]*\/[a-z0-9._\/-]+:(v?[0-9]|latest)/) judge(ref)
      }
    }
    END {
      if (!failed) print "images: " seen + 0 " references, each in " lock
      exit failed
    }' "$LOCK" $(files)
}

# --- what is here -------------------------------------------------------------------
verify_images() {
  local runtime ref digest here rc=0 same=0 absent=0
  runtime="${RUNTIME:-$(command -v podman || command -v docker || true)}"
  [ -n "$runtime" ] || die "neither podman nor docker found"
  "$runtime" info > /dev/null 2>&1 < /dev/null || die "$runtime does not answer"
  while IFS="$TAB" read -r ref digest; do
    case "$ref" in "" | "#"*) continue ;; esac
    if "$runtime" image inspect "${ref%:*}@$digest" > /dev/null 2>&1 < /dev/null; then
      same=$((same + 1)) # beside whatever else that tag may stand for here
    elif here="$("$runtime" image inspect --format '{{range .RepoDigests}}{{.}} {{end}}' "$ref" 2> /dev/null < /dev/null)"; then
      case "$here" in
        *"@$digest "*) same=$((same + 1)) ;;
        *) echo "DIFFERENT IMAGE: $ref is ${here:-an image of this machine}, recorded is $digest" >&2; rc=1 ;;
      esac
    else
      absent=$((absent + 1))
    fi
  done < "$LOCK"
  echo "images: $same as recorded, $absent not on this machine"
  return "$rc"
}

model_tags() { # name<tab>digest of every model the server has
  local base name
  for name in MODEL_SERVER MODEL_SERVER_HOST MODEL_SERVER_PORT; do
    [ -n "${!name+set}" ] || printf -v "$name" '%s' "$(./scripts/dotenv_value.sh "$name")"
  done
  base=http://localhost:11434
  if [ "$MODEL_SERVER" = host ]; then # as scripts/model_server.sh finds it
    [ "${MODEL_SERVER_HOST:-host.docker.internal}" != host.docker.internal ] || MODEL_SERVER_HOST=localhost
    base="http://$MODEL_SERVER_HOST:${MODEL_SERVER_PORT:-11434}"
  fi
  curl -sf --noproxy '*' -m 20 "${OLLAMA_API_BASE:-$base}/api/tags" | tr '{,' '\n\n' \
    | awk -F '"' '$2 == "name" { name = $4 } $2 == "digest" { print name "\t" $4 }'
}

verify_models() {
  local tags name digest here rc=0
  tags="$(model_tags)" || { echo "models: the model server does not answer; nothing compared" >&2; return 1; }
  while IFS="$TAB" read -r name digest; do
    case "$name" in "" | "#"*) continue ;; esac
    here="$(awk -F '\t' -v name="$name" '$1 == name { print $2 }' <<< "$tags")"
    case "$here" in
      "$digest") echo "models: $name as recorded" ;;
      "") echo "models: $name is not on this machine" ;;
      *)
        rc=1
        cat >&2 <<EOF
!!! DIFFERENT MODEL: $name
!!!   here      $here
!!!   recorded  $digest ($MODELS)
!!! Its name stands for other weights than those the swarm was proven with. It is used
!!! as it is; what was measured says nothing about it.
EOF
        ;;
    esac
  done < "$MODELS"
  return "$rc"
}

# --- update ----------------------------------------------------------------------------
resolve() { # name:tag -> the digest its registry gives now
  local tag="${1##*:}" repo="${1%:*}" host url ask token="" accept
  host="${repo%%/*}"
  case "$host" in
    *.*) repo="${repo#*/}" ;;
    *)
      host=registry-1.docker.io
      case "$repo" in */*) ;; *) repo="library/$repo" ;; esac
      ;;
  esac
  url="https://$host/v2/$repo/manifests/$tag"
  accept="Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
  ask="$(curl -sI -m 60 -H "$accept" "$url" | tr -d '\r' | grep -i '^www-authenticate: *bearer' || true)"
  if [ -n "$ask" ]; then # an anonymous token, as every pull takes one
    token="$(curl -sf -m 60 "$(sed 's/.*realm="\([^"]*\)".*/\1/' <<< "$ask")?service=$(sed 's/.*service="\([^"]*\)".*/\1/' <<< "$ask")&scope=repository:$repo:pull" \
      | sed -n 's/.*"token" *: *"\([^"]*\)".*/\1/p')"
  fi
  curl -sfI -m 60 -H "$accept" ${token:+-H "Authorization: Bearer $token"} "$url" | tr -d '\r' \
    | awk 'tolower($1) == "docker-content-digest:" { d = $2 }
        tolower($1) == "content-type:" { t = $2 } # an index: one digest for every architecture
        END { if (d !~ /^sha256:/ || t !~ /(image\.index|manifest\.list)/) exit 1; print d }'
}

update() { # [name:tag, new tag]
  local work ref digest new now a b c d file tags
  work="$(mktemp -d)"
  # shellcheck disable=SC2064  # now, not at the exit
  trap "rm -rf '$work'" EXIT
  : > "$work/sed"
  [ $# -eq 0 ] || grep -q "^$1$TAB" "$LOCK" || die "$1 is not in $LOCK"
  while IFS="$TAB" read -r ref digest; do
    case "$ref" in "" | "#"*) continue ;; esac
    new="$ref"
    if [ $# -gt 0 ]; then
      [ "$ref" = "$1" ] || continue
      new="${ref%:*}:$2"
    fi
    now="$(resolve "$new" < /dev/null)" || die "$new: its registry gives no index for it; nothing changed"
    [ "$ref@$digest" != "$new@$now" ] || continue
    echo "images: $ref $digest -> $new $now"
    a="${ref%:*}" b="${ref##*:}" c="${new##*:}" d="$(sed 's/\./\\./g' <<< "$ref")"
    cat >> "$work/sed" <<EOF
s|$d@$digest|$new@$now|g
s|^$d$TAB$digest\$|$new$TAB$now|
s|$d\([^A-Za-z0-9_.@-]\)|$new\1|g
s|$d\$|$new|
s|repository=$a --set image.tag=$b --set image.digest=$digest|repository=$a --set image.tag=$c --set image.digest=$now|
EOF
  done < "$LOCK"
  if [ -s "$work/sed" ]; then
    { files; printf '%s\n' "$LOCK" conventions/licensing.md .env.example; } | while read -r file; do
      sed -f "$work/sed" "$file" > "$work/new"
      cmp -s "$work/new" "$file" || cat "$work/new" > "$file" # keeps its mode
    done
  else
    echo "images: nothing moved"
  fi
  if [ $# -eq 0 ]; then
    if tags="$(model_tags)"; then
      awk -F '\t' 'NR == FNR { now[$1] = $2; next } $1 in now { $0 = $1 "\t" now[$1] } { print }' \
        <(printf '%s\n' "$tags") "$MODELS" > "$work/new"
      cmp -s "$work/new" "$MODELS" || { echo "models: $MODELS rewritten"; cat "$work/new" > "$MODELS"; }
    else
      echo "models: the model server does not answer; $MODELS is as it was" >&2
    fi
  fi
  check
}

case "${1:-}:$#" in
  check:1) check ;;
  verify:1)
    rc=0
    verify_images || rc=1
    verify_models || rc=1
    exit "$rc"
    ;;
  models:1) verify_models || true ;;
  update:1 | update:3) shift; update "$@" ;;
  *) echo "usage: images.sh check | verify | models | update [<name:tag> <new tag>]" >&2; exit 2 ;;
esac; exit # on this line: update may have rewritten this file while bash reads it
