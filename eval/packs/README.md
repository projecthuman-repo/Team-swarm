# eval/packs — mined task packs with held-out tests (code-quality round Q9)

`make mine-pack TARGET=<checkout> PACK=<name> MAX=100` walks the
first-parent history of the repository's integration branch (else main; a
local branch, else `origin/`'s) and writes one directory per validated
instance (a rerun first removes the pack's earlier instances):

    eval/packs/<name>/<id>/task.json     repository, base and fixing commit, title, body,
                                         labels, role, fail_to_pass, pass_to_pass, tests_run,
                                         reference {files, hunks, lines} of the non-test change
    eval/packs/<name>/<id>/held_out/     the files under tests.paths at the fixing commit
    eval/packs/<name>/rejected.jsonl     candidates that did not validate, with the reason

A candidate is a commit that changes a file under the profile's
`tests.paths` (else the default globs). Every such file is held out and run
at the base (the held-out files copied in) and at the fix. A file not named
like a test module (`test_*.py`, `*_test.py`, `*.test.<ext>`,
`*.spec.<ext>`, `*_test.go`, `test-*.<ext>`) that fails at the fix is not a
test — a conftest, a helper or a data file: it is copied in with the tests,
never run by the grader; a real test under another name (`__tests__/sub.js`,
`test/sub.js`, a profile's `check_*.py`) passes at the fix and counts. It is
valid when it also changes a non-test file, none of its held-out tests fails
at the fixing commit, and at least one fails at the base (fail-to-pass);
tests that pass at both are pass-to-pass.
The engine never sees `held_out/` or the reference change:
`scripts/shadow_eval.py --pack <name>` (Q10) grades a run with them
afterwards. Run the miner where the target's dependencies are installed: a
target image (each scratch worktree gets the caches of its lockfiles; a
lockfile without one rejects the candidate), or the target's own virtualenv
(an import path into the checkout — an editable install of the target — is
replaced by the worktree's copy; nothing else is added, so a test that only
imports with an extra path fails at the fix, as it would in the grader; a
checkout's `node_modules` is linked in). `MINE_PACK_Q16=0` mines as Q9 did.

`eval/golden/` is the smoke pack.
