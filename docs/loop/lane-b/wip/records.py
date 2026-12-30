"""records.py ROW 'journal text' 'state cell' 'state evidence': decisions, ledger, journal and state of a row."""
import datetime, sys
R = "/home/user/team-swarm/docs/loop/lane-b/"; rec = "/tmp/claude-0/s/187625299374/scratchpad/records/"
row, journal, cell, evidence = sys.argv[1:5]
low = row.lower()
def rd(p): return open(p).read()
new = rd(rec + low + ".decisions.md"); d = rd(R + "DECISIONS.md")
title = new.strip().splitlines()[0]
if title not in d: open(R + "DECISIONS.md", "w").write(d.rstrip() + "\n\n" + new.strip() + "\n")
l = rd(R + "LEDGER.md"); add = rd(rec + low + ".ledger.md")
if add.splitlines()[0] not in l:
    lines = l.splitlines(True); at = next((i for i, x in enumerate(lines) if "| B4" in x), len(lines))
    open(R + "LEDGER.md", "w").write("".join(lines[:at]) + add + "".join(lines[at:]))
now = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
open(R + "JOURNAL.md", "a").write(f"- {now} · {row} · {journal}\n")
s = rd(R + "STATE.md").splitlines(True)
for i, x in enumerate(s):
    if x.startswith(f"| {row} |"):
        name = x.split("|")[2].strip(); s[i] = f"| {row} | {name} | {cell} | {evidence} |\n"
open(R + "STATE.md", "w").write("".join(s))
