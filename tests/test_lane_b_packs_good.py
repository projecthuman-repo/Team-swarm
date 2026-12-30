# ruff: noqa: E501 - the packs and the registries are read across
"""Lane B, row B1: a good pack has no problem and no idle note.

The reader names whatever looks like something it knows and was not taken
(agent/packs/leftover.py). Here is the other side of that: packs as people write them, in
each form, against repositories as they are laid out, with prose around the names. Every one
is read whole, and nothing is said about it.
"""

import pytest

from agent.packs import forms, program
from agent.packs.registry import Repository

ADR_TOOLS = {
    ".adr-dir": "docs/adr\n",
    "docs/adr/0001-record-architecture-decisions.md": "# 1. Record architecture decisions\n\nDate: 2024-01-10\n\n## Status\n\nAccepted\n\n## Context\n\nWe need to record the decisions.\n\n## Decision\n\nWe will use Architecture Decision Records.\n\n## Consequences\n\nSee Michael Nygard's article.\n",
    "docs/adr/0002-use-sqlite.md": "# 2. Use SQLite\n\nDate: 2024-01-12\n\n## Status\n\nSuperseded by [3. Use Postgres](0003-use-postgres.md)\n\n## Context\n\nOne process.\n\n## Decision\n\nWe will use SQLite.\n\n## Consequences\n\nOne writer.\n",
    "docs/adr/0003-use-postgres.md": "# 3. Use Postgres\n\nDate: 2024-02-01\n\n## Status\n\nAccepted\n\nSupersedes [2. Use SQLite](0002-use-sqlite.md)\n\n## Context\n\nTwo processes write.\n\n## Decision\n\nWe will use Postgres 16.\n\n## Consequences\n\nA server to run. ADR-0002 is history.\n",
    "docs/adr/README.md": "# Decisions\n\n* [1. Record architecture decisions](0001-record-architecture-decisions.md)\n* [3. Use Postgres](0003-use-postgres.md)\n",
    "docs/invariants.md": "# Invariants\n\n- **INV-001** — No amount is a float: amounts are integers of cents.\n- **INV-002** — A posted entry is never changed.\n- **INV-003** — Every query is limited to one tenant.\n",
    "docs/testing.md": "# Testing\n\n| ID | Test |\n|---|---|\n| INV-001 | tests/test_money.py |\n| INV-002 | tests/test_ledger.py |\n\nINV-003 is checked by a property test, see ADR-0003.\n",
    "db/migrations/0001_init.sql": "", "db/migrations/0002_users.sql": "", "db/migrations/0003_entries.sql": "",
}  # fmt: skip
MADR = {
    "docs/decisions/adr-template.md": "# {short title}\n\n## Context and Problem Statement\n\n{Describe}\n\n## Decision Outcome\n\nChosen option: {option}\n",
    "docs/decisions/0000-use-markdown-architectural-decision-records.md": "---\nparent: Decisions\nnav_order: 0\n---\n# Use Markdown Architectural Decision Records\n\n## Context and Problem Statement\n\nWhich format?\n\n## Considered Options\n\n* MADR\n* None\n\n## Decision Outcome\n\nChosen option: \"MADR\".\n",
    "docs/decisions/0001-queue-in-the-database.md": "---\nstatus: accepted\ndate: 2024-03-05\ndeciders: the team\n---\n# Keep the queue in the database\n\n## Context and Problem Statement\n\nJobs were lost.\n\n## Considered Options\n\n* Redis (rejected)\n* A table\n\n## Decision Outcome\n\nChosen option: \"A table\", because it is in the transaction.\n\n### Consequences\n\n* Good, because nothing is lost.\n\n## More Information\n\nReplaced nothing.\n",
    "docs/decisions/index.md": "| Nr | Decision | Status |\n|---|---|---|\n| ADR-0001 | [Keep the queue in the database](0001-queue-in-the-database.md) | accepted |\n",
    "docs/invariants/INV-010-idempotent-jobs.md": "# INV-010 Jobs are idempotent\n\nA job that runs twice has the effect of one run.\n",
    "docs/invariants/README.md": "- [INV-010](INV-010-idempotent-jobs.md): Jobs are idempotent\n",
    "docs/de/decisions/0001-queue-in-the-database.md": "# Die Queue bleibt in der Datenbank\n\nEin Job geht sonst verloren.\n",
}  # fmt: skip
BACKSTAGE = {
    "docs/architecture-decisions/adr001-add-adr-log.md": "---\nid: adrs-adr001\ntitle: 'ADR001: Architecture Decision Record (ADR) log'\n---\n\n## Context\n\nWe need a log.\n\n## Decision\n\nWe keep one.\n",
    "docs/architecture-decisions/adr002-default-catalog-file-format.md": "---\nid: adrs-adr002\ntitle: 'ADR002: Default software catalog file format'\n---\n\n## Background\n\nEntities need a format.\n\n## Decision\n\nYAML, in catalog-info.yaml.\n",
    "docs/architecture-decisions/index.md": "# Architecture Decision Records\n\nEach is one file.\n",
}  # fmt: skip
LOG4BRAINS = {
    ".log4brains.yml": "project:\n  name: app\n",
    "docs/adr/20240110-use-log4brains-to-manage-the-adrs.md": "# Use Log4brains to manage the ADRs\n\n- Status: accepted\n- Date: 2024-01-10\n",
    "docs/adr/20240301-queue-in-the-database.md": "# Keep the queue in the database\n\n- Status: accepted\n\n## Decision Outcome\n\nA table.\n",
    "docs/adr/index.md": "# Architecture knowledge base\n",
    "docs/invariants.yaml": "invariants:\n  - id: INV-001\n    title: Jobs are idempotent\n    rule: A job that runs twice has the effect of one run.\n    tests: [tests/test_jobs.py]\n  - id: INV-002\n    title: No lost job\n    rule: Every job is written in the transaction that needs it.\n",
}  # fmt: skip
MONOREPO = {
    "services/api/docs/adr/0001-rest.md": "# REST\n\n## Status\n\nAccepted\n\n## Decision\n\nREST.\n",
    "docs/adr/ADR-0001-one-repository.md": "# ADR-0001: One repository\n\n**Status:** accepted\n\n## Decision\n\nAll services live here.\n",
    "docs/adr/ADR-0002-typescript.md": "# ADR-0002: TypeScript everywhere\n\n**Status:** accepted, replaces the guide of 2023\n\n## Decision\n\nNo new JavaScript.\n",
    "docs/invariants.md": "# Invariants\n\n### INV-001: The api never imports the web\n\nOnly packages/contracts is shared.\n\n### INV-002: Contracts are versioned\n\nA breaking change is a new version.\n",
    "docs/history/2023.md": "# 2023\n\nWe wrote INV-001 down after the outage.\n",
    "apps/web/src/a.test.ts": "", "services/api/db/migrations/0007_orders.sql": "", "services/billing/db/migrations/0002_bills.sql": "",
}  # fmt: skip

CHAINED = """---
pack: ledger-2
program: ledger
number: 2
repository: acme/app
engine: claude
model: claude-opus-5
gates: [lint, unit, contract]
migrations: [db/migrations/0004_ledger.sql]
---

# The ledger

This pack adds the ledger. Run the tests with `make test`; the engine of the reports stays as it
is. Prompts are run one after the other, each on its own branch.

## Prompt 1 — The ledger table

Engine: codex

### Context

The agent that posts entries exists (`app/post.py`). The model layer is `app/models.py`, and the
repository class `app/repository.py` reads from it. INV-003 holds for every query here as well.

### Objective

One table for the entries of all tenants.

### Constraints

- INV-001
- INV-002
- INV-003
- ADR-0003

### Steps

1. Write `db/migrations/0004_ledger.sql` like `db/migrations/0003_entries.sql`.
2. Add `Ledger` to `app/models.py`; the model validates the currency.
3. Write `tests/test_ledger.py::test_a_posted_entry_is_never_changed` first and see it fail.

```python
engine = create_engine(url)
```

### Acceptance Criteria

Tests:
- `tests/test_ledger.py::test_a_posted_entry_is_never_changed`
- `tests/test_ledger.py::test_amounts_are_cents` — a float is refused

CI gates: `lint`, `unit`

The page of the ledger still loads in under a second.

### Out-of-scope

Reports. The gate for contracts comes with prompt 2.

### Idempotency Note

The migration runs once; running the prompt again changes nothing.

## Prompt 2 — The contract

### Context

Prompt 1 made the table.

### Objective

The contract of `GET /ledger`.

### Constraints

- INV-001 to INV-003

### Steps

1. Describe the answer in `contracts/ledger.yaml`.

### Acceptance Criteria

Tests: `tests/test_contract.py::test_the_answer_matches[empty ledger]`

CI gates: all

### Out-of-scope

Writing entries.

### Idempotency Note

Safe to run again.

## Pack Completion Checklist

- [ ] `tests/test_ledger.py::test_amounts_are_cents` passes on `integration`
- [ ] the gates are green

## STOP gate

Pack 3 starts only when a person says so.
"""

CHARTER = """# Jobs that are not lost

Every row is one pull request. What the team knows stands in `docs/`; ask nobody.

## First the queue

**Q1 · The table.** Keep the jobs in one table, as ADR-0001 says. A worker takes a job with
`SKIP LOCKED`, and INV-010 holds. The model of a job is `app/job.py`.
*Accept:* `tests/test_queue.py::test_two_workers_take_two_jobs` passes; gates: `lint`, `unit`.

**Q2 · The retries.** A job that fails is tried five times, then it is set aside.

- the delay doubles
- a person sees what was set aside

*Accept:* `tests/test_queue.py::test_a_failed_job_is_tried_again` and
`tests/test_queue.py::test_the_sixth_time_it_is_set_aside`; CI gates: `lint`, `unit`.

## Then the page

**Q4 · The page.** Show what was set aside.
*Accept:* `tests/test_page.py`; gates `lint` and `unit`.
"""

SIX_PART = """# The catalog reads YAML

## Goal

The catalog reads `catalog-info.yaml` files (ADR-0002).

## You will need

- the parser in `src/catalog/parser.ts`
- a file with two entities

## Steps

1. Write `src/catalog/parser.test.ts`.
2. Make it pass.

## Expected

Both entities are in the catalog.

## If it fails

Restore the parser from the last commit. Do not change the tests.

## Acceptance

- `src/catalog/parser.test.ts > reads two entities` passes
- Gates: `lint`, `unit`
"""

PLAIN = """# Smaller things in the web app

They are independent of each other. The api keeps its contracts.

Constraints: INV-001, INV-002

## Say when a page is stale

The header shows the time of the last answer. Use TypeScript (ADR-0002). The repository of the
components is `packages/ui`.

### Acceptance

- `apps/web/src/a.test.ts > says when the page is stale`
- Gates: `lint`

## Order the orders by date

Write `services/api/db/migrations/0008_orders_by_date.sql`: an index on the date. The model
returns them in this order.

### Acceptance

Tests:
- `services/api/tests/test_orders.py::test_they_are_ordered_by_date`

CI gates: `lint`, `unit`
"""

BARE = """# Jobs

## Keep the queue in the database

Every job is written in the transaction that needs it. Constraints: INV-001 and INV-002.

### Acceptance

- `test_no_job_is_lost`
- `test_a_job_runs_twice_without_harm`

CI gates: `lint`
"""

HEADED = """---
engine: claude
repository: acme/app
gates: [lint, unit]
---
# Money

## Cents everywhere

Amounts are integers. See `docs/adr/0003-use-postgres.md` for the types.

### Constraints

- INV-001
- ADR-0003

### Steps

1. Run `pytest tests/test_money.py` and see it fail.
2. Change `app/money.py`.

### Acceptance

- [ ] `pytest tests/test_money.py::test_cents` passes
- [ ] CI gates: `lint`, `unit`

### Out of scope

The reports, their tests, and INV-002.
"""

FENCED = """Copy one block at a time.

## Goal

Every answer has an `ETag`.

## You will need

The middleware in `app/http.py`.

## Steps

1. Add the header.

## Expected

The second request is answered with 304.

## If it fails

Read the log.

## Acceptance

Tests: `tests/test_http.py::test_the_second_answer_is_304`

CI gates: lint, unit
"""

DEUTSCH = """# Kleinere Sachen

## Die Seite der Buchungen

INV-002 gilt. Das Modell `Buchung` bekommt ein Datum, der Agent schreibt es nicht.

### Akzeptanz

Die Seite zeigt das Datum.

### Acceptance

Tests: `tests/test_page.py::test_datum`

CI gates: lint
"""

ROWS = """# The program

| Letter | Meaning |
|---|---|
| A | the api |
| W | the web |

1. **A1 · Versions.** Every contract has a version; INV-002 says why. *Accept:*
   `services/api/tests/test_versions.py::test_a_version_is_in_the_path`, gates `lint`, `unit`.
2. **W1 · The new version.** The web reads version 2 and no other.
   *Accept:* `apps/web/src/a.test.ts`; gates `lint`, `unit`.
"""

GOOD = {
    # name: (pack, repository, tests, gates, constraints, engines) of its prompts
    "chained, adr-tools": (CHAINED, ADR_TOOLS, [2, 1], [2, 3], [4, 3], ["codex", "claude"]),
    "a charter, MADR": (CHARTER, MADR, [1, 2, 1], [2, 2, 2], [2, 0, 0], ["local"] * 3),
    "six parts, Backstage": (SIX_PART, BACKSTAGE, [1], [2], [1], ["local"]),
    "plain, a monorepo": (PLAIN, MONOREPO, [1, 1], [1, 2], [3, 2], ["local"] * 2),
    "plain, Log4brains and YAML": (BARE, LOG4BRAINS, [2], [1], [2], ["local"]),
    "plain with a header": (HEADED, ADR_TOOLS, [1], [2], [3], ["claude"]),
    "six parts, no repository of rules": (FENCED, {"app/http.py": ""}, [1], [2], [0], ["local"]),
    "German prose": (DEUTSCH, ADR_TOOLS, [1], [1], [1], ["local"]),
    "rows in a list, a monorepo": (ROWS, MONOREPO, [1, 1], [2, 2], [1, 0], ["local"] * 2),
}


@pytest.mark.parametrize("name", GOOD)
def test_a_good_pack_is_read_whole_and_nothing_is_said_about_it(name):
    text, files, tests, gates, constraints, engines = GOOD[name]
    pack = forms.read("pack.md", text)
    program.check(
        [pack], Repository.archived([(p, t.encode()) for p, t in files.items()], "acme/app")
    )
    assert ([str(p) for p in pack.problems], [str(n) for n in pack.notes]) == ([], [])
    assert [len(p.tests) for p in pack.prompts] == tests
    assert [len(p.gates) for p in pack.prompts] == gates
    assert [len(p.constraints) for p in pack.prompts] == constraints
    assert [pack.engine_of(p) or "local" for p in pack.prompts] == engines


# prose that holds the words of a setting, a gate, a test or an ID, and sets nothing
PROSE = [
    "Target: Node 20 and no other.", "Agent: the worker takes the job.", "The model: a table with two columns.",
    "Repository: use the repository pattern for the reads.", "Engine: the template engine renders the page.",
    "| Model | Table |\n|---|---|\n| User | users |", "| Engine | Version |\n|---|---|\n| Postgres | 16 |",
    "| Role | May |\n|---|---|\n| reviewer | read |", "Runs on: Linux.", "Database engine: postgres 16",
    "- engine: `postgres`\n- repository: `app/repository.py`", "Models: `User`, `Order`.", "Model: small.", "CI: nothing changes there.",
    "The gate at the door stays closed.", "CI runs on every push.", "Checks: the amount is positive.",
    "Invariants of the type are checked in its constructor.", "Constraints of the database: a unique key.",
    "#### Tests\n\nThe tests of the module stay as they are.", "#### Definition of done\n\nThe page loads.",
    "Use UTF-8, SHA-256 and ISO-8601.", "Ticket ABC-123 and PR-45 ask for it.", "> The team said: do it by May.",
    "```yaml\nengine: postgres\nmodel: small\n```", "```yaml\nname: x\nservices:\n  db: {image: postgres}\n```",
    "Accept: `application/json` is the header.", "Accepted values: `a`, `b`.", "Unit tests: none are needed.",
    "Write `test_b` first and see it fail.", "Coding agent: read CONTRIBUTING.md first.",
    # the work itself is about engines, models, roles, a repository class or gates
    "- `engine`: `claude` or `codex`\n- `model`: `gpt-5`, `claude-opus-5`", "| Engine | Limit |\n|---|---|\n| claude | 5 |\n| codex | 3 |",
    "| Role | May |\n|---|---|\n| frontend | read |\n| backend | write |", "| Model | Context |\n|---|---|\n| gpt-5 | 400k |",
    "The default of the config file becomes:\n\n```yaml\nengine: codex\nmodel: gpt-5\n```", "Write `config.yaml`:\n\n```yaml\nmodel: gpt-5\n```",
    'Call `run(task, engine="codex")`.', "- Repository: `packages/ui`", "The engine is a rule engine, local to the page.",
    "The feature gate `new-ledger` hides it.", "#### The payment gate\n\nIt calls `stripe` and waits.",
]  # fmt: skip
ACCEPTED = [
    "- `test_a` passes\n- All other tests stay green\n- Gates: `lint`",
    "Tests:\n- `test_a` — the amount is `0`, not `None`\n\nCI gates: `lint`\n\nThe page shows `status` and `name`.",
    "Tests: `test_a`\n\nCI gates: `lint`\n\n- `curl localhost/health` answers 200\n- `make test` is green",
    "- [ ] `test_a` passes\n- [ ] `app/a.py` has no `TODO`\n- [ ] CI gates: `lint`",
    "Tests:\n\n| Test | What it shows |\n|---|---|\n| `test_a` | the amount in `cents` |\n\nCI gates: `lint`",
    "- `test_a` passes, and so does the whole suite\n- the coverage does not fall\n- CI gates: `lint`",
    "Tests: `test_a` (new)\nCI gates: `lint` (as before)",
    "- `test_a` passes on Linux and macOS\n- The gate `lint` is green",
    "Tests: `test_a`\nCI gates: `lint`\n\nA person looks at the page `/orders` and at the job `nightly`.",
    # a word in backticks beside check, checks, jobs, CI or gate is no gate yet
    *(
        f"- `test_a` passes\n- CI gates: `lint`\n- {line}"
        for line in (
            "Manual check: the page shows `pending` after a click.",
            "Check: `amount` is an integer.",
            "Jobs: `cleanup` and `digest` are in the queue",
            "`test_a` runs in CI with `postgres` started as a service",
            "CI starts `redis` before the tests",
            "the feature gate `new-ledger` is off by default",
            "The checks `amount-positive` and `amount-integer` are in the table",
            "CI builds the image and pushes it to `registry`",
            "The gate runs `ruff` and `mypy`",
            "The gate opens for `admin` only",
            "The page shows lint, unit and types as three rows",
            "The unit is `EUR`; the format is ISO",
        )
    ),
]


@pytest.mark.parametrize(
    "text, accept",
    [*((text, ACCEPTED[0]) for text in PROSE), *(("Do it.", one) for one in ACCEPTED)],
)
def test_prose_around_the_names_is_only_prose(text, accept):
    pack = forms.read(
        "p.md", f"# Work\n\n## One\n\nA first line.\n\n{text}\n\n### Acceptance\n\n{accept}\n"
    )
    program.check([pack], Repository.archived([], "acme/app"))
    assert ([str(p) for p in pack.problems], [str(n) for n in pack.notes]) == ([], [])
    [prompt] = pack.prompts
    assert ([t.name for t in prompt.tests], [g.name for g in prompt.gates]) == (
        ["test_a"],
        ["lint"],
    )
