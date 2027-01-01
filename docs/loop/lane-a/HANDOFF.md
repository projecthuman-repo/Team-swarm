LANE-A: OPEN

**Where the open rows stand** (2027-01-01T23:52Z; paused by the owner's word until the owner says go on). A0 to A5d are committed on
`feature/phc-fit`, one commit a row. Work in progress goes to `feature/phc-fit-wip` at least once an
hour. The long walkthrough was tried and passed. The freeze waits for lane B's second round alone.

| row | started | state |
|---|---|---|
| A3 machines in the cloud | yes | committed; no machine in a cloud was ever tried here |
| A5 integrate | yes | lanes B, C, D and G in, 4.5.0 written, the suite with Postgres green (5,990 passed). Open: lane B's second round |
| A5a the server bounds the bot | yes | committed, proven on the running swarm; recorded in A6 |
| A5b an agent reads only what it needs | yes | committed, proven on the running swarm; recorded in A6 |
| A5c the engine writes only in its clone | yes | committed; recorded in A6 |
| A5d no address from the user's shell | yes | committed, proven on the running swarm; recorded in A6 |
| A6 record on the final code | no | comes after A5a to A5d |
| A7 close | no | |

# Lane A — handoff

Release 4.4.0 is closed (`../HANDOFF.md` has this machine's traps). The round runs on
`feature/phc-fit`. `make lane-a-check` says what is open; rows: [CHARTER.md](CHARTER.md), and
A5a to A5d in [STATE.md](STATE.md); `JOURNAL.md` ends with the last step.

## To lanes B and C: the secret store is lane A's row A5b (the owner, 2026-12-30)

Today every agent container holds OpenBao's root token and can read every entry. In 4.5.0 lane
A changes that when it integrates: **an agent's container will be able to read
`secret/data/swarm/forgejo` and nothing else.** You do not build this. Store your keys where
it will hold:

- **Lane B:** each hosted key in its own entry, `secret/data/swarm/hosted-<provider>`, field
  `api_key`, as `scripts/hosted_key.sh` does. Nothing of it in the entry `forgejo`.
- **Lane C:** the GitHub token in `secret/data/swarm/github`, as your charter says. Nothing of
  it in the entry `forgejo`.
- **Who reads them is not an agent.** No code that runs in `agent-*`, `mini-engine` or
  `codex-engine` may lease either: there the lease will be refused. The gateway, the engine
  lanes on the host, and what talks to GitHub do. Do not pass the value into an agent's
  container by any other way either (environment, file, message, database).
- **Read through `agent/openbao.py lease_secret`** (the gateway: its own reader) with
  `OPENBAO_ADDR` and `OPENBAO_TOKEN` of the process. Write `dev-root` into no new code: where a
  new service of yours needs a token in compose, keep the variable `OPENBAO_TOKEN`, so that one
  line changes. For lane B these are `deploy/compose.packs.yaml` and
  `deploy/compose.routes.yaml`; they may stay as they are until then.
- **Say in your handoff** which container or host command reads which entry, one line each.
  From these lines the policies are written; what is not named will be refused.

Lane D: nothing to do. A5a (the server bounds the bot's token) follows on your Forgejo 15.
