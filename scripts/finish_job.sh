#!/usr/bin/env bash
# One long job at a time, detached from the session that started it (finish
# loop F1; docs/loop/FINISH.md §5).
#   finish_job.sh start <name> -- <command...>   refused while a job runs
#   finish_job.sh status                         one line
#   finish_job.sh wait                           blocks until the job ends, at
#                                                most FINISH_WAIT_S (540), one line
#   finish_job.sh stop                           ends the running job
# The job's output goes to docs/loop/logs/<name>.log. The heartbeat is the last
# time the job showed work — its log grew, its processes used the processor, or
# the containers used at least half a processor (a build, a model answering) —
# so a hung command goes stale even though it is still alive; not while some
# container is that busy, whether for this job or not.
# Exit codes of status / wait: 0 finished well · 1 finished with an error ·
# 2 no job · 3 gone (the machine was restored: start it again) · 4 running,
# but no heartbeat for FINISH_STALE_S (1800): diagnose · 5 running.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
LOGS="docs/loop/logs"
JOB="$LOGS/job" # name, pid, started, heartbeat, rc
BEAT_S="${FINISH_BEAT_S:-15}"
STALE_S="${FINISH_STALE_S:-1800}"
WAIT_S="${FINISH_WAIT_S:-540}"

# held for the job's whole life; no lock file = no job was ever started
# (a shared probe: two callers never take each other for a job)
locked() { [ -e "$JOB/lock" ] && ! flock -s -n "$JOB/lock" true; }
read_() { cat "$JOB/$1" 2>/dev/null; }

beat() { echo "$1" > "$JOB/heartbeat.new" && mv "$JOB/heartbeat.new" "$JOB/heartbeat"; }
members() { ps -o pid= -s "$1" | grep -vw "$1"; } # a session without its leader, the keeper
containers_cpu() { ps -eo cputimes=,cgroup:400= | awk '/docker|libpod/ { s += $1 } END { print s + 0 }'; }

run_job() { # in its own session; holds the lock on fd 9, which the job never gets
  local name="$1" log="$LOGS/$1.log" child last="" now work cpu cpu_last
  shift
  echo "$$" > "$JOB/pid"
  set -m # its own process group: a job that signals its group spares this keeper
  "$@" > "$log" 2>&1 < /dev/null 9>&- &
  child=$!
  set +m
  cpu_last="$(containers_cpu)"
  while kill -0 "$child" 2>/dev/null; do
    now="$(date +%s)"
    # bytes logged, and processor seconds of the job (this loop's shell excluded)
    work="$(stat -c %s "$log" 2>/dev/null) $(ps -o pid=,cputimes= -s "$$" | awk -v me="$$" \
      '$1 != me { s += $2 } END { print s + 0 }')"
    cpu="$(containers_cpu)"
    if [ "$work" != "$last" ] || [ $(((cpu - cpu_last) * 2)) -ge "$BEAT_S" ]; then beat "$now"; fi
    last="$work" cpu_last="$cpu"
    for _ in $(seq "$BEAT_S"); do
      kill -0 "$child" 2>/dev/null || break
      sleep 1 9>&-
    done
  done
  wait "$child"
  echo "$?" > "$JOB/rc"
}

status() {
  local name started beat now rc
  name="$(read_ name)"
  [ -n "$name" ] || { echo "job: none"; return 2; }
  started="$(read_ started)" beat="$(read_ heartbeat)" now="$(date +%s)"
  if locked; then
    if [ $((now - beat)) -ge "$STALE_S" ]; then
      echo "job $name: NO HEARTBEAT for $((now - beat))s: no output, no processor time (running $((now - started))s) — diagnose $LOGS/$name.log"
      return 4
    fi
    echo "job $name: running $((now - started))s, heartbeat $((now - beat))s ago — $LOGS/$name.log"
    return 5
  fi
  rc="$(read_ rc)"
  [ -n "$rc" ] || { echo "job $name: GONE without a result — start it again"; return 3; }
  echo "job $name: finished, exit $rc — $LOGS/$name.log"
  [ "$rc" = 0 ]
}

case "${1:-}" in
  start)
    name="${2:-}"
    if [ $# -lt 4 ] || [ "$3" != "--" ] || ! [[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || [ "$name" = job ]; then
      echo "usage: finish_job.sh start <name> -- <command...>" >&2
      exit 2
    fi
    shift 3
    mkdir -p "$JOB"
    exec 9> "$JOB/lock"
    flock -w 2 9 || { echo "refused: $(status 9>&-)" >&2; exit 1; }
    rm -f "$JOB/rc"
    echo "$name" > "$JOB/name"
    date +%s > "$JOB/started"
    beat "$(cat "$JOB/started")"
    setsid scripts/finish_job.sh _run "$name" "$@" > /dev/null 2>&1 < /dev/null &
    echo "job $name: started — $LOGS/$name.log"
    ;;
  _run)
    shift
    run_job "$@"
    ;;
  status) status ;;
  wait)
    end=$(($(date +%s) + WAIT_S))
    while line="$(status)"; rc=$?; [ "$rc" = 5 ] && [ "$(date +%s)" -lt "$end" ]; do sleep 2; done
    echo "$line"
    exit "$rc"
    ;;
  stop)
    locked || { status; exit; }
    pid="$(read_ pid)"
    # everything in the job's session except its keeper, which records the end
    for sig in TERM KILL; do
      members "$pid" | xargs -r kill -s "$sig" 2>/dev/null
      for _ in $(seq 20); do [ -n "$(members "$pid")" ] || break; sleep 0.5; done
    done
    for _ in $(seq 10); do locked || break; sleep 0.5; done
    status
    ;;
  *)
    echo "usage: finish_job.sh start <name> -- <command...> | status | wait | stop" >&2
    exit 2
    ;;
esac
