# reader: REFUTED. The frozen copy passes its own 505 tests, and the repairs of the last round that I re-ran hold. But realistic packs in all four forms are still misread while pack-check says "no problem" with rc 0, often without even a note.

One end-to-end run shows it (`make pack-check FILE=.../rev-b1-sceptic/w/e2e/packs/a.md REPO=.../w/e2e/app`): one chained prompt and an ordinary repository, "1 pack, 1 prompt, no problem", rc 0, no note. In that single run:
- INV-001 was bound to a remark in docs/testing.md.
- INV-002 was bound to a text that says it is not enforced.
- A superseded ADR was bound without a note.
- `Engine: local` was read as claude.
- One of two tests and one gate were lost.
- INV-003 and INV-004 were lost.
- A second migration 0003 was not noticed.

12 findings follow, ordered by harm. All of them were run. Line numbers are those of the frozen copy.

Six smaller ones are left out of the list:
- `ledger-2.MD` in a directory is left out without a word, although a README is named.
- `gates: lint and unit` in a header becomes one gate, and `CI gates: all` then takes it.
- `depends_on:` naming an unknown or later pack is not said.
- An ADR that a prompt uses only by its path `docs/adr/0003-queue.md` is refused as "no prompt uses it".
- Translations in a folder (`docs/de/adr/`, `docs/adr/de/`) or with the suffix `-de` are refused as two definitions, with "give the other a number of its own" as the first advice.
- conventions/packs.md points to docs/PACKS.md and `make pack`, neither of which is in this commit.

## 1. [high] A registry whose way of writing is not recognised is skipped silently, and any passing mention elsewhere becomes the rule
- where: agent/packs/registry.py:292-307 (rules), :555-560 (_row_ids, first cell only), :587-601 (_ids_of), :399-414 (_own_of knows only INV and ADR), :784-785 (broken YAML gives [])
- how: docs/invariants.md holds `### Invariant INV-001: No amount is ever a float`; docs/testing.md holds `- INV-001: covered by a property test since March`; the prompt's constraint is INV-001. The same result with: `## 1. INV-001 — …`; `## No amount is a float (INV-001)`; a table `| # | ID | Rule |` with the ID in the second column; a table without outer pipes; `- Rule INV-001: …`; `> INV-001: …`; `<a id=…></a>**INV-001** …`; `**INV-001**` with the rule after a blank line; YAML `- invariant: INV-001`, `code:` or `key:`; docs/invariants/001-no-float.md; docs/decisions/D-107-queue.md titled `# Use a queue` beside `- D-107: discussed on Monday in the team` in docs/notes.md; and a docs/invariants.yaml with one YAML error or a merge conflict in it.
- happens: INV-001 binds to docs/testing.md, so the task gets "covered by a property test since March" as its rule. No problem and no note, rc 0. When there is no mention elsewhere, the message says that the repository does not define the ID, not that the registry could not be read.
- should: packs.md: "What cannot be read is a problem with its line, never a guess." A file named after the kind of ID that contains the ID must not lose silently to a remark.
- remedy: When the rule found comes from a worse place, or nothing is found, and a registry of the ID's kind (or one named in packs.toml) contains the ID without defining it, report a problem with path and line. A registry that does not parse is a problem too. Also accept a word or number before the ID in headings, and the ID in any column headed ID.

## 2. [high] A document that repeats the registry's rule and adds to it replaces the registry, silently, even where it says the rule does not hold
- where: agent/packs/registry.py:332-337 (`longer`) and :341-354 (_fullest)
- how: docs/invariants.md `- INV-001: No amount is ever a float.` and docs/audit-2024.md `### INV-001: No amount is ever a float / Not enforced in billing: floats are fine there until Q3.` Also docs/meetings/may.md `- INV-001: No amount is ever a float. We decided to drop this for the report service.`, and an old pack kept in docs/packs/. In one place: docs/invariants.md `No tenant reads another tenant's rows.` and docs/invariants-old.md `No tenant reads another tenant's rows, except support staff.`
- happens: The audit, the minutes or the pack binds, and in the last case the version "except support staff". The task is told that floats are fine. No note, rc 0.
- should: packs.md: the best place counts, and only "a registry that lists only the beginning" gives way. A whole sentence in the registry is no beginning. If another text is taken instead of the registry's, the person must be told.
- remedy: Let the registry give way only when its entry is a title without a full sentence, and otherwise keep it. Whenever a text other than the registry's shortest or best one binds, write a note that names both places. No test covers this branch: turning it off leaves all 505 green.

## 3. [high] `Engine:`, `Model:` or `Repository:` one line too low in a prompt is ignored without a word, so work meant for this machine goes to a hosted engine
- where: agent/packs/forms.py:264-286 (_settings)
- how: Header `engine: claude`; in the prompt, `This prompt touches customer data; it stays on this machine.`, a blank line, then `Engine: local`. Also after `Depends on: the merge of prompt 3` (a label with four words or more), `*Size S*`, a table `| Engine | codex |`, a fenced yaml block, `> Engine: codex`, `Engine — codex`, `Target repository: swarm/web`, `Repository: the web repository of the team`; and in a charter on the row's own line: `**R1 · The report.** Engine: codex. Write it.`
- happens: The prompt runs on claude (or in the pack's repository). No problem and no note, rc 0. The report does show `engine claude`, but nothing says that a line was not read.
- should: packs.md says "only right here", and also that nothing unreadable is passed over in silence. Here a plan is used and the task's text leaves the machine against what the pack says.
- remedy: After reading a prompt, look for any other line outside a fence that _SETTING matches and whose value names an engine, a model or a repository, and report it as a problem: "stands too low, not read". Do not let an unknown label of four words or more end the search.

## 4. [high] A header that is not at the very top, or whose keys are nested, is lost whole and silently
- where: agent/packs/header.py:103-133 (find), :162-179 and Value.text(); agent/packs/forms.py:188-220 (_header)
- how: (a) `# Reports`, then `---`, `engine: claude`, `repository: swarm/web`, `---`, then `## One` (title above the front matter). (b) `Engine: claude` and `Repository: swarm/web` as text or a table below the title of a plain pack. (c) A fenced yaml block with only name, engine, model and repository, or a fence opened as ```yaml title=header. (d) `pack:` as a mapping: `pack: {name: x, engine: local, repository: swarm/web}`; `number: [2]`; `model: [claude-opus-5]`.
- happens: Engine, model, repository and number stay empty; the pack runs on the default engine in the active repository. (a) to (c) are treated as text for every prompt. (d) passes even in a chained pack, because the key `pack` exists. No note, rc 0.
- should: A block that a person can only have meant as the header is read, or is a problem with its line.
- remedy: A `---` … `---` or yaml block above the first prompt that has any key of KEYS but is not taken as the header is a problem. The same goes for a list or mapping where a scalar is expected.

## 5. [high] Of several test names without backticks only the first is read; the others are dropped without a message
- where: agent/packs/acceptance.py:116-127 (_loose, `by_file or i == 0`), used at :148 and :163
- how: `Tests: test_a / test_b`, `test_a + test_b`, `test_a & test_b`, `test_a test_b`, `test_a to test_c`, `test_a … test_c`, `test_a (and test_b)`, `test_a. Also test_b.`; `Tests: tests/test_a.py: test_one, test_two`; `TestLedger (test_a, test_b)`; `Tests: test_a`, a blank line, `test_b and test_c`; `- test_a passes` / `- also test_b passes`; one missing backtick: ``Tests: `test_a, `test_b` ``.
- happens: Only test_a is named. With `tests/test_a.py: test_one, test_two` it is the file and test_two, while test_one is gone. With the missing backtick test_a is gone. rc 0, no note. The same lists with backticks on every name are a problem.
- should: The module's own words: "Every entry … is read or is a problem: a name that gets lost here is a check nobody runs."
- remedy: In _loose, a word after the first that _BARE matches is either taken or, below a `Tests:` label, a problem. An odd number of backticks in an entry is a problem.

## 6. [high] Gates named outside a `CI gates:` label are lost silently, even when they are in the header's list
- where: agent/packs/acceptance.py:49-51 (_LABEL, _BOLD_LABEL), :243-252 (take with kind ""), :337-352
- how: Chained: ``CI gates: `lint`, `unit` ``, a blank line, ``The gate `contract` must be green as well.`` Also ``- CI gates: `lint`, `unit` `` followed by ``- also `contract` ``, and `CI gates: lint, unit (and contract)`. Plain, charter and six-part: ``- CI gates — `lint`, `unit` ``; ``- CI gates `lint` and `unit` are green``; ``*Accept:* `test_x` passes; gates full.``; ``… `test_a.py::test_one`, gates: `full` `` (a comma before the label); `- CI-Gates: lint`; ``- Gates that must be green: `lint` ``.
- happens: `contract` is dropped although the header lists it. In the three other forms no gate is read at all and there is no message. The same words on the same line after a full stop are a problem (left_over).
- should: A gate named in the acceptance is read, or is a problem.
- remedy: Run the check of left_over over every acceptance text that was not read as a gate list: a known gate's name in backticks, or the word gate(s) or CI beside a code span or a name, is a problem. Accept a comma or a dash around the label.

## 7. [high] Constraints are lost: a range written with a spaced hyphen, IDs meant for every prompt, and all IDs but INV- and ADR- in a charter or six-part pack
- where: agent/packs/acceptance.py:63-66 and :424 (what follows ` - ` is cut off before the check for leftovers); agent/packs/forms.py:574-582 (_bound) and :570, :659
- how: (a) `- INV-002 - 004`: only INV-002 is bound, no note. `INV-001 -- INV-004`, `INV-001 → INV-004` and `INV-001 ~ INV-004`: the two ends only, no note. (b) Above the first prompt: `Every prompt keeps INV-003 and INV-004.` or `Constraints for all prompts: INV-002, INV-003` (chained, charter, plain). (c) Charter `Constraints: SEC-3, D-107, SEC-99.` and a six-part `## Constraints` with the same IDs. (d) A chained prompt with a section `### Invariants` or `### Additional constraints`.
- happens: The rules are not bound and their text does not travel. SEC-99, which does not exist, is not reported in (c). rc 0, no note.
- should: (a) Four spellings of the same range are documented; this one is either read or a problem. (b) The text above the prompts "goes to every prompt", so its IDs should bind every prompt or be reported. (c) An explicit list of constraints is read in every form; plain does it already.
- remedy: Test for a number after the dash before cutting there, and treat `--`, `→` and `~` between two IDs as a range or a problem. Add _bound of the pack's context to every prompt, or note that it binds nothing. Read a `Constraints` label in charter and six-part packs with constraints().

## 8. [medium] A superseded decision binds without the promised note when the status is a sentence, stands in the title, or stands under a numbered heading
- where: agent/packs/registry.py:101-103 (_STATUS needs a colon), :680-690 (_status, a heading exactly `status`), used at agent/packs/program.py:151
- how: docs/adr/0002-use-postgres.md with `**Superseded by [ADR-0005](0005-x.md).**`, `Superseded by ADR-0005.` or `> Superseded by ADR-0005` below the title; `# 2. Use Postgres (superseded)`; `# 2. [SUPERSEDED] Use Postgres`; `**Status** Superseded by ADR-0005`; `Date: 2024-01-01 | Status: Superseded`; `## 1. Status` followed by `Superseded`; `## Status (2024-01-01)`; `State: superseded`.
- happens: status is empty, there is no note, and the task is told to keep the old decision.
- should: packs.md: "A decision that is superseded, deprecated or rejected by its own status, in a line, a part or a table, is a note."
- remedy: Of a decision, also take as its status a line above the first part that begins with a word of _OVER (after marks and `>`), such a word in brackets in the title, and `Status` behind a number, a date or a separator.

## 9. [medium] In a plain pack, headings that are no work become tasks, and acceptance under a slightly different heading is not read
- where: agent/packs/forms.py:679-716 (_read_plain) and :706-707
- how: `# Ledger` with `## Context`, `## Constraints` (INV-001), `## The ledger table`, `## Acceptance` (`test_a`, gates: lint), `## STOP gate` (Ask a person.). Separately, in a prompt: `### Acceptance tests`, `### Acceptance & gates`, `### Tests` with `### Gates`, `### Verification`, `### Definition of done`, each with ``- `test_a` ``.
- happens: Five prompts, "no problem": "STOP gate", "Constraints" and "Acceptance" are each a task with a pull request of its own, and the one real task has no test, gate or constraint. With the other headings the tests are not read and there is no note, although a charter row without *Accept:* gets one.
- should: "Every second-level heading starts one prompt" is documented, but a heading the program itself knows as a section, a checklist or a STOP gate is no work. A person who wrote a STOP gate gets the opposite.
- remedy: In a plain pack, a second-level heading that named(…, CHAINED), the checklist or _STOP recognises is a problem. A prompt without an acceptance section gets the note a charter row gets, and a problem when a heading or label in it holds the word acceptance, tests or gates.

## 10. [medium] `.swarm/packs.toml`, the way out the tool itself recommends, is ignored silently when its key or path is slightly wrong
- where: agent/packs/registry.py:261-272 (named), :274-283 (_place)
- how: docs/rules.md `INV-001: No amount is a float.`, docs/invariants.md `INV-001: Amounts are strings.` and in the settings: `registry = ["docs/rules.md"]` (key), `[packs]` above `registries`, `["docs/rule.md"]` (typing error), `["./docs/rules.md"]`, `["architecture/rules"]` or `["architecture/rules/"]` (a directory without `**`), `["rules.csv"]` (a kind of file that is not read).
- happens: The setting has no effect; docs/invariants.md (or a mention) binds, with no message.
- should: A person who names the registry has decided which definition binds. A setting without effect must be reported, as invalid TOML is.
- remedy: An unknown key, and an entry that matches no readable file of the commit, raise the same error as a wrong type. Strip `./`, and read a directory as `<dir>/**`.

## 11. [medium] Migration numbers that collide are not seen when the prompt gives only the file's name or the header lists another one
- where: agent/packs/migrations.py:16-20 and :61-66 (in_text needs the directory); agent/packs/program.py:226 (`listed or told`)
- how: The repository has db/migrations/0003_users.sql. (a) ``1. Write the migration `0003_ledger.sql`.`` or `0002_ledger.sql`; ``Write in `db/migrations/`:`` with ``- `0003_ledger.sql` `` below; `[the migration](../db/migrations/0003_ledger.sql)`. (b) Header `migrations: [db/migrations/0004_a.sql]` while a prompt writes `db/migrations/0003_ledger.sql`. (c) `migrations: 0004-0006` is read as number 4 alone.
- happens: rc 0, no note; two migrations 0003 reach the repository. The same bare name in the header is reported.
- should: "Migration numbers rise, each used once, none below the repository's last."
- remedy: In the prompts, read a bare `NNNN_name.sql` in backticks like a bare header entry (the only directory, else ask). Compare the paths the prompts write in addition to the header's list. Treat `0004-0006` as a range or a problem.

## 12. [medium] Tests in ordinary command lines are lost, tests that are to be removed are required, and two quoted titles become one
- where: agent/packs/acceptance.py:102-108 (_in_command), :130-168 (tests_of), :78 (is_test, quoted)
- how: (a) Outside a `Tests:` label: ``- `cd api && pytest tests/test_a.py::test_one` passes``, `PYTHONPATH=. pytest …`, `$ pytest …`, `./gradlew test --tests LedgerTest`, `docker compose run app pytest …`. (b) ``Tests: - `tests/test_a.py::test_old` is removed``, ``… `test_one` (not `tests/test_a.py::test_two`)``, ``~~`test_a`~~, `test_b` ``. (c) `Tests: "adds up", "refuses zero"`.
- happens: (a) No test is read. In plain, charter and six-part packs this is silent, and by reading also in a chained pack once another test is named. (b) The removed or excluded test is required, so by reading the prompt can never be accepted. (c) One test titled `"adds up", "refuses zero"`, which exists nowhere.
- should: (a) A test in backticks counts, or the line is a problem. (b) For gates, "not" and "except" are a problem already; tests need the same. (c) Two titles.
- remedy: In _in_command, skip `cd … &&`, `VAR=…`, `$` and wrappers up to the first runner, and report a span that names an exact test but is not read. Apply _NOT, `removed`, `deleted` and `~~` to tests as a problem. In is_test, a quoted title must not contain its own quote mark.

## survivors
- registry.py:332 `if best == REGISTRY and not found.also:` -> `if False:`. The documented rule "a registry that lists only the beginning gives way" can be removed whole and all tests stay green (see finding 2).
- registry.py:332 `and not found.also` dropped: a registry with two contradicting rules is silently settled by a third document.
- registry.py:335 `and not _within(rule, found)` dropped, and :336 `not (…).also` dropped: which longer document wins, and whether two longer ones contradict each other, is untested.
- registry.py:322 `if best == REGISTRY:` -> `if False:`. "An own file outside a registry is compared with what the registry says" is untested.
- registry.py:324 `best in (REGISTRY, DOCUMENT)` -> `best == REGISTRY`: a one-word entry in a plain document against a sentence in another file.
- registry.py:300 `_is_pack(path, text)` dropped: other packs kept in the repository then define IDs. packs.md says a pack defines nothing.
- registry.py:446 `first[0] == 1 and len(tops) == 1` -> `len(tops) == 1`, and :444 `first[0] == 1` dropped: which files count as an ADR's own by title.
- markdown.py:47 `len(bare) >= len(mark)` dropped: three backticks then close a block of four, the documented way to hold fences in a prompt.
- acceptance.py:126 and :166 (`"::" in word and _TESTISH…` -> False; `or _names_a_test(piece)` dropped): a vague test name beside an exact one, without backticks, is dropped in silence.
- acceptance.py:226 `block.indent > self.indent or` dropped: an indented list of gates after a blank line below a label that already has names is no longer read.
- acceptance.py:339 `not (text.endswith(":") and not CODE.search(text))` -> `not text.endswith(":")`: ``- `tests/test_a.py`:`` in a list is dropped.
- acceptance.py:393 `low + MAX_RANGE` boundary, and `low < high` -> `low <= high`: a range of exactly 200, and INV-004 to INV-004.
- forms.py:255 `(prompt.engine or prompt.model)` -> `prompt.engine`: a prompt's `Model: gpt-5` under a pack with `engine: claude` is no longer a problem.
- forms.py:363 `gaps and` dropped: gaps in a charter's numbers, documented as allowed, become a problem and no test notices.
- header.py:121 the check for a heading above a fenced yaml block -> `if False:`: a yaml example inside a prompt becomes the pack's header; and program.py:135 `and what` dropped: an ID that is only mentioned and has two definitions becomes a problem.

## held
- All 505 tests of the unit pass in my copy (165 registry, 340 read and exact).
- I re-ran cases 1, 2a, 2b, 6a, 6b, 6d, 7a, 7b, 7c, 8 and 9 of findings-b1-last.md on my own files. A one-word YAML name no longer loses to a mention. A SEC- rule against DECISIONS.md is now a problem that names both. A named registry comes before an ADR's own file. Two rules under one ID in one file are a problem. A commented rule is not read. Long rules keep their statement, and the note says when the decision is cut. Front matter travels. A coverage table is no rival.
- The chained structure is robust. A wrong heading level, `Prompt two`, an emoji or a bracket in the prompt's heading, a bold prompt heading, a phase heading between prompts, a STOP gate in the middle, a second or missing section, and two fences in one prompt are each a problem with a line. `Prompt 1/2`, `1 of 2`, `1a` and a prompt in one fence with its own `Engine:` are read right.
- Repository layouts read right: adr-tools (status part and "Superseded by [link]"), MADR with front matter and a template, Backstage adr001-…, ADR0003.md, adr_0004_…, architecture/decisions, reStructuredText, DECISIONS.md with headings, a decisions table with a Status column, and a README index that says other words than the ADR.
- Migrations with a path: Flyway, Rails, Django, Knex, Supabase and Alembic with numbers; taken numbers and steps back are reported.
- Gate lists with `+`, `&`, `|`, `/`, spaces, `…`, "all but e2e" or "as in prompt 1" are problems and no guess. `all` takes the header's list.
- 49,445 randomly damaged packs and registries (two seeds, about 70 s each): no crash, none slower than one second.
- `make pack-check` through scripts/pack.sh with a stand-in runtime: README and index files in a directory are named, `a.md,b.md` is refused as no such file, REPO= is read from the last commit.
- This repository's own docs: 110 D- and 6 LB- decisions found, none with a second definition.

## not_checked
- The real container image and `--active` (the local Forgejo); I ran scripts/pack.sh only with a stand-in runtime that starts Python here.
- What the runner does later with the misread values (row B2, B3 and B5 are not in this copy); that a removed test can never be accepted, and that the hosted engine really starts, is by reading.
- macOS specifics (bash 3.2, GNU Make 3.81) and sha256 repositories: by reading only.
- Refusal of design-tool packs: by reading only; a title like `# Figma: import tokens into our app` looks refused, with the way out in the message.
- Very large repositories and the 300-second limits of git.
