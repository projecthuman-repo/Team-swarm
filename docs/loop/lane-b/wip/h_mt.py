import sys, asyncio; sys.path.insert(0, ".")
from agent.packs import start
from agent.packs.registry import Repository
R = Repository("swarm/sandbox-repo", {}, {}.__getitem__)
print(asyncio.run(start._connected(lambda c: start.start([("p.md", b"# x\n## one\ndo it\n")], R, start.Typed(), c, "swarm/sandbox-repo"))))
