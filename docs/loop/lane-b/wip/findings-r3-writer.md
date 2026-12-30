# writer: Not refuted as a whole, but not clean. The repairs I replayed hold: the earlier fuzz ran about 31,000 random drafts, with no lost prompt, test, gate or constraint and no crash. The OUT= and REPO= forms I tried behave.

I found 12 faults worth fixing. The worst: with the plan in docs/ beside docs/invariants.md or docs/decisions.md, the writer is told those rules do not exist. It hands out ADR-0001 again and reports 'the check finds nothing', while make pack-check on the same file refuses it. The second: 'None required' or an existing 'ADR-0004: ...' in the outline becomes a new ADR number and passes the check.

Five smaller faults are left out:
- ENGINE=claude-code says 'not turned on' although claude is on.
- About 2500 notes beside the plan overflow PACK_FILES, and the message then says the plan cannot be read.
- '--->' in a finding closes the refusal comment early.
- A control character in the outline's title spoils the YAML header in all three rounds.
- Two runs at the same moment write two packs named ledger-1 without a word.

The snapshot was not frozen. write.py, registry.py, check.py and pack.sh changed between 00:57 and 00:59, after I had copied it. I took a new copy, pinned its checksums and re-ran every finding there. All results below are from that version, which was still unchanged when I finished.

## 1. [high] Registries that lie beside the plan are treated as packs: their rules vanish and taken ADR numbers are assigned again
- where: agent/packs/write.py:634-636 (beside, then repository.without over all `others`); agent/packs/registry.py `without`/`rules`
- how: Checkout with docs/decisions.md (## ADR-0001: Postgres is the only store, ## ADR-0002: Money is an integer of cents) and docs/invariants.md; the plan is docs/ledger.md in the same directory. make pack-write SPEC=<app>/docs/ledger.md REPO=<app>, with a stand-in model. Repeated with docs/adr/ledger.md beside docs/adr/0004-money.md, and with the plan outside the checkout as control.
- happens: The writer is told 'none: no ID but the pack's own'. The pack assigns ADR-0001, says 'the check finds nothing' and exits 0. make pack-check REPO= on the same file then fails: 'ADR-0001 is taken in repo4: docs/decisions.md:3'. Where the draft names INV-001 from docs/invariants.md, all three rounds are refused with 'INV-001 resolves to nothing: neither repo3 defines it'. Control outside the checkout: both rules are told and the pack passes.
- should: docs/PACKS.md: the writer gets the rules the repository registers, and ADR numbers begin at the first free one. pack-write and pack-check must agree on the same file.
- remedy: Hand only real packs to repository.without, e.g. `if _is_pack(path, text)`. Tried in my copy: INV-001 is back and all 45 tests stay green. Add a test with the plan in docs/ beside the registry; the whole line can be deleted today without a test noticing.

## 2. [high] 'None required' and existing decisions become new ADR numbers, and the check then forces a prompt to write them down
- where: agent/packs/write.py:230-233 (outline) and _NONE at 255-257
- how: Outline answers with decisions ["No new decisions"], ["None required"], ["Not applicable"], ["None needed"], ["keine"], ["TBD"]; and ["ADR-0004: Money is an integer of cents"], which is a line of the rules the writer has just been shown.
- happens: Each gives adrs: ADR-0005: "No new decisions" (and so on). A draft without it is sent back with 'ADR-0005 is assigned and no prompt uses it', so the writer adds it, and the pack passes pack-write and pack-check. For the existing decision the number is stripped and ADR-0005 'Money is an integer of cents' is assigned beside the real ADR-0004; it passes as well.
- should: A sentence that says there is no decision assigns none. A decision that exists in the repository is named by its own ID, not decided a second time under a new number.
- remedy: Treat entries that begin with none/no/not applicable (and the usual words of other languages) as none. If an entry names an ID the repository has, or carries the title of one, drop it from the new numbers and say so. Tell the writer in FIRST not to list existing decisions.

## 3. [medium] One make pack-write may cost four times HOSTED_TASK_USD (and four times the minutes, turns and tokens)
- where: agent/packs/write.py:553-557 (session.run without task_id or allow); agent/hosted/ledger.py _SUMS/_room
- how: HOSTED_AUTH_CLAUDE=key, HOSTED_BUDGET_USD=100, HOSTED_TASK_USD=2. The outline and three refused drafts went through the real ledger.begin/end (temporary table in Postgres, the engine itself stubbed).
- happens: Four sessions, each allowed $2, 60 min and 1,500,000 tokens: $8.00 booked with HOSTED_TASK_USD=2. Without a task_id the ledger's `by_task` is always 0. With one task_id the second session is refused with 'HOSTED_TASK_USD: this task's runs have cost $2.00 of the $2.00'.
- should: The owner's limit for one piece of work covers the whole command, as it does for a task with its repairs and its review. Only HOSTED_BUDGET_USD caps it now.
- remedy: In engine(), make one uuid and one settings.allowance() per command and pass both to every session.run, so that the drafts share the limits. Or say plainly in the documentation that each of up to four questions has the full limit.

## 4. [medium] The older text given to `make pack` hides the edited file beside the plan: an ADR number is assigned twice
- where: agent/packs/write.py:643-647 (packs.setdefault by name, [*given, *near, *kept])
- how: ledger-1 was given to make pack (stub of _given). Its file was then extended with ADR-0006, which docs/PACKS.md allows for prompts that are not out. Then the next pack was drafted beside it. Also: two files beside the plan that both say pack: ledger-1, the second with ADR-0006.
- happens: Both times the new pack ledger-2 assigns ADR-0006, 'the check finds nothing', exit 0. make pack-check on both files: 'ADR-0006 is already assigned by ledger-1.md:10'.
- should: docs/PACKS.md: the packs in that directory, in the repository and those given all count, 'Their numbers and ADR numbers are taken'.
- remedy: Choose one version for order, gates and titles, but collect ADR numbers and pack numbers from every version of every pack before names are merged (add those of the shadowed ones to `taken`).

## 5. [medium] A question the model's window cuts goes unnoticed in the usual case
- where: agent/packs/write.py:516-521 (`read * 6 < len(prompt)`); docs/PACKS.md:138-139
- how: Stand-in model with the window `make start` writes (16384 tokens) and four characters to a token: plan of 39,210 characters, outline of 12 prompts, first draft refused once. The second draft's question has 84,735 characters, about 21,183 tokens; the server reads 16,384.
- happens: The answer is accepted ('draft 2 of at most 3: the check finds nothing') although about 4,800 tokens were never read. With this window the test fires only above 98,304 characters. Between 4 and 6 characters a token a cut is never seen; for languages with fewer characters a token the gap is wider. That a real Ollama cuts silently like this is my knowledge, not run here.
- should: 'when it was cut off, the command says so and names OLLAMA_CONTEXT_LENGTH'.
- remedy: Compare with the window itself: pass OLLAMA_CONTEXT_LENGTH to the writer, or ask Ollama for the context length, and refuse when prompt tokens reach it, leaving room for the answer. Keep the ratio only as a fallback.

## 6. [medium] The plan's `program:` is overruled or dropped without a word, and unrelated plans fall into one program
- where: agent/packs/write.py:110-114 (setting); header.KEYS `product`; slug cut at 40 here and at 64 in forms.py
- how: Plans named phase-two.md with front matter: (a) `product: Acme Shop` above `program: ledger`; (b) `title: Ledger: phase two` above `program: ledger` (no valid YAML); (c) no front matter but a fenced yaml sample with `program: demo` in the text. (d) `program: customer-notification-preferences-center-v2` beside a hand-written pack 1 of that program. (e) план.md and отчёт.md; ...-preferences-email.md and ...-preferences-sms.md with the same first 40 characters.
- happens: (a) program acme-shop; (b) program phase-two, and the broken header is not mentioned; (c) program demo; (d) the program is cut to 40 characters, pack 1 is not recognised, so the new one is number 1 again without its gates; (e) both plans become `pack`, or one 40-character program, so the second plan's pack would become pack 2 of the first and wait for its STOP gate.
- should: docs/PACKS.md: 'The program is `program: <name>` in the plan's front matter, else the plan's file name.'
- remedy: Read only front matter, let `program:` win over `product:`, and stop with the header's own problem when it is no valid YAML. Use one slug length in both places, and refuse, asking for `program:`, when a name gives an empty or a cut slug.

## 7. [medium] A refused draft counts after all once it is committed, while the command says it counts for no pack
- where: agent/packs/write.py:137-140 (kept) against 455-463 (beside)
- how: SPEC=docs/plans/ledger.md inside the checkout; three refused drafts leave ledger-1.md with the comment; it is committed; the same command again.
- happens: stderr says 'ledger-1.md is a draft that the check refused: it counts for no pack', and in the same run 'writes pack 2 of the program ledger', 'assigns ADR-0006'. The writer is told of 'pack 1 `ledger-1`' and of 'ADR-0005 (assigned by pack ledger-1)' as things it can build on.
- should: docs/PACKS.md: until the comment is taken away it counts for no pack, so the next draft takes its number.
- remedy: Leave out texts that hold REFUSED in kept() too, and test it with a committed draft.

## 8. [low] Another plan with `program:` in its front matter is presented to the writer as an earlier pack
- where: agent/packs/write.py:115 (before) and 464-468 (beside returns every Markdown file)
- how: plans/ledger.md and plans/phase2.md, both with `program: ledger` as docs/PACKS.md advises; phase2.md has the headings Goals and Non-goals. Second run with `number: 2` in phase2.md.
- happens: The question says 'Earlier packs of this program: - pack None `phase2`: Goals; Non-goals', and HOW says that what comes before is merged. With `number: 2` in the other plan the first pack of the program gets number 3.
- should: A plan is no pack; only packs count, and a small writer must not be told that unbuilt work is already there.
- remedy: Count a file beside the plan as a pack only when it is one: `pack:`, `adrs:` or `gates:` in the header, or prompts of the chained, charter or six-part form. Never count one read as `plain` without `form: plain`.

## 9. [low] An answer with prose, a lone </think> or a line break in a string ends the run with the wrong reason
- where: agent/packs/write.py:475-485 (from_text) and 418-420 (no second try for the first draft)
- how: from_text with: 'Here is the pack in the form {title, prompts}:' before a whole answer; 'I think {maybe}...</think>' before it (no opening tag); a raw line break inside a string; a trailing comma; and '{"a":' followed by 200,000 '['.
- happens: The first four: 'the writer's answer is no JSON of the form it was asked for (cut off?)'. An empty `{}` or a small object in the prose before the answer is taken as the answer. The last: RecursionError, which is no NoDraft, so drafts that already exist would be lost as well (by reading). If it happens at the outline or at draft 1 the command ends with 'no pack was written' although two rounds are left, and the answer is not kept.
- should: The function promises 'The JSON object in an answer, whatever stands around it'. An answer that cannot be read is a round to repeat, not the end of an hour's work.
- remedy: Drop everything up to the last </think>, try every `{` with JSONDecoder(strict=False) and take the object that has the wanted keys, and catch RecursionError. Spend one of the ROUNDS on asking again, and drop '(cut off?)' when finish_reason is not `length`.

## 10. [low] Wrong types are written into the pack as Python text, and repeated prompts pass
- where: agent/packs/write.py:251, 269-301, 366-389
- how: steps: [{"step":1,"action":"Write `src/a.py`","file":"src/a.py"}]; context: ["The app...","It has..."]; objective: {"text":"It does."}; context: true; an outline and a draft of twelve identical prompts.
- happens: All pass with 'the check finds nothing'. The pack says "1. {'step': 1, 'action': 'Write `src/a.py`', 'file': 'src/a.py'}", "['The app books nothing.', ...]", 'True'. The twelve equal prompts with the same single test pass too, although from the second one on there is nothing left to do.
- should: What is not in the form that was asked for goes back to the writer, as wrong tests and gates do. One prompt is one pull request, so the same prompt twice is a finding.
- remedy: In misread() report every field whose value is not of the schema's type, and prompts whose title, steps and tests equal those of an earlier one.

## 11. [low] A hosted engine reads the active repository with its links, although REPO= takes them out on purpose
- where: agent/packs/registry.py:231-233 (clone to `to`), against scripts/pack.sh:74-77 and 154-155
- how: Repository with committed links `notes -> /etc/hostname` and `up -> ../../../..`; HOSTED_ENGINES=claude; engine stubbed so that it lists its directory; once with REPO=, once with the active repository (clone from a local address).
- happens: With REPO= the links arrive as plain text files. Without REPO= the engine's directory holds both live links, and one leads out of the copy. Whether the engine follows them is not shown: Claude's own settings should block reads outside; I did not start a real one.
- should: pack.sh gives the reason itself: 'without its links: one could lead out of the copy'. The same holds for the default case, where agents wrote the branch.
- remedy: Clone with `-c core.symlinks=false` when `to` is given, and extend the test with the link to that case.

## 12. [low] A full disk leaves half a pack under the pack's name, and the next run counts it
- where: scripts/pack.sh:257-260
- how: OUT= on a tmpfs of 4 KB, a draft of 24 KB; then the disk gets room and the command is run again.
- happens: The message is right about the whole draft ('The draft is .../pack.md'), but ledger-1.md stays with 4096 bytes, and the only reason given is 'cannot be written, or came meanwhile'. The next run takes the half file for pack 1 and writes ledger-2.md.
- should: A file that could not be written whole is not left there as a pack.
- remedy: Write to a hidden name in the same directory and `ln` it to the target (fails when the target exists), then remove the hidden one. Or remove the target when this run created it and cat failed.

## survivors
- write.py:636 `repository.without(...)` deleted: copies of packs define rules, and finding 1 would disappear; no test looks at it
- write.py:645 `*kept(repository)` left out in main: packs in the repository are not counted (only kept() itself is tested)
- write.py:645 order [*near, *given, ...]: the file beside wins over what was given to make pack
- write.py misread: tests not compared (`tests/test_a.py::test_1 — it books` and `pytest tests/...` then pass)
- write.py misread: gates not compared (`gates: ["all"]` then passes)
- write.py misread: titles not compared (`a #` is read as `a`)
- write.py setting: invariants that an earlier pack adds are not told to the writer
- write.py _nearest: `reverse=True` dropped, so the rules and files least like the plan are shown; and the line `… and N more` dropped
- write.py _gates: a broken .swarm/checks.toml ends the run; a profile without stages gives an empty gate list
- write.py write(): the check's notes are no longer said
- pack.sh: `if [ $code = 0 ]` removed, so a refused draft also gets 'read it, then: make pack FILE='
- pack.sh: the plan itself is passed as a pack beside itself (`-ef` test removed)
- pack.sh: `[ -w "$BESIDE/" ]` removed (an hour's draft fails only at its file); unreadable files beside are passed on
- pack.sh: HEADROOM_ENABLED, GATEWAY_URL or FORGEJO_BASE_BRANCH not passed to the writer (three mutations, each survives)
- pack.sh: `need_started` removed from write; and `umask 077` removed around the copy for the hosted engine

## held
- Earlier fuzz against the unit, five seeds, about 31,000 random drafts: no prompt, test, gate or constraint lost, no crash. The only differences are cosmetic (`<!--` in a title, lists inside checklist items). Four of the five seeds ran before the snapshot changed; rendering and checking code is the same in both versions.
- OUT=: existing file, the plan itself, a file below a file, directory with spaces, with one and two trailing slashes, `dir/../x.md`: right each time, nothing written over
- REPO=: path with spaces, trailing slash, bare, shallow, without a commit, a file, not there: right result or a clear message
- Two runs at the same moment: nothing overwritten (ledger-1.md and ledger-1-draft-2.md)
- A plan of 200 KB and one with front matter, CRLF or a comment in the YAML: refused or read with a clear message; the 200 KB plan is refused before anything is asked
- A refused draft edited by hand: with the comment left in or taken away it reads as a clean pack
- Wrong tests, constraints with prose beside the ID, gates outside the list, empty lists, a missing or surplus prompt, a line over 10,000 characters: all go back to the writer with their line
- Nothing hosted without being turned on: with HOSTED_ENGINES empty no engine starts, ENGINE=local stays in the image, a typed engine that is off is refused before the plan is sent, and a typo is refused
- The host branch with a stubbed engine: the copy holds the last commit only, and it is gone afterwards
- Nothing in the unit starts a pack

## not_checked
- No real model, gateway, container runtime or Forgejo: the runtime was a stand-in that hands on only what -e names, the model a local HTTP server, the active repository a clone from a local address
- How a real Ollama cuts a question (finding 5) is my knowledge, not a run
- One unintended step of mine: re-running an experiment with HOSTED_ENGINES=claude after the snapshot had changed started the real `claude` program twice for its sandbox probe. The probe talks to a stand-in on this machine, without login or key, and stopped at 'bubblewrap not installed', so no model was asked and no plan was sent. `uv` made /tmp/engine-lane-env at 01:08:24, outside my directory. I left it there because it is the product's shared path and another job may use it; it can be deleted.
- In the snapshot as it is, HOSTED_ENGINES set only in deploy/.env makes every make pack-write fail with 'not turned on here', because engine_env.sh exports only names that .env.example lists and the HOSTED_ lines are missing there. With the .env.example of lanes/b5 it works, so it closes when that row is merged. Not counted as a finding.
- The snapshot's test file fails on its own: test_a_hosted_engine_reads_the_active_repository, NameError 'check', because two imports are missing. /home/user/team-swarm already has them. I added them only in my mutation copy, so that mutants were not counted as killed for that reason.
- macOS, bash 3.2 and BSD tools: not run
- agent/hosted/* and agent/gateway.py were read only where pack-write calls them
- One mutation (a prompt without a test passes misread) also survived; it changes nothing, because the check itself reports it, so it is not in the list
