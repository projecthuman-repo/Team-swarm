# Lane D — decisions

## LD-001 — What keeps a result valid (D0)

A round of eight rows changes code in every commit, so "nothing outside the documents has
changed since" would make every proof stale the moment the next row begins. Each row's live
proofs name the files they stand on, the code they run through included (its scope in
`scripts/lane_d_check.sh`); a change there makes them stale and no block covers that. A path
of a scope that is not there would never change, so the check asks for each. The rows' own
tests count once they passed on a commit of this history, because D7 asks for the whole
suite and `make ci-local` on the last code, with nothing but documents and reports changed
since. The price is that the proofs are run again at the end: they are one script.

## LD-002 — What a block covers, and where the owner's items are (D0)

The charter blocks a failing check after three different attempts, so the lane's blocks
have one kind, `attempts`, with a file that tells them, and one key for one proof. The
proofs a rule of the swarm stands on (nothing reached from inside a job or a service, the
push to `main`, a weakened profile, "as before") have no key: they cannot be blocked. The
lane has no owner's page: an item is a line `- <key> — <the action>` of `HANDOFF.md`, whose
first line is the check's last line.
