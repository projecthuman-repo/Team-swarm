#!/usr/bin/env bash
# Where a repository comes from, and how this machine's own login reads and writes it
# (lane C, C2 and C3). Sourced by scripts/product_lib.sh; works with bash 3.2.
#
# No credential is asked for, printed or stored: git is run with the helpers, keys and
# agents it is set up with here, or with `gh`'s own login, and never at a prompt.
BRANCHES="$LOCAL/branch"     # <name>: the branch of the checkout it was added from
SOURCE_AT="$LOCAL/source-at" # <name>: the source's commit that was brought in last
SETTLED_BY_HAND="$LOCAL/settled" # <name>: the commits a human made of a conflict, for `make sync`
OFFERED="$LOCAL/offered" # <name>: the commits `make sync` put on sync/main and sync/integration
# who commits in the copy: the swarm's accounts there, under the addresses they are made with
OURS='@(swarm|swarm\.local|noreply\.localhost)$'

# run from a hook of git's, or by an alias, these would send every git here to that repository
while IFS= read -r one; do
  case "$one" in "" | GIT_CONFIG*) ;; *) unset "$one" ;; esac
done <<< "$(git rev-parse --local-env-vars 2> /dev/null)"

is_address() { # an address git reads over a network, not a folder here, nor an option of git's
  case "$1" in
    -*) return 1 ;;
    http://* | https://* | ssh://*) ;;
    *://*) return 1 ;;
    *@*:*) [ ! -e "$1" ] ;;
    *) return 1 ;;
  esac
}
shown() { # $1 = address: without the user in it, for people to read
  case "$1" in
    *://*@*)
      local rest="${1#*://}" host
      host="${rest%%/*}"
      echo "${1%%://*}://${host##*@}${rest#"$host"}" ;;
    *) echo "$1" ;;
  esac
}
secret_in() { # $1 = address: is there a password or a token where its user stands?
  local user
  case "$1" in *://*) user="${1#*://}" user="${user%%/*}" ;; *) return 1 ;; esac
  case "$user" in *@*) user="${user%@*}" ;; *) return 1 ;; esac
  case "$1 $user" in
    *" "*:* | *" "gh[a-z]_* | *" github_pat_"* | *" glpat-"*) return 0 ;;
    http*) [ "${#user}" -gt 39 ] ;; # longer than a name is on GitHub
    *) return 1 ;;
  esac
}
OWN_GIT_IN="" # a checkout whose own settings of ssh and of logins count
ssh_command() { # the ssh this machine's git uses, told never to ask
  local cmd="${GIT_SSH_COMMAND:-}"
  [ -n "$cmd" ] || cmd="$(git -C "${OWN_GIT_IN:-.}" config --get core.sshCommand 2> /dev/null)" || cmd="${GIT_SSH:-ssh}"
  case "${cmd%% *}" in
    ssh | */ssh | ssh.exe | */ssh.exe) cmd="$cmd -o BatchMode=yes -o ConnectTimeout=30" ;;
  esac
  echo "$cmd"
}
settings_there() { # of OWN_GIT_IN, for as_checkout. Not written there: inside of `<( )` bash 3.2
  # takes the `)` of a pattern for its end, and the quote of a comment for one that begins
  case "$1" in *credential*) git -C "$OWN_GIT_IN" config -z --get-regexp '^credential\.' 2> /dev/null ;; esac
  # a proxy, a certificate, a login in a header; this user's own are read by git itself
  git -C "$OWN_GIT_IN" config --local --includes -z --get-regexp '^http\.' 2> /dev/null
}
as_checkout() { # $1 = credential or http, $2… = git's words: with those settings of OWN_GIT_IN,
  # which stand in its own file or in one that it includes; through the environment, since
  # a helper's line may hold anything
  local n="${GIT_CONFIG_COUNT:-0}" kinds="$1" one nl="
"
  shift
  if [ -n "$OWN_GIT_IN" ]; then
    case "$kinds" in *credential*) # its list, not one more
      export "GIT_CONFIG_KEY_$n=credential.helper" "GIT_CONFIG_VALUE_$n="
      n=$((n + 1)) ;;
    esac
    while IFS= read -r -d '' one; do
      export "GIT_CONFIG_KEY_$n=${one%%"$nl"*}" "GIT_CONFIG_VALUE_$n=${one#*"$nl"}"
      n=$((n + 1))
    done < <(settings_there "$kinds")
    export "GIT_CONFIG_COUNT=$n"
  fi
  exec git "$@"
}
at_home() { # $1 = address: AT_HOME, the words that make it git's remote `swarm-home`. To look,
  # to read, to push and to name it by, all alike: an address alone goes elsewhere than a remote
  # (pushInsteadOf, an includeIf that asks which remotes there are)
  AT_HOME=(-c "remote.swarm-home.url=$1" -c "remote.swarm-home.pushurl=$1")
}
goes_to() { # $1 = address: what this machine's git makes of it (url.<base>.insteadOf). Not
  # asked in the swarm's own checkout, whose rules do not hold where it is read and written
  local AT_HOME
  at_home "$1"
  git -C / "${AT_HOME[@]}" ls-remote --get-url swarm-home 2> /dev/null || echo "$1"
}
host_in() { # $1 = address: its server
  local host="${1#*://}"
  host="${host%%/*}"
  lower "${host##*@}"
}
only_for() { # $1 = address: gh hands a token for a company's server, out of this shell, to
  # whatever host it is asked about. It is for the one that GH_HOST or GITHUB_HOST names
  local one
  for one in "$(chosen GH_HOST)" "$(chosen GITHUB_HOST)"; do
    [ "$(host_in "$1")" != "$(lower "$one")" ] || return 0
  done
  unset GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN
}
# own_git <address> <git's words…>: standard output is git's; what it complained of is in
# OWN_ERR, whole in OWN_SAID, so not to be called in $( ). For http(s): without a login, as a public repository
# is read; with git's own; with gh's. Any other failure than a refused login ends it
OWN_ERR="" OWN_SAID="" OWN_REFUSED=""
own_git() {
  local address="$1" login gh err said
  shift
  err="$(mktemp)" OWN_ERR="" OWN_SAID="" OWN_REFUSED=""
  for login in nobody git gh; do
    gh=""
    case "$login $address" in
      "nobody http"* | "git "*) ;;
      "gh http"*) gh="$(command -v gh)" || continue ;;
      *) continue ;;
    esac
    (
      # never at a prompt or in a window, and not for ever at a server that says nothing
      export GIT_ASKPASS="" SSH_ASKPASS="" GIT_TERMINAL_PROMPT=0 LC_ALL=C
      GIT_SSH_COMMAND="$(ssh_command)" && export GIT_SSH_COMMAND
      git config --get http.lowSpeedTime > /dev/null 2>&1 \
        || export GIT_HTTP_LOW_SPEED_LIMIT="${GIT_HTTP_LOW_SPEED_LIMIT:-1}" GIT_HTTP_LOW_SPEED_TIME="${GIT_HTTP_LOW_SPEED_TIME:-300}"
      case "$login" in
        nobody) as_checkout http -c credential.helper= "$@" ;;
        git) as_checkout "credential http" "$@" ;;
        gh) only_for "$(goes_to "$address")"
          as_checkout http -c credential.helper= -c "credential.helper=!'$gh' auth git-credential" "$@" ;;
      esac
    ) 2> "$err" && { rm -f "$err"; OWN_ERR=""; return 0; }
    said="$(grep -E '^(fatal|error|remote|ERROR|ssh|git@|Host key|Permission| !)' "$err" | tail -3 | tr '\n' ' ')"
    [ -n "$said" ] || said="$(tail -1 "$err")"
    # git names the address it used, which insteadOf may have given a login
    said="$(sed 's,//[^/ ]*@,//,g' <<< "$said")"
    # what a server said to a login is worth more than that there was none to try next
    if [ -z "$OWN_ERR" ] || ! grep -q 'could not read \(Username\|Password\)' <<< "$said"; then
      OWN_ERR="$said" OWN_SAID="$(sed 's,//[^/ ]*@,//,g' "$err" | tail -30)"
    fi
    grep -qiE 'could not read|authentication failed|not found|access denied|denied to|returned error: 40[134]|forbidden' "$err" || { OWN_REFUSED=""; break; }
    OWN_REFUSED=yes
  done
  rm -f "$err"
  return 1
}
no_login() { # $1 = address: why it could not be read, and what else there is to try
  local https="" company="" at
  at="$(goes_to "$1")" # a rule of git's may read an https address by SSH, where gh has no say
  case "$1" in
    http*)
      # gh would have had one, for whatever server it is
      if [ "${at#http}" != "$at" ] && [ -n "$OWN_REFUSED" ] && [ -n "${GH_ENTERPRISE_TOKEN:-}${GITHUB_ENTERPRISE_TOKEN:-}" ] \
        && [ -z "$(chosen GH_HOST)$(chosen GITHUB_HOST)" ] && command -v gh > /dev/null; then
        company="$(host_in "$at")"
        case "$company" in github.com | *.ghe.com) company="" ;; esac
      fi ;;
    *) ! command -v gh > /dev/null || https="$(web_of "$1")" ;;
  esac
  [ -z "$https" ] || https=". The login of gh reads https addresses alone: $https.git"
  [ -z "$company" ] || https=". GH_ENTERPRISE_TOKEN of this shell was not used: if it is for $company, say so with GH_HOST=$company in deploy/.env"
  echo "(${OWN_ERR% })$https"
}
pushes_to() { # $1 = address: where this machine's git takes a push to it
  local at to
  at="$(mktemp -d)"
  git init -q "$at" && git -C "$at" config remote.home.url "$1"
  to="$(git -C "$at" remote get-url --push home)"
  [ "$to" != "$(git -C "$at" remote get-url home)" ] || to="$1" # read and written alike
  rm -rf "${at:?}"
  echo "${to:-$1}"
}
home_of() { # $1 = name: the address of its home: SRC itself, or where that checkout pushes to
  local from home
  from="$(source_of "$1")" home="$from"
  if is_address "$from"; then # git may be told to push elsewhere than it reads (pushInsteadOf)
    home="$(pushes_to "$from")"
  else
    [ -z "$(git -C "$from" rev-parse --show-prefix 2> /dev/null || echo none)" ] || die "$from is no checkout any more"
    home="$(git -C "$from" remote get-url --push origin 2> /dev/null)" \
      || die "$from has no remote named origin, so its work has no home but that folder: make results REPO=$1"
  fi
  ! secret_in "$home" || die "where $(shown "$from") is pushed to has a password or a token in its address, and none is taken. Let git keep it: a credential helper, or gh auth login"
  is_address "$home" || die "the home of $from is $(shown "$home"), not an address on a server: make results REPO=$1"
  echo "$home"
}
web_of() { # $1 = address: the repository's page, or nothing
  local host path="$1" scheme=https real
  case "$1" in
    http://*) scheme=http path="${1#http://}" ;;
    https://*) path="${1#https://}" ;;
    ssh://*) path="${1#ssh://}" ;;
    *) path="${1/://}" ;; # user@host:owner/name
  esac
  host="${path%%/*}" path="${path#*/}" host="${host##*@}"
  case "$1" in
    http*) ;;
    *)
      host="${host%%:*}"
      # a name that ~/.ssh/config gives a meaning to; without ssh, one with a dot is a host
      real="$(ssh -G -- "$host" 2> /dev/null | sed -n 's/^hostname //p')"
      case "${real:-$host}" in *.*) host="${real:-$host}" ;; *) host="" ;; esac
      # where they take SSH on port 443
      case "$host" in ssh.github.com) host=github.com ;; altssh.gitlab.com) host=gitlab.com ;; altssh.bitbucket.org) host=bitbucket.org ;; esac
      ;;
  esac
  host="$(lower "$host")"
  path="${path#/}" path="${path%/}" path="${path%.git}"
  [ -z "$host" ] || echo "$scheme://$host/$path"
}
note_source() { # $1 = name, $2 = the path or address. For a path, the branch that is
  # checked out there is the one `make sync` follows (none is: it asks), for an address the
  # default branch there; one noted before for the same source stays
  local branch same=""
  [ "$(cat "$LOCAL/repos/$1" 2> /dev/null)" != "$2" ] || same=1
  if ! is_address "$2"; then
    if [ -z "$same" ] || [ ! -e "$BRANCHES/$1" ]; then
      mkdir -p "$BRANCHES"
      branch="$(git -C "$2" symbolic-ref -q --short HEAD || true)"
      if [ -n "$branch" ]; then printf '%s\n' "$branch" > "$BRANCHES/$1"; else rm -f "${BRANCHES:?}/${1:?}"; fi
    fi
  elif [ -z "$same" ]; then rm -f "${BRANCHES:?}/${1:?}"; fi
  [ -n "$same" ] || rm -f "${SOURCE_AT:?}/${1:?}" "${SETTLED_BY_HAND:?}/${1:?}" "${OFFERED:?}/${1:?}"
  mkdir -p "$LOCAL/repos"
  printf '%s\n' "$2" > "$LOCAL/repos/$1"
}
note_commit() { mkdir -p "$SOURCE_AT"; echo "$2" > "$SOURCE_AT/$1"; } # $1 = name, $2 = the source's commit
source_of() { cat "$LOCAL/repos/$1" 2> /dev/null || true; } # $1 = name
copy_url() { echo "http://localhost:3000/$(active_owner)/$(active_repo).git"; }
as_admin() { # git on the copy in the local Forgejo; the token goes in through the environment
  GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=http.extraHeader \
    GIT_CONFIG_VALUE_0="Authorization: token $(cat "$SECRETS/swarm-admin.token")" \
    GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null \
    no_proxy=localhost NO_PROXY=localhost GIT_TERMINAL_PROMPT=0 GIT_LFS_SKIP_SMUDGE=1 git "$@"
}
clone_copy() { # $1 = folder: the copy, every branch, with files as they are in it: neither
  # this machine's settings nor the repository's attributes change a line's end on the way;
  # and no hook of this machine's stands in what is read and merged there
  as_admin clone -q --origin origin --no-checkout --no-tags "$(copy_url)" "$1" \
    && git -C "$1" config core.autocrlf false && git -C "$1" config core.hooksPath /dev/null \
    && mkdir -p "$1/.git/info" \
    && echo '* -text -filter -ident -working-tree-encoding' > "$1/.git/info/attributes"
}
plain_git() { # git without this machine's settings: a merge comes out the same everywhere
  GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_LFS_SKIP_SMUDGE=1 \
    git -c core.hooksPath=/dev/null -c commit.gpgsign=false -c gc.auto=0 -c core.quotePath=false \
    -c user.name=swarm-admin -c user.email=swarm-admin@swarm.local "$@"
}
# scripts/forgejo_sync.py as the administrator: the token first, then the text on standard
# input, if there is one
sync_admin() {
  { cat "$SECRETS/swarm-admin.token"; [ -t 0 ] || cat; } | in_image "$AGENT_TAG" python scripts/forgejo_sync.py "$@"
}
