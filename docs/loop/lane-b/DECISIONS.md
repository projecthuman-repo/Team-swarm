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

- **The closing look** (`agent/packs/leftover.py`), at the end of the check, compares what stands in a pack
  with what was read of it. What was lost and changes what a prompt does is a problem with its line; what
  somebody may only have meant is a note.
- **A setting that does not stand where it is read is a problem** when it says otherwise than what holds. For
  the engine always: it decides whether text leaves the machine.
- **The registry's own words bind.** Only a bare title gives way to a document that says more, and a note
  names the places. A registry that cannot be parsed, a line of it that is not understood, and an entry of
  `.swarm/packs.toml` without effect stop the check.
- **A removed or excluded test** is a problem in a list of tests and a note in prose. In a plain pack a heading
  of the second level that is no task is a problem.
- **After it, the second look** (`agent/packs/again.py`) says what may still be lost: gates joined by a slash or a
  plus, an engine in other words, gates in plain words, a registry that gave way. It may only add. Each repair
  inside the reading modules had cost something they read before, twice without a word, so the last one was
  taken back and this pass was held against the reader of `4964fdd` instead, input by input: some 400,000
  of them, many alike, and no test, gate, engine, rule, problem or note was lost. What it still does not see
  stands in `conventions/packs.md`.
- **Known and left:** a line with thousands of blanks in a row takes seconds, for the reader's own patterns.

## LB-7 — running a pack: rows, a runner of its own, and the pull request as the only truth

`make pack` writes rows; a service (`pack-runner`, `deploy/compose.packs.yaml`) releases prompts. A
prompt goes out when Forgejo says that the pull request before it is **merged into `integration`**:
`done` in `tasks` means only that one was opened. The file's text is stored and read again for every
release, so what runs is what was checked, and constraints take their text from `integration` at that
moment. The task row and its outbox row go in together; the issue is found again by a mark in its text
when a run was cut short. The issue does not have `swarm-ready`: the ingester would make a second task
of it.

- **A prompt that is tried again is a new issue and a new task.** Budget, attempts and wall clock are
  counted per task: the old one would start spent.
- **`REPO=` is the active repository or refused.** One repository is active at a time (lane C changes
  that); the header's owner may differ, the name may not.
- **An existing test file.** The swarm undoes edits of existing tests unless the issue says
  `swarm-tests-change`. A pack that names a new test in an old file asks for exactly that, so its issue
  gets the label, unless the test is surely in the file already; `PACK_TESTS_CHANGE=0` does not give it.
- **Decisions are written under a lock of the table,** after a look at whether pack and prompt are still
  what they were when Forgejo or the checks were asked: that takes seconds to minutes, and the runner or
  another person may have gone on meanwhile. Then nothing is written and the command says so.
- **Length.** A message of more than 1 MiB would block the relay for everybody: NATS refuses it, and
  the relay sends it again. All rules of a prompt together get 40,000 characters, the longest cut
  first and saying so; a text of more than 600,000 bytes is red before it is sent.
- **The checklist** is evaluated by the machine where it names tests, gates or files, and an item is met
  only when it matches a small, closed form of what was looked at; an unusual wording goes to a person, even
  where a reader would call it met. What is not met, or could not be looked at,
  holds the gate until it is or a person types `ANYWAY=1`.
- **One pack of a program at a time,** in whatever order they are given, and several packs in one command
  only as one program: else each would be built on work that does not exist yet.
- **A red prompt can be left out** by a person (`ANYWAY=1`, or `FROM=` beyond it): somebody who did the
  work by hand in another pull request had no way on.
- **`TO=` stays** until it is typed anew or lifted by `make pack-continue`, as `ENGINE=` does: a file given
  again changes no more than the file says.
- **A prompt is known by its text, then by its title, then by its number,** not by its place in the file. A
  pack that is given again with a prompt put in, taken out or moved keeps the pull request of each prompt with
  the prompt it was made for; the first version counted places, and an inserted prompt inherited its
  neighbour's merge.
- **Up to the last prompt that is released or merged, the file says what it said,** left-out prompts
  included. Another text, prompt or number there is refused as a whole; behind it the pack follows the file,
  and what a command leaves out or holds back is said.
- **`FROM=` names the first prompt to run behind what is out.** It is "the same again" only where it names the
  first one that ran.
- **A pack whose predecessor leaves the program does not start unasked:** it builds on work that is still
  running. The command names `make pack-continue`. A command with several packs writes all rows before it
  decides which one starts.
- **A red prompt that is gone from the file is left out with `ANYWAY=1` only.** `FROM=` runs everything from
  there on, also what was left out behind it, and the refusals say so.
- **A test or gate counts as gone only by what is said of its own name;** in doubt the item stays not met.
- **What was sent is kept as a digest** (`pack_prompts.sent`): a merge of a text that has been changed since
  stops the pack and says so, instead of counting for the new one.
- **What is no longer wanted is closed by its mark.** Every issue of a pack carries `<!-- pack:<name>/… -->`;
  the runner closes whatever is open under that name beside the one it waits for. So a run that was cut
  short between Forgejo and the database leaves nothing open for long.
- **`make dlq-replay` asks the pack.** A task of a prompt that has been given up, or of a pack that has gone
  on, is not sent again: it would open a second pull request for work that is done.
- **`depends_on:` of a header is a condition,** not a remark: a pack that names another one of this machine
  starts when that one is done. It is asked each time until the first prompt is out. A pack nobody gave to
  this machine is a note, because it may have been run by hand.
- **What a waiting pack waits for is worked out when it is shown,** not stored: a stored reason went on naming
  a pack that was done.
- **The runner is down while `make add-repo` switches:** a prompt released then would be taken by the
  agents of the other repository. It comes back however the switch ends.
- **An issue is asked for once.** The helper of 4.4 repeats a call three times, which makes two issues of
  one when only the answer was lost; the next look finds the first by its mark.

## LB-8 — the writer gives parts, the pack is put together here

A small model asked for a whole pack gets its form wrong before its content. So the writer answers in
JSON of a given form, first the decisions and the list of prompts, then every prompt's sections, and
`agent/packs/write.py` makes the chained pack of it: the ADR numbers are assigned between the two, and
nothing the writer says can open or close a section. What was given is compared with what the reader
reads back; a difference goes to the writer like any other finding of the check.

- **Three rounds,** then the last draft is written with what is wrong with it in a comment. A draft with
  that comment counts for no pack: else each failed try would take a number and be told to the next
  writer as work that exists.
- **`ENGINE=` that names no engine is refused.** "The strongest" may be a hosted one, and a typing error
  must not send a plan off the machine.
- **In doubt a decision is new.** Small models count from 1, so a number says little: an entry of the outline is
  an existing decision only when it says that decision's title or names the ID and nothing more. A decision
  that is there twice is seen, a lost one is not; every entry that is left out is printed.
- **Two questions, two rules.** Which numbers are taken is asked widely: any file that looks like a pack counts.
  Which files define rules is the registry's to say, for this command as for the check.
- **One `make pack-write` is one task** to `HOSTED_TASK_USD`, turns, minutes and tokens.
- **A question that Ollama cut is refused.** 0.40.25 cuts one that is too long to about half of the window and
  says so only in its log; the command looks at the number of tokens that were read.
- **A draft names a test for every prompt.** The reader accepts `none` from a person; from a model it is
  the easy way out, and a prompt without a test is accepted unseen.
- **A model of Ollama's is asked without thinking** (`reasoning_effort: none`). Ollama holds an answer to
  its form only after the thoughts, and the small model of this product thinks in circles: 32 minutes without
  an end, 59 seconds without. Other servers and the hosted engines are not told.
- **One prompt for each step of the plan, with its tests.** Left to itself the small model made six of three
  steps, half of them "test what the one before wrote", and numbered them as decisions. A number that
  nobody defines is taken off a prompt's title: the command assigns the numbers.
- **A stopped command leaves no writer behind.** An hour of the model's work would go on for nobody.
- **Known:** the local model numbers a step as a decision though the plan names none, and does not take it back
  when told (the recorded draft; two of three drafts on this plan passed at once). A number that no prompt
  uses stays a problem: taking it away unasked would hide a real decision that a prompt forgot to name.

## LB-9 — a pack's prompt is held to its names, after the repository's own checks

The stage of row B3 (`agent/acceptance.py`) runs after a green gate, wherever the gate runs: the
worker, the sealed gate, the escalation lane, the engine lanes, the local check. `SWARM_ACCEPTANCE=0`
switches it off; a task without a pack is judged as in 4.4.

- **Outcomes come from a reporter, never from words on the screen.** Each runner in
  `agent/test_runners/` gets a reporter of ours, copied outside the repository, or its own
  machine-readable stream is read. A runner nobody knows gives no verdict, and no verdict is red.
- **What "passes" means.** The whole file of a named test runs. A name that means several tests needs
  all of them. Skipped, deselected and expected failures are not passed, an expected failure that passes
  included. A file passes with one test that passes and none that fails.
- **The named file is git's and stays as it was.** Git calls and digests are made before the change's
  code runs, and compared again after the reporters' runs.
- **A gate's name is read from the base commit:** a stage, a command, a program behind its starter. One
  that does not exist is said so and is red, unless the pack's header allows it.
- **Every command that is a runner is asked,** those of `[tests].run` first, then the full stage's.
- **What no change can satisfy fails before the engine runs.**
- **The sealed gate gets the names on standard input.** A green answer that does not answer every name is
  red, so an old image cannot pass one.
- **The local check trusts the database, not the pull request,** for the names. A mismatch, or a database
  that is silent, is "not checked".
- **A name means the same in the local check and in the agents' gate, by adding and never by taking away.**
  For a pull request held to names the sandbox runs its own checks and those only the agents' gate has.
  Handing it `QUALITY_CHECKS` itself would have let a setting remove checks from the merge gate of 4.4.
- **`make graph` does not split a task that is held to names:** its parts would not carry them.
- **What a repair is told may only be what the runner reported.** A new file with tests under other names is
  said, once, and only where it takes no room from the failures themselves: the small model wrote six good
  tests, none under the name it was given, and did not see why that is red.
- **The checker waits a run out when its caller has gone.** The sandbox works on regardless; a lock that
  is free too early makes the next check red for no reason of its own.

## LB-11 — hosted routes: declared as data, off, and capped before the request

`make litellm` stays the local route alone. `make litellm-routes` starts the same gateway with the routes
of `deploy/litellm/routes.toml` that have a key in OpenBao and a cap from the owner.

- **The most a request can cost is held in Postgres before it is sent,** in one compare-and-set, and
  replaced by the provider's own count at the file's prices. LiteLLM's budgets look afterwards, do not
  hold when many ask at once, and count a model they do not know as free. Valkey has no volume here.
- **A cap comes only from the owner:** `HOSTED_ROUTE_CAPS=anthropic=5` in the shell or `deploy/.env`, in
  US dollars and in all. `routes.toml` refuses a cap, so no change to the repository can spend. The
  charter lists the cap among the fields of a route; it is given beside them. An entry that cannot be
  read turns every route off.
- **Only a sure "no" is free.** The hold goes back when the provider refused (4xx but 408, 503, 529) or no
  connection was made. A 500, a lost answer or one that cannot be read keeps its hold for good, because
  it may be billed. A provider's bad day can so use a cap up; the way out is a higher one.
- **A stream is settled with the provider's count only.** LiteLLM guesses one when it is missing, and
  thinking that is not shown is not in the guess.
- **The ladder is ours, behind one deployment of LiteLLM for each name.** LiteLLM's own order cools a
  failed route down and tells only the last error. Ours goes on after an error, a full cap or a request
  that is too long, and says what each route said.
- **What other calls hold is waited for, up to 120 s;** a cap that is reached is refused at once.
- **The keys are only in the gateway's memory,** leased from OpenBao at its start. The agents have a
  second key that opens the list of models and a hosted chat and nothing else; the `api` tier's engine
  has none, a server on its container's loopback adds it.
- **`REVIEW_ROUTE` never falls back to the local model.** Off, capped, empty or refused is an error of the
  reviewer, and that blocks as it did in 4.4. Which tasks are reviewed is unchanged.
- **Hosted routes take text only.** Tools, pictures, `n` above 1 and parameters nobody knows are refused:
  no hold covers them.
- **The api agents follow the swarm:** `make add-repo` and `make start` renew them, or stop them and say
  why, so that none works in the repository before.
- **LiteLLM fetches nothing itself.** `compose.yaml` says that the gateway's way out is used only with the
  opt-in flag. It was not so: the pinned LiteLLM fetched its price list at every start and a list of
  Anthropic's headers at the first such request. `LITELLM_OFFLINE_MODE` and the local price list are set
  now, for the local gateway too.
- **`licensing.md` says `enterprise/` is unused;** importing the pinned LiteLLM's proxy loads modules of
  `litellm_enterprise`. With routes on they are blocked. The local-only gateway loads them as in 4.4:
  that is lane A's to decide, since it changes what 4.4 starts.
- **Kubernetes gets no hosted route.**

## LB-10 — engine lanes: the owner's own tool, held by a sandbox that is tried, not assumed

`make engine-lane ENGINE=claude|codex` is an agent worker of the swarm with another engine step
(`agent/hosted/lane.py`): claim, heartbeat, pull request, row and events are 4.4's, only `RUNNER` differs.

- **The tool's sandbox is tried at every start.** The installed tool runs against a stand-in on this
  machine that tells it to read outside, write outside, reach the network and find the key; the lane starts
  only when each fails. `HOSTED_SANDBOX=off` skips the proof and the sandbox, and says so.
- **The engine's clone is never trusted.** The patch is read with the lane's own git directory and index;
  gate, review and push each get a fresh clone. `AGENTS.md` is read from the commit and no link is followed:
  a link in the repository sent a file of the owner's to the engine's maker before the repair.
- **The other engine reviews before the push,** with the form and the P0/P1 rule of 4.4's Codex review, and
  one round of repair. A missing verdict is named and blocks nothing unless `CODEX_REVIEW_REQUIRED=1`; then
  nothing is written while the reviewer is away, and a change nobody can judge fails with the reason.
- **The limits belong to the task, not to a run:** turns, minutes and tokens are counted from `hosted_runs`
  over repairs, reviews and give-backs. A person's replay gives them again, but not the money.
- **Money is set aside first,** under a lock, and a task starts only when all of `HOSTED_TASK_USD` is free.
  A cost nobody learns keeps the whole sum. Codex has no money limit of its own: the lane counts its tokens at
  the prices of `prices.toml` and refuses key mode for a model without a price.
- **Trouble gives the task back** (rate limit, network, sign-in): `pending`, no attempt used, and the lane
  waits 1, 5, 15, then 30 minutes. A lane that was killed leaves its task to the next one.
- **No tool outlives its lane.** A small process beside each run holds one end of a pipe and ends the tool
  when the lane is gone: Claude Code went on, and went on being paid, after a closed terminal before that.
- **The bot's token is in no command line of the lanes on the host,** the escalation lane included: git gets
  it as a header through its environment. The agents' containers (`run_sandboxed_aider`) still have it in
  git's arguments; the owner gave that to lane A (`feature/code-quality`).
- **Corrections of the charter.** "Neither tool is in an image" is true of Claude Code: 4.4 ships the Codex
  CLI (Apache-2.0) in `deploy/Containerfile.codex`, and that stays. `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` must
  not be used: on Linux it reset the permission mode, and a command read and wrote outside the clone. Codex's
  plain `-s workspace-write` can read everything; the lane gives it a permission profile of its own. The real
  runs the charter gives to lane M are lane G's, in a codespace (`feature/codespace`).

## Second round

- **A second reader beside the first.** The four forms of the first round stay as they are, strict to the
  letter. What is none of them and has headings that name prompts is read by `agent/packs/layouts.py` (form
  `written`), which reads what people wrote. Both give the same `Pack`.
- **`STRICT=1`.** Where the first round refused and this round writes a note, `Pack.doubt` decides: a note, or
  with `STRICT=1` a problem. The library is strict unless it is told otherwise, the commands are not, and what
  `make pack-write` drafts is always held to the strict reading.
- **Every line has one place.** `layouts.places_of` gives each line that is not empty one of: header, shared
  text, a prompt, checklist, people, nowhere. `make pack-check` prints the counts; "nowhere" is a problem.
- **A heading that could be a prompt and is not taken is said,** as a problem where the numbers leave a hole or
  name one twice, as a note where it only looks like one. Counted headings (`1.`, `2.`) are prompts only below
  a chapter of prompts or with the parts of a prompt under them.
- **A phase's text goes to the prompts of that phase,** a rule "for every prompt in this pack" to all of them,
  wherever it stands; a closing chapter to nobody unless its heading names a rule. Chapters before the first
  prompt are for the model unless the heading says that they are for people.
- **Single prompt files.** A file with one prompt and the parts of a prompt beside it on the same level is one
  prompt with all of them.
- **Two readings left as they are,** each with a note in the check: a chapter below the last prompt whose words
  could be for the model or for people (`Order`, `Usage of …`) goes to people; an acceptance chapter in another
  language than English on the prompts' level is not taken for a part of the last prompt.
- **The header is read by what it says, not by how it is set** (`agent/packs/written.py`, `keys.py`,
  `entries.py`): YAML first, then line by line; nested, flat, a list, a table of two columns or with the keys
  across, in a block, between rules or in none. A key nobody uses and a line nobody understands are notes with
  their line; words about a rule go to every prompt.
- **Small readings.** `adrs-introduced: 2` is a count, no decision; "all previous packs" is 01 up to the one
  before; two keys for what a pack waits for are joined; a year in a title is no pack number; `### headings`
  below a metadata chapter are text.
- **Where an ID is known.** The repository's definition binds; then the header of the pack, then the header of an
  earlier pack of the series, the latest words first. What the pack's own text outside its prompts explains, in
  a form in which a document would (`| INV-060 | Every list is paged |`), counts like a header: a plan keeps its
  rules in a chapter, and the words go into the task of the prompt that names the ID.
- **One sentence for every unknown ID,** which holds whether a prompt keeps to a rule or is to write it: what the
  text says is all that is known, do not make up what it means, and only where the text asks for it, decide it or
  write it down. No reader tells surely which of the two a prompt does.
- **A document is written here only if the words surely say so.** Changing one (`Update X`, `Add a section to X`),
  keeping to it or reading it leans on it, and in doubt it is a note: one too many costs a look, one too few
  hides that a document is missing. Three readers with fresh context each found sentences that were read the
  wrong way; the kinds they named are tests now.
- **What looks like an ID and is none.** Norms and published catalogues (ISO-8601, CVE-…), samples ("the sample
  order is ORD-5"), names of packs and prompts. One number of our own with zeros before it (GDPR-001) is a rule.
- **A pack that names no product is in no series,** and a note says so where several packs are read.
- **Other spellings are pointed to.** `ADR 12`, `LUM_4`, `LUM-3 to LUM-5`, and a rule in YAML or `.mdc`: the task
  says where they stand, and that they were not understood as a definition.
- **Limits of B10.** Some sentences are still read the wrong way (of the last reader's 130 that were made to fail,
  5 lean on a document and give no note, 2 give one too many); `US-12` and single letters count as IDs only under
  a heading of rules or beside others of their kind; prompts numbered `SEC-1` hide the rule `SEC-9`. A file of
  900 kB made of nothing but IDs, file names or titles takes over 40 seconds; 1,000 prompts take three.
