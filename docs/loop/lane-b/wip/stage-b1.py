"""The tree of row B1 alone: HEAD + the reader, in a directory (argv[1])."""
import os, re, shutil, subprocess, sys
R = "/home/user/team-swarm"; OUT = sys.argv[1]
os.makedirs(OUT)
subprocess.run(f"git -C {R} archive HEAD | tar -x -C {OUT}", shell=True, check=True)
def text(p): return open(f"{R}/{p}").read()
def put(p, s, x=False):
    os.makedirs(os.path.dirname(f"{OUT}/{p}"), exist_ok=True)
    open(f"{OUT}/{p}", "w").write(s)
    if x: os.chmod(f"{OUT}/{p}", 0o755)
def once(s, a, b=""):
    assert s.count(a) == 1, (s.count(a), a[:80]); return s.replace(a, b)
for p in ["__init__", "markdown", "acceptance", "forms", "header", "registry", "migrations", "program", "check", "model", "leftover"]:
    put(f"agent/packs/{p}.py", text(f"agent/packs/{p}.py"))
for p in ["conventions/packs.md", "conventions/extensions.d/lane-b.toml", *(f"tests/test_lane_b_packs_{n}.py" for n in ("read", "exact", "registry", "good"))]:
    put(p, text(p))
shutil.copytree(f"{R}/tests/fixtures/packs", f"{OUT}/tests/fixtures/packs")
s = text("agent/packs/__main__.py")
i, j = s.index("COMMANDS = {"), s.index("def main(")
put("agent/packs/__main__.py", s[:i] + 'COMMANDS = {"check": "check:main"}\n\n\n' + s[j:])
s = text("ingest/engine_route.py")
s = s[:s.index("# --- which engine a task goes to")].rstrip() + "\n"
s = once(s, "import os\nfrom collections.abc import Iterable\n\n")
put("ingest/engine_route.py", s)
# the script: only `check`
s = text("scripts/pack.sh")
head = [l for l in s[:s.index("# The packs go into")].splitlines() if not re.match(r"#   (start|continue|status|write|runner|runner-down|runner-gone) ", l)]
s = "\n".join(head) + "\n" + s[s.index("# The packs go into"):]
s = once(s, 'MODEL_TYPED="${MODEL:-}" # the library has a MODEL of its own: the agents\'\n')
s = once(s, 'MODEL_OF_AGENTS="$MODEL"\n')
i, j = s.index("# The pack runner (deploy/compose.packs.yaml)"), s.index("base_branch() {")
s = s[:i] + s[j:]
s = "\n".join(l for l in s.split("\n") if not l.startswith("agents_model()"))
i, j = s.index("# The hosted engine that writes a pack here"), s.index('case "$command" in')
s = s[:i] + "\n" + s[j:]
i = s.index("repo_files() {"); j = s.index("\n}\n", i) + 3
s = s[:i] + s[j:]
i, j = s.index("  start)\n"), s.index('  *) die "no such command')
s = s[:i] + s[j:]
put("scripts/pack.sh", s, True)
s = text("mk/lane-b.mk")
s = once(s, "lane-b-check pack-check pack pack-continue pack-status pack-write", "lane-b-check pack-check")
s = once(s, "$(filter pack-check pack pack-continue pack-status pack-write,$(MAKECMDGOALS))", "$(filter pack-check,$(MAKECMDGOALS))")
i, j = s.index("# PACK and ENGINE have defaults"), s.index("endif\n")
s = s[:i] + "override FILE := $(value FILE)\noverride REPO := $(value REPO)\nexport FILE REPO\n" + s[j:]
s = s[:s.index("pack: ## run a prompt pack")].rstrip() + "\n"
put("mk/lane-b.mk", s)
s = text("docs/loop/lane-b/DECISIONS.md")
put("docs/loop/lane-b/DECISIONS.md", s[:s.index("## LB-7 ")].rstrip() + "\n")
s = text("docs/loop/lane-b/LEDGER.md")
put("docs/loop/lane-b/LEDGER.md", "".join(l for l in s.splitlines(True) if not re.search(r"\| B[2-7]( — [^|]*)? \|$", l.strip())))
for p in ("JOURNAL", "STATE", "HANDOFF"):
    put(f"docs/loop/lane-b/{p}.md", text(f"docs/loop/lane-b/{p}.md"))
