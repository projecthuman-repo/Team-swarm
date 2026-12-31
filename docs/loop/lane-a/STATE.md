# Lane A — state

The charter is [CHARTER.md](CHARTER.md). This table is for reading: `make lane-a-check` decides
each row from artifacts and never reads it. The round began on 2026-12-30 on
`feature/phc-fit`, from `11d8748`, the commit that closed 4.4.0.

| id | row | status | note |
|---|---|---|---|
| A0 | Start the round | code and tests committed | recorded with the others on the last code |
| A1 | Models that fit the computer | code and tests committed | the live proof (a second model reviews, one task merged) is open |
| A2 | A model server on another machine | code and tests committed | live with a second container as the machine: two tasks merged, one across a cut of seven minutes |
| A3 | Machines in the cloud for bigger models | OPEN | |
| A4 | While the lanes work | done | B, C and D said READY, G handed over part one |
| A5 | Integrate | under way | merged: G (070c5fd), C (c806228), D (38cc4b6), B (1e7675b); the joined documents and the version are open |
| A6 | Record on the final code | OPEN | |
| A7 | Close | OPEN | |

## Added by the owner on 2026-12-30, word for word

> For 4.5.0, two rows of your own after lane D's Forgejo is merged, each proven live on the
> version 4.5.0 ships:
>
> a. The server bounds the bot. With the bot's token, through git and through the API: a push
> to a branch outside feature/* is refused, a tag is refused, deleting a branch that is not its
> own feature/* is refused; a forced push to its own feature/* branch still works. The rules are
> applied to every registered repository.
>
> b. An agent container cannot read what it does not need. From inside an agent container, the
> hosted API key and the GitHub token cannot be read from the secret store; the bot's lease
> still can. No engine holds the store's root token.

| row | title | status | note |
|---|---|---|---|
| A5a | The server bounds the bot | OPEN | after `origin/feature/stack` is merged (Forgejo 15); what 4.4.0 allows was tried on Forgejo 11 (D-113) |
| A5b | An agent container cannot read what it does not need | OPEN | after `origin/feature/stack` is merged; the hosted keys are lane B's (`hosted-<provider>`), the GitHub token lane C's (`github`) |
| A5c | The engine writes only in its clone | OPEN | lane A's own, from D-114: aider names the guidance by a path outside the clone, a model that copies it loses its edit; on a host an empty file is left there |
| A5d | `make start` takes no address from the user's shell | OPEN | A-1 of lane G, the gravest: `DATABASE_URL` of the user's own project gets the swarm's tables; `NATS_URL`, `OPENBAO_ADDR`, `APICURIO_URL`, `FORGEJO_URL` likewise; with a test |

All four come before A6: they are recorded on the final code.

## The order of A5, and lane G (the owner, 2026-12-30)

> For 4.5.0: merge origin/feature/codespace first at A5 (lane G is adding F-10, one context
> size per task). A-1 is a row of its own with a test. The rest of A-2 to A-20 is yours at
> integration.

Lane G stands in for lane M. Its findings are in `docs/loop/lane-g/JOURNAL.md` on that branch:
A-2 to A-20, but A-3, which is A5b, and A-19, which 4.4.0's documents settle.

## The end of the round (the owner, 2026-12-31), word for word

> 1. One more piece of code belongs into 4.5.0: lane B's second round, branch origin/feature/packs-real,
> from origin/feature/phc-fit. Lane B's pack reader was run over 21 real PHC packs and read none of them
> right and accepted. Go on with everything else. Merge that branch when the first line of
> docs/loop/lane-b/HANDOFF.md there is "LANE-B: READY" and the second is "second round". The final
> recording starts only after that merge.
> 2. When all code of 4.5.0 is in, freeze it: push it to feature/phc-fit with docs/loop/phc-fit/FROZEN,
> which holds the commit, and say so in your message. From then on only docs/ and eval/reports/ change.
> 3. On that commit you do not record everything yourself. The sessions of lanes B, C and D record their own
> rows, and the helper records Q13, each on its own machine and each pushed as docs/loop/ and eval/reports/
> alone on the branches lane/b-4.5, lane/c-4.5, lane/d-4.5 and lane/q13-4.5. You record the rest: your own
> rows, ci-local, P1 to P5, the suites, the other steps of verify-integration, the walkthrough. Merge their
> evidence as it arrives. A row that comes back dirty or red is yours to look into.
> 4. Then docs/loop/phc-fit/READY as your charter says.

And of the same day: work in progress goes to `feature/phc-fit-wip` at least once an hour; `feature/phc-fit`
keeps one commit a row; no turn ends while a row is open and can be worked on.
