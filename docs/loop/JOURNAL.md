# Journal of the finish loop

Append-only, one line per turn: time · row · what was done · evidence · next.
- 2026-12-21T23:38Z · F0, F1 · daemon started, container and internal network proven, hosts asked once; finish-check, finish-job, finish-record and finish-up written · `F1 tests` PASS on d86b77b; whole suite 1066 passed, 19 skipped; reviewer's 14 findings fixed · next: F2, once the environment card for five hosts is answered
- 2026-12-21T23:42Z · F0 · the owner accepted the environment card; the five hosts answer (Codeberg with its own 429) · uv layer, both models' first bytes, Debian index 200 · next: F2
- 2026-12-22T02:27Z · F2 · syft 1.58.0 and percli 0.55.1 pinned and installed by finish-up · `make ci-local` PASS on e8d143f (1073 s) · next: F3
- 2026-12-22T02:55Z · F3, F4 · build inputs, MODEL_SERVER, Forgejo provisioning; the schema registry had never started (fixed); 26 findings by readers fixed · eight proofs PASS; 40 prompt and 3.2 output tokens a second · next: F5. Open: the proof that starts from an empty daemon (removing everything was refused by the session's permission check)
- 2026-12-22T03:00Z · — · the VM was restored: `make finish-up` brought everything back in two minutes, with another proxy port · next: F5
- 2026-12-22T03:25Z · F5 · eleven of twelve steps that call no model pass at the first try; the twelfth was the seed's fault · discovery pass, uncommitted code · next: the model steps
- 2026-12-22T04:35Z · F5 · first real task of the swarm: written, red, repaired, green, pull request #1, in 25 minutes; six defects that only a real runtime shows fixed (D-095) · suite 1123 passed, 17 skipped · next: the remaining steps
- 2026-12-22T05:20Z · F5 · Codex had never run on this model server (four causes, D-096); the gateway refused to start without a key (D-097); Strix's first request has 61,981 tokens: two steps are the owner's · suite 1150 passed, 19 skipped · next: F6, F7, then every step on the final code
- 2026-12-22T06:15Z · F6 · this repository as a target: 52 of its tests failed in the image, now none; a profile can name dependency groups and Debian packages (D-098) · suite 1152 passed, 19 skipped · next: F7
- 2026-12-22T06:20Z · F7 · `make mine-pack` over the 123 commits of the branch, in 40 minutes: 84 validated, 8 rejected (seven whose tests already pass at the base, one whose test fails at its own fix: a TypeScript fixture that needs `node_modules`) (D-099) · next: record every step
- 2026-12-22T08:50Z · F5 · the final run: a real task ended red (two causes, D-100), the next one was green at the first try in 14 minutes, pull request #2 armed · L1.5 and L3.2 PASS on 9ee12d7 · next: R13, the steps without a model, Q13
- 2026-12-22T12:20Z · F5 · every step but Q13 recorded on 13e7a3d: 19 PASS, the real escalation run SKIP as allowed; two smokes had asked for nothing (D-101); real tasks take 6 to 25 minutes · next: Q13, ten tasks
- 2026-12-22T17:50Z · F5 · Q13 passed in two seconds without running a task; the runners now refuse that (D-102), and the real run took 4 h 55 min: 2 of 10 green at the first try, 1 after a repair, 3 cut off at 30 minutes · next: record the other steps again on this code
