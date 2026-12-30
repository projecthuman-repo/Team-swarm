LANE-B: OPEN 8

Resume here: `docs/loop/lane-b/CHARTER.md` is the post, `make lane-b-check` says what is left,
`JOURNAL.md` ends with the next step. Branch `feature/packs`; one commit per unit
(`lane-b(B<n>): …`), pushed after each.

How a unit is closed: tests, a reader with fresh context that tries to refute the change, commit,
push. A result is recorded on committed code:

    scripts/finish_record.sh docs/loop/lane-b/evidence.tsv "B0 tests" -- <command>

Traps of this machine are in `docs/loop/HANDOFF.md`.

**The owner's word of 2026-12-30, in force:**

- Commit and push each row the moment its own tests pass. Until then push work in progress to
  `feature/packs-wip`, at least once an hour. `feature/packs` keeps one commit for each row.
- Before B7: syft, as the repository installs it (`scripts/finish_tools.sh`), and the licence gate whole. A
  gate that could not run is not a pass.
- The pack reader has one line that is exempt from the security scan, with the rule and the reason beside it
  (`_documents` in `agent/packs/registry.py`). No second one.
- **Lane M is lane G.** The owner's Mac cannot run the product: the real runs of Claude Code and Codex are done
  by lane G in a GitHub codespace, branch `feature/codespace`. The charter's text is kept as it came.
- No Console API key is tried in a cloud session: they refuse those calls.
- The bot's token on git's command line in 4.4 (worker, escalation lane) is lane A's, on
  `feature/code-quality`. The engine lanes' own way stays.
