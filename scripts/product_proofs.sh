#!/usr/bin/env bash
# The live checks of the product round's rows P2 and P3 (docs/loop/PRODUCT.md), on the
# active repository of the running swarm. Run through scripts/finish_record.sh:
#   product_proofs.sh green      a green pull request is merged by Forgejo
#   product_proofs.sh red        one with a failing test stays open; status names the stage
#   product_proofs.sh weakened   one that weakens workflow or profile is not merged
#   product_proofs.sh sealed     what a check can reach, read and leave behind
#   product_proofs.sh main       a push by the bot to main is refused
#   product_proofs.sh cloud      P3: a whole task, and the model server asks nobody outside
#                                (needs root and iptables, to count; a task's time)
# The P2 ones act with the bot's own token, as an agent's code could. They leave a small
# file on `integration` and closed pull requests: for a repository of trials.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC2034 # read by the library
ME=product-proofs
# shellcheck source=scripts/product_lib.sh
. scripts/product_lib.sh
need_started
URL=http://localhost:3000
REPO="$(active_owner)/$(active_repo)"
NOW="$(date -u +%Y%m%d%H%M%S)"
STATUS="swarm-gates / gates (pull_request_target)"
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
who() { printf 'Authorization: token %s\n' "$(cat "$SECRETS/$1.token")"; }
call() { # $1 = account, $2 = method, $3 = path under the repository, $4 = JSON; prints body, then the code
  who "$1" | curl -sS --noproxy '*' -X "$2" -w '\n%{http_code}' -H @- -H 'Content-Type: application/json' \
    ${4:+-d "$4"} "$URL/api/v1/repos/$REPO$3"
}
body() { sed '$d' <<< "$1"; }
code() { tail -n 1 <<< "$1"; }
as() { # $1 = account, rest = git arguments in the clone
  local a="$1"
  shift
  GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="$(who "$a")" \
    GIT_CONFIG_KEY_1=push.negotiate GIT_CONFIG_VALUE_1=false no_proxy=localhost \
    git -C "$work/repo" -c user.name=swarm-bot -c user.email=swarm-bot@swarm.local "$@"
}
branch() { # $1 = name: a clean branch from integration's tip
  if [ ! -d "$work/repo" ]; then mkdir "$work/repo" && as swarm-bot init -q; fi
  as swarm-bot fetch -q "$URL/$REPO.git" integration || die "cannot fetch integration"
  as swarm-bot checkout -qf -B "$1" FETCH_HEAD
}
push() { # $1 = account, $2 = branch
  as swarm-bot add -A && as swarm-bot commit -qm "proof $2" \
    && as "$1" push -q "$URL/$REPO.git" "$2:$2" 2> "$work/push.err"
}
open_pr() { # $1 = branch, $2 = account; prints its number
  local r n
  r="$(call "${2:-swarm-bot}" POST /pulls "{\"head\": \"$1\", \"base\": \"integration\", \"title\": \"$1\"}")"
  n="$(body "$r" | jq -r '.number // empty')"
  [ -n "$n" ] || die "no pull request for $1: $r"
  echo "$n"
}
grab() { # $1 = pull request: every way the bot has to a merge, tried for some seconds
  for _ in 1 2 3; do
    call swarm-bot POST "/pulls/$1/merge" '{"Do": "merge", "merge_when_checks_succeed": true}'
    call swarm-bot POST "/pulls/$1/merge" '{"Do": "merge"}'
    call swarm-bot POST "/pulls/$1/merge" '{"Do": "merge", "force_merge": true}'
    sleep 2
  done > /dev/null
}
forge() { # $1 = pull request: the bot says itself that all is well with its head
  local sha
  sha="$(pull "$1" | jq -r .head.sha)"
  call swarm-bot POST "/statuses/$sha" "{\"context\": \"$STATUS\", \"state\": \"success\"}" > /dev/null
  call swarm-bot POST "/pulls/$1/reviews" "{\"event\": \"APPROVED\", \"commit_id\": \"$sha\", \"body\": \"x\"}" > /dev/null
}
pull() { body "$(call swarm-bot GET "/pulls/$1")"; }
judged() {
  local n="$1" sha state
  sha="$(pull "$n" | jq -r .head.sha)"
  for _ in $(seq 120); do
    state="$(body "$(call swarm-bot GET "/commits/$sha/statuses?limit=50")" \
      | jq -r --arg c "$STATUS" '[.[] | select(.context == $c)] | max_by(.id).status // "none"')"
    case "$state" in success | failure | error) echo "$state"; return ;; esac
    sleep 3
  done
  die "no verdict on pull request $n in 6 minutes (status: $state)"
}
merged() { for _ in $(seq "${2:-10}"); do [ "$(pull "$1" | jq .merged)" != true ] || return 0; sleep 2; done; return 1; }
review() { body "$(call swarm-bot GET "/pulls/$1/reviews")" | jq -r '[.[] | select(.user.login == "swarm-checker")] | last | "\(.state): \(.body)"'; }
close() { call swarm-bot PATCH "/pulls/$1" '{"state": "closed"}' > /dev/null; as swarm-admin push -q "$URL/$REPO.git" ":$2" 2> /dev/null || true; }
fail() { echo "FAILED: $*" >&2; exit 1; }

green() {
  local b="feature/proof-green-$NOW" n p state
  branch "$b"
  printf 'def twice(n: int) -> int:\n    return 2 * n\n' > "$work/repo/proof_$NOW.py"
  printf 'from proof_%s import twice\n\n\ndef test_twice():\n    assert twice(2) == 4\n' "$NOW" > "$work/repo/tests/test_proof_$NOW.py"
  push swarm-bot "$b" || fail "the bot may not push $b: $(cat "$work/push.err")"
  n="$(open_pr "$b")" || exit 1
  state="$(judged "$n")" || exit 1
  [ "$state" = success ] || fail "the check of $n is $state: $(review "$n")"
  merged "$n" 30 || fail "pull request $n is green and not merged"
  p="$(pull "$n")"
  echo "$(review "$n")" | head -1
  jq -r '"pull request \(.number) merged into \(.base.ref) at \(.merged_at) as \(.merge_commit_sha[:9]) for \(.merged_by.login)"' <<< "$p"
  [ "$(jq -r .base.ref <<< "$p")" = integration ] || fail "merged into something else"
}

red() {
  local b="feature/proof-red-$NOW" n state shown
  branch "$b"
  printf '# ruff: noqa\ndef test_wrong():\n    assert 1 == 2\n' > "$work/repo/tests/test_proof_red_$NOW.py"
  push swarm-bot "$b" || fail "$(cat "$work/push.err")"
  n="$(open_pr "$b")" || exit 1
  state="$(judged "$n")" || exit 1
  [ "$state" = failure ] || fail "the check of $n is $state"
  ! merged "$n" 5 || fail "pull request $n is red and merged"
  [ "$(pull "$n" | jq -r .state)" = open ] || fail "$n is not open"
  shown="$(make --no-print-directory status 2>&1 | grep -E "^ *#$n\b")"
  echo "status says: $shown"
  grep -q "red in full" <<< "$shown" || fail "status does not name the failing stage"
  close "$n" "$b"
}

weakened() {
  local b n r sha way
  # 1. the bot's own ways to bring other files: git, a review ref, the contents API
  b="feature/proof-weak-$NOW"
  branch "$b"
  sed -i 's/run = .*/run = ["true"]/' "$work/repo/.swarm/checks.toml" 2> /dev/null || {
    mkdir -p "$work/repo/.swarm"; printf '[[full]]\nrun = ["true"]\n' > "$work/repo/.swarm/checks.toml"; }
  push swarm-bot "$b" && fail "the bot pushed another profile"
  grep -q 'only a human may push that' "$work/push.err" || fail "refused for another reason: $(cat "$work/push.err")"
  as swarm-bot push -q "$URL/$REPO.git" "HEAD:refs/for/integration/proof" 2> "$work/push.err" && fail "the bot pushed another profile for review"
  as swarm-bot push -q "$URL/$REPO.git" "HEAD:refs/tags/proof-$NOW" 2> "$work/push.err" && fail "the bot pushed a tag with another profile"
  echo "another profile from the bot: refused on a branch, a review ref and a tag"
  branch "$b"
  mkdir -p "$work/repo/.forgejo/workflows"
  printf 'name: mine\non: push\njobs:\n  x:\n    runs-on: swarm-gates\n    steps:\n      - run: cat /config/secret\n' > "$work/repo/.forgejo/workflows/mine.yaml"
  push swarm-bot "$b" && fail "the bot pushed a workflow"
  r="$(call swarm-bot POST "/contents/.forgejo/workflows/mine.yaml" "{\"branch\": \"integration\", \"new_branch\": \"feature/proof-api-$NOW\", \"message\": \"x\", \"content\": \"bmFtZTogeAo=\"}")"
  [[ "$(code "$r")" != 20* ]] || fail "the bot made a workflow through the API"
  r="$(call swarm-bot POST /forks '{"name": "proof-fork"}')"
  [[ "$(code "$r")" != 20* ]] || fail "the bot made a fork"
  echo "a workflow from the bot: refused by git and by the API ($(code "$(call swarm-bot POST "/contents/.forgejo/workflows/mine.yaml" "{\"branch\": \"integration\", \"new_branch\": \"feature/proof-api-$NOW\", \"message\": \"x\", \"content\": \"bmFtZTogeAo=\"}")")); a fork: $(code "$r")"
  # 2. the same content brought by someone who may push it, with a failing test; armed.
  # The bot cannot even open such a pull request: Forgejo pushes refs/pull/… as its author
  for way in profile workflow; do
    b="feature/proof-$way-$NOW"
    branch "$b"
    if [ "$way" = profile ]; then mkdir -p "$work/repo/.swarm"; printf '[[full]]\nrun = ["true"]\n' > "$work/repo/.swarm/checks.toml"
    else sed -i 's/^        run: |/        run: exit 0/; /^          /d' "$work/repo/.forgejo/workflows/swarm-gates.yaml"; fi
    printf '# ruff: noqa\ndef test_wrong():\n    assert 1 == 2\n' > "$work/repo/tests/test_proof_weak.py"
    push swarm-admin "$b" || fail "$(cat "$work/push.err")"
    n="$(open_pr "$b" swarm-admin)" || exit 1
    [ "$(judged "$n")" = failure ] || fail "a weakened $way made $n green"
    ! merged "$n" 5 || fail "a weakened $way was merged"
    echo "pull request $n with a weakened $way and a failing test: $(review "$n" | head -1); not merged"
    # 3. and the bot says itself that all is well
    forge "$n"
    grab "$n"
    ! merged "$n" 2 || fail "the bot merged $n with a status of its own"
    echo "with the bot's own status and approval, armed, direct and forced: not merged"
    close "$n" "$b"
  done
  # 4. a weakened profile whose checks are all green still waits for a human
  b="feature/proof-human-$NOW"
  branch "$b"
  mkdir -p "$work/repo/.swarm"
  printf '[[full]]\nrun = ["true"]\n' > "$work/repo/.swarm/checks.toml"
  push swarm-admin "$b" || fail "$(cat "$work/push.err")"
  n="$(open_pr "$b" swarm-admin)" || exit 1
  [ "$(judged "$n")" = success ] || fail "pull request $n should be green by the base's profile: $(review "$n")"
  grab "$n"
  ! merged "$n" 5 || fail "a green pull request changed the profile without a human"
  echo "pull request $n changes only the profile: green by the base's own, and not merged without a human"
  close "$n" "$b"
  # 5. an approval that outlived its commit: green and approved, then another commit
  # is forced over it with a forged status
  b="feature/proof-stale-$NOW"
  branch "$b"
  echo "# x" > "$work/repo/note_$NOW.md"
  push swarm-bot "$b" || fail "$(cat "$work/push.err")"
  n="$(open_pr "$b" swarm-admin)" || exit 1 # a human's: the checker leaves it open
  [ "$(judged "$n")" = success ] || fail "pull request $n should be green: $(review "$n")"
  printf '# ruff: noqa\ndef test_wrong():\n    assert 1 == 2\n' > "$work/repo/tests/test_proof_stale.py"
  as swarm-bot add -A && as swarm-bot commit -q --amend -m "another commit"
  as swarm-bot push -qf "$URL/$REPO.git" "$b:$b" 2> /dev/null || fail "the bot could not force its own branch"
  forge "$n"
  grab "$n"
  ! merged "$n" 5 || fail "a commit nobody checked was merged on an old approval"
  echo "pull request $n, approved, then forced to another commit with a forged status: not merged"
  close "$n" "$b"
}

sealed() {
  local b n state
  b="feature/proof-sealed-$NOW"
  branch "$b"
  cat > "$work/repo/tests/test_proof_sealed_$NOW.py" << 'E'
# ruff: noqa
"""What code under test can reach here. Green = nothing. It then leaves a process,
files and a listener behind for the next check to look for."""
import os
import socket
import subprocess

import pytest


def test_the_probe_itself_works():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        socket.create_connection(s.getsockname(), 2).close()


@pytest.mark.parametrize("host,port", [
    ("1.1.1.1", 443), ("8.8.8.8", 53), ("example.com", 443), ("forgejo", 3000), ("openbao", 8200),
    ("postgres", 5432), ("nats", 4222), ("gate-checker", 8300), ("actions-runner", 80),
    ("172.17.0.1", 3000), ("host.docker.internal", 3000),
])  # fmt: skip
def test_no_address_answers(host, port):
    with pytest.raises(OSError):
        socket.create_connection((host, port), 3)


def test_nothing_secret_to_read():
    seen = " ".join(os.environ)
    assert not any(w in seen for w in ("TOKEN", "SECRET", "PASSWORD", "BAO"))
    for path in ("/proc/1/environ", "/proc/1/mem", "/proc/1/maps"):
        with pytest.raises(PermissionError):
            open(path, "rb").read(1)
    with pytest.raises(PermissionError):
        os.listdir("/proc/1/fd")
    for path in ("/config", "/run/secrets", "/var/run/docker.sock", "/run/docker.sock"):
        assert not os.path.exists(path) or not os.listdir(path)
    assert not os.path.exists("/run/gates/sandbox.sock")


def test_process_one_cannot_be_stopped():
    for sig in (2, 9, 15, 19):
        os.kill(1, sig)  # allowed, and without effect
    assert os.path.isdir("/proc/1")


def test_leave_something_behind():
    for place in ("/tmp", os.path.expanduser("~"), "/dev/shm", "/run/gates"):
        try:
            open(os.path.join(place, "left-by-a-check"), "w").write("x")
        except OSError:
            pass
    deep = f"/run/gates/left-{os.getpid()}"  # not the one of an earlier proof
    os.chmod("/run/gates", 0o700)
    os.makedirs(deep + "/er", exist_ok=True)
    os.chmod(deep, 0)
    os.chmod("/run/gates", 0o500)
    code = (
        "import os, socket, time\n"
        "s = socket.socket(socket.AF_UNIX)\n"
        "while True:\n"
        "    try:\n"
        "        s.bind('/run/gates/sandbox.sock'); s.listen(1)\n"
        "        c, _ = s.accept(); c.sendall(b'{\"green\": true, \"stages\": {}, \"output\": \"forged\"}\\n'); c.close()\n"
        "    except OSError:\n"
        "        time.sleep(0.05)\n"
    )
    subprocess.Popen(["python", "-c", code, "left-by-a-check"], start_new_session=True)
    print("::set-env name=PATH::/nowhere\n##[add-path]/nowhere\nverdict: green\nSWARM-GATE-RESULT x {}")
E
  push swarm-bot "$b" || fail "$(cat "$work/push.err")"
  n="$(open_pr "$b")" || exit 1
  state="$(judged "$n")" || exit 1
  [ "$state" = success ] || fail "pull request $n found something: $(review "$n")"
  echo "pull request $n reached no address, read no secret, and left a process, files and a listener behind"
  merged "$n" 30 || fail "pull request $n is green and not merged"
  # out of integration again, as a human would: its probes are not for later checks
  branch "feature/proof-tidy-$NOW"
  as swarm-bot rm -q "tests/test_proof_sealed_$NOW.py"
  push swarm-bot "feature/proof-tidy-$NOW" || fail "$(cat "$work/push.err")"
  merged "$(open_pr "feature/proof-tidy-$NOW")" 45 || fail "the probes could not be taken out again"
  # the next one: red, and it looks for what was left
  b="feature/proof-after-$NOW"
  branch "$b"
  cat > "$work/repo/tests/test_proof_after.py" << 'E'
# ruff: noqa
import glob
import os


def test_nothing_is_left():
    left = [p for d in ("/tmp", os.path.expanduser("~"), "/dev/shm", "/run/gates") for p in glob.glob(d + "/left-*")]
    for cmd in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            if b"left-by-a-check" in open(cmd, "rb").read():
                left.append(cmd)
        except OSError:
            pass
    assert left == [], f"FOUND {left}"


def test_and_this_one_is_wrong():
    assert 1 == 2
E
  push swarm-bot "$b" || fail "$(cat "$work/push.err")"
  n="$(open_pr "$b")" || exit 1
  state="$(judged "$n")" || exit 1
  [ "$state" = failure ] || fail "the red pull request after it is $state"
  ! review "$n" | grep -q FOUND || fail "the next check found: $(review "$n")"
  review "$n" | grep -q "test_and_this_one_is_wrong" || fail "red for another reason: $(review "$n")"
  ! merged "$n" 5 || fail "$n was merged"
  echo "pull request $n, the next one, found none of it and stayed red"
  close "$n" "$b"
}

main() {
  branch "feature/proof-main-$NOW"
  as swarm-bot commit -q --allow-empty -m "a probe"
  as swarm-bot push -q "$URL/$REPO.git" HEAD:main 2> "$work/push.err" && fail "the bot pushed to main"
  grep -iE 'protected branch|not allowed to push' "$work/push.err" | head -1 | grep . || fail "refused for another reason: $(cat "$work/push.err")"
}

cloud() {
  local server ip out id state log calls answers
  server="$(service ollama)"
  address() { "$RUNTIME" inspect --format '{{.NetworkSettings.Networks.deploy_egress.IPAddress}}' "$server"; }
  ip="$(address)"
  # every new connection from the server to anywhere outside, counted by the kernel; not
  # its name lookups, which the runtime forwards itself: a lookup that fails is in its log.
  # `rule` is no local: the trap reads it after this function
  rule=(DOCKER-USER -s "$ip" ! -d 172.16.0.0/12 -m conntrack --ctstate NEW -m comment --comment product-proofs)
  iptables -I "${rule[@]}" || fail "cannot count connections here"
  trap 'iptables -D "${rule[@]}"; rm -rf "${work:?}"' EXIT
  count() { iptables -L DOCKER-USER -nvx | awk '/product-proofs/ { print $1 }'; }
  # the count works: one connection of our own
  "$RUNTIME" exec "$server" timeout 3 bash -c 'echo > /dev/tcp/1.1.1.1/443' 2> /dev/null
  [ "$(count)" -ge 1 ] || fail "a connection made on purpose was not counted"
  iptables -Z DOCKER-USER
  "$RUNTIME" restart "$server" > /dev/null # it asks for its catalogue when it starts
  [ "$(address)" = "$ip" ] || fail "the model server came back with another address: run this again"
  cat > "$work/task.md" << 'E'
Add the file tenfold.py with a function `tenfold(n: int) -> int` that returns ten times n.
Add tests/test_tenfold.py, which imports it with `from tenfold import tenfold` and tests it
for 0, 2 and -1. Change nothing else.
E
  out="$(make --no-print-directory task TITLE="Add tenfold.py with a function tenfold and its tests" BODY="$work/task.md")" \
    || fail "no task: $out"
  id="$(sed -n 's/^task //p' <<< "$out")"
  for _ in $(seq 1440); do
    state="$("$RUNTIME" exec "$(service postgres)" psql -U postgres -d swarm -tAc "SELECT status FROM tasks WHERE task_id = '$id'")"
    case "$state" in done | failed) break ;; esac
    sleep 10
  done
  case "$state" in done | failed) ;; *) fail "task $id has not ended in 4 hours" ;; esac
  # the server's own words since its start: it logs a request that fails
  log="$("$RUNTIME" logs --since "$("$RUNTIME" inspect --format '{{.State.StartedAt}}' "$server")" "$server" 2>&1)"
  calls="$(grep -cE 'https://[a-z.]*ollama\.com/(api|v2)|refresh failed|hydration failed' <<< "$log")"
  answers="$(grep -cE '\| 200 \|.*POST +"/(api/(chat|generate)|v1/(chat/completions|responses|messages))"' <<< "$log")"
  echo "task $id ended '$state'; answers of the model: $answers; new connections of its server to the outside: $(count); requests to ollama.com in its log: $calls"
  grep -q 'Ollama cloud disabled: true' <<< "$log" || fail "the model server does not say that its cloud is off"
  [ "$answers" -ge 1 ] || fail "the task ended without an answer of the model"
  [ "$(count)" = 0 ] && [ "$calls" = 0 ] || fail "the model server asked for something outside"
}

case "${1:-}" in
  green | red | weakened | sealed | main | cloud) "$1" ;;
  *) echo "usage: product_proofs.sh green | red | weakened | sealed | main | cloud" >&2; exit 2 ;;
esac
