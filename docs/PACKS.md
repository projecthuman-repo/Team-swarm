# Prompt packs

A prompt pack is one Markdown file with numbered prompts. Every prompt becomes one task and one pull
request into `integration`, and the next one starts when the one before it is merged. The swarm can
read packs you have, run them, and write one from a plan.

How a pack is written — the four forms, exact test names, constraints by ID — is in
[`conventions/packs.md`](../conventions/packs.md). An example of each form is in
`tests/fixtures/packs/`. Packs for a design tool (Claude Design, Figma, Lovable) are refused: that is
no code work.

## The whole path

```bash
make pack-write SPEC=../ledger.md       # drafts ledger-1.md from a plan, if you have no pack yet
make pack-check FILE=../ledger-1.md     # reads it, starts nothing
make pack FILE=../ledger-1.md           # runs it, one pull request after the other
make pack-status                        # where it stands
make pack-continue PACK=ledger-1        # past its STOP gate: a person types this
```

The swarm runs (`make start`) and serves your repository (`make add-repo`). Where it serves several, `REPO=`
says which one a pack is for; without it, it is the one a command named last.

## `make pack-check FILE= [REPO=]`

Prints what a pack holds and everything that cannot be read, one problem a line with its place, and
fails when there is one:

```
p/ledger-1.md  chained pack `ledger-1`, program ledger, number 1: 3 prompts
  1    The ledger table  (line 19)
         tests  tests/test_ledger.py::test_post_writes_one_entry
         gates  lint, unit
         bound  INV-001 (docs/invariants.md:3), ADR-0002 (p/ledger-1.md)
         runs   engine local, model the engine’s own, repository swarm/app
p/ledger-1.md:31: constraint INV-404 resolves to nothing: …
pack-check: 1 pack, 3 prompts, 1 problem
```

- `FILE=` is a pack, several of one program in quotes, or their directory. Several are checked together:
  an ADR number is assigned once, the gate list only grows, migration numbers rise.
- `REPO=<checkout>` looks the IDs up in the last commit of a checkout. Without it they are looked up in
  the active repository's `integration`; with neither, every constraint is a problem.

## `make pack FILE= [FROM=] [TO=] [ENGINE=] [MODEL=] [REPO=]`

Checks the pack the same way; one with a problem starts nothing. Then the pack runner, a service of its
own (`deploy/compose.packs.yaml`), goes through it:

1. The first prompt becomes an issue (label `pack`) and a task. The task carries the text above the
   prompts, the prompt as written, the text of every rule it names as `integration` has it at that
   moment, and the exact tests and gates it is held to.
2. The pull request of the task is merged into `integration`, by the swarm's checks or by you.
3. The next prompt goes out. A pull request that is green and not merged is waited for.

| you type | it does |
|---|---|
| `FROM=3` | begins with prompt 3, by the pack's own numbers; the ones before it that are not out are left out, and so is what you put before the pack's beginning later |
| `TO=5` | holds after prompt 5. It stays so until you type another `TO=` or `make pack-continue`. When prompt 5 leaves the file, the pack holds after the one before it |
| `ENGINE=claude`, `ENGINE=codex`, `ENGINE=local` | wins over the pack's header and its prompts, and stays. A hosted engine needs its lane: [`HOSTED_ENGINES.md`](HOSTED_ENGINES.md) |
| `MODEL=` | the model of the engine it is typed for; with another `ENGINE=` later it is typed again. The local agents have one model, a setting of the machine |
| `REPO=<owner/name>` | the repository the pack is for, of [those that are served](REPOSITORIES.md), also where the header names it otherwise |

**The same command again** changes nothing. After the last prompt that is out or merged the pack follows
the file: a prompt there takes the text the file has now, and new ones may come anywhere. Up to there it
stays as it is, the prompts that were left out in between as well: a file that has another text, another
prompt or another number there is refused as a whole, and nothing changes. Put its text back, and write
what is to be different as a new prompt after it.

A prompt is known by its text, its title and its number, not by its place: give each a title of its own.
One that was left out stays left out when others are put before it, when it is numbered anew and when its
text changes; `FROM=` with its number, or with that of a prompt before it, brings it back. The command
prints what it changed.

**Several packs** in one command, or a directory of them, are packs of one program: their headers name the
same `program:` and their place in it, `number:`. One runs at a time. The next one waits for the STOP gate
of the one before, whatever order they were given in. Packs without a program are given one by one, and
run side by side; one that names another in `depends_on:` is refused until that one is done. That is
asked each time you give the pack, until its first prompt is out. Of a pack that never ran on this
machine nobody here knows whether it is done: the command says so and starts.

To give a program another name, give all its packs that are not done in one command. When only the one
at work leaves it, nothing is before the next one any more. That one does not start by itself, and the
command says so: give it with the new name too, or let it run beside the other with `make pack-continue
PACK=<it>`.

A prompt that names a new test in a test file that exists gets the label `swarm-tests-change`: without
it the swarm undoes every edit of an existing test file. In doubt it gets the label: only when the file
surely holds the test (a function of that name, in the class that is named) it does not. In JavaScript a
`todo` and a skipped test are none yet. In Python one that is marked as skipped counts as there: a prompt
that is to take the mark away says `[swarm-tests-change]` in its text, which does what the label does.
`PACK_TESTS_CHANGE=0` in `deploy/.env` keeps such files read-only.

## When a prompt is red

The pack stops and an issue with the label `needs-human` says why: the task failed, its pull request was
closed or went somewhere else, or its checks are red. Nothing after it goes out. What goes on from there:

| you type | then |
|---|---|
| `make pack-continue PACK=ledger-1` | its pull request, if you merged it or put it right, is taken as it is now. Else the prompt starts again as a new task, and the old pull request and issue are closed |
| `make pack FILE=../ledger-1.md FROM=2` | prompt 2 starts again with the text the file has now; with `ENGINE=` on another engine. To begin with a smaller prompt you put before it, name that one |
| `make pack-continue PACK=ledger-1 ANYWAY=1` | the pack goes on without the prompt. `FROM=3` does the same. Its pull request is closed; if somebody has merged it by then, the prompt counts as merged |
| `make dlq-replay TASK=<id>` (or `SEQ=`) | the same task runs once more; type `make pack-continue` then. It is refused when the prompt has started again or was left out |

While a prompt is red, a file that has another text for it, or a new prompt to run before it, is refused
without `FROM=`: the refusal names the one that takes it, and what comes back with that. What was left out
before the red prompt follows the file, and stays left out.

A pull request of the earlier try that is merged after you changed the prompt's text stops the pack once
more: what was merged is not what the file says. `make pack-continue` lets it count.

## The checklist and the STOP gate

After the last prompt the completion checklist is looked at item by item on the tip of `integration`: tests
and gates an item names run there, files it names are looked up. An item is met when that is all it says
(“`docs/ledger.md` is there”, “all CI gates are green”, “every named test passes”). What it says beyond
that is for a person, with what was found: that all tests pass, that something holds on `main` or on
every commit, a number, that something is gone. So is an item with anything else in backticks, a
function, a command or a gate the pack does not have: it is listed as “not looked at”. A test that is to
be gone is said to be so right at its name, “`tests/test_old.py` is deleted” or “no `tests/test_old.py`
is left”: said otherwise, a test that is not there is not met. The result is in a `needs-human` issue and
in `make pack-status`, and the pack stands at its STOP gate.

`make pack-continue PACK=ledger-1` passes the gate. An item that is not met, or that could not be looked at
because the local check was away, is looked at again first. It holds the gate until it is met or you say
`ANYWAY=1`. The next pack of the same `program:` starts then, if it was given already; `make pack
FILE=<the next one>` gives it later. Nothing passes a gate by itself.

## `make pack-status [PACK=]`

Every pack with its prompts: what is merged, out, waiting or red, with issue, task and pull request, and
what it waits for now. `make status` ends with one line for each pack that is not done. A pack belongs to the
repository it was started on; the packs of every repository that is served go on side by side. On one that is
not served any more it stands still, and goes on when `make add-repo` has brought it back.

## `make pack-write SPEC= [REPO=] [OUT=] [ENGINE=]`

Drafts a pack from a plan or a brief: any text that says what is wanted. The writer gets the plan, the
repository's files, the rules it registers, its gates, and the packs of the same program that came
before. First it names the decisions and the prompts. A decision that is new gets an ADR number, from the
first free one; one the repository has keeps its own. In doubt it is new: a decision in other words than
the repository's may get a second number. The command names every entry that it left out, as decided
already or as no decision. Then every prompt is written. The draft goes through the check of `make
pack-check` together with the program's earlier packs, and what the check finds goes back to the writer.
That makes at most three drafts, and an answer that cannot be read counts as one.

- **Who writes:** the strongest this machine has turned on. A hosted engine (`HOSTED_ENGINES`), else the
  first hosted route of the model gateway that is on, else the local model. `ENGINE=local` keeps it on
  this machine; with the other two the plan and what is named above leave it
  ([`HOSTED_ENGINES.md`](HOSTED_ENGINES.md)). A hosted engine runs here and reads a copy of the
  repository's last commit, without its links; with both on it is Claude Code, unless `ENGINE=codex`. One
  command counts as one task: `HOSTED_TASK_USD` and the limits of turns, minutes and tokens hold for all
  its questions together. An engine that cannot write now ends the command: `ENGINE=local` then writes
  with the local model.
- **What it stands on:** `integration` of the active repository, or the last commit of `REPO=<checkout>`.
- **Where it goes:** `<program>-<number>.md` beside the plan, or `OUT=`, a file that is not there yet or a
  directory. When that name is taken, by a refused draft or by another run, it is
  `<program>-<number>-draft-2.md`, and the command says so: both name themselves alike, so keep one.
- **The program** is `program: <name>` in the plan's front matter (YAML between two lines of `---` at its
  top), else the plan's file name. A name without letters from a to z, or one that would be cut (more than
  about 60 characters), is refused: write `program:` then.
- **What counts as an earlier pack:** those in that directory, those in the repository and those that
  `make pack` was given. Their numbers and ADR numbers are taken, in every version there is of them, and
  their decisions can be named. A pack is a file with `pack:`, `adrs:`, `gates:` or `form:` in its header,
  or with prompts in the chained, charter or six-part form that name exact tests, gates or *Accept:*. A
  registry, a note or another plan is none, nor is the plan itself. Whether a file defines rules is
  another question: only one with `pack:` does not, as in `make pack-check`.
- **What comes out** passes the check, or the command fails and lists what is still wrong. The draft is
  there all the same, with that list in a comment at its end. Until you take the comment away it counts
  for no pack, so the next draft takes its number. The check reads the form, not the sense: read the pack
  before you run it. The writer starts nothing.

The local model's drafts often need a last hand. Of three drafts from one plan of three steps, on the same
machine, two passed the check at once and one kept a decision number that no prompt uses through all
three rounds: take the line out of `adrs:`, and the comment at the end with it.

A small model needs a window that holds the question and the answer. Ollama cuts what is longer without
telling who asked, so the command compares what was read with the window the model was loaded with: when it
was too small, it says so and names `OLLAMA_CONTEXT_LENGTH`.

## Where it is kept

Tables `packs` and `pack_prompts` (`db/migrations/016_packs.sql`) hold the file as it was given and the
state of each prompt; the rest is in Forgejo. The runner can be stopped at any moment and finishes what
it finds half done. `make stop` stops it, and `make start` brings it back when a pack goes on.

| setting (`deploy/.env`) | default | |
|---|---|---|
| `PACK_POLL_S` | 15 | seconds between two looks of the runner |
| `PACK_TESTS_CHANGE` | 1 | the label `swarm-tests-change`, see above |
