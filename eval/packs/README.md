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

A candidate is a commit that changes a test module: a file under the
profile's `tests.paths` (else the default globs) named like a test —
`test_*.py`, `*_test.py`, `*.test.<ext>`, `*.spec.<ext>`, `*_test.go`,
`test-*.<ext>` for Python, JavaScript/TypeScript, Go and Ruby. Every changed
file under `tests.paths` is held out (a conftest, a helper or a data file
is copied in with the tests); only test modules are run. It is valid when it
also changes a non-test file, none of its held-out test modules fails at the
fixing commit, and at least one fails at the base with the held-out files
copied in (fail-to-pass); test modules that pass at both are pass-to-pass.
The engine never sees `held_out/` or the reference change:
`scripts/shadow_eval.py --pack <name>` (Q10) grades a run with them
afterwards. Run the miner where the target's dependencies are installed: a
target image (each scratch worktree gets the caches of its lockfiles; a
lockfile without one rejects the candidate), or the target's own virtualenv
(the worktree's `src/` and root come first on `PYTHONPATH`, ahead of an
editable install of the target; a checkout's `node_modules` is linked in).

`eval/golden/` is the smoke pack.
