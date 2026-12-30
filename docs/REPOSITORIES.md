# Several repositories

The swarm works on as many repositories as you add, at the same time. Each has its own copy
in the local Forgejo, its own image with its toolchain and dependencies, its own local check
of pull requests, and its own tasks. For what comes from GitHub and goes back there, see
[GITHUB.md](GITHUB.md).

## Add, list, choose

```bash
make add-repo SRC=../numbers
make add-repo SRC=https://github.com/you/shop.git NAME=shop
make repos
make task REPO=shop TITLE="Add a discount to the cart" BODY=../discount.md
make status REPO=numbers
```

- **`make add-repo SRC=<folder or address> [NAME=]`** copies a repository in and serves it
  beside those that are there. `SRC` is only read. An address may be of a private repository,
  if `git` or `gh` on this machine can read it. The first one you add takes the place of the
  sample; every further one gets a worker, a check and queues of its own.
- **`make repos`** lists them. For each it says whether the swarm starts from green, who works
  on it, how many tasks are under way, its image and where it came from. `CHECK=1` runs each
  one's checks again first, and with `REPO=<name>` those of that one alone.
- **`REPO=<name>`** says which one you mean, for `task`, `status`, `results`, `sync`,
  `publish`, `inject` and `escalation`. Without it a command means the one used last; `make
  repos` marks that one with `*`.

With one repository nothing of this shows: the containers, the commands and what they print
are those of 4.4.

All of them belong to one owner in the local Forgejo, `swarm` as shipped (`FORGEJO_OWNER`). With
another owner in the settings, a further repository is refused.

## How they share the machine

The first repository has the four agents. Each further one has one worker, which takes the
tasks of all four roles, and three small containers for its local check. `SWARM_REPO_WORKERS=2`
in `deploy/.env`, and then `make start`, gives each further one two workers. The model is one and the same: on the
processor it works on one task at a time, so two tasks at once take about as long as one after
the other.

A worker runs only tasks of its own repository, on that repository's image. If a further one's image
does not build at `make start`, or its local check does not start, it gets no containers. `make
repos` and `make status` say why, the others go on, and the next `make start` tries it again. If the
image does not build while you add a repository, it is not served, and a copy made just then does not
stay: mend it, commit, and run `make add-repo` again. A copy that was there before is kept as it is;
with a new `NAME=` you get today's commit.

**Whose the four agents are** is decided when they are started, and stays so until the next
`make start` or `make swarm`. That matters only to somebody who sets `FORGEJO_REPO` in a shell.
A command that would leave tasks behind is refused, and says how many wait and what to do; so is
giving the four agents to another repository while any task waits for them.

## New commits of the source

```bash
make sync REPO=shop
```

The copy's `main` goes on to the commit the source has now, and never the other way round. Then
the same commits go into `integration`, by a pull request that the local check has to pass.
What the swarm has merged stays. Run it as often as you like; it can be interrupted.

It reads the source's default branch, or, for a folder, the branch that was checked out when
you added it. `BRANCH=<name>` follows another one from now on.

It stops, opens an issue labelled `needs-human` in the copy, and prints the issue's address when

- the new commits **conflict** with what the swarm has merged. The issue names the files and
  has the commands that settle it. The last of them is `make sync REPO=shop
  SETTLED=integration:<commit>`, with the commit you made. It has to pass the same check.
- the **check is red** with the new commits. The issue has what the check said.
- the source's **history was written anew**, so that commits the copy already has are gone
  there. The issue lists them. `REWRITTEN=<commit>` joins the two if that is what you want.

Where the new commits change a lockfile or the checks profile, the image is made again first.
While a task of the repository is under way `make sync` refuses that: run it again when the task
has ended.

`make sync` on a machine where no swarm runs, and `make sync GROUPS="agent dev"` anywhere, is
the Python environment of who develops the swarm itself, as in 4.4.

## Take one out

```bash
make remove-repo NAME=shop
make remove-repo NAME=shop DATA=delete
```

The first ends its worker, its check and its queues, and keeps its copy in Forgejo, its tasks
and its image: `make add-repo` with the same `SRC` and `NAME` takes it up again. The second
deletes the copy and the image too. Your own repository is touched by neither. It is refused
while tasks of that repository are under way.

**`DATA=delete` asks nothing, and what is only in the copy is gone with it:** merged work that you
did not fetch or publish, and open pull requests, also one whose check still runs. Run `make results
REPO=shop` or `make publish REPO=shop` first.

## One at a time, as in 4.4

`SWARM_REPOS_AT_ONCE=0` in `deploy/.env`: `make add-repo` switches from one repository to the
other, and only one is active.

## What to know before you add a second one

- **They are not sealed off from each other.** All agents use one account in the local Forgejo.
  Code of one repository that runs in its agent could open a pull request in another one; that
  one's own checks would still have to pass before it is merged into `integration`, and `main`
  stays yours. Repositories whose code must not know of each other belong on two machines. On one,
  delete the first (`make remove-repo NAME=<first> DATA=delete`) before you add the second.
  `SWARM_REPOS_AT_ONCE=0` does not keep them apart: the earlier copy stays in the same Forgejo, and
  the same account can read it.
- **The optional engines and the chat** (`make engines`, `make codex-engine`, `make chat`) work
  for the first repository.
- **Kubernetes** (`deploy/k8s/`) serves one repository.
