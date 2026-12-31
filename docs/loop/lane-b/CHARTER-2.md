# Team-swarm lane B, second round — every pack the owner has already written

You are lane B of the Team-swarm round (GitHub `projecthuman-repo/Team-swarm`), working as Claude Code in a cloud session, started by the repository's owner. Everything here is approved: do not ask for approval and do not offer alternatives — decide, record it, continue. You run the loop yourself; no scheduled task, no timer, no cron, no `/loop`. If this post arrives again, read `docs/loop/lane-b/HANDOFF.md` and resume: decide each row from its artifacts, not from what a state file says.

**Why.** The owner's requirement for this program is that every prompt pack written for PHC in the past can be run by it. Your reader was built from a description of the newest format, without a real pack at hand. The owner's reviewer has now run it (code of `33c8541`) over 21 real packs from 14 families. The result: none was both read correctly and accepted.

| What happened | Packs |
|---|---|
| accepted with "no problem", but read wrongly: phases and notes taken for prompts, the real prompts under them fused | 3 of 21 — one holds 22 prompts and was read as 4, one holds 21 and was read as 6, one holds 22 and was read as 24 |
| the newest, chained format, refused | 5 of 21 — three with no prompt found at all, two with the letters of their prompt numbers dropped, so that prompt 01-B is "01 a second time" |
| older layouts, refused for sections they never had; in one of them 40 prompts were read as 1, in another none was found | 11 of 21 |
| the prompts found, and headings meant for people counted as prompts beside them (19 read where 15 and 18 stand); refused only for IDs that the repository does not define yet | 2 of 21 |

The first line is the worst: such a pack would have run. The real packs are the owner's property and the repository is public, so you do not get them; their layouts are described below with invented content. When you hand over, the reviewer runs your reader over the real ones again and answers with counts.

## Standing rules

- **Hard rules of the swarm stay intact:** agents have no egress; the outbox is the only JetStream publisher; claims are compare-and-set; the bot pushes only `feature/*`; auto-merge targets `integration` only and a human promotes to `main`; secrets come from OpenBao or the machine's own login and never travel on a command line; the license gate is fail-closed for what ships; a red gate never pushes. Hosted engines stay off by default.
- **Never weaken a check to pass it.** No existing test, gate or verify step is edited, skipped, deleted or loosened. Where an existing test pins a refusal that this round turns into a note, keep the refusal behind a named switch the way earlier rounds did (`STRICT=1`), and keep it on for what `make pack-write` drafts.
- **Report only what you can show:** a commit, a table row, a log line. What is not verified is called not verified.
- **Git:** create `feature/packs-real` from the newest commit of `origin/feature/phc-fit`; one commit per row, `lane-b(B<n>): <summary>`, pushed when the row's own tests pass; work in progress to `feature/packs-real-wip` at least once an hour. Never push `main`, `feature/code-quality`, `feature/phc-fit` or another lane's branch; never merge on GitHub; the remote refuses tags, do not retry.
- **Your files:** `agent/packs/`, `conventions/packs.md`, `docs/PACKS.md`, `scripts/pack.sh`, `mk/lane-b.mk`, `tests/test_lane_b_*.py`, `tests/fixtures/packs/`, `scripts/lane_b_*`, `docs/loop/lane-b/`. Lane A is changing other parts of the same release at this moment: touch nothing else. No migration and no new field of the `Task` message; if a row cannot be done without one, write it up in your handoff for lane A.
- **Maker and checker:** every row is read before its commit by a subagent with fresh context that is asked to refute it, and that writes packs of its own in the layouts below to do so. Three different attempts on one failing point, then record it as not proven and take the next.
- **Confidential:** never ask for the owner's packs, and commit no pack text you did not invent yourself.

## The layouts

Every layout occurs in the real packs. IDs, names and content here are invented.

**1 · Chained, as it is really written.** The title comes first; the header stands below it in a fenced block, sometimes under a heading such as `## Fixed Metadata Header`, and its keys are nested under `pack:`, or flat:

````markdown
# LUMEN — Swarm Pack 04: Reading room

```yaml
pack:
  number: "04"
  title: "Reading room"
  depends-on: ["03"]
  repo-paths-touched:
    - "services/reading/"
  invariants-in-scope:
    - "LUM-004"   # a book is lent once at a time
  adrs-introduced:
    - "0007"
```
````

````markdown
```yaml
pack: 04
title: Reading room v0 — the lending service: one copy, one reader
repo: lumen
depends-on: [00, 01, 02, 03]
invariants-in-scope:
  - LUM-004 (a book is lent once at a time) — introduced here, active
adrs-delivered:
  - ADR-0007 (lending)
gates-introduced:
  - lending-check
gate-stack-at-close (6): lint, typecheck, unit, license-gate, schema-lint, lending-check
prompts: 3 (P04-A..P04-C), one prompt = one PR
```
````

The second is not valid YAML (a colon inside a title, text behind list items, a count inside a key); it is what the packs contain and has to be read.

Prompt numbers carry letters, which are part of the number: `## Prompt 04-A — …`, `## Prompt P04-A — …`, `## Prompt-04-A: …`, `## Prompt X-04-A — …`. Sections are headings (`### Context`, `### Acceptance Criteria`, `### Idempotency Note`) or bold leads (`**Context.** …`, `**Constraints (by ID).** …`, `**Acceptance criteria.** …`, `**Idempotency.** …`). The end is `## Pack 04 Completion Checklist` and a line `**STOP — confirm before Pack 05 (…).**`

A pack can also be one chapter of a longer development plan: after nine chapters of plan comes `## 10. Prompt Pack for Agentic Swarm`, and in it `### Pack L9-00 — Lane bootstrap` with its sections one level *above* it: `## Context`, `## Objective`, and so on to `## Idempotency Note`, then the next `### Pack L9-01 — …`. The chapters of the plan are shared text for the reader's notes, not prompts.

**2 · Prompts under phases.** Phases, parts or packs are headings; the prompts stand one level below them, and headings before and after them are for people:

````markdown
# Lumen — Claude Code Prompt Pack
## Gap audit
## PHASE 1 — Foundations (weeks 1–2)
### PROMPT-L01 — Shelf schema
### PROMPT-L02 — Lending service
## PHASE 2 — Readers
### PROMPT-L03 — Reader page
## Running this pack
````

Also: `# Prompt 0 — The constitution` on the first level and `## Prompt 1 — …` on the second, in one file; `# Part A` with `## Prompt A.1 — …`; one file with several packs in it (`# Pack 1 …`, `# Pack 2 …`), a hundred prompts in all.

**3 · The prompt is one fenced block.** Under the prompt's heading stands an explanation for the person, then the prompt itself in a fenced `text` block, then more explanation. Inside the block: either plain prose with a list of files that may be touched, numbered tasks and a part "Verification before declaring complete:", or parts in capitals — `TASK:`, `REPO:`, `BRANCH:`, `DEPENDS ON:`, `CONTEXT`, `SCOPE LOCK`, `PRE-FLIGHT`, `IMPLEMENT`, `GUARDRAILS`, `ACCEPTANCE`, `VERIFY`, `FINISH`. A fenced block can hold a whole Markdown file with headings of its own; those are content, never prompts.

**4 · Bold leads of their own.**

````markdown
## P1.1 — Shelf repository
**Context for Claude Code.** …
**Your task.** … (several paragraphs)
**Constraints.** …
**Definition of done.** `make lint` exits successfully. …
**Stop and ask if.** …
````

or `### Prompt 9.1 — …` with `**Objective.**`, `**Context.**`, `**Preconditions.**`, `**Invariants in force.**`, `**Task.**`, `**Files you may create or modify.**`, `**You must NOT.**`, `**Acceptance criteria.**`, `**Verification.**` (a fenced `bash` block), `**STOP conditions.**`, `**Commit.**`; or `### Prompt 0.1 — …` with `**Implements:**`, `**Read first:**`, `**Build:**`, `**Constraints:**`, `**Acceptance:**`, `**Done:**`, under a chapter `## STANDING INSTRUCTIONS (paste once; governs every prompt in this pack)`, which belongs to every prompt.

**5 · Compact.** `### P17.1 — Shelf search`, one paragraph, then `**Done when:** …; …; ….` Before the first prompt the pack names its goal, what it depends on, an exit gate, and a contract of another document that every prompt inherits.

**6 · The same layouts as a PDF.**

## Rows

**B8 · Find the prompts, all of them and nothing else.** Where headings outside fenced blocks name prompts — by the word, or by a number of the forms above under a pack's title — exactly these are the prompts, on whatever level each stands. A phase, a part, an audit, a how-to or a closing note is never a prompt; what a phase says before its first prompt is shared text of its prompts. A number is kept whole, with its letters and its prefix, and prompts run in the order of the file. Every line that is not empty belongs to exactly one of: header, shared text, a prompt, the checklist, notes for people — and the check prints how many lines went where, so that nothing disappears in silence. *Accept:* fixtures for layouts 1 to 5 and their variants, each with its expected list of prompts; a test that a pack whose prompt headings and prompts differ in number is refused; every wrong reading of the table above rebuilt with invented content and read correctly.

**B9 · The header as it is written.** Nested or flat, below the title, under a heading of its own, valid YAML or not. What cannot be read as YAML is read line by line; what is still unclear is a note with its line. *Accept:* both headers above and their variants give the same facts: number, title, dependencies, paths, IDs in scope, decisions introduced, gates.

**B10 · IDs.** An ID is known when the repository defines it, when the pack's own header puts it in scope or introduces it, or when an earlier pack of the same series does. An ID known nowhere is a note, and the prompt's task tells the model that the ID is not defined in the repository and that it must not make up its meaning. A document the pack leans on and the repository does not hold is a note too, once for each document. `STRICT=1` refuses both. *Accept:* tests for each source, for a series read as a directory, and for the text the model gets.

**B11 · The older layouts run.** For layouts 2 to 5, each prompt's task holds its full text, unchanged, and the shared text that applies to it. From it are taken, where they are there: the files that may be touched, the conditions to stop, and the acceptance — named tests, verification commands, the definition of done. A section that a layout never had is no problem; a prompt that names no test is judged by the repository's own gates and by the reviewer against its definition of done, and the check says so. What the swarm does itself wins over the pack's words, and the task says so in one sentence: branches, commits, pushes, pull requests and sessions. A verification command whose tool the repository's image does not have is a note that names it, never a silent pass. A condition to stop that is met ends the prompt with an issue for a person. *Accept:* a test for each layout from the file to the task's text and its acceptance; a live run with the local model of a three-prompt pack in layout 4, its three pull requests merged in order.

**B12 · A verdict for each prompt.** `make pack-check` says for each prompt `ready`, `ready, with notes` or `needs you`, with the reason in plain words: the repository it names is not registered; it creates a repository; it needs a cloud account, a live cluster, hardware or the network, which an agent does not have; it is work in a design tool. `make pack` runs what is ready and stops before the first prompt that needs a person. The last line counts the three. A directory of packs gives one line a pack and the totals. *Accept:* tests for each reason; a directory of fixtures in all layouts.

**B13 · PDFs.** `make pack-import FILE=<pdf>` writes a Markdown pack beside it, with its headings, lists and code restored as far as the PDF allows and a note at each place that a person should compare; `make pack-check` of a PDF says to do that. A PDF is never run directly. The library it needs passes the license gate. *Accept:* fixtures made from your own Markdown packs of layouts 1 and 3, printed to PDF and read back to the same prompts.

**B14 · Close.** `conventions/packs.md` and `docs/PACKS.md` describe every layout, the verdicts and `STRICT=1`; `make lane-b-check` decides B0 to B14 from artifacts; all rows recorded on the last code, with `make ci-local` and the suite with Postgres. The handoff begins with the verdict, `LANE-B: READY` when all rows are shown, and `second round` as its second line, then what is not proven. Your last message: the last line of the check, the commit, how each layout is read with one line of evidence each, and what is not verified. The owner's reviewer then runs your reader over the real packs; if counts come back that are wrong, that is this round's work too.
