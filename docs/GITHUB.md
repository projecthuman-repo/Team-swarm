# GitHub, in and out

The swarm works on a copy in the Forgejo on your machine. This page is about the ways between
that copy and GitHub: reading a private repository, bringing its new commits in, bringing the
merged work out, and taking issues as tasks. Everything here works for an Enterprise Server,
and the first three for any other git server, too.

Nothing is pushed, opened or written at GitHub unless you run a command that says so, or turn
the issues on.

## In: a private repository

```bash
gh auth login
make add-repo SRC=https://github.com/you/shop.git
make sync REPO=shop
```

The repository is read with the login this machine has: `git`'s own credential helper or SSH
key, else `gh`. No login is asked for, kept or passed to an agent, and an address with a password
or a token in it is refused. If reading fails, the message says what to do. For an Enterprise Server
say which one it is, `GH_HOST=git.example.com` in `deploy/.env`: `gh`'s token for such a server is used
for that one and for no other.

`make sync` brings later commits in: [REPOSITORIES.md](REPOSITORIES.md#new-commits-of-the-source).

## Out: the merged work

```bash
make publish REPO=shop
```

pushes what the swarm has merged to the repository it came from
(git's `pushInsteadOf` and `insteadOf` count, and it prints where that is), as the branch
`swarm/integration`, and opens a pull request against the default branch there if `gh` is
installed and signed in. Without `gh` it prints the address that opens it, and where the text is.
For a repository you added as a folder, the home is that folder's `origin`.

The branch is the swarm's `integration`, commit for commit. So it also has the two files of the
swarm: `.swarm/checks.toml`, if you had none, and `.forgejo/workflows/swarm-gates.yaml`, which does
nothing at GitHub. At a home that is a Forgejo itself, that is a workflow which waits for a runner that
nobody has there.

The text lists what was merged, task by task, with what its checks said. Work that a revert took
back is said to be taken back and closes no issue. Run the command again after more was merged: the
branch goes on, and the text with it.

**It never** pushes to a default branch, forces a push, or merges. That is yours to do, and:

- **Merge with a merge commit, not by squashing.** The swarm knows by the commits what you have
  taken. After a squash the next pull request shows the same work again.
- **Read the notes it prints.** A commit whose message says `Fixes #12` closes issue 12 at
  GitHub once it is in the default branch, whichever issue was meant. The command names them.

It stops and says so when

- commits would go out that are **not the swarm's** and that GitHub has on no branch: your own
  that you never pushed, or some that were taken back there since. They are listed, and nothing
  is pushed. `UNPUSHED=yes` pushes them all the same.
- **somebody added commits** to `swarm/integration`. A push would lose them. Take them into the
  default branch, or publish to another branch: `BRANCH=swarm/<name>`.
- a **pre-push hook** that this machine has for all repositories (`core.hooksPath`) refuses. What the
  hook said is printed.
- an old server does not say **which branch is another name of the default one**, and one at the same
  commit might be.

## Issues as tasks

Off until you give it a token. Then, about once a minute, open issues labelled `swarm-ready` in
the GitHub home of each repository the swarm serves become tasks.

**1. Make a token that can do only this.** GitHub, *Settings, Developer settings, Fine-grained
tokens*: only these repositories, and under *Repository permissions* only **Issues: Read and
write**. Your own `gh` login would work (`gh auth token | make github-issues`), but it can do far
more, and every container of the swarm, an agent too, can ask the local OpenBao for what is kept
there.

**2. Give it to the swarm.**

```bash
make github-issues
```

It asks for the token without showing it, tries it on each repository, and starts the reader.
The token is kept in `deploy/.secrets/`, readable by you alone, and in the local OpenBao at
`secret/data/swarm/github`, from where the reader leases it for each pass. It goes to the server it
was given for and to no other. Issues are read on one server at a time: `GITHUB_HOST=git.example.com
make github-issues` moves the reader to another one, and asks for a token of that one.

**3. Make the labels in the repository** and put them on an issue:

| label | what it says |
|---|---|
| `swarm-ready` | this is a task |
| `role:backend`, `role:frontend`, `role:review`, `role:triage` | who takes it; without one, triage |
| `swarm-hard` | a hard one, as on Forgejo |

Any other label is yours and changes nothing.

The issue's title and text are the task: see "Writing a task the model can do" in the
[user guide](USER_GUIDE.md).

**The result comes back as one comment**, changed when the outcome changes: merged; or not green
after so many repairs, and that nothing was merged; or a pull request that is still open, and the
check it is red at. It names the pull request in your local Forgejo, or those of its parts where the
task was taken apart. What a check printed, and what the model wrote, stay there, because an issue may
be public. When you `make publish` and merge, the issue is closed by that pull request.

**An issue is taken once**, with the text it had then. To edit it, or to take the label off and set
it again, starts nothing: for another try write a new issue.

**Who may give a task:** whoever may set a label, which on GitHub takes triage rights. So:

- Do not let an issue form or an action set `swarm-ready` by itself: then everybody can.
- Read the whole issue before you label it. It is read as it stands at the next pass, about a
  minute later, and as GitHub shows it: HTML comments and whatever else shows nothing are left
  out, and of an image it says only that there is one. The address behind a link, the text of a
  folded section, and the source of a diagram or a formula come along: open them.
- One GitHub repository belongs to one swarm. Two that read the same one would both do its issues.

`make status` has a line on how it goes, and the reader's last error if there is one. A comment that
GitHub refuses, on a locked issue for example, is tried again after two minutes, four, eight, a day at
most, and named there until then. `make
github-issues OFF=1` ends it and forgets the token; take the token back at GitHub as well.

Settings, all in `.env.example`: `GITHUB_HOST` for an Enterprise Server, `GITHUB_POLL_S`,
`GITHUB_PROXY`.
