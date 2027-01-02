#!/usr/bin/env bash
# `make sync [REPO=] [BRANCH=]` (lane C, C2): the source's new commits, into the swarm's
# copy. The source is read with this machine's own login (scripts/source_lib.sh) and never
# written.
#   main          goes on to the source's commit; where a human has merged the swarm's work
#                 into the copy's main, the two are joined. Nothing on main is lost
#   integration   takes the same commits through a pull request that the local check has to
#                 pass, joined with what the swarm has merged there; this command merges it
#                 when the check is green, and what lands is exactly what was checked
#   a conflict    stops: one needs-human issue in the copy names the files and says how to
#                 settle it. So do a red check, and a source whose history was written anew
# Safe to repeat and to interrupt. What it merges it makes itself, each time, from the
# source, `main` and `integration`; a branch that somebody else could have pushed is never
# taken up, except the one commit a human names in full:
#   SETTLED="main:<commit> integration:<commit>"   what that human made of a conflict or a
#                 red check; it goes the same way, through the same check
#   REWRITTEN=<commit>   join the source's new history with the commits it dropped
#   BRANCH=       the source's branch to follow from now on. Without it, for an address the
#                 default branch there; for a path the branch that was checked out when it
#                 was added
#
#   sync.sh skip python|source   for the Makefile, whose `sync` was 4.4's `uv sync`: says
#                                "yes" when that half is not meant (DECISIONS LC-5)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=sync
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
WAIT_S=7200 # as long as one check may take (GATE_TIMEOUT_S)
ROUNDS=5    # of an integration that keeps moving

if [ "${1:-}" = skip ]; then
  if [ -n "${REPO:-}${BRANCH:-}${SETTLED:-}${REWRITTEN:-}" ]; then said=source
  elif [ -n "${GIVEN:-}" ]; then said=python # GROUPS= or EXTRAS=
  elif [ -n "$RUNTIME" ] && running forgejo && [ -n "$(source_of "$(first_repo)")$(more_repos)" ]; then
    said=source
    [ ! -d .venv ] || said="source python"
  else said=python; fi
  case " $said " in *" $2 "*) ;; *) echo yes ;; esac
  exit 0
fi

[ -d .venv ] || [ -n "${REPO:-}${BRANCH:-}${SETTLED:-}${REWRITTEN:-}" ] \
  || say 'the Python environment of who develops the swarm itself is not made here; that is make sync GROUPS="agent dev"'
use_repo
need_started
name="$(active_repo)" owner="$(active_owner)"
export FORGEJO_REPO="$name" FORGEJO_OWNER="$owner" # whatever add-repo does while this waits
from="$(source_of "$name")"
[ -n "$from" ] || die "$name is the swarm's own sample and has no source; add yours: make add-repo SRC=<path or address>"
why="$(local_check_of "$name")"
[ -z "$why" ] || die "$why: nothing would judge the new commits. make start"
image_has scripts/forgejo_sync.py
settled_main="" settled_integration=""
for one in ${SETTLED:-}; do
  [[ "$one" =~ ^(main|integration):[0-9a-f]{40}$ ]] \
    || die "SETTLED=$one: main:<commit> or integration:<commit>, the commit in full (git rev-parse HEAD)"
  case "$one" in main:*) settled_main="${one#*:}" ;; *) settled_integration="${one#*:}" ;; esac
done
again="make sync REPO=$name${SETTLED:+ SETTLED=\"$SETTLED\"}" # what goes on from here
work="$(mktemp -d)"
ended() {
  rm -rf "${work:?}"
  [ ! -e "$ELSEWHERE/$name" ] \
    || say "note: the image of $name is the one for the new commits now; make sync REPO=$name goes on from here, make start goes back"
}
trap ended EXIT
g() { plain_git -C "$work/repo" "$@"; }

# --- the source's commit, and the copy as it is -------------------------------------------
[ -z "${BRANCH:-}" ] || git check-ref-format "refs/heads/$BRANCH" || die "BRANCH=$BRANCH is no name of a branch"
followed="$(cat "$BRANCHES/$name" 2> /dev/null || true)" # empty: an address's default branch
branch="${BRANCH:-$followed}"
say "reading $(shown "$from")"
clone_copy "$work/repo" 2> "$work/err" || die "the copy could not be read: $(tail -1 "$work/err")"
if is_address "$from"; then
  at_home "$from" # as add-repo's clone read it, and as goes_to says where a login goes
  own_git "$from" -C "$work/repo" "${AT_HOME[@]}" -c core.hooksPath=/dev/null fetch -q --no-tags -- swarm-home "+${branch:+refs/heads/}${branch:-HEAD}:refs/source" \
    || die "cannot read ${branch:+the branch $branch of }$from with this machine's own git or gh login $(no_login "$from")"
  if [ -n "${BRANCH:-}" ] && [ -z "$followed" ] && own_git "$from" -C "$work" "${AT_HOME[@]}" ls-remote --symref -- swarm-home HEAD > "$work/head"; then
    followed="$(sed -n 's,^ref: refs/heads/\(.*\)[[:space:]]HEAD$,\1,p' "$work/head")"
  fi
else
  [ -z "$(git -C "$from" rev-parse --show-prefix 2> /dev/null || echo none)" ] || die "$from is no checkout any more"
  # one that 4.4 added has no note of its branch, nor one that had none checked out
  if [ -z "$branch" ] && [ ! -e "$BRANCHES/$name" ]; then
    branch="$(git -C "$from" symbolic-ref -q --short HEAD || true)"
    default="$(git -C "$from" symbolic-ref -q --short refs/remotes/origin/HEAD 2> /dev/null || true)"
    [ -n "$branch" ] || die "no branch is checked out in $from: which one is main to follow from now on? make sync REPO=$name BRANCH=<branch>"
    case "$branch" in main | master | "${default#origin/}") ;;
      *) [ "$(git -C "$from" for-each-ref refs/heads | wc -l)" -le 1 ] \
        || die "which branch of $from is main to follow from now on? The one checked out there is $branch: make sync REPO=$name BRANCH=<branch>" ;;
    esac
  fi
  git -C "$work/repo" fetch -q --no-tags "$from" "+${branch:+refs/heads/}${branch:-HEAD}:refs/source" 2> "$work/err" \
    || die "cannot read ${branch:+the branch $branch of }$from: $(tail -1 "$work/err"). Another branch: make sync REPO=$name BRANCH=<branch>"
fi
source="$(g rev-parse "refs/source^{commit}")" || die "$from has no commit there"
for one in "$settled_main" "$settled_integration"; do
  [ -z "$one" ] || g cat-file -e "$one^{commit}" 2> /dev/null || die "the copy has no commit $one: push it to a branch there, as the issue says"
done
g merge-base "$source" origin/main > /dev/null || die "$from shares no commit with the copy: it is another repository, or its history was written anew. Add it under another NAME="
where="$(shown "$from")${branch:+ (branch $branch)} at ${source:0:9}"

# --- what needs a human --------------------------------------------------------------------
room_for() { # $1 = branch of the copy that only this command makes
  ! g show-ref --verify -q "refs/remotes/origin/${1%%/*}" \
    || die "the copy has a branch called ${1%%/*}, and git keeps no $1 beside it: delete it, http://localhost:3000/$owner/$name/branches, and run this again"
}
copy_push() { # $1 = commit, $2 = branch of the copy that only this command makes
  room_for "$2"
  as_admin -C "$work/repo" push -q "$(copy_url)" "+$1:refs/heads/$2" < /dev/null 2> "$work/err" || die "the copy did not take $2: $(tail -3 "$work/err")"
  g update-ref "refs/remotes/origin/$2" "$1"
}
on_its_own() { # $1 = main | integration, $2 = commit: a human's. `to` is the branch it has, or gets:
  # a new one, since on that name may be what the human made of it meanwhile
  local n
  to="$(g for-each-ref --count=1 --contains "$2" --format='%(refname:strip=3)' refs/remotes/origin/settle)"
  [ -z "$to" ] || return 0
  for n in "" -2 -3 -4 -5; do
    to="settle/$1-${2:0:9}$n"
    room_for "$to"
    if as_admin -C "$work/repo" push -q --force-with-lease="refs/heads/$to:" "$(copy_url)" "$2:refs/heads/$to" < /dev/null 2> "$work/err"; then
      g update-ref "refs/remotes/origin/$to" "$2"
      return 0
    fi
    g show-ref --verify -q "refs/remotes/origin/$to" || break
  done
  die "the copy did not take $to: $(tail -3 "$work/err")"
}
keep_theirs() { # $1 = sync/main | sync/integration, $2 = what goes there now: what somebody else
  # put on it gets a branch of its own before it is written over
  local at theirs known to
  at="$(g rev-parse -q --verify "refs/remotes/origin/$1^{commit}")" || return 0
  # not by whose commit it is: a human can be the account that this command commits as
  known="$(g cat-file --batch-check='%(objectname) %(objecttype)' < <(cat "$OFFERED/$name" 2> /dev/null) | sed -n 's/ commit$//p')"
  # shellcheck disable=SC2086 # one a word
  theirs="$(g log --format=%cn "$at" --not "$2" origin/main origin/integration "$source" $known --remotes=origin/settle)" \
    || die "what is on $1 in the copy could not be read"
  [ -n "$theirs" ] || return 0
  on_its_own "${1#sync/}" "$at"
  say "note: $1 in the copy had $(grep -c . <<< "$theirs") commit(s) that this command did not put there, of $(sort -u <<< "$theirs" | paste -sd , -). They are on its branch $to now, and not in what is checked. To have them in: make sync REPO=$name SETTLED=${1#sync/}:$at"
}
write_over() { # $1 = sync/main | sync/integration, $2 = commit: what was looked at, and nothing that
  # came there meanwhile
  local at try
  room_for "$1"
  for try in 1 2 3 4 5; do
    keep_theirs "$1" "$2"
    at="$(g rev-parse -q --verify "refs/remotes/origin/$1")"
    if as_admin -C "$work/repo" push -q --force-with-lease="refs/heads/$1:$at" "$(copy_url)" "$2:refs/heads/$1" < /dev/null 2> "$work/err"; then
      g update-ref "refs/remotes/origin/$1" "$2"
      return 0
    fi
    cp "$work/err" "$work/refused"
    as_admin -C "$work/repo" fetch -q --prune --no-tags "$(copy_url)" "+refs/heads/sync/*:refs/remotes/origin/sync/*" < /dev/null 2> "$work/err" \
      || die "the copy could not be read: $(tail -1 "$work/err")"
    [ "$(g rev-parse -q --verify "refs/remotes/origin/$1")" != "$at" ] || break
  done
  die "the copy did not take $1: $(tail -3 "$work/refused")"
}
offer() { # $1 = main | integration, $2 = what a human made of it, or nothing: `tip` is on sync/<$1>
  [ -z "$2" ] || on_its_own "$1" "$2"
  mkdir -p "$OFFERED"
  grep -qxF "$tip" "$OFFERED/$name" 2> /dev/null || echo "$tip" >> "$OFFERED/$name" # before it is there
  write_over "sync/$1" "$tip"
}
needs_human() { # $1 = what, $2 = title; the text on standard input
  local number
  number="$(sync_admin human "sync-$1" "$2")" || exit 1
  say "stopped: issue #$number needs you — http://localhost:3000/$owner/$name/issues/$number"
}
by_hand() { # $1 = branch, $2 = what it starts from, $3 = the command there, $4 = what to do then,
  # $5 = the commit that is joined there, or nothing: the source's.
  # Only commands stand in these blocks: a Mac's shell takes a `# …` after one for its words
  local place words checked="It has to pass the same check as everything else."
  place="${5:-$source}"
  place="$1-$(g rev-parse --short=9 "$2")-${place:0:9}" # another one each time
  words="$(tr ' ' '\n' <<< "${SETTLED:-}" | grep -v -e "^$1:" -e '^$' | tr '\n' ' ')$1:<commit>"
  case "$words" in *" "*) words="\"$words\"" ;; esac
  [ "$1" != main ] || checked="No check runs there: main has what the source has, and what the swarm works on is
integration, which has a pull request, or an issue, of its own."
  cat << END
In any folder (user swarm-admin, password in $SECRETS/swarm-admin.password of the swarm's
checkout):

    git clone $(copy_url) $name-$place && cd $name-$place
    git checkout -b settle/$place $2
    $3

$4 Then:

    git push origin settle/$place
    git rev-parse HEAD

The last one prints the commit you made. In the swarm's checkout, with that commit in full:

    make sync REPO=$name SETTLED=$words

$checked
END
}
conflict() { # $1 = branch, $2 = what a human made of it, or nothing
  local list
  # shellcheck disable=SC2016 # these are Markdown's
  list="$(sed 's/.*/- `&`/' <<< "$files")"
  if [ -n "$2" ] && g merge-base --is-ancestor "$source" "origin/$1"; then # it came after them
    say "commit ${2:0:9} conflicts with $1 in: $(tr '\n' ' ' <<< "$files")"
    needs_human "$1-conflict" "Commit ${2:0:9} conflicts with $1" << END
$1 has every commit of $where. These files were changed in commit $2, which
SETTLED= names, and in $1 in ways that git does not join:

$list

$1 is as it was. $(by_hand "$1" "origin/$1" "git merge $2" "It says that it conflicts. Mend the files, \`git add\` them, \`git commit\`." "$2")
END
    return
  fi
  say "the source's new commits conflict with $1 in: $(tr '\n' ' ' <<< "$files")"
  copy_push "$source" sync/source # so that no login of the source's home is needed
  needs_human "$1-conflict" "The source's new commits conflict with $1" << END
make sync read $where. These files were changed there and in $1 in ways that git does
not join:

$list

$1 is as it was. $(by_hand "$1" "origin/$1" "git merge $source" "It says that it conflicts. Mend the files, \`git add\` them, \`git commit\`.")

Or change the source, so that the two agree, and run $again again.
END
}

# --- a source whose history was written anew -------------------------------------------------
of_both() { # $1 = commit, $2 = branches, $3… = others: what of <$1> is in one of <$2> and in no <$3>
  # shellcheck disable=SC2086 # one a word
  g rev-list "$1" --not "${@:3}" | grep -vxF -f <(g rev-list "$1" --not $2)
}
# What is in the copy of the source's commits that this source does not have
last="$(cat "$SOURCE_AT/$name" 2> /dev/null || true)" gone="" how=""
if [ -n "${REWRITTEN:-}" ]; then
  [ "$REWRITTEN" = "$source" ] || die "REWRITTEN=$REWRITTEN: the source is at $source"
elif [ -n "${BRANCH:-}" ] && [ "$BRANCH" != "$followed" ] \
  && { is_address "$from" || [ -e "$BRANCHES/$name" ]; }; then : # another line of work
elif [ -n "$last" ] && g cat-file -e "$last^{commit}" 2> /dev/null; then
  # of those read last, the ones that arrived: a conflict or a red check kept others out
  gone="$(of_both "$last" "origin/main origin/integration" "$source")"
  how="which were brought in before"
else
  # no note of what was read (added by 4.4), or of a commit that never arrived: what on main
  # is neither the source's, nor of an account of this Forgejo, nor made here by a human
  gone="$(g log --format='%H %ce' "$source..origin/main" | grep -vE "$OURS" | cut -d' ' -f1 \
    | grep -vxF -f <(cat "$SETTLED_BY_HAND/$name" 2> /dev/null; echo none))"
  how="and this swarm has no note of where they came from"
fi
if [ -n "$gone" ]; then
  say "the copy has $(grep -c . <<< "$gone") commit(s) that the source does not have any more"
  # shellcheck disable=SC2086 # one commit a word
  needs_human rewritten "The source's history was written anew" << END
make sync read $where. Commits that it does not have are in the copy here, $how:

$(g log --no-walk --max-count=30 --format='- %h %s (%an)' $gone)

Nothing was changed. What do you want of them?

1. Keep them here beside the source's history: make sync REPO=$name${BRANCH:+ BRANCH=$BRANCH} REWRITTEN=$source
   (make publish then brings them back to the source's home, so not for something that
   must not be there.)
2. Or begin anew without them: make add-repo SRC='$from' NAME=<another name>
3. Or undo them in the copy first, with a commit on main and one on integration, and then
   do as in 1. What they changed is gone then; they themselves stay in the history, and
   make publish brings that to the home. So for something that must not be there, a secret
   for example, 2 is the only way.
END
  exit 1
fi
if [ -n "$branch" ] && { [ -n "${BRANCH:-}" ] || { ! is_address "$from" && [ ! -e "$BRANCHES/$name" ]; }; }; then
  mkdir -p "$BRANCHES"
  printf '%s\n' "$branch" > "$BRANCHES/$name"
fi
note_commit "$name" "$source" # before anything arrives: this may be stopped at any time
if [ -n "$settled_main" ] && [ -n "$(of_both "$settled_main" origin/integration origin/main "$source")" ]; then
  die "SETTLED=main:${settled_main:0:9} has commits of integration that nobody has promoted: is it the one you made for integration?"
fi

# --- the merges, made here ------------------------------------------------------------------
# What the swarm itself keeps in the repository: the workflow of its local check is never
# the source's to change, and a checks profile does not go because the source has none
WORKFLOW=.forgejo/workflows/swarm-gates.yaml PROFILE=.swarm/checks.toml
has() { g cat-file -e "$1:$2" 2> /dev/null; } # $1 = commit, $2 = path
keep() { # $1 = main | integration: those two, in what is checked out and not committed yet
  if has "origin/$1" "$WORKFLOW"; then g checkout -q "origin/$1" -- "$WORKFLOW"; fi
  if has "origin/$1" "$PROFILE" && [ -z "$(g ls-files -- "$PROFILE")" ]; then g checkout -q "origin/$1" -- "$PROFILE"; fi
}
proposed() { # the checks profile is, byte for byte, one that the swarm proposed: nobody has
  # had a hand in it
  local one now
  now="$(g rev-parse -q --verify "HEAD:$PROFILE")" || return 1
  [ -n "$(g cat-file -p "$now" | sed -n '1s/^\(# Proposed by the swarm\).*/\1/p')" ] || return 1
  for one in $(g log --full-history --diff-filter=A --format=%H HEAD -- "$PROFILE"); do
    [ "$(g rev-parse -q --verify "$one:$PROFILE")" != "$now" ] || return 0
  done
  return 1
}
join() { # $1 = main | integration, $2 = commit, $3 = message: into what is checked out.
  # 1 = a conflict, in `files`
  ! g merge-base --is-ancestor "$2" HEAD || return 0
  g merge -q --no-ff --no-commit "$2" > "$work/err" 2>&1 || true
  g rev-parse -q --verify MERGE_HEAD > /dev/null || die "git does not merge ${2:0:9}: $(tail -1 "$work/err")"
  if [ -n "$(g ls-files -u -- "$PROFILE")" ]; then
    if ! has MERGE_HEAD "$PROFILE"; then g checkout -q HEAD -- "$PROFILE"
    elif proposed; then
      g checkout -q MERGE_HEAD -- "$PROFILE" # one that was proposed gives way to the source's own
    fi
  fi
  keep "$1"
  files="$(g diff --name-only --diff-filter=U)"
  if [ -n "$files" ]; then g reset -q --hard; return 1; fi
  g commit -q -m "$3" || die "the merge could not be committed"
}
prepare() { # $1 = main | integration, $2 = what a human made of it, or nothing: `tip` is the
  # commit it goes on to. 1 = it has the source's commits, 2 = a conflict, in `files`
  tip="" files=""
  if g merge-base --is-ancestor "$source" "origin/$1"; then # and what the human made of it later?
    [ -n "$2" ] && ! g merge-base --is-ancestor "$2" "origin/$1" || return 1
  fi
  if [ "$1" = main ] && [ -z "$2" ] && g merge-base --is-ancestor origin/main "$source"; then tip="$source"; return 0; fi
  g checkout -q -f --no-track -B "made-$1" "${2:-origin/$1}" 2> "$work/err" || die "git: $(tail -1 "$work/err")"
  join "$1" "origin/$1" "Merge $1" && join "$1" "$source" "Merge the source's new commits, up to ${source:0:9}" || return 2
  keep "$1"
  g diff --cached --quiet || g commit -q -m "Keep what the swarm's check stands on" || die "the commit could not be made"
  tip="$(g rev-parse HEAD)"
}
same_again() { # an earlier run's commit is this very merge, or this one with empty commits on
  # top, and its check has not failed: then it is that one, and what was checked of it counts
  local old tree
  old="$(g rev-parse -q --verify "refs/remotes/origin/sync/integration^{commit}")" || return 0
  tree="$(g rev-parse "$tip^{tree}")"
  [ "$(g rev-parse "$old^{tree}")" = "$tree" ] || return 0
  if g merge-base --is-ancestor "$tip" "$old"; then
    [ -z "$(g log --format='%T %P' "$tip..$old" | grep -vxE "$tree [0-9a-f]+")" ] || return 0
  elif [ "$(g log -1 --format=%P "$old")" != "$(g log -1 --format=%P "$tip")" ]; then return 0; fi
  case "$(sync_admin verdict sync/integration "$old" < /dev/null)" in
    green* | waiting*) tip="$old" ;;
    *) # a check that failed counts for its commit for ever
      if g merge-base --is-ancestor "$tip" "$old"; then
        g checkout -q -f -B made-integration "$old" && g commit -q --allow-empty -m "Check it again" \
          || die "the commit could not be made"
        tip="$(g rev-parse HEAD)"
      fi ;;
  esac
}
by_a_human() { # $1 = what a human made of it, or nothing, $2 = where the branch was: its commits
  # that came from neither side are noted, since `make publish` asks whose each one is.
  # Before they are offered: somebody else may merge that pull request
  local one
  [ -n "$1" ] || return 0
  mkdir -p "$SETTLED_BY_HAND"
  g rev-list "$1" --not "$2" "$source" | while IFS= read -r one; do
    grep -qxF "$one" "$SETTLED_BY_HAND/$name" 2> /dev/null || echo "$one" >> "$SETTLED_BY_HAND/$name"
  done
}
commits() { # $1 = branch: what it gets, for a pull request
  local n
  n="$(g rev-list --count --no-merges "origin/$1..$source")"
  echo "From $(shown "$from")${branch:+ (branch $branch)} at ${source:0:9}."
  echo
  g log --no-merges --max-count=30 --format='- %h %s (%an)' "origin/$1..$source"
  [ "$n" -le 30 ] || echo "- … and $((n - 30)) more"
}
fetch_copy() {
  as_admin -C "$work/repo" fetch -q --prune --no-tags "$(copy_url)" "+refs/heads/*:refs/remotes/origin/*" 2> "$work/err" \
    || die "the copy could not be read: $(tail -1 "$work/err")"
}

# --- main ------------------------------------------------------------------------------------
stopped=0
prepare main "$settled_main"
case $? in
  0)
    n="$(g rev-list --count "origin/main..$source")"
    by_a_human "$settled_main" origin/main
    offer main "$settled_main"
    # an issue there that a commit's "fixes #7" does not mean, nor "closes !7"
    numbers="$(g log --format=%B "origin/main..$tip" | grep -oE '[#!][0-9]{1,9}' | tr -d '#!' | sort -un | head -200 || true)"
    # shellcheck disable=SC2086 # one number a word
    commits main | sync_admin main sync/main "$tip" $numbers > /dev/null || exit 1
    if [ "$n" = 0 ]; then say "main has ${settled_main:0:9} too"; else say "main has the $n new commit(s) of $where"; fi
    fetch_copy # Forgejo has moved main, and deleted sync/main
    ;;
  1) say "main has every commit of $where" ;;
  *) conflict main "$settled_main"; stopped=1 ;;
esac

# --- integration --------------------------------------------------------------------------------
own_image() { [ "$(repo_image "$name")" != "$(target_tag "$name")" ]; } # AGENT_IMAGE is the user's
onto_it() { # the agents go on on the image that was made meanwhile
  local n
  n="$(tasks_under_way "$name")"
  [ "${n:-0}" = 0 ] || say "note: $n task(s) under way begin again, on the image with the new dependencies"
  logged swarm compose "--profile swarm up -d --no-deps $(workers_of "$name")"
  [ "$name" != "$(first_repo)" ] || readers # an engine is built from that image
}
arrived() { # integration has the commits: what stands on it goes on too. $1 = the commit it
  # was at when they were checked, or nothing where somebody else merged them
  if [ -e "$ELSEWHERE/$name" ]; then
    onto_it
    rm -f "${ELSEWHERE:?}/${name:?}"
  fi
  if [ -n "${1:-}" ] && g diff --quiet "$1" origin/integration -- "$PROFILE"; then
    note_base "$name" green "$(g rev-parse origin/integration)"
  else # that check was by the profile of before
    check_base || die "$gate"
    note_base "$name" "$green" "$base"
    [ "$green" = green ] || say "warning: with the checks profile it has now, integration is red: $gate"
    if [ -n "$SERVICES_CHANGED" ]; then # lane D: its containers get the services that profile names
      repos_compose
      several || services_settle
      logged gates ./scripts/forgejo_gates.sh
      onto_it
    fi
  fi
}
settle() { # nothing is under way any more, but for a conflict with main
  local commit one
  if [ -e "$ELSEWHERE/$name" ]; then
    read -r commit _ < "$ELSEWHERE/$name"
    if g merge-base --is-ancestor "$commit" origin/integration 2> /dev/null; then arrived # merged without this command
    else # those that arrived may stand on what it was made for: the note is of an earlier try
      fresh_image integration || die "the image could not be made again from integration"
      onto_it
    fi
  fi
  [ "$stopped" != 1 ] || return 0
  sync_admin settled sync- < /dev/null || exit 1
  g for-each-ref --format='%(refname:strip=3)' refs/remotes/origin/sync refs/remotes/origin/settle | while IFS= read -r one; do
    case "$one" in
      sync/image | sync/source) ;; # this command's own
      sync/main | sync/integration)
        # its commits came another way, and Forgejo keeps it until what it has is there
        if ! g merge-base --is-ancestor "origin/$one" "origin/${one#sync/}"; then
          write_over "$one" "$(g rev-parse "origin/${one#sync/}")"
        fi ;;
      settle/*) # a human's, whose work has to be in one of the two
        g merge-base --is-ancestor "origin/$one" origin/integration || g merge-base --is-ancestor "origin/$one" origin/main || continue ;;
      *) continue ;; # somebody's
    esac
    as_admin -C "$work/repo" push -q --force-with-lease="refs/heads/$one:$(g rev-parse "origin/$one")" "$(copy_url)" ":refs/heads/$one" < /dev/null 2> "$work/err" \
      || say "note: the copy keeps its branch $one, which nothing needs any more: $(tail -3 "$work/err")"
  done || exit 1
}
image_for() { # the image for `tip`, where it stands on other lockfiles or another profile
  local n made ready
  made_of="$(g diff --name-only origin/integration "$tip" | sync_admin images)" || exit 1
  [ -n "$made_of" ] || return 0
  made_of="$(tr '\n' ' ' <<< "$made_of")" made_of="${made_of% }"
  if own_image; then
    say "note: the new commits change $made_of, and the image $name runs on, $(repo_image "$name"), is not made from them (AGENT_IMAGE): it has to have what they ask for"
    return 0
  fi
  if [ -s "$ELSEWHERE/$name" ]; then # made by an earlier round or run?
    read -r made _ ready < "$ELSEWHERE/$name"
    # what integration has changed since then is in the tip too
    if [ "$ready" = ready ] && g diff --name-only "$made" "$tip" > "$work/changed" 2> /dev/null \
      && [ -z "$(sync_admin images < "$work/changed")" ]; then return 0; fi
  fi
  n="$(tasks_under_way "$name")"
  case "$n" in "" | *[!0-9]*) die "the tasks of $name could not be counted, and its image is about to change: make status" ;; esac
  [ "$n" = 0 ] || [ "$round" != 1 ] \
    || die "$n task(s) on $name have not ended, and the new commits change what its image is made of ($made_of): run this again when they have"
  say "the new commits change $made_of: its image first"
  copy_push "$tip" sync/image
  fresh_image sync/image "$tip" "$(g rev-parse origin/integration)" || {
    [ $? != 2 ] || die "the checks of other pull requests do not end, and the new image waits for them: make status; run this again"
    cp "$LOGS/build-target.log" "$LOGS/build-sync.log" 2> /dev/null || true # the next one writes there too
    fresh_image integration || true
    die "no image could be made for the new commits: $LOGS/build-sync.log"
  }
}
QUIET_S="$WAIT_S"
end=""
for round in $(seq "$ROUNDS"); do
  prepare integration "$settled_integration"
  case $? in
    1)
      if [ "$round" = 1 ]; then say "integration has them too: nothing to do"; else say "integration has them now"; fi
      settle
      exit "$stopped"
      ;;
    2) conflict integration "$settled_integration"; exit 1 ;;
  esac
  same_again
  image_for
  offer integration "$settled_integration"
  was="$(g rev-parse origin/integration)"
  by_a_human "$settled_integration" "$was" # before it is offered: anybody may merge it from then on
  number="$(commits integration | sync_admin offer sync/integration "The source's new commits, up to ${source:0:9}")" || exit 1
  say "pull request #$number brings them into integration: http://localhost:3000/$owner/$name/pulls/$number"
  end="$(sync_admin wait "$number" "$tip" "$was" "$WAIT_S" < /dev/null)" || exit 1
  case "$end" in
    merged) break ;;
    moved*)
      say "${end#moved }: once more"
      fetch_copy
      ;;
    waiting*) die "not merged yet, $end. The check goes on without this command; later $again merges what it found green" ;;
    broken*) die "the check did not come to an end, ${end#broken }: make status, and $again, which checks it anew" ;;
    refused*) die "pull request #$number was not merged: ${end#refused }" ;;
    *)
      say "the check is red: ${end#red }"
      [ ! -e "$ELSEWHERE/$name" ] || fresh_image integration || say "warning: the image is still the one for the new commits"
      needs_human integration-red "The source's new commits do not pass the checks" << END
Pull request #$number brings in $where, and the local check says: ${end#red }

integration is as it was. Is it this machine (a time limit, no memory left)? Then run
$again again, which checks it anew. Is it the commits? Mend them at the
source and run it again; or here: $(by_hand integration "$tip" "git log -1" "Mend it there and commit that.")
END
      exit 1
      ;;
  esac
done
[ "$end" = merged ] || die "integration moved $ROUNDS times while its pull request was checked: run this again"
fetch_copy
g merge-base --is-ancestor "$tip" origin/integration || die "Forgejo says that pull request #$number is merged, and integration does not have ${tip:0:9}: look at it there"
say "merged into integration: what was checked, commit ${tip:0:9}"
arrived "$was"
settle
exit "$stopped"
