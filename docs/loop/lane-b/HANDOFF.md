LANE-B: OPEN 7
second round

Resume here: `docs/loop/lane-b/CHARTER-2.md` is the post of the second round (rows B8 to B14), `CHARTER.md`
that of the first; `make lane-b-check` says what is left, `STATE.md` has the rows, `JOURNAL.md` ends with the
next step. Branch `feature/packs-real`, from `origin/feature/phc-fit` (`889b436`, 4.5.0); one commit per row
(`lane-b(B<n>): …`), pushed after each; work in progress on `feature/packs-real-wip`.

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

**Not verified here:**

- **Lane G's, in a codespace:** a task done by the real Claude Code or the real Codex, on a sign-in (`login`) or
  on a key (`key`); a real provider behind the gateway; the prices in `agent/hosted/prices.toml` and
  `deploy/litellm/routes.toml` against a real bill. `docs/HOSTED_ENGINES.md` ends with the whole list.
- macOS, Podman and GNU Make 3.81 themselves. The scripts were run under Bash 3.2 on Linux, in part.
- PHC's own packs: none was at hand. The reader was tried on packs written after the charter's description.
- This branch together with `feature/code-quality` or `feature/codespace`: the merge was tried for conflicts, and
  nobody has run the tests on the result.
- The local model's drafts are not steady: three rounds of the recorded one kept a decision number that no
  prompt uses (`proofs/draft-by-the-local-model.md`, 21 minutes); two trials before it passed with the first draft.

**Where this branch meets `feature/code-quality`** (tried on 2026-12-30 against `11d8748`; whoever folds it in):

- `agent/sandbox.py`: both sides took the bot's token out of git's arguments. Theirs is `git_auth(env, remote,
  secret)`, here `lane_remote` and `let_in`. Theirs can stand; `agent/hosted/flow.py` (`clones`) then calls it
  too, and `test_the_bots_token_is_on_no_command_line` says whether both lanes still hold.
- `agent/ci_checker.py`: a paragraph of the module's text and one import beside another. Keep both.
- `deploy/compose.yaml`, service of `make ingest-container`: keep their list and add `SWARM_HARD_ENGINE`.
- `scripts/add_repo.sh`: keep the line `./scripts/pack.sh runner-down # lane B` before the switch.
- `scripts/forgejo_setup.sh`: both made the reading of labels end; either will do.
