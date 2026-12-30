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

## LD-008 — A service has no network, and a socket is its only door (D2)

The charter asks for a network without egress. A private network still has neighbours: two
runs at once would meet there, and compose makes it on whatever address range the machine
has left. So each service runs with `network_mode: none`, and the gate reaches it through a
unix socket in a volume that is mounted read-only beside the gate. The gate listens on
`127.0.0.1` and passes on; tests see an ordinary address. From inside a service nothing at
all answers, which is more than the row asks.

## LD-009 — New for each run means a lease (D2)

A gate container cannot start containers (that would need the runtime's socket), and a fresh
container per run costs seconds. So a service waits, ready, for one run: the gate holds a
connection for as long as it needs it, and when it lets go the container ends itself and the
runtime starts a new one with nothing in it (its data are on a tmpfs). One run at a time;
others wait. The wait is not part of a check's time limit.

## LD-010 — The process that guards a service is not the service's user (D2)

A test may be a superuser in Postgres and start programs there. In the first version such a
program could take the socket and serve the next run. Now the container's process 1 empties
the folder of the socket as one user, runs the service as another, gives up what it had as
root before the first byte from outside, and ends the container when the run ends.

## LD-011 — What a command leaves running ends with it, where there are services (D2)

A daemon left by one check could hold a service of the next. Each gate becomes the parent of
what its commands leave behind (Linux's child subreaper) and ends it. That makes a check that
relies on a daemon from the check before red in every gate, where it used to differ from gate
to gate. A profile without services keeps the behaviour of 4.4.

## LD-012 — No service is no verdict (D2)

A test that fails because Postgres is not there says nothing about the change. So this is
never red and never green: the agent's task is tried again, the pull request keeps no
verdict and the reason is in the log, the escalation lane stops. A change that shuts a
service down from its own test therefore is never judged; it is never merged either.

## LD-013 — Forgejo 15 and not a newer one, and the runner stays (D5)

The charter asks for the current LTS. That is 15 (supported until 2027-07-15); 11 has had no
fixes since 2026-07-16. The runner has a version line of its own, and 13.3.0 speaks to both.

## LD-014 — Each series has its own data (D5)

A newer Forgejo migrates its database for good, and an older one refuses it. The first
version of `deploy/forgejo/series.sh` carried the data upwards at every change to 15 and
kept one copy per series. A reader showed that going 15, 11, 15, 11 then deleted what had
been made on 15, without a word. Now a series that ran here before goes on with its own data
and only a new one begins with the other's. A kept copy is replaced only by a later state of
the same series, so no order of changes can lose anything; the price is a copy on the disk
for each series, and that work made on one is not on the other.

## LD-015 — A runner's registration belongs to the server's container (D5)

A runner that was registered on 11 stops when 15 answers, and stays stopped after it has
been registered again until it is restarted. `scripts/forgejo_gates.sh` therefore remembers
which container it registered with and restarts the runner when that is another.

## LD-016 — A tool that writes into `node_modules` writes to a folder of the run (D3)

Vite and Vitest put a bundled configuration and their caches under `node_modules`, which in a
target image is read-only and shared. The agents that built the first shapes went around it with
`--configLoader runner`, which cannot load every configuration. `node_writes` names those folders
instead; the image has links there to folders under `/tmp`. `.bin` and `.pnpm` cannot be
named: what is run comes from the image only.

A reader then showed a red change turn green: Vitest 5 keeps translated modules in
`.vitest-cache`, its key does not know `tsconfig.json`, and the second gate of a task read what
the first had left. So these folders are empty before every gate and every scratch worktree,
whatever is named, and `.vitest-cache` is not proposed: Vitest goes without it.

## LD-017 — Tests that `[tests] run` does not run are named (D3)

A profile has one command that is handed test files. A new file it cannot find makes it end with
an error, which on the base read as "the new test fails without the change". So the profile
names the others under `also`: protected like every test, run by a check of the full stage,
never handed to `run`. The price: a bug fix whose only new test is an end-to-end one is asked
for a test that `run` runs.

## LD-018 — The shapes are written for this and not copied (D3)

Each is a small service somebody could have brought, with real versions in its lockfile and
nothing of any project of the owner's. Their manifests say MIT, as such projects do.

## LD-019 — What a proposal does not know, it says (D3)

Native builds, GPU packages, a script it cannot take apart: each is a comment at the head of the
proposed profile. A detector never leaves tests out without a word.
