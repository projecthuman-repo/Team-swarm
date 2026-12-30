#!/bin/bash
# copy.sh DIR: the main tree as it stands, as a repository of its own
R=/home/user/team-swarm; rm -rf "$1"; mkdir "$1"; git -C $R ls-files -co --exclude-standard | tar -C $R -cf - -T - | tar -C "$1" -xf -
ln -s $R/.venv "$1/.venv"; git -C "$1" init -q; git -C "$1" add -A 2>/dev/null; git -C "$1" -c user.name=t -c user.email=t@t commit -qm x
