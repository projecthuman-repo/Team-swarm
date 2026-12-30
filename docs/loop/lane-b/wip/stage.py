"""The tree of row B2: HEAD (with B1) + everything of the main tree but the writer (B4)."""
import os, re, shutil, subprocess, sys
R = "/home/user/team-swarm"; OUT = sys.argv[1]
os.makedirs(OUT)
subprocess.run(f"git -C {R} archive HEAD | tar -x -C {OUT}", shell=True, check=True)
said = subprocess.run(["git", "-C", R, "status", "--porcelain", "-uall"], capture_output=True, text=True, check=True).stdout
LATER = {"agent/packs/write.py", "tests/test_lane_b_packs_write.py", "scripts/lane_b_proofs.sh",
         "docs/loop/lane-b/proofs/plan.md"}
for line in said.splitlines():
    p = line[3:]
    if p in LATER or line.startswith(" D"): continue
    os.makedirs(os.path.dirname(f"{OUT}/{p}") or OUT, exist_ok=True)
    shutil.copy2(f"{R}/{p}", f"{OUT}/{p}")
def edit(p, f):
    s = open(f"{OUT}/{p}").read(); t = f(s); assert t != s, p; open(f"{OUT}/{p}", "w").write(t)
def once(s, a, b=""):
    assert s.count(a) == 1, (s.count(a), a[:90]); return s.replace(a, b)
def cut(s, a, b):
    i = s.index(a); return s[:i] + s[s.index(b, i):]
def sh(s):
    s = "\n".join(l for l in s.split("\n") if not re.match(r"#   write ", l))
    i = s.index("repo_files() {"); s = s[:i] + s[s.index("\n}\n", i) + 3:]
    s = cut(s, "# The hosted engine that writes a pack here", 'case "$command" in')
    s = cut(s, "  write)\n", "    ;;\n"); s = once(s, "    ;;\n    ;;\n", "    ;;\n")
    return s
edit("scripts/pack.sh", sh)
edit("agent/packs/__main__.py", lambda s: once(s, ', "write": "write:main"'))
def mk(s):
    assert s.count(" pack-write") >= 2; s = s.replace(" pack-write", "", 2)
    s = once(s, "override SPEC := $(value SPEC)\noverride OUT := $(value OUT)\n")
    s = once(s, "ENGINE_GIVEN SPEC OUT", "ENGINE_GIVEN")
    s = re.sub(r"\npack-write: ##[^\n]*\n\t[^\n]*\n", "", s)
    return s.rstrip() + "\n"
edit("mk/lane-b.mk", mk)
def packs(s):
    s = re.sub(r"make pack-write [^\n]*\n", "", s, count=1)
    s = once(s, "read packs you have, run them, and write one from a plan.", "read packs you have and run them.")
    return cut(s, "## `make pack-write", "## Where it is kept")
edit("docs/PACKS.md", packs)
def lb8(s):
    i = s.index("## LB-8 "); j = s.find("\n## LB-", i)
    return (s[:i].rstrip() + "\n" + ("" if j < 0 else "\n" + s[j + 1:]))
edit("docs/loop/lane-b/DECISIONS.md", lb8)
edit("docs/loop/lane-b/LEDGER.md", lambda s: "".join(l for l in s.splitlines(True) if not re.search(r"\| B4( — [^|]*)? \|$", l.strip())))
if os.path.exists(f"{OUT}/docs/HOSTED_ENGINES.md"):
    edit("docs/HOSTED_ENGINES.md", lambda s: cut(s, "- **`make pack-write` with", "\nIt goes to the maker"))
