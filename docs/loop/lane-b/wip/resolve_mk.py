"""mk/lane-b.mk after a merge: both sides' lines, without what this file must not have."""
import re, sys
p = sys.argv[1]
s = open(p).read()
s = re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", lambda m: m[1].rstrip("\n") + "\n\n" + m[2], s, flags=re.S)
s = s.replace("""# what is typed reaches the script as it is: make expands nothing in it
pack-check: override export FILE := $(value FILE)
pack-check: override export REPO := $(value REPO)
""", "")
open(p, "w").write(re.sub(r"\n{3,}", "\n\n", s))
