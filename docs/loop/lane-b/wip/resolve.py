"""resolve.py TREE: the conflicts lane B's rows make with one another, settled: both sides stay."""
import re, subprocess, sys
T = sys.argv[1]
names = subprocess.check_output(["git", "-C", T, "diff", "--name-only", "--diff-filter=U"], text=True).split()
C = re.compile(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", re.S)
def both(s, between=""):
    return C.sub(lambda m: m[1].rstrip("\n") + "\n" + between + m[2], s)
for n in names:
    s = open(f"{T}/{n}").read()
    if n == "conventions/extensions.d/lane-b.toml":
        s = both(s, "\n[[extension]]\n")
    elif n == "mk/lane-b.mk":
        s = both(s, "").replace(".PHONY: lane-b-check pack-check\n", "")
        s = s.replace("""# what is typed reaches the script as it is: make expands nothing in it
pack-check: override export FILE := $(value FILE)
pack-check: override export REPO := $(value REPO)
""", "")
        s = s.replace(".PHONY: lane-b-check pack-check engine-lane hosted-key\n", ".PHONY: engine-lane hosted-key\n")
        s = s.replace("""# the Makefile's own ENGINE (engine-image) is not an answer: only a typed one counts
engine-lane: override export ENGINE := $(if $(filter file,$(origin ENGINE)),,$(value ENGINE))
hosted-key: override export PROVIDER := $(value PROVIDER)
hosted-key: override export FILE := $(value FILE)
""", "# --- hosted engines (row B5; docs/HOSTED_ENGINES.md) " + "-" * 38 + "\n")
        if "engine-lane:" in s:
            s = s.replace("pack-write,$(MAKECMDGOALS)", "pack-write engine-lane hosted-key,\\\n  $(MAKECMDGOALS)")
            s = s.replace("override OUT := $(value OUT)\n", "override OUT := $(value OUT)\noverride PROVIDER := $(value PROVIDER)\n")
            s = s.replace("ENGINE_GIVEN SPEC OUT\n", "ENGINE_GIVEN SPEC OUT PROVIDER\n")
            s = s.replace("\t@./scripts/engine_lane.sh\n", "\t@ENGINE=\"$$ENGINE_GIVEN\" ./scripts/engine_lane.sh\n")
        s = re.sub(r"\n(#[^\n]*\n)(?=[a-z])", r"\n\1", s)
        s = re.sub(r"(\t[^\n]*\n)(# )", r"\1\n\2", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
        for target in re.findall(r"^([a-z-]+):.*?## .*\n(?:\t.*\n)+", s, re.M):
            assert len(re.findall(rf"^{target}:.*## ", s, re.M)) == 1, target
    elif n == "deploy/agent-settings.toml":
        def names_of(m):
            out = []
            for x in re.findall(r'"([A-Z_0-9]+)"', m[1] + m[2]):
                if x not in out: out.append(x)
            lines, line = [], " "
            for x in out:
                if len(line) + len(x) + 4 > 96: lines.append(line); line = " "
                line += f' "{x}",'
            return "\n".join([*lines, line]) + "\n"
        s = C.sub(names_of, s)
    elif n in (".env.example", "scripts/start.sh", "scripts/stop.sh", "scripts/task.sh", "scripts/lane_b_status.sh"):
        s = both(s)
    elif n == "db/schema.sql":
        s = both(s)
    elif n == "docs/RUNBOOK.md":
        s = both(s)
        rows = [l for l in s.splitlines(True) if l.startswith("| `018_")]
        if len(rows) == 2: s = s.replace(min(rows, key=len), "")
        a = [l for l in s.splitlines(True) if l.startswith(("| `018_", "| `019_"))]
        s = s.replace("".join(a), "".join(sorted(a)))
    elif n == "tests/test_lane_b_contract.py":
        s = both(s)
        s = re.sub(r'TABLES = .*?\n(?=\n\n)', """TABLES = ("packs", "pack_prompts", "hosted_runs", "hosted_lanes", "hosted_routes",
          "hosted_route_calls", "tasks")  # fmt: skip
MIGRATIONS = ("016_packs.sql", "017_task_engine.sql", "018_hosted_runs.sql",
              "019_hosted_routes.sql")  # fmt: skip
""", s, count=1, flags=re.S)
        s = re.sub(r'(        "DROP TABLE [^\n]*\n)+', """        "DROP TABLE pack_prompts, packs, hosted_runs, hosted_lanes, hosted_route_calls, "
        "hosted_routes; "
""", s)
    else:
        print("BY HAND:", n); continue
    open(f"{T}/{n}", "w").write(s); print("settled:", n)
