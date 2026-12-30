# Lane B — decisions

Newest last. `LB-<n>`; lane A folds them into `docs/loop/DECISIONS.md`.

## LB-1 — the lane's check is the product check's shape, with its own tables

`scripts/lane_b_check.sh` sources `scripts/finish_lib.sh` as the two checks before it do: a row is
closed by files, recorded results and git, never by `STATE.md`. Its tables live in
`docs/loop/lane-b/` (`evidence.tsv`, `blocked.tsv`, `OWNER_STOP.md`), so no other lane's check reads
or changes them. Code is what the product round calls code (D-104 b), so a change under `eval/packs`
makes a result stale too. Only the four live proofs may wait for the owner, each under a key of its
own: one that never ran on a block that kept it from running, one that failed on a file with three
written attempts. A test, a gate or a document that is missing is always work here. The first line of
`HANDOFF.md` is part of row B7: `scripts/lane_b_check.sh --handoff` writes the line that is due once
what is here is committed and pushed, so one commit is enough.

## LB-2 — `make help` reads the included files too

Every lane's targets live in `mk/*.mk`, and `scripts/help.sh` read the `Makefile` alone, so none of
them would have been listed. It now reads both. The tests that look for documented targets still read
only the `Makefile` (they may not be edited), so `README.md` and `docs/RUNBOOK.md` cannot name a
lane's target until lane A decides how; `docs/PACKS.md` and `docs/HOSTED_ENGINES.md` are not read by
those tests, and a test of this lane checks their targets instead.

## LB-3 — `ENGINE` and `PACK` keep their meaning for the older targets

The `Makefile` already sets `ENGINE ?= mini` and `PACK ?= …` for the evaluation. The lane's targets
therefore will take these two only when they were typed (`$(origin …)`), so `make pack FILE=x` without
`ENGINE=` never means `mini`.

## LB-4 — a pack is read by its form, and what is not understood is a problem

`agent/packs/` reads packs in the agent image; the host passes them in as an archive on standard
input (D-105: Python runs in the product's images). Four forms, recognised in the order chained,
charter, six-part, plain; `form:` in a header decides. The names of the header's keys are this
repository's, with the usual spellings as aliases: no pack of PHC's was in reach of this round, so
that PHC's own packs read without a change is **not verified**. An unknown key is a note, one that
looks like a known key is a problem.

A chained prompt has to name a test and a gate or say `none`: the charter wants exact names, and a
forgotten list would otherwise read like a decision.

## LB-5 — an ID resolves to its definition, not to a mention

Where a definition stands decides, not its form: a registry the repository names, an ID's own file in
one, files named after the kind of ID, other documents (the order is in `conventions/packs.md`). Two in
equally good places that say different things are a problem that names both. An earlier version ranked by
form as well, a heading above a list item: it took `## SEC-3 — how it is tested` for the rule and said
nothing. A wrong rule that travels with a task costs a pull request; a problem costs one line in
`.swarm/packs.toml`. Without a repository (no `REPO=`, the swarm not running) every constraint is a problem: a prompt
whose rules nobody can read is not checked. `REPO=` is read at its last commit, `.gitattributes`
`export-ignore` notwithstanding: repositories keep their documents out of archives, and the rules are
in the documents.

`INV-027`, which the charter names, is defined nowhere in this repository's registries, only
mentioned: a pack that binds a prompt to it here is refused until somebody writes it down.

## LB-6 — the reader gives up early rather than guess

Two readings by fresh readers found fifty ways to lose a test, a gate, a rule or a prompt without a
word. What came of them, beyond the single repairs: a line of more than 10,000 characters is a problem
(patterns stay linear); an unknown label does not end a list of tests, since a name too many makes a
prompt red and one too few checks nothing; a gate is a name, never what is left of a sentence.
