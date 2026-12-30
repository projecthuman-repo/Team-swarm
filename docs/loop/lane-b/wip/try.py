import sys
sys.path.insert(0,'/home/user/team-swarm')
from agent.packs import forms
for f in sys.argv[1:]:
    p=forms.read(f,open(f).read())
    print('##',f,p.form,p.name,p.program,p.number,p.title,p.engine,p.model,p.repository)
    for x in p.prompts: print('  ',x.number,x.title,'line',x.line,[t.name for t in x.tests],[g.name for g in x.gates],[c.name for c in x.constraints],x.engine,x.model,len(x.text))
    print('  checklist',len(p.checklist),'stop',p.stop and p.stop.line,'adrs',p.adrs)
    for x in p.problems: print('  PROBLEM',x)
    for x in p.notes: print('  note',x)
