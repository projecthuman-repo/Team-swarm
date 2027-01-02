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
one the lock does not have goes into the profile's `[[toolchain.tools]]` with a checksum of
its own. Nothing resolves "latest", neither at build nor at task time.

## LD-006 — The conformance check finds mistakes, not malice (D1)

`containerfile = "<path>"` builds whatever the repository's owner wrote, on the agent image,
from the base commit. The check afterwards looks at what the swarm stands on: the user, the
entry point, `/app`, git, the interpreter, the loader's and Python's settings, and that the
build after it is not steered. It is no defence against an owner who means harm: they own the
machine. A change of an agent cannot reach it, because the file is read at the base commit.
The file has to lie under `.swarm/`: Forgejo refuses the bot every change of that folder, so
the rule holds on the server too and not only in the gate.

## LD-007 — `python_skip` names what is left out of the image (D1)

GPU libraries are gigabytes that no check here can use. `profile-init` proposes the list,
the profile shows it, and the build prints it. The first proposal named every such package; a
reader showed what that does to a repository whose code says `import torch` at its head: its
base, green on 4.4, turns red. A second rule, "every import of it is guarded", fell to the
next reader: a guard that only raises a better message, a test that patches `torch.cuda`, a
package that brings torch under another module's name. The rule now is the other way round
(`scripts/profile_gpu.py`): a package stays unless the code shows that it goes on without it and
nothing else that is installed wants it, by the lockfile's own graph; what cannot be told, a
requirements file included, is installed as before. A third reader broke that as well: a guard
shows that the code *loads* without `onnxruntime`, not that its tests pass, and they do compute
with it, on the processor. So no reading of the code decides about a library that computes on a
processor too; it stays, some GB large, and the profile says that `python_skip` can drop it. A
fourth reader found ten more ways to need a library that is guarded (`assert find_spec("cupy")`,
a flag set beside the import and raised on), and a fifth fourteen more after those were read too
(the guard in one file and its flag in another, a parameter's id, a doctest, a pytest setting).
Listing them does not end, so the code is not asked any more whether it can do without a library.
Nor is the lockfile asked who needs what: a sixth reader installed CuPy beside jax, and CuPy loads
the `nvidia-…` packages that only jax names, and an extra spelled `test_all` is `test-all` in the
lockfile. What is left is all or nothing: the GPU libraries of jax, TensorFlow and XGBoost are left
out where they are the only ones in the only Python lockfile and nobody but those three asks for
one or names it (a seventh reader had a second lockfile whose torch came with another package, an
eighth had it in the `requirements.txt` of the same folder). The three compute without them: that reader ran each, installed for real, with warnings
as errors.
Everything else is installed as on 4.4, and the profile says that `python_skip` can drop it, which
the owner can try in one run. A project with CuPy or PyTorch pays for it in the size of its image,
as before. The scientific shape has JAX.

A later Yarn's lockfile is held to the same: its `exec:` protocol runs a script of the
repository in the build whatever the flags say, so only packages of the registry and patches of
them are taken, and every other kind is refused by name. That reads the lockfile only. Yarn also
resolves what `package.json` or a catalog names and the lockfile lacks, and only then says that
the lockfile is out of date: the script had run by then, as root (4.5.0 to 4.17.0). Reading all
those files the way each Yarn does is a race; instead `deploy/target/no_child.cjs` is loaded
before Yarn and takes from its process every way to start another. No code of a repository or a
package runs in Yarn's own process, and an installation from the registry starts none.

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

## LD-020 — The canon is strict from the first day (D4)

The charter: red "when a change adds … something the canon avoids and the repository has not
allowed". A profile made before 4.5 allows nothing, so a repository built on Express is red
when a change adds more of it, until its owner answers. Letting old profiles pass was the
other way; it would have made the gate green for want of an answer. The red output says what to
use and how to allow it, `docs/STACKS.md` and `docs/TROUBLESHOOTING.md` say how an owner puts
that on `integration` (tried on the running server), and `SWARM_CANON=0` turns it off.

The lane's tests hold the canon's behaviour with a copy of the file as it was shipped, so that
an owner's edit turns no test red. The file itself is protected in this repository's profile:
a person changes it, never the swarm.

## LD-021 — F4's proof of a push ran on a new server, and a second one beside it (D5)

`finish_proofs.sh forgejo-push` pushes `main`'s tip to `integration` and expects the refusal of
the rule. Since the product round `integration` is ahead of `main`, so git itself refuses that
push, on 11 as on 15. The older proof is not edited: `lane_d_proofs.sh pushed` runs it as it is
against a new Forgejo 15, and `rights` asks the running server from `integration`'s own tip,
where only the rule can refuse: `main` and `integration` closed, `feature/*` open, the bot no
administrator. It reads the bot's token from `deploy/.secrets`, not from OpenBao.

## LD-022 — The cluster's task has a scripted model (D6)

The row is about the path: outbox, relay, stream, agent, gate, push. A model server on one node
of this machine would have proved less for more: a small model's failure looks like a broken
path. So `scripts/k8s_task.sh` gives one fixed edit, says so in its first and last line, and
asks git, the database and the network what became of it. What a model does on these shapes is
proved elsewhere.

## LD-023 — A name is a way out (D6)

The namespace's policy let every pod ask the cluster's DNS, which hands public names on, and a
name carries data (`<data>.example.com`). In compose the agents' network resolves nothing. So
the swarm's pods ask a second server of k3s's CoreDNS that knows the cluster's names alone.
The price: the installer refuses a cluster whose CoreDNS does not read `coredns-custom`. The
path was written for k3s, and a cluster where agents may ask any name would not be this swarm.

## LD-024 — No policy of a chart, and the proof asks through the neighbours (D6)

Network policies add up. The charts of PostgreSQL and Valkey each brought one with `egress: - {}`;
an agent is a superuser of the one (`COPY … FROM PROGRAM`) and may tell the other to connect
(`MIGRATE`), so it reached the internet through both while its own connections were refused. A
reader found it, not the proof. Their policies are off, the installer stops when any chart
brings one with a way out, and the proof asks through both, beside a pod outside the namespace
that does get answers.

## LD-025 — What a policy leaves open, the pod closes itself (D6)

A second reader found two more ways, by reading k3s's rules and then trying them: its network
policies accept every ping request, with any text in it, and a new pod is open until the policy
is in force, for about 50 ms. Neither can be closed by a policy. A cluster with another network
plugin would close them, but the charter asks for one node to run once, and Calico or Cilium in
its place would leave the owner of a k3s without either. So the pods in which an agent's code can
run (the agents, and PostgreSQL, whose superuser they are) have no group that may open a ping
socket, and a first container that waits until the policy holds and fails where none is enforced.
That container is worth more than its reason: until now a cluster that ignores policies would
have run the swarm without a word. Valkey, NATS and the relay run nothing an agent wrote.

A third reader restarted the node and saw that container pass where there is no policy at all:
while the mesh starts it carries nobody, and silence was all the container asked for. It now
wants a neighbour's answer beside the API server's silence. The same reader found that k3s opens
the ports of NodePort services on the node to every pod. k3s does not start with a range of one
port, so it is two ports wide in a k3s that the installer makes, and the RUNBOOK says what to do
about one that was there. The template for skills had neither the container nor the setting
against pings and has both now; under gVisor the setting has no effect, which its source says and
the RUNBOOK too. The proof asks one port by UDP and TCP now, of another namespace and of the node.
Each of its probes was tried with the policy opened by hand first: two of them had been deaf.

A fourth reader ran a skill under gVisor, where a pod resolves no name of the mesh, and none
started any more: that container asks by number now. It also froze k3s for 15 seconds on a
cluster without the policy: the API server is part of k3s, was silent, and five pods passed. So
two servers have to be silent, the second one CoreDNS, which runs on while k3s restarts; the
same freeze lets the script of before through and not this one. The range of node ports is in a
file of k3s's settings and no longer a flag, which would have won over what the machine's owner
writes there, and a k3s that had the wide range keeps its rules until the machine restarts.
