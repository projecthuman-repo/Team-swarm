# eval/packs — mined task packs with held-out tests (code-quality round Q9)

`make mine-pack TARGET=<checkout> PACK=<name> MAX=100` walks the
first-parent history of the repository's integration branch (else main) and
writes one directory per validated instance:

    eval/packs/<name>/<id>/task.json     repository, base and fixing commit, title, body,
                                         labels, role, fail_to_pass, pass_to_pass, tests_run,
                                         reference {files, hunks, lines} of the non-test change
    eval/packs/<name>/<id>/held_out/     the test files at the fixing commit
    eval/packs/<name>/rejected.jsonl     candidates that did not validate, with the reason

A candidate is a commit that changes a test file (the profile's `tests.paths`,
else the default globs). It is valid when it also changes a non-test file,
none of its held-out test files fails at the fixing commit, and at least one
fails at the base with the held-out files copied in (fail-to-pass); held-out
files that pass at both are pass-to-pass. The engine never sees `held_out/`
or the reference change: `scripts/shadow_eval.py --pack <name>` (Q10) grades
a run with them afterwards. Run the miner where the target's dependencies
are installed (its own virtualenv, or a target image).

`eval/golden/` is the smoke pack.
