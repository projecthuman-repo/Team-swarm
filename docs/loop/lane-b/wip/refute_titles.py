import sys, traceback
sys.path.insert(0, sys.argv[1])
from agent.packs import write
from tests.test_lane_b_packs_write import SPEC, repository, PLAN
def ask_of(plan):
    return lambda q, s: plan
around = write.setting("ledger.md", SPEC, repository(), [], ())
print([r[0] for r in around.rules])
for t in ["ISO-8601 dates","UTF-8 names","RFC-7231: caching","SHA-256 digests","ADR7: The report","ADR0002 — The report","TLS-1.3 only","AES-256 encryption of backups","ADR-2 the","INV-1: x", "INV-9: x"]:
    try:
        o = write.outline(SPEC, around, ask_of({**PLAN, "prompts":[{"title":t,"objective":"It prints."}], "decisions":[t]}))
        print(repr(t), "->", [p["title"] for p in o["prompts"]], o["adrs"], o["decided"])
    except Exception as e:
        print(repr(t), "->", type(e).__name__, e)
for s in ["none","None.","No TODO in the tests.","No decision is TBD.","Keine Entscheidung ist offen.","No rule is undecided.","","No open decisions","Nothing is TBD in the ADRs.", "No test is there as TODO.", "There are no undecided decisions.", "No gate is identified as not applicable.", "No tests are TODO."]:
    print(repr(s), write._none(s))
