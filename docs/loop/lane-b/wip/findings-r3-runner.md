# runner: Not ready as it stands. The release order, the locks, the refusals and the issue handling held in everything I played. Five faults are serious, and I ran all of them. (1) The STOP gate ticks items as met although nobody looked at what they say. (2) FROM= is ignored when a new prompt stands before the pack's first one, so the prompt it leaves out goes out. (3) A prompt that is moved or rewritten into a left-out place before a released one is lost, or the runner fails for ever with an IndexError. In both cases the command says only "the text around the prompts is taken as it is now". (4) MODEL= can say "runs on local" while the work goes to Claude. (5) A task can miss the label it needs to edit an existing test file. The first three come from one gap each in checklist.says_more, start._first/_begins and start._kept/_again. 12 findings follow; I left out 2 small ones: a pack file with a NUL byte ends in a traceback, and ENGINE=claude typed after MODEL= on a pack for claude goes back to the pack's own model, though the command does say so.

## 1. [high] The STOP gate ticks an item as met although what it says in backticks was never looked at
- where: agent/packs/checklist.py:74 (says_more removes every code span) and :58-66 (names_of drops a span that is no known gate, test or file)
- how: Pack with gates: [full] and these checklist items: "`src/ledger.py` has `Ledger.post`", with src/ledger.py holding only a comment; "every named test passes on `main`"; "the gates `full` and `e2e` are green", where the pack has no gate e2e. Merge the last prompt, let the runner look, then make pack-continue without ANYWAY.
- happens: All three come out as [x] in the needs-human issue. The check was asked only for the one test and `full`, and the gate passes. The same goes for "`docs/a.md` is on `main`", "`INV-010` is in `docs/invariants.md`", "`CHANGELOG.md` has `v1.2.0`", "`make ledger` is in `Makefile`" and "`docs/a.md` and `docs/b.md:12` are there".
- should: PACKS.md: an item is met when that is all it says; what it says beyond that is for a person, and "that something holds on `main`" is one of its own examples. The tests cover main only without backticks.
- remedy: Only a span that names_of took as a test, gate or file may be removed. Any other span, except the name of the base branch, makes the item one for a person. A name in a list of gates that the pack does not know should be said as "not looked at".

## 2. [high] FROM= is ignored when it names the prompt the pack began with and a new one stands before it: the prompt it leaves out goes out
- where: agent/packs/start.py:377-379 (_first returns 0) with :385-386 (_begins returns 0)
- how: make pack with prompts 1, 2, nothing out yet. Then a file with a new prompt 1 and the old ones as 2, 3, given with FROM=2. The same with a pack that waits for days behind the STOP gate of the one before: ledger-2 has prompts 2, 3, then the file gets a prompt 1 and FROM=2 is typed.
- happens: It says "prompt 1 is new" and nothing of FROM=. The runner releases prompt 1 first, seen with an issue and a task. When the identical command is typed a second time before that, it says "prompt 1 is left out", so the same command again changes something.
- should: "FROM=3 begins with prompt 3 …; the ones before it are left out, and so is what you put before it later", and the same command again changes nothing.
- remedy: FROM= may count as "the same again" only when every place before it is already skipped or out. Otherwise return `first`, so that new prompts before it are left out. Test: a new prompt before the first one, with FROM= on the old first, for a running and for a waiting pack.

## 3. [high] A prompt put into a left-out place before a released one is lost without a word, or the runner fails for ever
- where: agent/packs/start.py:264 (_kept looks only at begun rows), :268 (gone ignores a row whose new place is <= fixed), :281-284 (places <= fixed are not written)
- how: (a) Prompts 1-4 with FROM=3, prompt 3 is out; the file now has 2 and 4 with their places changed. (b) P1-P5 with FROM=P3, P3 is out; the file now has what was P5 in the place of P2, and no P5. (c) 2 was left out with ANYWAY=1, 3 is out; the file has a wholly different prompt 2.
- happens: Each time it says only "the text around the prompts is taken as it is now". (a) The waiting prompt never runs, and the gate says "Left out by a person: 1, 2, 4", which nobody did. (b) After P4 the pack stands at "tried again soon: IndexError: list index out of range". The same file, FROM=P2 and pack-continue answer "nothing changed; it is running" or "is running"; only the old file put back helps. (c) The new prompt never runs.
- should: "New prompts may come anywhere after the last one that is out"; a file that says otherwise is refused, as it is before a merged prompt ("what is new goes after it"). "The command prints what it changed."
- remedy: In _kept, compare every place up to `fixed` with its row, skipped rows too: refuse a new prompt, or a waiting one that was moved there, with the words used for merged ones, and at least say when a left-out prompt's text changes. Treat a row whose new place is <= fixed as gone.

## 4. [high] MODEL= says the work "runs on local" while it goes to Claude
- where: agent/packs/start.py:304-306 (`engine or LOCAL`)
- how: A pack with `engine: claude` and `model: claude-opus-5`; make pack, then make pack MODEL=claude-opus-5. Or all prompts are out and MODEL=claude-haiku-4-5 is typed.
- happens: It prints "what starts from now on runs on local, claude-opus-5". The next task has engine claude, model claude-opus-5 and the label engine:claude.
- should: The command says where the work goes. Here it says that code stays on the machine, and it leaves it.
- remedy: With no ENGINE= typed now or before, print only the model ("MODEL=… for what starts from now on") or the engine the prompts really have. Never put LOCAL in for "nothing typed".

## 5. [high] The label swarm-tests-change is missing when the new test's name is part of another word in the file
- where: agent/packs/release.py:122 (`inside not in there`)
- how: tests/test_s1.py holds `def test_one_and_more()`, and the prompt names `tests/test_s1.py::test_one`. Or the file has TestA::test_save and the prompt names `TestB::test_save`.
- happens: The task's labels are role:backend and pack only. With a file that holds another name (test_other), the label is there.
- should: PACKS.md: "A prompt that names a new test in a test file that exists gets the label swarm-tests-change: without it the swarm undoes every edit of an existing test file." Without it the prompt cannot go green, and starting it again makes no difference.
- remedy: Look for a definition of the whole name (word boundary, and its class where one is named). In doubt, give the label.

## 6. [medium] A new prompt that gets the number of a left-out one is left out silently, and the left-out one runs as new
- where: agent/packs/start.py:230-241 (third way: by number) and :466-467 (_change says nothing when both are skipped)
- how: 2 is red, then make pack-continue ANYWAY=1. Before the next prompt is out, the file gets a new prompt X as number 2, and the left-out one becomes 3 with a slightly changed text. Simpler: only the text of 2 is rewritten, and a new 2a comes after it.
- happens: In the first case it says "prompt 3 is new; prompt 4 was prompt 3" and nothing of X. X is skipped, and the prompt the person went past is released. In the second it says only "prompt 2a is new": the second half runs without the first, and nobody is told. With only the text of 2 changed it says "the text around the prompts is taken as it is now".
- should: The command prints what it changed. What a person left out stays out, and a new prompt runs or is said to be left out.
- remedy: Say it whenever a left-out place takes another text ("prompt 2 has a new text and stays left out: FROM=2 brings it back"). Compare titles before numbers, so that a prompt with its old title is found before a stranger with its number.

## 7. [medium] depends_on: does not hold when the other pack is named as its own header names it, or when the line is added later
- where: agent/packs/start.py:143-153 (_needs compares lower case with the slug, and is called only for new packs)
- how: A pack with `pack: Ledger 1` runs (it is stored as ledger-1). Then a pack b with `depends_on: [Ledger 1]` is given. Separately: pack c is given and then given again with `depends_on: [a]`, while a runs.
- happens: "b depends on Ledger 1, which was not run here", "b: starts", and its prompt 1 goes out beside the pack it needs. For c it says "the text around the prompts is taken as it is now". A name that nobody ever gave starts the pack too, with that note (a test wants this).
- should: PACKS.md: one that names another in `depends_on:` is refused until that one is done.
- remedy: Put the names through forms.slug before the lookup, and ask _needs in _again as well while nothing of the pack is out. Write into PACKS.md that a pack this swarm never ran is only a note, or refuse it.

## 8. [medium] A task replayed by stream sequence can come alive although its prompt was left out at the same moment
- where: scripts/dlq_triage.py:240-249 (replay by SEQ= asks gone_on without holding the task's row); agent/packs/release.py:145-148 says that the caller holds it
- how: Prompt 1 is red. While the transaction of make pack-continue ANYWAY=1 is open, make dlq-replay SEQ=<n> asks gone_on and still sees "red". Its UPDATE then waits for the other to commit. Played with two connections and a stand-in for NATS.
- happens: Both succeed: prompt 1 is skipped and its task is pending again beside the task of prompt 2. Its pull request can be merged although a person left it out. When the replay is refused, ReplayRefused is caught by nobody on this path and ends in a traceback.
- should: As with TASK=<id>: refused, in one line, when the prompt has gone on.
- remedy: In replay(), take the row FOR UPDATE before gone_on, as replay_task_by_id does, and catch ReplayRefused around it. The window is short, but the lock costs one line.

## 9. [medium] A left-out prompt keeps the whole pack from starting because of its engine
- where: agent/packs/start.py:173 (_new) and :293 (_again): _row is asked for skipped prompts too
- how: Prompt 1 has `Engine: codex`, the header `engine: claude`. make pack FROM=2 MODEL=claude-opus-5.
- happens: "prompt 1: engine codex does not run `claude-opus-5`", and nothing starts, although FROM=2 leaves exactly that prompt out.
- should: Only what runs has to fit; the notes for skipped prompts are already held back for the same reason.
- remedy: For a skipped prompt do not raise: keep the file's own engine and model in its row, and check them when it is back.

## 10. [low] The status of a waiting pack names a pack that is long done, and nobody starts one whose predecessor left the program
- where: agent/packs/start.py:215-219 (reason is written once) and :601-608 (_next)
- how: (a) A program of three packs; p-1 runs and passes its gate, p-2 starts. (b) p-1 is running and is given again without `program:` or with another one; it runs to its end and its gate is passed.
- happens: (a) make status says "p-3: waits for the pack p-1", which is done and no longer in the list; it really waits for p-2. (b) "no pack waits behind p-1", and p-2 stands at "waits for the pack p-1" for ever, without a word of what to type. make pack-continue PACK=p-2 starts it.
- should: The status says what a pack waits for now. A pack with nothing left before it starts, or the command says how.
- remedy: Work out the reason of a waiting pack in the status from of_program instead of storing it. When a pack leaves its program, call _go for the first one that waits there.

## 11. [low] A prompt that was merged after ANYWAY=1 is reported as left out
- where: agent/packs/runner.py:157-161 (what let_go returns is not looked at)
- how: 2 is red with an open pull request, then make pack-continue ANYWAY=1. A person merges the pull request before the runner looks (15 s, longer when it is stopped).
- happens: 2 stays "skipped", and the STOP gate's issue says "are merged into `integration`: 1, 3. Left out by a person: 2", although the pull request of 2 is in integration.
- should: release() looks at the same answer ("somebody was faster"). What is merged counts as merged, or is at least said.
- remedy: When let_go returns True for a skipped line, set the row to merged with the pull request's number and SHA, unless `sent` differs from the digest: then say it in the reason.

## 12. [low] Two answers of make pack that are not so: "goes on" for a pack that stays held, and "another text" when only the number is new
- where: agent/packs/start.py:331-334 and :396-418
- how: (a) A pack held after TO=1; the file gets a new text for prompt 4, or ENGINE=claude is typed. (b) 1 is merged; the file numbers all prompts anew (11, 12, 13), with every text as it was.
- happens: (a) "goes on", and at the runner's next look it is held as before. (b) Refused with "the file has another text for prompt 1, which is merged … put its text back", although the text is the same.
- should: (a) TO= stays until another TO= or pack-continue, so nothing goes on. (b) The refusal names what is different: the number.
- remedy: (a) Say "goes on", and set the pack to running, only when the next waiting prompt is within `until`. (b) When the digest is the same and only the number differs, say so ("it is numbered 11 in the file: keep the number it went out with").

## survivors
- start.py:314 `if gone or any(…)` -> `if any(…)`: a last prompt taken out of the file keeps its row, and the runner then reads past the file's end. No test takes only the last waiting prompt away.
- start.py:432 `if kept is not None and kept not in place` -> `if kept and …`: a pack held "before the first prompt" (until=0) fails with a KeyError when a file is given again.
- start.py:379 `not (red and place.get(…) == first)` -> `not red`: the same FROM=1 again on a pack whose prompt 2 is red is refused instead of changing nothing.
- start.py:259 the check of `seen` (tries of the red prompt) weakened to `seen is None`, and removed whole: both survive, so a FROM= decided on an older try is written.
- start.py:385 `any(p["tries"] for p in old) or` removed: a prompt put in front after something was started is left out instead of run.
- start.py:242-244 the last way of found_again (a started prompt with another in its place) removed whole, and without `p["tries"] and`: both survive.
- start.py:519 `or new` removed: a pack that makes an earlier one of its program wrong is taken.
- start.py:445 `if len(pack.prompts) > fixed` -> `if True`: an old TO= typed again when all prompts are out is refused instead of being nothing.
- start.py:622 the checklist of pack-continue written without looking whether the pack is still the same.
- release.py:122 `inside not in there` -> `True`: every prompt that names a test in a file that exists gets swarm-tests-change, also when the test is there already.
- forge.py:144 the `/` after the pack's name removed from the pattern of sweep: the pack `led` closes the issues of `led-1`.
- forge.py:98 `if len(found) < PAGE` -> `if True`: only the first 50 open pack issues are seen, so marks are missed and issues are made twice.
- forge.py:190 `and pull["base"]["ref"] == self.base` removed from withdraw: a merge into another branch counts as "somebody was faster", so a prompt that was merged into main never starts again.
- runner.py:269 `[issue, line["issue"]]` -> `[issue]`: the red prompt's own issue is closed at the stop, while the needs-human issue points to it.
- dlq_triage.py:240 gone_on taken out of the replay by SEQ=: no test plays this path.

## held
- The unit's own tests: 138 of 138 pass in one run of my copy, with the test schema reused to save time. A 51-test part also passes with the original fixture.
- My own random walks, over 1,000 of them, with what walk3.py does not play: chained, charter (with gaps) and plain packs; prompts numbered anew, removed, swapped, replaced; one to five edits at once; FROM= and TO= at random. No merged prompt went out twice, no left-out prompt was released except as described in the findings, every task had the file's text and its row's engine, no pack was stuck, and a refused command changed nothing.
- TO= stayed with its prompt through every move in 400 of those walks. Nothing went out behind it, apart from the lost-prompt finding, which moves the hold as well.
- 150 walks over three packs whose program, number and length change, given one by one or two at once: never two active packs in one program, and never a start while an earlier one was not passed.
- A red prompt split into two, moved behind the next one, replaced under FROM=, or combined with TO=: what was said and done agreed.
- ENGINE= and MODEL= on waiting and red prompts: each change was said before a task went out, and the task had that engine and model. ENGINE=local on a hosted pack stays, by reading.
- A replay by TASK=<id> against FROM=, pack-continue and ANYWAY=1 at the same moment: the existing tests cover it, and the lock order is right by reading.
- Of 69 mutants 30 were killed, among them those on the order within a program, on the replay's refusal, on what was merged with another text, and on closing the triage issue.

## not_checked
- Real containers, NATS and Forgejo: everything ran against Postgres and the stand-ins. scripts/pack.sh and deploy/compose.packs.yaml I read; only the unit's own tests ran them.
- agent.acceptance.ask is a stub in this copy ("the local check does not judge names yet"), so tests and gates of a checklist were judged by stand-ins only.
- That the sandbox really undoes edits without swarm-tests-change I took from PACKS.md, docs/REFERENCE.md and a look at agent/sandbox.py; I did not run it.
- Kills and other people at work in the middle of a command: walk3.py plays that. My walks run each command whole, and I did not run walk3.py again.
- The six-part form, packs with rows of several letters, and prompts with a repository of their own.
- Two prompts with exactly the same title and text: one directed case was right; found_again keeps only the first of them per text, which I did not take further.
- make pack-write, and the reading of packs beyond what running them needs.
