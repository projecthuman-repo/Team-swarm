#!/bin/bash
# the stop of the writer under Bash 3.2 with a stand-in for docker
B=/tmp/claude-0/s/187625299374/scratchpad/chk-sh/bash32/bash; d=$(mktemp -d); cd /tmp/claude-0/s/187625299374/scratchpad/mine4
cat > $d/docker <<'X'
#!/bin/bash
D="$(dirname "$0")"
case "$1" in ps) echo id ;; rm) echo "$3" > $D/killed; kill "$(cat $D/runs)" ;;
run) while [ $# -gt 1 ] && [ "$1" != --cidfile ]; do shift; done; echo $$ > $D/runs; sleep ${MADE:-0}; echo 0123 > "$2"; exec sleep 60 ;; esac
X
chmod +x $d/docker; echo "# Plan: x" > $d/plan.md
for made in 0 5; do rm -f $d/runs $d/killed
MADE=$made RUNTIME=$d/docker SPEC=$d/plan.md ENGINE=local $B scripts/pack.sh write 2> $d/err & p=$!
until [ -s $d/runs ]; do sleep .1; done; sleep .3; kill -TERM $p; wait $p; echo "made $made rc=$? killed=$(cat $d/killed) $(cat $d/err | head -3)"; done
