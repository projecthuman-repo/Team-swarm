#!/bin/bash
# a fresh copy of the main tree at mine-b4, with rows B5's and B6's modules laid over it
set -e
R=/home/user/team-swarm; T=/tmp/claude-0/s/187625299374/scratchpad/mine-b4
rm -rf "$T"; mkdir -p "$T"
tar -C "$R" --exclude=./.git --exclude=./.venv --exclude=node_modules --exclude=./docs/loop/logs -cf - . | tar -C "$T" -xf -
cp /home/user/lanes/b5/agent/hosted/*.py "$T/agent/hosted/"
cp /home/user/lanes/b6/agent/gateway.py "$T/agent/"
ln -sfn "$R/.venv" "$T/.venv"
