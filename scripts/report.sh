#!/usr/bin/env bash
# `make report` (lane C, C5): one text file about this machine and the swarm on it, for
# whoever helps: deploy/.local/report.txt. Reads only, and says what it could not read.
#
# In it: the system, the versions, what `make doctor` says, which services run, the model
# and its measured speed, the last `make selftest`. Not in it: a secret, an address or a
# name of a repository, a task, this machine's name or yours. What deploy/.env sets is
# named, without its values.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=report
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
mkdir -p "$LOCAL"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
here="$(pwd -P)"

# --- what must not be in it ----------------------------------------------------------
# What stands in this repository is no secret and tells nobody apart: the `ollama` that people
# write where a key is asked for, a user called swarm. So such a value stays as it is
ours() { # it comes on standard input: what stands on a command line can be read by everybody here
  grep -rqwF --include '*.sh' --include '*.yaml' --include '*.mk' --include Makefile --include .env.example \
    --exclude-dir .local -f /dev/stdin .env.example Makefile mk scripts deploy 2> /dev/null <<< "$1"
}
SECRETIVE='(TOKEN|KEY|SECRET|PASS|PASSWORD|PASSWD|CREDENTIALS?|AUTH|COOKIE)'
settings() { # of a file like deploy/.env: every value whose name says that it is a secret, and
  # every line of one that goes over several lines
  awk -v secretive="$SECRETIVE" -v q="[\"']" '
    open != "" { line = $0; if (index(line, open)) { sub(open ".*", "", line); open = "" } print line; next }
    /^[ \t]*(export[ \t]+)?[A-Za-z_][A-Za-z0-9_]*[ \t]*=/ {
      name = value = $0
      sub(/[ \t]*=.*/, "", name); sub(/^[^=]*=[ \t]*/, "", value)
      if (value ~ "^" q) {
        open = substr(value, 1, 1); value = substr(value, 2)
        if (at = index(value, open)) { value = substr(value, 1, at - 1); open = "" }
      } else { sub(/[ \t]+#.*/, "", value) }
      if (open != "" || toupper(name) ~ secretive) print value
    }' "$1" 2> /dev/null
}
{
  cat "$SECRETS"/* 2> /dev/null
  for name in $(compgen -e | grep -iE "$SECRETIVE"); do printf '%s\n' "${!name}"; done
  settings deploy/.env
  settings .env
} > "$work/values"
{ cat "$work/values"; tr -s '[:space:]' '\n' < "$work/values" | grep -E '.{6,}'; } | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' \
  | grep -E '.{4,}' | sort -u | while IFS= read -r value; do ours "$value" || printf '%s\n' "$value"; done \
  | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2- > "$work/secrets" # a whole one before its words
grep -E '.{6,}' "$work/secrets" > "$work/long" || true
names() { # names of people, places and repositories -> what stands for them
  local name
  printf '%s\t%s\n' "$here" '[#5]' "${HOME%/}" '~'
  name="$(other_checkout 2> /dev/null)"
  printf '%s\t%s\n' "${name%/deploy}" '[#6]'
  for name in "$(id -un 2> /dev/null)" "$(uname -n 2> /dev/null)" "$(uname -n 2> /dev/null | cut -d. -f1)"; do
    [ "${#name}" -lt 3 ] || ours "$name" || printf '%s\t%s\n' "$name" '[#2]'
  done
  name="$(chosen MODEL_SSH)" # the machine with the model (A2)
  [ -z "$name" ] || printf '%s\t%s\n' "$name" '[#4]' "${name%:*}" '[#4]' "$(sed 's/^[^@]*@//; s/:[0-9]*$//' <<< "$name")" '[#4]' "${name%%@*}" '[#2]'
  while IFS= read -r name; do
    [ -z "$name" ] || ours "$name" || printf '%s\t%s\n' "$name" '[#3]'
  done <<< "$({ all_repos; cat "$LOCAL"/repos/*; } 2> /dev/null)"
  for name in "$(chosen FETCH_PROXY)" "${HTTPS_PROXY:-}" "${https_proxy:-}" "${HTTP_PROXY:-}" "${http_proxy:-}" "${ALL_PROXY:-}" "${all_proxy:-}"; do
    name="${name#*://}" name="${name%%/*}" name="${name##*@}"
    case "$name" in "" | localhost* | 127.*) ;; *) printf '%s\t%s\n' "$name" '[#4]' "${name%:*}" '[#4]' ;; esac
  done
}
names | awk -F '\t' '$1 != "" && $1 != "/" { print length($1) "\t" $0 }' | sort -rn | cut -f2- > "$work/names"
# the addresses that the product itself knows: no one's own
grep -rhoE --include '*.sh' --include '*.yaml' --include '*.lock' --exclude-dir .local "[a-z][a-z0-9+]*://[^][/[:space:]\"'\`<>(){}\$\\]+" \
  scripts deploy 2> /dev/null | sort -u > "$work/known"
# and the names of its images, which are written without a scheme
sed -n 's/^\([^#[:space:]][^[:space:]]*\):[^:[:space:]]*[[:space:]].*/\1/p' deploy/images.lock 2> /dev/null | sort -u > "$work/images"
clean() { # what was read, without them: plain text for awk, no pattern
  awk -F '\t' -v secrets="$work/secrets" -v names="$work/names" -v known="$work/known" \
    -v images="$work/images" '
    BEGIN {
      while ((getline line < secrets) > 0) secret[++n] = line
      while ((getline line < names) > 0) { split(line, part, "\t"); name[++m] = part[1]; as[m] = part[2] }
      while ((getline line < known) > 0) ours[line] = 1
      while ((getline line < images) > 0) image[line] = 1
    }
    function put(text, old, new, whole,   at, out, end) { # whole: not as a part of a longer word
      while ((at = index(text, old)) > 0) {
        end = at + length(old)
        if (whole && ((at > 1 && substr(text, at - 1, 1) ~ /[A-Za-z0-9_]/) || substr(text, end, 1) ~ /[A-Za-z0-9_]/))
          out = out substr(text, 1, end - 1)
        else out = out substr(text, 1, at - 1) new
        text = substr(text, end)
      }
      return out text
    }
    function places(text,   out, scheme, all) { # an address on a server that is not one of those
      while (match(text, /[A-Za-z][A-Za-z0-9+.-]*:\/\/[^\/ \t"\047`<>,;)]+/)) {
        all = substr(text, RSTART, RLENGTH)
        scheme = substr(all, 1, index(all, "://") + 2)
        out = out substr(text, 1, RSTART - 1)
        text = substr(text, RSTART + RLENGTH)
        sub(/^.*@/, "", all); if (index(all, "://") == 0) all = scheme all
        if (!(all in ours) && all !~ /:\/\/(localhost|127\.0\.0\.1|\[#)/) all = scheme "[#4]"
        out = out all
      }
      return out text
    }
    function pictures(text,   out, all, host, plain) { # an image that is not one of those: its
      # name says whose registry it is in, or whose corner of a public one
      while (match(text, /[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]+)?\/[^ \t"\047`<>,;@]+(@sha256)?:/)) {
        all = substr(text, RSTART, RLENGTH)
        host = substr(all, 1, index(all, "/") - 1)
        plain = all
        sub(/(@sha256)?:$/, "", plain); sub(/^docker\.io\/(library\/)?/, "", plain)
        if ((host ~ /[.:]/ || all ~ /@sha256:$/) && !(plain in image) && substr(text, 1, RSTART - 1) !~ /[\/.~_\]]$/)
          all = "[#4]" (all ~ /@sha256:$/ ? "@sha256:" : ":")
        out = out substr(text, 1, RSTART - 1) all
        text = substr(text, RSTART + RLENGTH)
      }
      return out text
    }
    {
      line = $0
      for (i = 1; i <= n; i++) line = put(line, secret[i], "[#1]", length(secret[i]) < 6)
      for (i = 1; i <= m; i++) line = put(line, name[i], as[i], 1)
      print pictures(places(line))
    }' \
    | sed -E -e 's#(gh[a-z]_|github_pat_|glpat-|hvs\.|sk-)[A-Za-z0-9_-]{8,}#[\#1]#g'
}
first() { "$@" 2> /dev/null | head -1; }

# --- what is in it -----------------------------------------------------------------------
{
  echo "swarm report, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "== the system"
  uname -srm
  [ ! -r /etc/os-release ] || sed -n 's/^PRETTY_NAME="\{0,1\}\([^"]*\).*/\1/p' /etc/os-release
  [ "$(uname -s)" != Darwin ] || echo "macOS $(first sw_vers -productVersion), $(first sysctl -n machdep.cpu.brand_string)"
  echo "$(getconf _NPROCESSORS_ONLN 2> /dev/null || echo '?') processors"
  echo
  echo "== versions"
  echo "swarm $(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)"
  if [ -e .git ]; then
    echo "commit $(git rev-parse HEAD 2> /dev/null), $(git status --porcelain 2> /dev/null | grep -c .) changed file(s)"
  else echo "not a git checkout"; fi
  first git --version
  first make --version
  echo "bash $BASH_VERSION"
  first curl --version | cut -d' ' -f1,2
  first "${RUNTIME:-no-runtime}" --version
  echo "compose $(first "${RUNTIME:-no-runtime}" compose version --short)"
  echo
  echo "== make doctor"
  ./scripts/doctor.sh 2>&1
  echo
  echo "== what runs"
  if [ -z "$RUNTIME" ] || ! "$RUNTIME" info > /dev/null 2>&1; then echo "no container runtime answers"
  else
    # further repositories' services are repo-<name>-…: counted, not named
    "$RUNTIME" ps -a --filter label=com.docker.compose.project=deploy \
      --format '{{.Label "com.docker.compose.service"}}: {{.Status}}' \
      | sed -E 's/^repo-.*-(agent|actions-runner|gate-checker|gate-sandbox):/of a further repository, \1:/' | sort | grep . \
      || echo "nothing is started"
    echo
    echo "== the images and the models"
    ./scripts/images.sh verify 2>&1 || true
    for image in "$AGENT_TAG" "$INGEST_TAG"; do
      built="$("$RUNTIME" image inspect --format 'of {{.Created}}, {{.Id}}' "$image" 2> /dev/null)" || built="is not built"
      echo "$image $built"
    done
  fi
  echo
  echo "== the model"
  echo "$(model_now architect), MODEL_SERVER=$(chosen MODEL_SERVER | grep . || echo 'not chosen yet')"
  if [ -s "$LOCAL/speed" ]; then
    read -r prompt output mode < "$LOCAL/speed"
    echo "measured: $prompt prompt and $output output tokens a second (${mode:-?})"
  else echo "its speed was not measured: make start"; fi
  echo
  echo "== settings in deploy/.env, by name"
  # only names that the product knows: a line may be a part of somebody's key
  grep -rhoE --include '*.sh' --include '*.yaml' --include '*.mk' --include Makefile --include .env.example --include '*.py' \
    --exclude-dir .local '[A-Z][A-Z0-9_]{2,}' .env.example Makefile mk scripts deploy agent ingest 2> /dev/null | sort -u > "$work/ours"
  sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=.*( # make start)$/\2 (written by make start)/p; t
    s/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=.*/\2/p' deploy/.env 2> /dev/null | sort -u > "$work/set"
  awk 'NR == FNR { ours[$1] = 1; next } $1 in ours { print; n++; next } { other++ }
    END { if (!n) print "none that the swarm knows"; if (other) print "and " other " that it does not know" }' "$work/ours" "$work/set"
  echo
  echo "== the last make selftest"
  if [ -s "$LOCAL/selftest/result" ]; then cat "$LOCAL/selftest/result"
  else echo "it was not run: make selftest"; fi
  echo
  echo "Left out: [#1] a secret, [#2] this machine or its user, [#3] a repository, [#4] a server or a"
  echo "proxy, [#5] the folder of this swarm, [#6] the folder of another one"
} 2>&1 | clean > "$work/report"

! grep -qFf "$work/long" "$work/report" || [ ! -s "$work/long" ] || die "a secret would be in it: nothing was written"
cat "$work/report" > "$LOCAL/report.txt"
say "written: $here/$LOCAL/report.txt"
say "no secret, repository or task is in it; read it before you send it"
