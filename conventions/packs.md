# Prompt packs

A pack is one Markdown file of numbered prompts. One prompt is one task and one pull request into
`integration`; prompt k+1 starts when the pull request of prompt k is merged. `make pack-check
FILE=<pack>` reads a pack and starts nothing; `make pack FILE=<pack>` reads it the same way first and
starts nothing that has a problem. Running packs: `docs/PACKS.md`.

Four forms are written for this swarm. Packs that people wrote before it, in whatever layout, are read
too: see “Packs as they have been written”.

What cannot be read is a problem with its line, never a guess: the command names it and fails. What
looks like something the reader knows — an engine, a test, a gate, an ID, a header — and stands
where it is not read is a problem when it would change what a prompt does, else a note, which stops
nothing. A line of more than 10,000 characters and a fence that nothing closes are problems. What
stands between `<!--` and `-->` is not read, not even a prompt; a note says so.

## `STRICT=1`

`make pack-check` and `make pack` read a pack the way it was meant: where a house form is not kept to
the letter, an ID is defined nowhere, or a document is missing that the pack leans on, they write a
note with its line and go on. With `STRICT=1` each of these is a problem, and a pack with a problem
does not start. What `make pack-write` drafts is always held to the strict reading. What could change
which prompts there are, or what one of them is, is a problem either way.

## The forms

The first form that recognises a file reads it, in this order. A header's `form:` decides it
instead. Any form may have the header of a chained pack: it is where `engine:`, `model:` and
`repository:` stand. A fenced `yaml` block is the header when it has a key only a pack has (`pack`,
`form`, `program`, `adrs`, `gates`, …); any other is text, and a problem above the first prompt when
it sets an engine, a model or a repository. A name, a number or an engine is one value, no list.

### `chained` — a header, chained prompts, a checklist, a STOP gate

A YAML header (between two `---` at the top, or a fenced `yaml` block above the first second-level
heading), then the prompts, the checklist and the gate. Every part is needed. The text between the
header and the first prompt goes to every prompt.

```markdown
---
pack: ledger-1            # its name
program: ledger           # packs of one program are checked together
number: 1                 # its place in the program
repository: swarm/app
engine: claude            # local (default), claude, codex
model: claude-opus-5
adrs:
  ADR-0002: One ledger table per tenant      # numbers this pack assigns
invariants:
  INV-010: A posted entry is never changed   # invariants this pack adds
gates: [lint, unit, contract]                # the CI gates, all of them
allow_missing_gates: [contract]              # named, and allowed not to exist yet
migrations: [db/migrations/0004_ledger.sql]  # optional; otherwise read from the prompts
---

## Prompt 1 — The ledger table

Engine: codex             (optional, as are Model:, Repository: and Role:; in any form)

### Context
### Objective
### Constraints
- INV-001
- ADR-0002
### Steps
### Acceptance Criteria
Tests:
- `tests/test_ledger.py::test_post_writes_one_entry`

CI gates: `lint`, `unit`
### Out-of-scope
### Idempotency Note

## Pack Completion Checklist
- [ ] `tests/test_ledger.py::test_post_writes_one_entry` passes on `integration`

## STOP gate
Pack 2 starts only when a person says so.
```

- **Prompts** begin with a heading `Prompt <n>` or `P<n>` and a title. The numbers rise by one; they
  need not begin at 1 (a program may count through). A prompt may stand in one fenced block, ready to
  be copied.
- **`Engine:`, `Model:`, `Repository:`, `Role:`** stand right under the heading. One that stands in
  it, lower, in a table, a quote or a fence, and says otherwise than what holds is a problem; a
  sentence that begins like one (`Model: gpt-5 is what we try first`) is a note, but for the engine.
- **Sections** are named by a heading, in bold, or as `Name:` at the start of a line, with or
  without a number (`### 5. Acceptance Criteria`). Another heading of the same level ends one, and
  so does the label of another part (`Rollback:`, `Out of scope:`).
- **Constraints** are IDs only. Their text comes from the repository's registries and travels with
  the task; prose without an ID is a problem, words beside an ID are a note. `INV-001 to INV-004`
  names four (also `INV-001–004`, `INV-002 - 004`), `INV-001/002` two; a range holds at most 200.
  Any other (`INV-001 ff.`, `INV-00x`) is a problem, and so is an ID that is left out (`except
  INV-003`).
- **In every form** a list under a heading or behind a label that speaks of constraints or
  invariants binds: in a prompt that prompt, above the prompts all of them. An ID that stands
  elsewhere above the prompts, under such a heading that is no list, or in an order (`Respect
  INV-003.`), and binds nobody is a note.
- **Acceptance Criteria** name exact tests and the CI gates. A prompt without either says so:
  `Tests: none`. `CI gates: all` are those of the header.
- **Lists of tests and gates** stand behind `Tests:` or `CI gates:`, or below, as a list or a table.
  With names on its own line a label has these and what is nested below it. What follows a dash
  explains. An entry that is no name is a problem: so is `all but e2e` (name the gates that count),
  a test that is removed or left out, a range of tests, and a gate of several words without
  backticks. A test outside such a list counts too when it stands in backticks, alone or in the
  command that runs it (`cd api && pytest tests/test_a.py::test_b`), is named with its file, or
  begins a list item. A gate named elsewhere in the acceptance is a problem, and so are tests under
  another heading (`### Verification`) when the prompt has none; of a test that only the steps name
  a note says so then.
- **Checklist items** and the **STOP gate** come after the last prompt, each once, the gate last. It
  is a heading at the prompts' level, or without one a line that begins with STOP below the
  checklist.

### `charter` — one prompt per row

`**P3 · title.** … *Accept:* …`: one to four letters and a number, the title in bold up to its full
stop; it may be an item of a list. Rows of several letters come in the order of the file. A row
reaches to the next row or heading. The text above the first row and under the headings between them
goes to every prompt. The numbers of a letter rise; gaps are allowed. A row without *Accept:* is a
note: only the repository's own checks judge it.

### `six-part` — a task in six parts

Goal, You will need, Steps, Expected, If it fails, Acceptance. One task a file, or several, each under
a heading of its own. All six are needed.

### `plain` — any other Markdown

Every second-level heading starts one prompt; the text above the first goes to all of them, the text
under a later first-level heading to the prompts below it. One that is no task (`## Constraints`,
`## Acceptance`, `## STOP gate`, a checklist) is a problem. The sections `Acceptance` and
`Constraints` in a prompt are read as above; the ADRs and invariants its text names elsewhere bind
it as well. A prompt without `### Acceptance` is a note.

## Packs as they have been written

What is none of the four forms and has headings that name prompts is read line by line
(`agent/packs/layouts.py`). `make pack-check` calls it `written pack`. Every layout below is read, and
they may be mixed in one file:

| layout | how it looks | what is taken from it |
|---|---|---|
| 1 chained | the title, a header in a block below it (nested, flat, valid YAML or not), `## Prompt 04-A — …`, a checklist, `**STOP — …**` | number, title, what it depends on, paths, IDs, gates; exact tests and gates of each prompt |
| 1 in a plan | `### Pack L9-00 — …` in a late chapter of a development plan, its sections one level above it | the prompts; the chapters of the plan are for people |
| 2 phases | `## PHASE 1`, `# Part A`, `# Pack 2` over prompts one level below, up to several packs in a file | what a phase says before its first prompt goes to the prompts of that phase |
| 3 fenced | the prompt is one block to be pasted: prose, or parts in capitals (`TASK:`, `SCOPE LOCK`, `VERIFY`) | the parts of the block; a file in a block is content |
| 4 bold leads | `**Your task.**`, `**Build:**`, `**Definition of done.**`, `**Stop and ask if.**` | each part by its name |
| 5 compact | one paragraph and `**Done when:** …; …` | the tests and commands it names |
| 6 PDF | any of them, printed | nothing directly: `make pack-import` writes Markdown first |

- **Prompts** are the headings outside fenced blocks that name one, by the word or by a number, on
  whatever level. A number is kept whole with its letters and prefix (`04-A`, `P9.1`, `PROMPT-L01`),
  and prompts run in the order of the file. Where the numbers leave a hole, name one twice, or a
  heading could be a prompt and is not taken, the check says so.
- **Every line that is not empty has one place:** header, shared text, a prompt, the checklist, notes
  for people. The check prints how many lines went where.
- **Shared text** is what stands above the prompts and is no note for people, what a phase says before
  its first prompt, and a chapter that says it is for every prompt, wherever it stands. An audit, how
  to run the pack, a glossary, an appendix are for people and in no task.
- **The task** of a prompt is its full text, unchanged, with the shared text that applies to it. Five
  things are taken from it and said once more in words every engine understands:
  - the files that may be touched. They are an order to the agent and to the reviewer; no gate
    compares them with the change;
  - the exact tests and CI gates, in all wordings of the real packs, also one paragraph ("Tests in
    `tests/a.py`: `test_b`, `test_c`. CI gates green: `lint`."). Behind such a lead a name need not
    begin with `test_`;
  - the commands that verify it (below);
  - the definition of done, for the reviewer;
  - the conditions to stop.
- **A prompt that names no test** is judged by the repository's own gates and by the reviewer against
  its definition of done, and the check says so. A section that a layout never had is no problem.
- **What the swarm does itself wins** over the words of the pack: branches, commits, pushes, pull
  requests and sessions. The task says so in one sentence, and such commands are not run.
- **A condition to stop that is met** ends the prompt: the agent writes `SWARM_BLOCKED.md`, and the
  prompt becomes an issue for a person. A wish to be asked that names no condition ("Ask me before you
  rename anything.") stays in the text and ends nothing by itself.
- **The header** is read by what it says: YAML first, then line by line. A key nobody uses and a line
  nobody understands are notes with their line.
- **IDs** are known from the repository, from the pack's own header, or from an earlier pack of the
  same series. Of one that is known nowhere the task says that it is defined nowhere, and that its
  meaning must not be made up.

### Commands that verify a prompt

Those in a part that verifies (`Verification`, `Definition of done`, `Acceptance`, `VERIFY`), in back
ticks or in a block of a shell's language, run as the last stage of the agents' gate. They run in the
agents' image, without a network, after the repository's own checks. Not run, and named with the
reason in the check and in the task:

- one whose tool the image does not have, or that needs the network;
- one that only the reviewer or a person can judge: by hand, after the merge, optional, meant to fail;
- one that ends well whatever it finds (`pytest || true`), or that never ends (a server, `--watch`);
- one in a definition of done that all prompts share, unless it says that it is for each prompt: the
  first prompt of a pack cannot meet what is true at its end.

Never silently: a green gate without the command is said to be that. The local check that guards a
pull request runs the repository's checks and the named tests, and not these commands.

## Verdicts

The check says of every prompt whether an agent can do it (`agent/packs/verdict.py`):

| verdict | |
|---|---|
| `ready` | it can |
| `ready, with notes` | it can, and somebody should read what is said of it: a command nobody runs, an ID nobody defines, something left for after the merge |
| `needs you` | it cannot, and the reason stands beside it |

It needs you when the repository it names is not registered (`make add-repo`), when it creates a
repository, when it needs a cloud account, a live cluster or environment, hardware or the network, or
when it is work in a design tool. What counts is what the prompt tells its reader to do. To write a
workflow that deploys something is work on files, and so is what a later prompt or a person is to do.
It is read from English sentences. A prompt in another language is a note, not a verdict.

## Refused: packs for a design tool

A pack written for Claude Design, Figma or Lovable is no code work. It is recognised by its header
(`engine: Figma`), its title (`… — prompts for Lovable`) or its instructions (`paste each prompt into
Claude Design`), not by a mention. `engine: local`, `claude` or `codex` in the header says that it is
code work all the same.

## Exact names

| what | read as a test |
|---|---|
| `tests/test_a.py::test_b`, `tests/test_a.py::TestA::test_b[one two]` | one test |
| `tests/test_a.py`, `src/a.test.ts` | every test of the file |
| `src/a.test.ts::adds up`, `src/a.test.ts > adds up` | the test with this title in the file |
| `test_b`, `TestA`, `TestA::test_b`, `testAddsUp` | the test of this name, wherever it is |
| `"adds up"` in a code span | the test with this title |

A file is one of tests by its own name or directory (`test_a.py`, `a_test.go`, `ATest.java`,
`__tests__/a.js`), not by the word in it: `latest.ts` is none. `tests/test_a*.py`, `test_…` and
`<name>` are not exact: a problem. Gates are the stages of the
repository's profile (`fast`, `types`, `full`) or its checks; `conventions/checks-profile.md`.

## IDs and where they resolve

An ID is upper case, a dash and a number: `INV-027`, `ADR-0041`, `SEC-API-3`, or with its year
`ADR-2024-003`; leading zeros do not count. It is looked up in the last commit of `REPO=<checkout>`,
or of the active repository's `integration`. An ID is defined by

- its own file: an ADR's by its name (`docs/adr/0041-….md`, `0041-…/README.md`, `ADR-0041.md`) or
  its title, an invariant's or a `D-` decision's by its name in a directory of them
  (`docs/invariants/INV-027-….md`), any by `id:` in the front matter;
- a heading, a list item, a paragraph or a table row that begins with it and says something, on that
  line or the next; before it a heading may have a number or a word (`## 3. Invariant INV-027: …`);
- in a registry also a heading that ends with it, `## No float (INV-027)`, and a row that has it in
  the column headed `ID`;
- an entry of a YAML, TOML or JSON file, `id: INV-027` or `INV-027: …`.

The best place counts: an own file in a registry; then files and directories named after the kind of
ID (invariants for `INV-`, ADRs or decisions for `ADR-`, `D-` and `DEC-`; `invariants-coverage.md`
is about them and is none); then `docs/`, `conventions/`, `architecture/` and the Markdown files at
the top. An own file outside a registry is compared with what the registry says. What an own file
says of other IDs counts only where nothing else defines them.

The registry's own words bind. Only where they are a bare title (a heading or a row without a
sentence) does the one other document that begins with that title and says more bind instead. Of
several definitions in one place the one that holds the words of all the others binds: an index, a
table of tests or a copy may repeat a rule or its beginning. A note names who says more than what
binds, less in the same place, or takes something back (`except`, `no longer`). Two that contradict
each other in one place are a problem that names both, and so is a single word (`INV-027:
Immutability`) beside a sentence elsewhere. What to do: give the other a number of its own, let no
line that only speaks of the rule begin with its ID, or name the registry (below). A table row of
single words (`| INV-027 | ledger | high |`) is a list of labels, and a `README` in a registry's
directory that points to the file with the rule is its index.

A registry that holds the ID in a line that is not understood, or that cannot be parsed, never loses
to a line elsewhere in silence: a problem names both, or a note (the second look, below). When
nothing defines an ID, the problem names the lines that hold it.

These define nothing: an ID in a sentence, one with nothing but a path, a test or a state
(`covered`, `accepted`, `ok`) beside it, a list of bare IDs, what stands between `<!--` and `-->`,
what an entry holds of another ID that has an entry of its own in the file, a template
(`adr-template.md`, `templates/`), the translation of a file that is there (`0002-queue.de.md`,
`de/0002-queue.md`), a change log and a pack. A file in the folder of a decision
(`0003-cache/01-benchmark.md`) takes no ADR number from its name.

The task gets the text as it is written, a table's row with the head of its table, an own file with
its front matter. Of a rule longer than 6,000 characters it gets the path, the status, the beginning
and the beginning of every part; of a decision only the beginning, what is decided (the parts under
`Decision`, `Decision outcome`, `Solution`, `Resolution`, `Chosen option`, `Entscheidung`, …) and
its `Consequences`. A note says so, and says when what binds is not whole in it or no heading says
where the decision is. A decision that is superseded, deprecated or rejected is a note: by its
status in a line, a part or a table, by its title (`# 2. Use Postgres (superseded)`), or by a line
that begins with the word.

Other registries are named in the repository's `.swarm/packs.toml`. They come before all others, an
ADR's own file included, so they also say which of two definitions binds. An entry that names no
readable file, and any other key, is an error:

```toml
registries = ["architecture/rules/**"]
```

## The second look

When a pack is read and checked, `agent/packs/again.py` looks at it once more. It changes nothing
that was read, takes back no problem and no note, and only adds:

- **Gates that are joined by something else than a comma.** Behind `CI gates:` a name in backticks
  that follows a gate after `/`, `+`, `&`, `|`, `then`, `plus`, `with` or `as well as` is a problem
  when it was not read: write a comma. The word gate, check, job or stage between them, or a tick,
  changes nothing. What only explains a gate stands in brackets behind it, or behind a dash:
  ``CI gates: `lint` (`ruff`), `full` — `lint` + `unit` ``.
- **An engine in other words.** A line that begins with `Engine:` or another name for it, stands
  where it is not read and names `local`, `this machine`, `claude` or `codex` in its first eight
  words is a problem when that is not the engine that holds, however the sentence goes on. It is a
  note when the engine that holds is named too, and in a fence, a table, a code span or the middle
  of a line or a heading (`## Warm the cache (target: local Redis)`), and where only the line below
  a tool or a target says `local`, or a tool, a target or an agent stands behind a number such as
  `1.1`, a letter (`a)`) or an alert mark (`[!NOTE]`). The header of another pack in a fence (it
  has `pack:`) says nothing.
- **Gates in plain words.** A usual gate (`lint`, `unit`, `types`, `typecheck`, `format`, `contract`,
  `e2e`, `integration`, `smoke`, `fast`, `full`) or one of the header's, without backticks beside the
  word gate or behind `gates` up to the full stop, is a note. It is not asked for.
- **A registry that gave way.** When the text of an ID comes from another place than the first
  registry that holds the ID, in any line or as the name of a file (`INV_001.md`), a note names both.
  So it does when a registry's title gave way to a longer text elsewhere. Of two registries of one
  rank the other one is named only where a line of it begins with the ID.

What is no gate and no setting is written so that it is not taken for one: the name in a sentence
without backticks, or as `the word full` where the bare name is taken for a gate too; another word
before the key (`field engine`); in a fenced example a comment (`# an example`). The message says
which of them the reader accepts.

Still not read, and nobody says so:

- a wish without the word `Engine` and a colon or dash (`This must stay on this machine.`), in other
  words than a name in a table (`| 1 | this machine |`), or that forbids the engine that holds behind
  its name (`Engine: claude is forbidden here`);
- an engine nobody knows that stands too low (`Engine: gpt-5`);
- a gate without backticks away from the word gate (`checks: lint, unit`), and names in backticks in
  a list of their own below a sentence such as `The CI gates are green:`;
- a gate that other words part from the one before it (``CI gates: `unit` on Linux + `e2e` ``).

And one that is read although it may be meant otherwise: ``the gate `contract` `` in a sentence of the
acceptance counts as asked for, also in ``The gate `contract` comes with prompt 2.``

## Several packs of one program

`FILE=` takes several packs or their directory; a `README` or an `index.md` in it is left out, and the
command says so. They are read in the order of `number:`.

- `depends_on:` names a pack that comes before; one that is not among them is a note.
- An ADR number is assigned once — in the program and in the repository — and never orphaned: the
  pack that assigns it has a prompt that uses it, by its ID or its path. One that exists under the
  title the pack gives it is the pack's own, from a run. It is a note when one title only holds the
  other, when an invariant has the pack's title in its text, or when the pack gives none; an ADR
  without a readable title is a problem.
- Every invariant and ADR named anywhere exists: in the repository, or assigned by this pack or one
  before it.
- The gate list only grows: a later pack leaves out no gate of an earlier one.
- Migration numbers rise, each used once, none below the repository's last; every directory of
  migrations counts for itself, and an `.up.sql` with its `.down.sql` is one. The header's list
  counts, and what the prompts name, by path or in backticks by the file alone. One without a
  directory is, in the header, the migration of that name or number in the prompts, else the one in
  the repository's only directory of them, or in the one that holds all the others (`db/migrations/`
  with `db/migrations/archive/`), or in the one its prompt names; else it is a problem, as is
  `0004-0006`. A bare number that the prompts give to a migration which exists is a note: the pack
  has run, or its own migration needs another number.

A pack for another repository than the one its IDs were looked up in is a note.

A directory of packs of several programs is read program by program, and each pack gets one line.

## A pack as a PDF

A PDF is never run as it is. `make pack-import FILE=<pdf>` writes a Markdown pack beside it, with
headings, lists and code restored from how they look: the size of a heading, the font of code, the
mark before an item. Each place that may have gone wrong gets a comment, `<!-- compare with page 3: … -->`.
What a print has cut off is not in the file, and nobody can restore it. A scan holds pictures and no
text, and is refused.

## Another form

One more entry of `FORMS` in `agent/packs/forms.py`: how it is recognised and how it is read, a
fixture in `tests/fixtures/packs/`, and a row in `conventions/extensions.d/lane-b.toml`.
