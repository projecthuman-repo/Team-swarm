# Lane D — decisions

## LD-001 — What keeps a result valid (D0)

A round of eight rows changes code in every commit, so "nothing outside the documents has
changed since" would make every proof stale the moment the next row begins. Each row's live
proofs name the files they stand on, the code they run through included (its scope in
`scripts/lane_d_check.sh`); a change there makes them stale and no block covers that. A path
of a scope that is not there would never change, so the check asks for each. The rows' own
tests count once they passed on a commit of this history, because D7 asks for the whole
suite and `make ci-local` on the last code, with nothing but documents and reports changed
since. The price is that the proofs are run again at the end: they are one script.

## LD-002 — What a block covers, and where the owner's items are (D0)

The charter blocks a failing check after three different attempts, so the lane's blocks
have one kind, `attempts`, with a file that tells them, and one key for one proof. The
proofs a rule of the swarm stands on (nothing reached from inside a job or a service, the
push to `main`, a weakened profile, "as before") have no key: they cannot be blocked. The
lane has no owner's page: an item is a line `- <key> — <the action>` of `HANDOFF.md`, whose
first line is the check's last line.

## LD-003 — What the canon's stage judges, and what it only names (D4)

The stage looks at what a change adds to manifests, container files and CI files, by the
names they hold and never by a search over text: a word in a comment or a README is no
dependency. The profile and with it a repository's answers are read at the base commit, so a
change cannot allow itself. Three choices follow from "never green for want of looking":

- A file that is a manifest by its name and cannot be read is red when the change made it so,
  and only named when it was so before. Red then also meets a test's empty `package.json` or a
  template with `{{ name }}`; `allow` does not answer that, the owner's own commit does.
- YAML that is no YAML (Helm templates) is read line by line and the stage says so.
- Sizes and depths are bounded (8 MB, TOML 1 MB, 30 parts in one TOML name): every reader
  was driven against files made to hang it.

What it cannot see is listed in `docs/STACKS.md` and stays guidance: imports in code, images
whose names come from a build argument or `.env`, Containerfiles with other names, packages
whose name on GitHub is not the product's. The escalation lane's model sees the canon only
through the gate's output, because that lane sends a task's text and the red output and
nothing else. A change could mark a file `skip-worktree` in its own clone; the gate looks at
commits, where that has no meaning.

## LD-004 — `canon` runs before `fast` (D4)

It takes less than a second, needs no tool, and what it finds is the wrong direction, not a
detail: a repair on top of it would be thrown away. The cost is that a task with both sees
the lint errors only after it.

## LD-005 — A tool is a version, addresses and checksums in one file (D1)

`deploy/tools.lock` is that file, and the build of the target image is the only thing that
fetches: a file whose checksum is another ends the build, wherever it comes from (a release,
PyPI, npm). A repository names a tool by its major version or by the exact one of the lock;
one the lock does not have goes into the profile's `[[toolchain.tool]]` with a checksum of
its own. Nothing resolves "latest", neither at build nor at task time.

## LD-006 — The conformance check finds mistakes, not malice (D1)

`containerfile = "<path>"` builds whatever the repository's owner wrote, on the agent image,
from the base commit. The check afterwards looks at what the swarm stands on: the user, the
entry point, `/app`, git, the interpreter, the loader's and Python's settings, and that the
build after it is not steered. It is no defence against an owner who means harm: they own the
machine. A change of an agent cannot reach it, because the file is read at the base commit.

## LD-007 — `python_skip` names what is left out of the image (D1)

GPU libraries are gigabytes that no check here can use. `profile-init` proposes the list,
the profile shows it, and the build prints it. What imports such a library without a guard
is red, which is the truth about that machine.
