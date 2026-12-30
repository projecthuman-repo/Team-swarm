import sys; sys.path.insert(0,'/home/user/team-swarm')
from agent.packs import acceptance as a
import re
for t in ("INV-1, INV-9-12","ADR-0012-2fa-with-totp.md"):
    print(a._MORE.findall(t), a._RANGE.findall(t), a.ID.findall(t))
    rest=a.ID.sub(" ",a._RANGE.sub(" ",a._MORE.sub(" ",t))); print(repr(rest), a._named_part(rest), re.search(rf"\b{a._PREFIX}\d",rest))
