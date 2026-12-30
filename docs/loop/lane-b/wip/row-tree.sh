#!/bin/bash
# row-tree.sh DIR: the tree of the next row, as a repository of its own with lint done
S=/tmp/claude-0/s/187625299374/scratchpad; rm -rf $1; python3 $S/stage.py $1 || exit 1; ln -s /home/user/team-swarm/.venv $1/.venv
git -C $1 init -q; git -C $1 add -A 2>/dev/null; git -C $1 -c user.name=t -c user.email=t@t commit -qm x
cd $1; .venv/bin/ruff check . | tail -3; .venv/bin/ruff format --check agent ingest scripts tests deploy | tail -2
.venv/bin/bandit -q -r agent ingest scripts -x tests --severity-level medium 2>&1 | grep -A3 Issue; .venv/bin/python scripts/agent_settings.py --check || echo SETTINGS
bash -n scripts/pack.sh; for f in $(git ls-files 'scripts/*.sh' | xargs grep -l "lane B\|lane_b" ); do bash -n $f; done; make -n lane-b-check > /dev/null || echo MAKE
grep -c "<<<<<<<\|>>>>>>>" -r agent docs mk conventions db deploy scripts tests -I --exclude-dir=.venv | grep -v ":0" | grep -v "test_" | head
