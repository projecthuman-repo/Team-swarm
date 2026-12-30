import sys, time, multiprocessing as mp
sys.path[:0]=['tests','.']
import test_lane_b_packs_exact as t
from agent.packs import markdown, migrations, program, forms
N=10_000
def rep(x,n=None): return (x*(N//len(x)+1))[:n or N]
long = {"sp":"# a" + " " * (N-9) + "b", "##":"#"*N, "a/":rep("a/"), "A-":rep("A-"), "rng":rep("INV-1 to "),"bt":"`"*N, "`a":rep("`a"), "**":"*"*N, "|":rep("| "), "test_":rep("test_",N-2) + "::", "-":rep("- "),"inv/":rep("INV-1/"), "V":rep("V1_"), "mig":rep("migrations/"), "(":"("*N, "a ":rep("a "), "a.":rep("a."), "tests:":rep("tests: "), "gates and":rep("all exact "), "copy each":rep("copy each prompt "), "::":rep("a::"), "[":"["*N, "a.py::":rep("a.py::"), "sp-only":" "*(N-1)+"x", "__":rep("_"), "INV-1, ":rep("INV-1, "), "1, ":"INV-1"+rep(", 1",N-6)}
fs={"plain":lambda l: markdown.plain(l),"mig":lambda l: migrations.in_text(l),
 "constraints":lambda l: t.chained(t.prompt(constraints=l)),"tests":lambda l: t.chained(t.prompt(accept=f"Tests: {l}\n\nCI gates: lint")),
 "gates":lambda l: t.chained(t.prompt(accept=f"Tests: none\n\nCI gates:\n- {l}")),
 "note":lambda l: program.check([t.chained(t.prompt(note=l))], t.repo()),
 "plainform":lambda l: forms.read("p.md","# T\n"+l+"\n\n## A\n"+l),
 "charter":lambda l: forms.read("p.md","# T\n**A1 · x.** "+l+"\n**A2 · "+l),
 "set":lambda l: forms.read("p.md","# T\n\n## A\nEngine: "+l+"\n"+l+"\n<!-- "+l+" --> x\nx"),
 "head":lambda l: t.chained(t.prompt(title=l)),
 "repo":lambda l: t.repo(**{"docs__a.md": l[:4990], "docs__adr__0001-a.md": f"# {l[:4980]}\n{l[:4990]}"}).rules}
def one(a):
    k,f=a; s=time.monotonic(); fs[f](long[k]); return time.monotonic()-s
if __name__=="__main__":
    end=time.monotonic()+50
    with mp.Pool(3) as p:
        jobs=[((k,f),p.apply_async(one,((k,f),))) for k in long for f in fs]
        worst=0
        for a,j in jobs:
            try: d=j.get(max(0.1,end-time.monotonic()))
            except mp.TimeoutError: print("TIMEOUT",a,flush=True); continue
            except Exception as e: print("ERR",a,repr(e)[:200]); continue
            worst=max(worst,d)
            if d>0.4: print(a, round(d,2),flush=True)
        print("worst",round(worst,2)); p.terminate()
