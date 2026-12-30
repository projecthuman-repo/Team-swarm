cd /home/user/team-swarm; rm -rf /tmp/claude-0/s/187625299374/scratchpad/sbx; cp -r deploy/forgejo/sandbox-repo /tmp/claude-0/s/187625299374/scratchpad/sbx; git -C /tmp/claude-0/s/187625299374/scratchpad/sbx init -q; git -C /tmp/claude-0/s/187625299374/scratchpad/sbx add -A; git -C /tmp/claude-0/s/187625299374/scratchpad/sbx -c user.name=t -c user.email=t@t commit -qm x
.venv/bin/python - <<'P'
import sys; sys.path.insert(0,'.')
from agent.packs import check, program
from agent.packs.registry import Repository
r=Repository.at('/tmp/claude-0/s/187625299374/scratchpad/sbx', name='swarm/sandbox-repo')
for f in ('sample-1','sample-red'):
    p=f'docs/loop/lane-b/proofs/{f}.md'
    packs=check.read_all([(p,open(p,'rb').read())]); program.check(program.in_order(packs), r); check.show(packs,r)
P
