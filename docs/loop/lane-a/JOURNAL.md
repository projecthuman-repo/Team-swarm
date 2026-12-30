# Lane A — journal

One line a unit, newest last.

- 2026-12-30T10:40Z · A0 · 4.4.0 closed at 11d8748 (`PRODUCT-CHECK: READY`, `FINISH-CHECK: OWNER 3`, ../close-4.4.0.txt); `feature/phc-fit` begun there · lanes C and D say READY, G has handed over part one, B has eight rows open
- 2026-12-30T11:05Z · A0 · `make lane-a-check`, `make release-check`, their 66 tests; a reader found three faults and five gaps, fixed (LA-1) · next: A1, the catalogue
- 2026-12-30T11:12Z · A5 · lanes G and C merged; the suite in four parts: 2,355 passed, 4 failed (the self-test did not know the new SSH port), fixed · found: the bot can merge into `main` in 4.4.0 (LA-3) · next: lane D
- 2026-12-30T11:32Z · A5 · lane D merged (Forgejo 15, toolchains, services, canon, Kubernetes); the services beside the checks work with several repositories (LA-4); the suite with Postgres: 3,341 passed, 22 skipped · next: live on Forgejo 15, then A1
- 2026-12-30T13:20Z · A5 · lane B merged; packs and engine lanes work with several repositories, services and the local check of each (LA-5); a reader found eleven faults, all fixed with tests · the suite with Postgres: 5,739 passed, 4 failed (two documents, a secret in a reason, a test that reads the SQL), fixed and run again with their files: 276 passed · next: A1
- 2026-12-30T14:50Z · A1 · the catalogue, `make models`, `model-add`, `model-use`, `model-qualify`, the choice in `make doctor` and `make start` (LA-6); a reader found four must-fix faults and twelve smaller ones, all fixed with tests · the suite with Postgres: 5,794 passed, 2 failed (the guide's target in mk/, a pinned order of names), fixed and run again with their files · open: the live proof · next: A2
