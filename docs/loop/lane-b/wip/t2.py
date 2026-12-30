import sys
sys.path.insert(0,'/home/user/team-swarm')
from agent.packs import forms
p=forms.read('c',open('docs/loop/lane-b/CHARTER.md').read())
print(p.prompts[1].text); print(len(p.context), sum(len(l) for l in p.lines[22:31]))
