# Decisions of lane C

Numbered LC-1 on; lane A folds them into `docs/loop/DECISIONS.md`.

## LC-1 — C0: what the check asks

As the product round's: rows from artifacts, a recorded result counts only on the code it
ran on. Two differences. The evidence table is called `product-evidence.tsv` because
`scripts/finish_record.sh` gives a table of that name the strict idea of code (everything
but `docs/` and `eval/reports/`), and no shared file had to change for it. A proof on the
running swarm also outlives a change of the test modules `tests/test_*.py`, which no proof
uses (`tests/fake_engine.py` and the fixtures count: proofs mount them); it has a committed
log besides, which names the commit and ends in `PROOF: PASS`.

The first line of `HANDOFF.md` must be the check's last line, so row C7 compares it with
the line the other rows lead to. The owner's items are written out in `HANDOFF.md` itself.

## LC-2 — C1: where a repository's tasks run

**The first repository keeps the place of 4.4** — `FORGEJO_REPO` and `AGENT_IMAGE` in
`deploy/.env`, the four agents, the queues `swarm.tasks.<role>`, the services of the
profile `gates`. With one repository nothing else exists, so nothing else can behave
differently.

**Each further one gets containers of its own**, generated into
`deploy/.local/compose.repos.yaml` (git-ignored) and prefixed `repo-<key>-`:

| service | what | why its own |
|---|---|---|
| `…-agent` | one worker for the four roles, on the repository's target image | a task runs where its toolchain and its dependency caches are; an agent has no container socket to start another image with, and gets none |
| `…-gate-sandbox` | the checks' sandbox, on the same image | the same |
| `…-gate-checker`, `…-actions-runner` | judge, merge, one job at a time | `agent/ci_checker.py` and the registration (one repository's scope) stay what the product round proved; a checker that serves several would have to be told which by a caller it does not trust |

One worker instead of four: on the processor one task runs at a time anyway, and four idle
workers a repository cost memory. `SWARM_REPO_WORKERS` asks for more. It has one durable
consumer per tier, over its four roles: with one per role it would never come to a triage
task while backend tasks keep arriving.

**One that fails keeps nobody waiting.** A further repository whose image does not build, or
whose local check does not start, has no containers at all until the next `make start`: not
a worker on yesterday's agent code, and not pull requests that nobody judges. `make status`
and `make repos` say which and why.

**A known limit: one bot.** Every agent uses the one account `swarm-bot`, and OpenBao opens
for each of them with the development token of `deploy/compose.yaml`. In 4.4 that reached
every repository of this Forgejo too, but only one had a checker that merges. With several,
code of repository B that runs in B's agent could open a pull request in A, and A's checker
would merge it into A's `integration` once A's checks are green; never a change to what
defines the checks, and never into `main`: 4.4's rule for that branch refuses pushes and
says nothing of who may merge there, so the server now has a hook that refuses the bot both
(`deploy/forgejo/pre-receive-swarm-human.sh`). A bot account per repository would not close
the rest while the token of OpenBao is one for all. So: repositories whose code may not know of each
other do not belong on one swarm. `SWARM_REPOS_AT_ONCE=0` gives 4.4's reach back, where the copies
of before stay readable as well: only `make remove-repo DATA=delete` takes one away.

**The message says where it belongs.** `Task.repo` (16, `owner/name`) and `Task.queue`
(17, the key; empty for the first repository). The subject is
`swarm.tasks.repo.<key>.<role>[.<tier>]`, inside the stream that is there and disjoint from
every consumer that is there. A worker that meets a task of another repository ends it with
that reason: it never runs it on its own image.

Rejected: one dispatcher that starts containers (needs the container socket); routing in the
relay (the outbox's subject decides, nothing else); a table of repositories in Postgres (a
second truth beside the containers and `deploy/.local`, needed before Postgres is up).

## LC-3 — C1: the switch, and what adding means

`SWARM_REPOS_AT_ONCE=1` is the default; `0` is 4.4: one active repository, adding switches,
refused while tasks are under way. A tree without `scripts/repos_lib.sh` behaves the same
way, which is how the tests of 4.4 (`tests/test_p1_commands.py`, their tree is a fixed list
of scripts) go on testing the path of the switch, unedited. Where a new repository would take the
first place, all tasks that wait for the four agents are counted, with the switch at `0` too:
their queues are the same whoever has the place.

**One owner.** The four agents, the bot's rights and the protected branches are of one account's
or organisation's repositories. So a further repository under another `FORGEJO_OWNER` than the
first one's is refused; who the first one's is, is noted with the place
(`deploy/.local/owner`), because a shell may name another at the next command.

The sample `swarm/sandbox-repo`, which `make start` makes, is displaced by the first
repository as in 4.4. Adding one that is there makes it the one the commands use.

## LC-4 — what 4.4 does that the post did not know

- `make ingest-container` reads the issues of `swarm/sandbox-repo` whatever repository is
  active: compose gives the ingest container no `FORGEJO_REPO`. Repaired in C1.
- A failed task's needs-human issue is opened in the active repository, whichever the
  task's is. Repaired in C1.
- 4.4 has a `make sync` already: `uv sync --frozen`, for who works on the swarm itself.

## LC-5 — C2: one `make sync`, both meanings

The post asks for `make sync [REPO=]`; the target exists (LC-4), and no command of 4.4 may
go. So `make sync` does what each asker means and nothing is taken away:

| said | the Python environment (4.4) | the source's new commits |
|---|---|---|
| `make sync` | yes; not where a swarm runs and no `.venv` is there | yes, where a swarm of this checkout runs and works on a repository that has a source |
| `make sync REPO=x` | no | of `x` |
| `make sync GROUPS=…` or `EXTRAS=…` | yes | no |

On a machine without a started swarm the plain command is 4.4's to the letter. The one
exception in the table is for somebody who uses the swarm and does not develop it: whoever
asks for new commits is not handed 1.2 GB of Python packages. It says so in a line, with
the switch that asks for them: `make sync GROUPS="agent dev"`. `BRANCH=`, `SETTLED=` and
`REWRITTEN=` are the source's as `REPO=` is.

## LC-6 — C1: how a job finds the checker of its repository

The workflow of a repository names `http://${GATE_CHECKER:-gate-checker}:8300`; the runner of
a further repository sets `GATE_CHECKER` for its jobs in its own configuration (`runner.envs`).
So one workflow text serves every repository, and nothing in it is anybody's to change: the
checker's own answer is what counts, and it reads one repository only. A workflow of 4.4 that
is already on `main` of the first repository goes on working as it stands; it is renewed only
where a repository becomes a further one.

## LC-7 — C1: what is not there, and what is refused

- `make add-repo` and `make remove-repo` ask first whether the images here know of several
  repositories. A 4.4 swarm that was updated and not started again would give the new
  repository's worker the first one's queue.
- `make remove-repo` of the first repository puts the sample in its place, so it refuses
  where a repository of the user's has the sample's name, and where the first place is only
  a shell's `FORGEJO_REPO`. A further one that `deploy/.env` names already, to be the first after
  the next `make start`, goes with that line: it names again whose the agents are.
- The Kubernetes manifests (`deploy/k8s/`) serve one repository, as in 4.4.
- The optional engines (`mini-engine`, `codex-engine`) serve the first repository only; a
  further one runs the default engine.

## LC-8 — C1: who says which repository a command means

In this order: `REPO=` of the command line; the shell's `FORGEJO_REPO`; the one used last;
the first. `REPO=` and `FORGEJO_REPO=` both on one command line are refused. What runs on the
machine itself (`inject`, `ingest`, `escalation`, `dlq`, `dlq-replay`) gets the same answer
from `mk/lane-c.mk`, which hands `REPO=` over by name: GNU make before 4.4 does not pass the
command line's variables to `$(shell)`, and a Mac has 3.81. Only `dlq` and `dlq-replay` also
name the repository `deploy/.env` has where the shell names another in its place: a task of
it can be given back, but nobody reads its issues, because no worker would do them.

**Which one is the first** is whose the four agents are, and that is noted when they are
started (`deploy/.local/first-repo`). In 4.4 every command asked `FORGEJO_REPO` anew; with a
queue for each repository, another word in the shell at the next command would have moved
the tasks of one to the agents of another. The first place goes, by `make start` or `make
swarm`, to the shell's name, else to `deploy/.env`'s, else to the sample. The shell's does not
count where it is a further one, differs only by case, or was taken out by `make remove-repo`
(which leaves a note in `deploy/.local/removed/`). It is not given away while tasks wait for the
agents: the command says how many, and how to go on. To count them the database has to run, so
it is started alone where nothing does, and asked until it answers; no answer, or one that is no
number, is no zero. Where the place would go to one that was served beside others, its own waiting
tasks hold that up as well, by whichever way it is done. The name in `deploy/.env` is read as the
registry spells it.
**One owner holds for all that are served.** With further ones, `make start`, `make swarm` and
`make add-repo` refuse another `FORGEJO_OWNER` and print the command that works; with one alone it
changes hands as in 4.4, but not while tasks of the first owner's wait. `make swarm` for a further one is
refused, and so are `engines`, `codex-engine` and `chat` for any but the first. With
`SWARM_REPOS_AT_ONCE=0` there is no first place, and the shell's name always wins, as in 4.4.

## LC-9 — C2: how the source's commits come in

**The login is this machine's own, tried in this order:** none (as a public repository is
read, so a login is not sent where none is needed), git's helpers and SSH keys, then `gh auth
git-credential`. Nothing is asked for, printed or stored; an address with a password or a
token in it is refused.

**`main`** goes on to the source's commit, by a pull request of `sync/main` that is merged as
a fast-forward or not at all. Where a human has merged the swarm's work into the copy's
`main`, the two are joined in a merge commit made here; `main` is never set back and never
forced. An issue of the copy that a message of the source closes on the way (`Fixes #7`
means the source's 7) is opened again.

**`integration`** takes the same commits by a pull request of `sync/integration`, joined
beforehand with what the swarm has merged, so that the check judges the result. `make sync`
merges it when the job's status and the checker's approval are there for exactly that commit,
again as a fast-forward. If `integration` moved meanwhile, it begins again, five times at
most. The checker does not merge it by itself, because only the swarm's own pull requests
are its to merge; and where the source changes the files that define the checks, which the
rule leaves to a human, the human is the one who typed `make sync`. For that case alone
Forgejo is asked with `force_merge`, so everything the rule wants is judged here first: a
status that the bot's token has set does not count, a dismissed approval neither, anybody's
request for changes stops it, and each try is judged anew.

**Where a pull request goes into is looked at each time it is read.** The bot can turn one of
them to `main` through the API, before the check, during it or before the merge. `make sync`
and the checker both ask for the branch again after the check; and the server's hook refuses
the bot and the checker a merge into `main` whatever the pull request says. Between the last
look and the merge is a moment in which `integration` or `main` can still move. The hook then
refuses the merge, for whoever asks for it, because what was judged is not what would go in; and
it begins again. The bot can rename no branch to or from `main`, `integration`, `sync/…` or
`settle/…`. Nor can anybody delete `sync/main` or `sync/integration` before its commits are where
they belong: the hook knows by these branches what is for which one, and without the branch, in the
moment of the merge, `main` would have taken what nobody had promoted. Where the commits came there
another way (a human merged them by hand), what was offered is let go of by the next `make sync`:
it sets the branch to where it was to go, and deletes it then.

**A commit that somebody else put on an offer is not lost, and not taken in either.** `make sync` notes
what it puts on `sync/main` and `sync/integration` (`deploy/.local/offered/`). Before it writes over
one of them it gives whatever it did not put there a branch `settle/…` of its own, and says how to
have it in: `SETTLED=`, which works after the source's commits have arrived as well. It does not ask
whose commit it is: a human in Forgejo is `swarm-admin` too. It writes over what it looked at and nothing
that came there since, and a commit named in `SETTLED=` that has no branch gets one as well.

**What is merged is made here, each time, from three commits:** the source's, `main`'s and
`integration`'s. A `sync/…` branch in the copy is written and never read, because the bot may
push to the copy (its hook refuses it those names besides). An earlier run's commit counts
only where it is this very merge, tree and parents, or that with empty commits on top, and
its check has not failed; after a failure an empty commit makes it another one, because a
verdict stays with its commit.

**The one thing a human's hands may add is a commit they name in full**,
`make sync SETTLED=<main|integration>:<commit>`: what they made of a conflict or of a red
check. The issue prints the commands, with the branch called after the two commits it joins, so that
a second conflict does not meet the branch of the first. Everything that a later run needs to
hear again (`SETTLED=`, `REWRITTEN=`, `BRANCH=`) stands in the command that is printed. What is settled
goes the same way through the same check, and the two files below are put back into it. A
commit for `main` that has work of `integration` nobody has promoted is refused: it was made
for the other branch.

**The swarm's two files.** `.forgejo/workflows/swarm-gates.yaml` stays the swarm's. A
`.swarm/checks.toml` does not go because the source has none, and a proposed one gives way
to the source's own; everything else git joins as any file.

**The image first.** Where the new commits change a lockfile or the profile, the target image
is made from exactly the commit that is checked, and with the caches of `integration`'s
lockfiles beside its own for the pull requests that are open. It is refused while tasks of
that repository are under way, waits until no check is, and is made from `integration` again
when the check is red. The workers, and the engines where it is the first
repository, go onto it when the commits are in, also where somebody else merged them. An
image of the developer's own is left alone and said so. The check
of a pull request that the bot did not open looks for the dependencies of the merge, not of
the base (`agent/merged_lockfiles.py`); the profile stays the base's, and the bot's own pull
requests are checked as before.

**A source whose history was written anew** stops everything before anything is changed: the
commit that was read last is noted before anything of it arrives, and where the source no
longer has what did arrive of it, an issue lists that. For a copy without a note (one that
4.4 added) it is what `main` has that is neither the source's nor of an account of this
Forgejo. `REWRITTEN=<commit>` joins the two. Without this the copy would keep a commit that was
taken back for a reason, and `make publish` would return it. `BRANCH=` with another branch than
the one that is followed is another line of work, and no history written anew.

**A folder that 4.4 added has no note of its branch.** The one that is checked out there is
taken when it is `main`, `master`, the default branch of its own origin or the only one;
otherwise, and where none is checked out, the command asks for `BRANCH=`, since a developer may have
a try checked out.

**This machine's git settings** stand where they are the developer's: how the source is
reached. In what is joined and pushed to the copy they do not, nor do hooks. What git tells
the commands that it calls itself (`GIT_DIR` and its like) is dropped at the start of every
script here: from a hook or an alias it would turn each git command to that repository.

**A conflict or a red check** opens one needs-human issue in the copy, for each branch and
kind one, with the text of the last run, and closed by the run that finds it settled. A job
that ended without the checker's word is no red check: it is made again.

## LC-10 — C3: what goes out

**The home** is the address the repository was added from, or the push address of `origin`
of the checkout, read and written with the logins that this checkout is set up with. An
address with a password or a token in it is refused, also where it stands as the user's name.
Where this machine's git has another address for it (`insteadOf`, `pushInsteadOf`), that is the one
that is looked at, read, pushed to and named, and all four are one: each is asked of the same made-up
remote (`swarm-home`), since git has rules that hold for a remote and not for a bare address
(`pushInsteadOf`, `includeIf "hasconfig:remote.*.url:…"`). A rule that holds in the folder of
the swarm's own checkout alone (`includeIf`, its `.git/config`) counts for none of them. `gh`'s token for Enterprise Servers
(`GH_ENTERPRISE_TOKEN`) is one for every such server in `gh`'s eyes, so it is given to `gh` only for
the host that `GH_HOST` (of the shell or of `deploy/.env`) or `GITHUB_HOST` names; where it was
kept back, and the home then refused every login that there was, the message says so, and for whom
the token would have to be. Not after another failure, nor where git reads the address by SSH, nor where one of the two names a server: there
the hint would talk somebody into giving a company's token to another server.
**The branch** is `swarm/integration`; `BRANCH=` takes another one, which has to begin with
`swarm/`. A default branch is refused by its name as the home states it, whatever it is
called, and so is a branch that is another name for one. A server that speaks only git's first
protocol does not say which branches are such names: there another branch at the same commit
is refused, since it could be one.

**Never forced, not even its own.** The post allows to force a branch that the swarm made;
that is not needed, because `integration` only goes forward, and it is not done, because
nothing at the home says who made a branch. One with commits of its own is refused with the
way out, and one that moves between the look and the push is refused by git.

**The pull request** is opened, or its text renewed, by `gh` where that is signed in to that
host; one from a fork with a branch of the same name is not taken for it. Without `gh` the
address of the page is printed and the text is kept in `deploy/.local/publish/`. The text
lists what the home's default branch does not have, by the merge commits; so the home should
merge it with a merge commit. Titles are written so that they call nobody and close nothing,
and without addresses and tokens that mean something only here; only an issue of the home
that a task came from is named with `Closes`.

**Whose each commit is** is asked of every one that would go out, by who committed it and by
which merged pull request brought it, not of the branch as a whole: commits that a developer
had in the checkout and pushed nowhere, or that the source took back since, are named one by
one, and nothing is pushed until `UNPUSHED=yes`. A pull request that brought them in is no
work of the swarm's. What was merged and then taken back stands in the text as taken back, or as
partly taken back where a revert names one of its commits, and closes nothing. git's own message
says which commit a revert is of, and so does that of Forgejo's button; a revert of the revert
counts again, also where it is one of the merge that brought the first. What a task's own branch
tried and took back is not work taken back later. One that says it in other words is not recognised.

**A hook that this machine asks before every push** (`core.hooksPath` of the user or of the
machine, also by an `includeIf` for this folder, or by the environment (`GIT_CONFIG_COUNT`); one that looks
for secrets, say) is asked for this
push too, and may refuse it; what it says is printed. The hooks of the checkout itself are not:
they stand in its files, and nothing is run from those.

**The commits themselves are not touched:** the branch is `integration`, commit for commit.
A task called `Fixes #12` has these words in its commit's message too, and GitHub closes its
own issue 12 when that arrives in a default branch. Such messages are named, in the output
and in the text, before anybody merges; a mention in a commit's message is not.

## LC-11 — C4: issues and results on GitHub

**One reader, beside the chats' one.** `ingest/github_issues.py` runs in the ingest image,
which has a way out, as the service `github-issues` of `deploy/compose.github.yaml`; that file
joins the compose commands only while the reader is turned on, so that every other command is
4.4's. It refuses to run where `AGENT_ROLE` is set. It polls (60 s; `GITHUB_POLL_S`), because
a machine of a developer's cannot be called by a webhook, and it stays away for as long as
GitHub says when it is refused for asking too much.

**The same rules as Forgejo's.** The issues go through `forgejo_issue_sync.ingest`: the row
and its outbox row in one transaction. The key is `github:<owner/name>#<number>`, in lower case
as GitHub's names do not differ by it; an issue of the same number and title in the same
repository here is the same one, so that a renamed home does not run everything again.

**Off until a token is there.** `make github-issues` takes it from standard input or a hidden
prompt, tries it on each home, keeps it in `deploy/.secrets/github.token` as the other tokens
are kept (the development OpenBao forgets on a restart) and puts it at
`secret/data/swarm/github`, where the reader leases it for each pass. It is kept with the server that
it was given for and goes to no other. `GITHUB_HOST` says for which one `make github-issues` is given a
token; without it, for the one that is read already. Until then the reader stays where it is,
whatever a shell or `deploy/.env` says, and it is ended before another token is put into OpenBao,
since it would lease that with its next pass. The reader hides it in every line it writes, its libraries' too. A token that was put
there by hand turns the reader on at the next `make start`. The command waits until the reader
has begun, and where it does not, says its last line. `gh`'s own login is used only when
somebody pipes it in, because it can do far more than write issues, and every container of the
swarm can ask OpenBao: a fine-grained token for that repository, *Issues: read and write*, is
what the guide asks for.

**One comment for a task**, changed when the outcome changes: an edit calls nobody. It is
written when there is a result, not when the task is taken. The address in it is the one of the
local Forgejo and says so; the pull request at GitHub is `make publish`'s, whose `Closes #n`
puts it on the issue. A closed pull request is looked at for seven days more, in case it is
opened again. `task_reports` (migration 020) notes what was written, and how often GitHub did
not take it: such a comment is tried again after two minutes, four, eight, a day at most, so that
one issue that refuses comments does not keep the others waiting. Until then every pass says that it
waits, and `make status` with it. Another token tries them all at once. A task that was taken apart
has the pull requests of its parts in its comment.

**The comment has the swarm's own words and nobody else's.** That it was merged, or stayed red after
so many repairs; the stage of the check only where a pull request is open and red. Not what a check
printed, nor what the model wrote. That text is
made by code and a model that somebody outside may have influenced through the issue itself,
and a public issue is read by everybody. It stands in the local Forgejo, where the comment
points. There is no switch for quoting it.

**What is read** is the issue as it stands at the poll after it was labelled, and as a person sees
it there: the text is made from the HTML that GitHub itself shows (`body_html`), not from its
source, which can hold what nobody sees (`ingest/as_shown.py`). What that HTML has and a browser
hides is left out too: everything within `<rp>`, and the name of a code block's language unless it is one
that GitHub knows, because an author can write a sentence there. Three things that a person sees only
by opening them come along, because a task may need them: the address behind a link, what
stands folded in `<details>`, and the source of a diagram or a formula. Of an image it says only
that there is one: no agent can fetch it, and its address and its words are not on the page. An
issue that cannot be read holds up no other. A server that does not give the HTML is not read. Of the labels, `swarm-ready`, the
role's label and `swarm-hard` count and no other is passed on: a `tier:` label chooses what a task
may cost, `swarm-tests-change` lets it change existing tests, and `bug` asks for a test that fails
first, which is said here and not there. One home belongs to one swarm: two that read
the same one would both do its issues.

**Who may give a task**: GitHub lets only people with triage rights label an issue. An issue
form that sets `swarm-ready` by itself would open that to everybody; the guide says so.

**What is left open.** In the development profile every container of the swarm can ask OpenBao,
an agent as well, and an agent reaches no server outside, but it could read this token. So the
guide asks for a fine-grained one that can write issues of these repositories and nothing
else. Closing it takes a policy of OpenBao's for each kind of container, which this release
does not have: 4.4 gives every one of them the same development token.

## LC-12 — C5: the self-test is a second swarm made by renaming a copy

**A copy, renamed, instead of parameters in the shared scripts.** The project name, the
ports, the image tags and the network `swarm-host` stand in about twenty scripts, make
files and compose files, many of which other lanes are changing now. A setting for each
would touch all of them, and one that is forgotten would act on the running swarm. The
self-test unpacks the commit into `deploy/.local/selftest/swarm` and writes the second
swarm's names into that copy (`renamed`): project `swarm-selftest`, images `…:selftest`,
every port 20000 higher. Then it reads the copy back (`left_over`): a line that would still
mean the first swarm ends the run before anything is started, with the line. `left_over`
knows the ways in which such names are written in this tree, and the usual others; it is no
proof for a way that nobody thought of, so a test reads the renamed tree with a plain search
besides. The copy also has the runtime written into it that this command uses: its scripts would
choose anew where a machine has two. The scripts that clean up, measure or prove, which
mean this machine as a whole and which the guide's commands never run, are not in the copy.

**What it runs** are the commands of the user guide's walkthrough, read from the guide.
`scripts/walkthrough.sh` is left as it is: it clears the machine first, which is what it is
for, and what this one must not do.

**The model is the running swarm's.** Two copies of a 9B model do not fit most machines. The
second swarm reaches it over the first one's network, as `MODEL_SERVER=host` does with an
Ollama on the machine. On that network stands one container of the second swarm, a forwarder
under a name of its own (`model-way`): a service called `ollama` there would answer to that name
too, and take some of the first swarm's own questions. Where none runs, the self-test
starts its own on the volume with the models, which stays: `make start` pulls them otherwise.
Because the model is shared, the self-test refuses to start while the first swarm has tasks
that wait or run. Where nothing was ever started, `make doctor` of this tree says which model
`make start` would take, since the copy would look for it on another port.

**The task may be tried three times:** the self-test asks whether the swarm works on this
machine, and a model that writes a wrong test is an answer about the model. Every other
step has one try. Containers, volumes, networks and images are listed before and after, by name; if
one that was there is gone, or a container of the first swarm that ran does not run any
more, the self-test has failed whatever else it showed. By name and not by id, because a
`make start` beside it makes the same ones anew.

**What it takes away** is what compose labelled as the second project's, and the images and
the one network that the product's own scripts make, under exactly the names they have in the
copy. It does so however the run ends: a closed terminal, a broken session, a cancelled job.
After a `kill -9`, or with `KEEP=1`, `make selftest OFF=1` or the next run does it, before it asks
how much memory is free. For that `make start` had to learn to end the other image builds when one
fails: they went on behind it and left their images after the end. After a `kill -9` nothing can
end them; so both look first whether a command for the second swarm still works, and say that it does
instead of saying that nothing is left.

**One at a time on a machine,** not in a checkout: the names and ports are the same whoever starts
it. The lock is a volume, `swarm-selftest-lock`, whose label says which process of which folder has
it; a runtime makes a volume of one name once, so two that ask at the same moment get one answer.
No container uses it, so `make clean` would take it for a leftover: it leaves that one name alone.

**What it is told of this shell** is what a new terminal has as well: the user, the runtime,
the proxies and the certificates. A list of what not to pass on had missed five names. It is
exported and never written on a command line, since a proxy's address may have a login in it.

**All of it has to run:** `make status` ends well also when it says that a part does not, so the
self-test reads the line that says that all runs, after the task and after stop and start.

**The report** names the settings in `deploy/.env` that the product knows, never a value, and
counts the others, since a line of a key over several lines looks like a name too. It leaves
out what `deploy/.secrets` holds, every variable whose name says that it is a secret, in capitals or
not, whole and word by word (no command it runs has one among its arguments), this machine's and the user's name, the names of the repositories, and
every address that the product itself does not have, and the name of every image that is not in
`deploy/images.lock`: a mirror may stand in a company's corner of a public registry. What stands in this repository is no
secret and tells nobody apart, so the `ollama` that people write where a key is asked for
stays. A secret shorter than four characters is not looked for. In the text stands `[#1]` and
so on for what was left out: a mark that no value contains. If a secret is in it all the
same, it is not written.

## LC-13 — C6: what a piece added from outside has to show

**One file for each lane, one table for each piece** (`conventions/extensions.d/<lane>.toml`):
`kind`, `name`, `entry` (a file, or a part of one), `check` (tests, a `make` target, or a script
of this repository). `make conformance` first runs what the kind requires and then the
piece's own `check`; one that runs nothing has not passed (a word after `make` that is no
target of this repository's make files is the name of a folder, with which make has nothing to do;
what ran is read from the report that pytest writes, with the marker for bandit that
`agent/sandbox.py` has on the same line for the same reason),
and neither has one that prints a
secret; and what a requirement says of a piece is not shown where it quotes one. This lane owns
three kinds and says what they require in `tests/test_lane_c_contracts.py`: a source of tasks turns
an issue of a home into exactly one task of that home's repository, refuses an agent's container,
asks nobody without its token and leaves the stream to the outbox; a place results go brings
`integration` there on a branch of its own, forces nothing and refuses a default branch; a service
is off as shipped, changes nothing of the swarm's and takes nothing by a name outside the file (a
network or volume that is `external`, this machine's own, `deploy…`, or named by a variable), is on
the internal network alone where its file or its Containerfile speaks of an agent, says only words from a list (what is not on it is
refused, not what is on a list of bad ones) and has no secret written into it. The tests take the
piece's `entry`, so they hold the next piece of that kind as well. **Every requirement has a bad
example that breaks it** (`tests/test_lane_c_conformance.py` counts them): this lane's own piece
had passed one that asked for nothing, because the played home had nothing to deliver.

**`ingest()` is told whose the issues are.** The first version of the guide forgot to say that it
took the repository from two variables of the module: a source written from it would have given
the work of one repository to the agents of another, and ended well. Now an issue with a key of
its own and no repository is refused.

**A kind it does not know is run by its own `check` and nothing else.** Lanes B and D register
kinds of their own, and their rules are theirs to write; that is said in the output, so that
nobody takes a green line for more than it is.

**A piece never changes a default.** A default changes by the rule of
`conventions/evaluation.md`: recorded runs of the pack, both ways, and a human.
