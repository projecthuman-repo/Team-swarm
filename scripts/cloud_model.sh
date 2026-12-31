#!/usr/bin/env bash
# `make cloud-model up|status|down` (PHC-fit round, A3; docs/CLOUD.md): a machine for a model
# that this one cannot hold, for a few hours and within limits you set.
#   up      MODEL=<name in make models> [CLOUD=machine|codespace|<a file of deploy/.local/cloud>]
#   status  everything `up` made, its hours and what they cost so far
#   down    deletes it and looks whether it is gone; this machine's own settings come back
# Nothing is made unless a limit is set and the estimate fits it: CLOUD_BUDGET_USD for machines
# with a price, CLOUD_CORE_HOURS for codespaces, both 0 as shipped. No payment method is ever
# added and no spending limit raised. Works with bash 3.2.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=cloud-model
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
MADE="$LOCAL/cloud" # <name>: kind, id, type, begun, ended, rate (micro-dollars or cores an hour), hours
KEPT="$LOCAL/cloud/settings" # what deploy/.env had before
LOCK="$MADE/lock"            # one `up` or `down` at a time; its pid
SPACE="" ADDRESS=""          # a name like these in the shell is not meant
shopt -u patsub_replacement 2> /dev/null || true # bash 5.2: an & in a cloud's word is an &
set_or() { local v; v="$(chosen "$1")"; echo "${v:-$2}"; }
whole() { [[ "$2" =~ ^(0|[1-9][0-9]{0,3})$ ]] || die "$1=$2: a whole number, at most 9999"; }
money() { awk -v m="$1" 'BEGIN { printf "%.2f", m / 1e6 }'; }
micro() { # $1 = dollars: in millionths
  [[ "$1" =~ ^[0-9]{1,6}(\.[0-9]{1,6})?$ ]] || die "$2=$1: dollars, as 5 or 2.50"
  awk -v d="$1" 'BEGIN { printf "%.0f", d * 1e6 }'
}
made() { [ ! -d "$MADE" ] || (cd "$MADE" && ls -1 2> /dev/null | grep '^swarm-model-'); }
get() { sed -n "s/^$2=//p" "$MADE/$1" 2> /dev/null | tail -1; } # $1 = machine, $2 = key
note() { echo "$2=$3" >> "$MADE/$1" || echo "$ME: $MADE/$1 cannot be written: note $2=$3" >&2; }
last() { tail -1 "$LOGS/$1.log" 2> /dev/null | printable; } # what a cloud said, for a terminal
used() { # $1 = machine: seconds since it was made, to its end where it has one, or to where it
  # has stopped by itself: a codespace, and a machine that its cloud deletes
  local end took most
  end="$(get "$1" ended)"
  took=$((${end:-$(date +%s)} - $(get "$1" begun)))
  most=$(($(get "$1" hours) * 3600 + $(get "$1" idle | grep . || echo 0) * 60))
  [ "$took" -ge 0 ] || took="$most" # the clock went back: all it could use
  [ -z "$(get "$1" ends)" ] || [ "$took" -le "$most" ] || took="$most"
  echo "$took"
}
spent() { # $1 = machine: millionths of a dollar, or of a core hour, so far; begun minutes count
  echo $((($(used "$1") + 59) / 60 * $(get "$1" rate) / 60))
}
spent_all() { # $1 = priced | cores
  local one sum=0
  while IFS= read -r one; do
    [ -z "$one" ] || [ "$(get "$one" unit)" != "$1" ] || sum=$((sum + $(spent "$one")))
  done <<< "$(made)"
  echo "$sum"
}
numbers() { # of <type> and three numbers, those that are: the shell counts with them
  awk -F '\t' '$1 != "" && $2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ && $4 ~ /^[0-9]+$/ && $4 > 0 && length($2 $3 $4) < 30 && length($4) < 12'
}
an_id() { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._:/-]*$ ]]; } # and no option of a cloud's command
an_address() { [[ "$1" =~ ^[A-Za-z0-9_][A-Za-z0-9._-]*@[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]{1,5})?$ ]]; }

# --- a cloud described by a file ------------------------------------------------------------
template() { # $1 = CLOUD -> TEMPLATE, its file; 1 = there is none
  [[ "$1" =~ ^[a-z0-9][a-z0-9-]*$ ]] || return 1
  TEMPLATE="$LOCAL/cloud/$1.toml"
  [ -f "$TEMPLATE" ] || TEMPLATE="deploy/cloud/$1.toml"
  [ -f "$TEMPLATE" ]
}
whole_template() { # every command is there before anything is made with one of them
  local one
  for one in create address delete list; do
    grep -q "^$one *= *\[[^']*\] *$" "$TEMPLATE" || die "$TEMPLATE has no \`$one\`, a list on one line of words in double quotes"
  done
}
by_template() { # $1 = create|address|delete|list; {words} from NAME_ TYPE_ ID_ HOURS IDLE PUBLIC
  local word line cmd=()
  line="$(sed -n "s/^$1 *= *\[\(.*\)\] *$/\1/p" "$TEMPLATE" | head -1)"
  [ -n "$line" ] || return 2
  while IFS= read -r word; do
    word="${word//\{name\}/$NAME_}" word="${word//\{type\}/${TYPE_:-}}" word="${word//\{id\}/${ID_:-}}"
    word="${word//\{hours\}/${HOURS:-}}" word="${word//\{minutes\}/${IDLE:-}}" word="${word//\{public_key\}/${PUBLIC:-}}"
    cmd+=("$word")
  done <<< "$(grep -o '"[^"]*"' <<< "$line" | sed 's/^"//; s/"$//')"
  "${cmd[@]}" < /dev/null
}
template_machines() { # type <tab> gpu_mb <tab> memory_mb <tab> micro-dollars an hour
  awk '
    function put() {
      if (t != "" && g ~ /^[0-9]+$/ && p ~ /^[0-9]+(\.[0-9]+)?$/) printf "%s\t%d\t%d\t%.0f\n", t, g, m, p * 1e6
      else if (t != "") print "cloud-model: " t " is left out: its gpu_mb or usd_per_hour is no number (as 1.90)" > "/dev/stderr"
      t = g = m = p = ""
    }
    /^\[\[machine\]\]/ { put(); next }
    { v = $0; sub(/^[^=]*= */, "", v); sub(/ *#.*/, "", v); gsub(/"/, "", v) }
    /^type *=/ { t = v } /^gpu_mb *=/ { g = v } /^memory_mb *=/ { m = v } /^usd_per_hour *=/ { p = v }
    END { put() }' "$TEMPLATE"
}

# --- a codespace, through the developer's own gh ----------------------------------------------
gh_ready() {
  command -v gh > /dev/null 2>&1 || die "gh is not installed: https://cli.github.com"
  gh auth status > /dev/null 2>&1 || die "gh is not signed in: gh auth login"
  SPACE_REPO="$(set_or CLOUD_CODESPACE_REPO "$(gh_home)")"
  [[ "$SPACE_REPO" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || die "CLOUD_CODESPACE_REPO=<owner/name>: whose codespace it is"
  LOGIN="$(gh_login)"
  [ -n "$LOGIN" ] || die "GitHub does not answer gh"
}
gh_login() { gh api user --jq .login 2> /dev/null; }
gh_home() { git remote get-url origin 2> /dev/null | sed -n 's#^.*github\.com[:/]\([^/]*/[^/]*\)$#\1#p' | sed 's/\.git$//'; }
gh_machines() { # type <tab> 0 <tab> memory in MiB <tab> cores in millionths
  gh api "repos/$SPACE_REPO/codespaces/machines" --jq '.machines[] | [.name, 0, (.memory_in_bytes / 1048576 | floor), .cpus * 1000000] | @tsv' 2> /dev/null
}
bridge() { # where a container of ours reaches this machine, and nobody else does
  if is_mac; then echo localhost; return; fi
  { "$RUNTIME" network inspect bridge || "$RUNTIME" network inspect podman; } 2> /dev/null \
    | sed -n 's/.*"[Gg]ateway": *"\([0-9.]*\)".*/\1/p' | head -1
}
hold_tunnel() { # $1 = machine: gh's own tunnel to its codespace, kept up by a process of ours
  # `gh codespace ssh` starts a codespace that has stopped, and may keep one awake. So the
  # tunnel comes again only while GitHub calls it Available and its timer (deploy/cloud/watch.sh)
  # has not stopped it, and it ends with the hours the codespace was given
  local said="$LOGS/cloud-tunnel.log" at
  at="$(bridge)"
  mkdir -p "$LOGS"
  : > "$said"
  # shellcheck disable=SC2016 # $1 to $4 are for that shell
  nohup bash -c ': swarm-cloud-tunnel # tunnel_is_up knows it by this, early: ps may cut the line
    while left=$(($4 - $(date +%s))) && [ "$left" -gt 0 ]; do
      case "$(gh codespace list --limit 100 --json name,state --jq ".[] | select(.name == \"$1\") | .state")" in
        Available)
          gh codespace ssh -c "$1" -- -T -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
            -L "$2:11435:127.0.0.1:11434" "end=\$((\$(date +%s) + $left)); while [ ! -e ~/.swarm-model/stopped ] && [ \$(date +%s) -lt \$end ]; do sleep 5; done; echo swarm-model-stopped"
          ! grep -q "^swarm-model-stopped" "$3" || exit 0 ;;
        Shut* | Archived | Deleted | Failed) exit 0 ;;
      esac
      sleep "${CLOUD_AGAIN_S:-10}"
    done' tunnel "$(get "$1" id)" "$at" "$said" "$(($(get "$1" begun) + $(get "$1" hours) * 3600))" > "$said" 2>&1 3>&- < /dev/null &
  note "$1" tunnel "$!"
}
tunnel_is_up() { # $1 = machine: the process that hold_tunnel started runs
  local pid
  pid="$(get "$1" tunnel)"
  [ -n "$pid" ] || return 1
  case "$(ps -ww -o args= -p "$pid" 2> /dev/null)" in *swarm-cloud-tunnel*) ;; *) return 1 ;; esac
}
drop_tunnel() { # $1 = machine: only the process that hold_tunnel started, and what it started
  tunnel_is_up "$1" || return 0
  # shellcheck disable=SC2046 # process ids
  kill "$(get "$1" tunnel)" $(pgrep -P "$(get "$1" tunnel)") 2> /dev/null
}

# --- a command on the machine that was made ------------------------------------------------------
far() { # $1 = a command there, $2 = the file for its standard input
  if [ -n "${SPACE:-}" ]; then gh codespace ssh -c "$SPACE" "$1" < "${2:-/dev/null}"
  else MODEL_SSH="$ADDRESS" ./scripts/model_remote.sh run "$1" "${2:-/dev/null}"; fi
}
set_timer() { # $1 = codespace | machine. It is trusted when it says that it watches, not before
  for _ in $(seq "${CLOUD_WAIT:-60}"); do # one that was just made answers after a while
    # its hours are counted from when it was asked for: what is over is told
    ! far "mkdir -p ~/.swarm-model && cd ~/.swarm-model && rm -f watch.log stopped && cat > watch.sh || exit 1
      (\$(command -v setsid) nohup sh watch.sh $HOURS $IDLE $1 $(used "$NAME_") > /dev/null 2>&1 < /dev/null &)
      for i in 1 2 3 4 5 6 7 8 9 10; do ! grep -q watching watch.log 2> /dev/null || exit 0; sleep 1; done
      cat watch.log >&2; exit 1" deploy/cloud/watch.sh > "$LOGS/cloud-watch.log" 2>&1 || return 0
    ! grep -q 'cannot stop' "$LOGS/cloud-watch.log" || return 1
    sleep "${CLOUD_LOOK_S:-5}"
  done
  return 1
}
model_server_there() { # its installation takes some minutes on a machine that has none
  say "waiting for the model server there"
  far "for i in \$(seq ${CLOUD_WAIT:-90}); do ! curl -sf -m 5 -o /dev/null http://127.0.0.1:11434/api/version || exit 0; sleep ${CLOUD_LOOK_S:-10}; done
    tail -3 ~/.swarm-model/install.log ~/.swarm-model/ollama.log >&2; exit 1" > "$LOGS/cloud-ollama.log" 2>&1
}

# --- the settings of this machine ----------------------------------------------------------------
OURS="MODEL_SERVER MODEL_SSH MODEL_SERVER_HOST MODEL_SERVER_PORT OLLAMA_API_BASE MODEL_WAIT AIDER_MODEL AIDER_EDITOR_MODEL MODEL_PROFILES OLLAMA_CONTEXT_LENGTH"
keep() { # deploy/.env's lines for them, once
  [ ! -e "$KEPT" ] || return 0
  local name
  { mkdir -p "$MADE" && : > "$KEPT.new"; } || return 1
  for name in $OURS; do
    grep -E "^[[:space:]]*(export[[:space:]]+)?$name[[:space:]]*=" deploy/.env 2> /dev/null >> "$KEPT.new"
  done
  mv "$KEPT.new" "$KEPT"
}
give_back() { # as they were
  [ -e "$KEPT" ] || return 0
  local name
  for name in $OURS; do ! in_env_file "$name" || drop_setting "$name"; done
  forget_limits
  rm -f "${LOCAL:?}/speed"
  [ -z "$(tail -c 1 deploy/.env 2> /dev/null)" ] || echo >> deploy/.env
  cat "$KEPT" >> deploy/.env && rm -f "${KEPT:?}"
}

# --- up ----------------------------------------------------------------------------------------------
at_work() { kill -0 "$(cat "$LOCK/pid" 2> /dev/null || echo 0)" 2> /dev/null; }
one_at_a_time() { # two would each find the limit free, or one delete what the other makes
  mkdir -p "$MADE" 2> /dev/null || die "$MADE cannot be made: nothing was made"
  if ! mkdir "$LOCK" 2> /dev/null; then
    ! at_work || die "another make cloud-model is at work here (Ctrl-C there ends it, and deletes what it made)"
    # one whose process is gone was left by a kill; of two that find it one alone can move it
    mv "$LOCK" "$LOCK.$$" 2> /dev/null && rm -f "${LOCK:?}.$$/pid" && rmdir "$LOCK.$$"
    mkdir "$LOCK" 2> /dev/null || die "$LOCK is in the way: another make cloud-model is at work, or delete that folder"
  fi
  trap 'rm -f "${LOCK:?}/pid"; rmdir "$LOCK"' EXIT
  echo $$ > "$LOCK/pid" || die "$LOCK cannot be written: nothing was made"
}
up() {
  local row need best="" type gpu memory rate limit have total minutes cloud unit id="" rc ends
  need_started
  cloud="${CLOUD:-$(chosen CLOUD_PROVIDER)}"
  [ -n "${MODEL_TYPED:-}" ] || die "usage: make cloud-model up MODEL=<name in make models> CLOUD=machine|codespace|<a cloud of yours>"
  [ -n "$cloud" ] || die "CLOUD=machine (one you have), codespace, or a file of deploy/.local/cloud: docs/CLOUD.md"
  row="$(model_row "$MODEL_TYPED")"
  [ -n "$row" ] || die "no model $MODEL_TYPED here: make models"
  one_at_a_time
  [ ! -e "$KEPT" ] || [ -n "$(made | while read -r one; do [ -n "$(get "$one" ended)" ] || echo "$one"; done)" ] \
    || die "$(chosen MODEL_SSH) is connected: make cloud-model down first, which gives your own settings back"
  [ -z "$(made | while read -r one; do [ -n "$(get "$one" ended)" ] || echo "$one"; done)" ] \
    || die "one is there already: make cloud-model status, make cloud-model down"
  HOURS="$(set_or CLOUD_MAX_HOURS 2)" IDLE="$(set_or CLOUD_IDLE_MINUTES 30)"
  whole CLOUD_MAX_HOURS "$HOURS"; whole CLOUD_IDLE_MINUTES "$IDLE"
  [ "$HOURS" -ge 1 ] && [ "$IDLE" -ge 5 ] || die "CLOUD_MAX_HOURS from 1, CLOUD_IDLE_MINUTES from 5"

  if [ "$cloud" = machine ]; then # nothing is made, and nothing costs what it did not cost before
    ADDRESS="$(chosen CLOUD_SSH)"
    an_address "$ADDRESS" || die "CLOUD=machine needs CLOUD_SSH=<user>@<machine>[:<port>], one that you have"
    connect "$ADDRESS" "$row" "make start again, or make cloud-model down for your settings before"
    say "$ADDRESS is yours: no limit holds there and nothing stops it. make cloud-model down only disconnects it"
    return
  fi
  minutes=$((HOURS * 60))
  [[ "$(field "$row" ram_mb) $(field "$row" gpu_mb)" =~ ^[0-9]+\ [0-9]+$ ]] || die "$MODEL_TYPED has no gpu_mb and ram_mb in the catalogue: how large it is is not known"
  if [ "$cloud" = codespace ]; then
    gh_ready
    [ "$IDLE" -le 240 ] || die "CLOUD_IDLE_MINUTES: GitHub takes 240 at most"
    [ -n "$(bridge)" ] || die "this machine's containers have no bridge with an address: they could not reach a codespace"
    minutes=$((minutes + IDLE)) # GitHub's own stop, where the timer's is refused
    unit=cores need="$(field "$row" ram_mb)" limit="$(set_or CLOUD_CORE_HOURS 0)"
    whole CLOUD_CORE_HOURS "$limit"
    limit=$((limit * 1000000))
    [ "$limit" -gt 0 ] || die "off: CLOUD_CORE_HOURS is 0. Set how many core hours you allow (deploy/.env); a codespace of 16 cores uses 16 an hour"
    best="$(gh_machines | numbers | awk -F '\t' -v need=$((need + 2048)) '$3 >= need' | sort -t "$(printf '\t')" -k4,4n -k3,3n | head -1)"
    [ -n "$best" ] || die "no codespace of $SPACE_REPO holds $(field "$row" name), which needs $need MiB (gh api repos/$SPACE_REPO/codespaces/machines says which there are)"
  else
    template "$cloud" \
      || die "CLOUD=$cloud: machine, codespace, or a file deploy/.local/cloud/<name>.toml ($(ls "$LOCAL"/cloud/*.toml deploy/cloud/*.toml 2> /dev/null | sed 's/.*\///; s/\.toml//' | sort -u | tr '\n' ' '))"
    whole_template
    limit="$(micro "$(set_or CLOUD_BUDGET_USD 0)" CLOUD_BUDGET_USD)" || exit 1
    unit=priced need="$(field "$row" gpu_mb)"
    [ "$limit" -gt 0 ] || die "off: CLOUD_BUDGET_USD is 0. Set how many US dollars you allow in all (deploy/.env)"
    best="$(template_machines | numbers | awk -F '\t' -v need="$need" '$2 >= need' | sort -t "$(printf '\t')" -k4,4n | head -1)"
    [ -n "$best" ] || die "no machine in $TEMPLATE holds $(field "$row" name), which needs $need MiB of graphics memory, and has a price"
  fi
  IFS=$'\t' read -r type gpu memory rate <<< "$best"
  have="$(spent_all "$unit")" total=$((rate * minutes / 60))
  [[ "$have" =~ ^[0-9]+$ ]] || die "what was used before cannot be read ($MADE): nothing was made"
  if [ "$unit" = priced ]; then
    echo "machine:  $type, $gpu MiB of graphics memory, \$$(money "$rate") an hour"
    echo "estimate: \$$(money "$total") for $HOURS hour(s), and \$$(money "$have") used before; the limit is \$$(money "$limit") (CLOUD_BUDGET_USD)"
  else
    echo "machine:  a codespace $(printable <<< "$type") of $SPACE_REPO, $((rate / 1000000)) cores, $memory MiB of memory, no graphics card"
    echo "estimate: $(money "$total") core hours for $HOURS hour(s) and the $IDLE minutes after which GitHub stops it, and $(money "$have") used before; the limit is $((limit / 1000000)) (CLOUD_CORE_HOURS)"
  fi
  [ $((have + total)) -le "$limit" ] || die "that is over the limit: nothing was made. Fewer hours (CLOUD_MAX_HOURS), a smaller model, or another limit"

  mkdir -p "$LOGS"
  if [ "$unit" = priced ]; then
    PUBLIC="$(./scripts/model_remote.sh key | tail -1)"
    [ -s "$PUBLIC" ] || die "there is no key for it: nothing was made"
  fi
  NAME_="swarm-model-$(date +%s)-$$" TYPE_="$type" ends=yes
  [ "$unit" = cores ] || grep -q '^deletes_itself *= *true' "$TEMPLATE" || ends="" # then it counts on
  # what a broken pipe or a redirection would swallow is said on the terminal (undo)
  trap '' PIPE
  exec 3>&2
  # written before it is made: whatever happens next, status and down know of it
  printf 'kind=%s\nunit=%s\ntype=%s\nbegun=%s\nhours=%s\nmodel=%s\nlogin=%s\nidle=%s\nends=%s\nrate=%s\n' "$cloud" "$unit" "$type" \
    "$(date +%s)" "$HOURS" "$(field "$row" name)" "${LOGIN:-}" "$((minutes - HOURS * 60))" "$ends" "$rate" > "$MADE/$NAME_"
  [ "$(get "$NAME_" rate)" = "$rate" ] || die "$MADE/$NAME_ cannot be written: nothing was made"
  say "making $NAME_; make cloud-model down deletes it"
  trap 'undo "interrupted"' INT TERM HUP # until its timer runs nothing but this stops it
  if [ "$cloud" = codespace ]; then
    id="$(gh codespace create -R "$SPACE_REPO" -m "$type" -d "$NAME_" --idle-timeout "${IDLE}m" \
      --retention-period 24h --default-permissions 2> "$LOGS/cloud-create.log" | tail -1)"
    an_id "$id" || undo "gh made no codespace: $(last cloud-create)"
    note "$NAME_" id "$id"
    seen_there || undo "it is not in your list of codespaces"
    SPACE="$id"
    set_timer codespace || undo "its timer could not be set: $(last cloud-watch)"
  else
    id="$(by_template create 2> "$LOGS/cloud-create.log")"
    rc=$?
    id="$(tail -1 <<< "$id")"
    ! an_id "$id" || note "$NAME_" id "$id"
    [ "$rc" = 0 ] && an_id "$id" || undo "the machine was not made: $(last cloud-create)"
    seen_there || undo "it is not in the list of your cloud ($TEMPLATE, list)"
    ID_="$id"
    for _ in $(seq "${CLOUD_WAIT:-60}"); do
      ADDRESS="$(by_template address 2> /dev/null | tail -1)"
      [ -z "$ADDRESS" ] || break
      sleep "${CLOUD_LOOK_S:-5}"
    done
    an_address "$ADDRESS" || undo "it has no address of the form <user>@<machine>"
    note "$NAME_" address "$ADDRESS"
    set_timer machine || undo "its timer could not be set: $(last cloud-watch)"
    grep -q '^deletes_itself *= *true' "$TEMPLATE" \
      || say "warning: after $HOURS hour(s) the machine shuts itself down; whether your cloud then stops asking for money is yours to know ($TEMPLATE, deletes_itself)"
  fi
  say "$NAME_ stops by itself after $HOURS hour(s), and after $IDLE minutes without a request"
  model_server_there || undo "no model server came up there: $(last cloud-ollama)"
  trap - INT TERM HUP
  if [ "$cloud" = codespace ]; then
    hold_tunnel "$NAME_"
    connect_host "$(bridge)" "$row"
  else
    connect "$ADDRESS" "$row" "The machine is there and counts: make start again, or make cloud-model down"
  fi
  echo "make cloud-model status shows what it has used; make cloud-model down deletes it"
}
seen_there() { # the list shows it once: only then does its absence mean something later
  for _ in $(seq "${CLOUD_WAIT:-60}"); do
    if there "$NAME_"; then note "$NAME_" seen 1; return 0; fi
    sleep "${CLOUD_LOOK_S:-5}"
  done
  return 1
}
undo() { # it is half there: deleted, not left. It may be called while an output is redirected
  trap '' INT TERM HUP PIPE
  exec 2>&3
  echo "$ME: $1" >&2
  remove "$NAME_" || die "$NAME_ may still be there and cost: look at your cloud, then make cloud-model down"
  echo "$ME: nothing of $NAME_ is left at your cloud" >&2
  give_back
  exit 1
}
kept_or_die() { keep || die "$KEPT cannot be written: your settings stay as they are. make cloud-model down deletes what was made"; }
connect() { # $1 = user@address, $2 = the model's line, $3 = what to do where start fails
  kept_or_die
  put_setting MODEL_SERVER remote
  put_setting MODEL_SSH "$1"
  # those of a model server elsewhere: this one's is at 11434 there
  drop_setting MODEL_SERVER_HOST; drop_setting MODEL_SERVER_PORT; drop_setting OLLAMA_API_BASE
  choose "$2" "$3"
}
connect_host() { # $1 = where gh's tunnel ends on this machine, $2 = the model's line
  kept_or_die
  put_setting MODEL_SERVER host
  if [ "$1" = localhost ]; then put_setting MODEL_SERVER_HOST host.docker.internal; else put_setting MODEL_SERVER_HOST "$1"; fi
  put_setting MODEL_SERVER_PORT 11435
  put_setting OLLAMA_API_BASE "http://$1:11435"
  put_setting MODEL_WAIT 1
  choose "$2" "The codespace is there and counts: make start again, or make cloud-model down"
}
choose() { # $1 = the model's line, $2 = what to do where start fails
  local name
  # what this shell says of them would win over what is written here
  for name in $OURS; do unset "$name"; done
  put_setting AIDER_MODEL "ollama/$(field "$1" tag)"
  ! in_env_file AIDER_EDITOR_MODEL || put_setting AIDER_EDITOR_MODEL ""
  put_setting OLLAMA_CONTEXT_LENGTH "$(field "$1" window)"
  profiles
  echo "the model $(field "$1" name) works there from now on:"
  make --no-print-directory start || die "make start did not end well. $2"
}

# --- status and down ------------------------------------------------------------------------------------
listed() { # what the cloud says is there, one a line: its id, then its name; not 0 = nobody knows
  if [ "$(get "$1" kind)" = codespace ]; then
    # another login of gh's would see none of this one's
    [ "$(gh_login)" = "$(get "$1" login)" ] || return 2
    gh codespace list --limit 100 --json name,displayName --jq '.[] | .name + " " + .displayName' 2> "$LOGS/cloud-list.log"
  else by_template list 2> "$LOGS/cloud-list.log"; fi
}
there() { # $1 = machine: 0 = there (and FOUND its id), 1 = gone, 2 = nobody knows
  local all id rest
  NAME_="$1" ID_="$(get "$1" id)" TYPE_="$(get "$1" type)" FOUND=""
  [ "$(get "$1" kind)" = codespace ] || template "$(get "$1" kind)" || return 2
  all="$(listed "$1" | tr '\t\r' '  ')" || return 2 # pipefail: the list's own exit
  while read -r id rest; do
    [ -n "$id" ] || continue
    case " $id $rest " in *" $1 "*) FOUND="$id" ;; esac
    [ -z "$ID_" ] || [ "$id" != "$ID_" ] || FOUND="$id"
    [ -z "$FOUND" ] || an_id "$FOUND" || { FOUND=""; return 2; } # an option of the cloud's command
  done <<< "$all"
  [ -n "$FOUND" ]
}
status() {
  local one state rc any=""
  mkdir -p "$LOGS"
  while IFS= read -r one; do
    [ -n "$one" ] || continue
    any=1
    if [ -n "$(get "$one" ended)" ]; then state="deleted"
    elif [ -z "$(get "$one" seen)" ] && at_work; then state="is being made"
    else
      there "$one"
      rc=$?
      case "$rc" in
        0) state="is there" ;;
        1) state="is not in its cloud's list: make cloud-model down looks again and closes its line" ;;
        *) state="may be there: nobody could be asked" ;;
      esac
      if [ "$rc" = 0 ] && [ -n "$(get "$one" tunnel)" ] && ! tunnel_is_up "$one"; then
        if gh codespace list --limit 100 --json name,state --jq ".[] | select(.name == \"$(get "$one" id)\") | .state" 2> /dev/null | grep -q '^Available$'; then
          hold_tunnel "$one" # this machine was off
          state="$state; its tunnel had ended and is tried again"
        else state="is there and has stopped"; fi
      fi
    fi
    printf '%s  %s %s, %s, %s h of %s, ' "$one" "$(get "$one" kind)" "$(get "$one" type)" "$(get "$one" model)" \
      "$(awk -v s="$(used "$one")" 'BEGIN { printf "%.1f", s / 3600 }')" "$(get "$one" hours)"
    if [ "$(get "$one" unit)" = priced ]; then printf '$%s; ' "$(money "$(spent "$one")")"; else printf '%s core hours; ' "$(money "$(spent "$one")")"; fi
    echo "$state"
  done <<< "$(made)"
  [ -n "$any" ] || echo "make cloud-model up has made nothing"
  echo "in all: \$$(money "$(spent_all priced)") of \$$(money "$(micro "$(set_or CLOUD_BUDGET_USD 0)" CLOUD_BUDGET_USD)") (CLOUD_BUDGET_USD), $(money "$(spent_all cores)") of $(set_or CLOUD_CORE_HOURS 0) core hours (CLOUD_CORE_HOURS), by this machine's clock and the prices of the day"
}
delete_it() { # what the list found, else the id that is noted, else the name, which many clouds take
  ID_="${FOUND:-${ID_:-$NAME_}}"
  if [ "$(get "$NAME_" kind)" = codespace ]; then gh codespace delete -c "$ID_" --force
  elif template "$(get "$NAME_" kind)"; then by_template delete
  else echo "its file deploy/.local/cloud/$(get "$NAME_" kind).toml is not there"; fi > "$LOGS/cloud-delete.log" 2>&1
}
remove() { # $1 = machine; 1 = it is not known to be gone
  local rc gone=0
  drop_tunnel "$1"
  mkdir -p "$LOGS"
  there "$1" # for its id
  delete_it # whatever the list says: one that was just made may not be in it yet
  for _ in $(seq "${CLOUD_WAIT:-60}"); do
    there "$1"
    rc=$?
    case "$rc" in
      1) gone=$((gone + 1)); [ "$gone" -lt 2 ] || break ;; # two looks
      0) gone=0; delete_it ;;
      *) break ;;
    esac
    sleep "${CLOUD_LOOK_S:-5}"
  done
  [ "$gone" -ge 2 ] || return 1
  # one that no list ever showed can still come: a create that ran into a timeout goes on
  if [ -z "$(get "$1" seen)" ] && [ "$(used "$1")" -lt "${CLOUD_SETTLE_S:-900}" ]; then
    echo "$ME: $1 was never in your cloud's list, which is no proof yet: make cloud-model down looks again after a quarter of an hour" >&2
    return 1
  fi
  [ -z "$(get "$1" address)" ] || MODEL_SSH="$(get "$1" address)" ./scripts/model_remote.sh drop > /dev/null 2>&1
  note "$1" ended "$(date +%s)"
}
down() {
  local one left="" any=""
  one_at_a_time
  while IFS= read -r one; do
    if [ -z "$one" ] || [ -n "$(get "$one" ended)" ]; then continue; fi
    any=1
    if remove "$one"; then echo "$one is deleted, and its cloud does not have it any more"
    else
      left="$left $one"
      echo "$ME: $one is not known to be gone: $(last cloud-delete). When you see at your cloud that it is, delete the file $MADE/$one" >&2
    fi
  done <<< "$(made)"
  if [ -e "$KEPT" ]; then
    give_back
    echo "this machine's own settings are back: make start"
  elif [ -z "$any" ]; then echo "there is nothing to delete"; fi
  [ -z "$left" ] || die "look at your cloud yourself:$left. Then make cloud-model down again"
}
case "${1:-}" in
  up | status | down) [ $# = 1 ] || die "one of up, status and down, not $*"; "$1" ;;
  *) die "usage: make cloud-model up MODEL=<name> CLOUD=<where> | status | down" ;;
esac
