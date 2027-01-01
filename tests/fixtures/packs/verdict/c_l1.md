# MILL — Swarm Pack 03: Flour

```yaml
pack:
  number: "03"
  title: "Flour"
```

## Prompt 03-A — Graph layout

### Context
The mill grinds.

### Objective
Graph layout.

### Tasks
Lay out the network graph with a force simulation. Run the simulation on a cluster of nodes until it is stable.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-B — Scanner input

### Context
The mill grinds.

### Objective
Scanner input.

### Tasks
Connect the barcode scanner's keyboard events to the search field. Test it with synthetic events in Vitest.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-C — Production logging

### Context
The mill grinds.

### Objective
Production logging.

### Tasks
Configure structured logging. In production log JSON, in development log colours.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-D — Cluster view

### Context
The mill grinds.

### Objective
Cluster view.

### Tasks
Show the health of the cluster in the admin page. Read it from `GET /internal/cluster`, which the test server fakes.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-E — Auth0 roles

### Context
The mill grinds.

### Objective
Auth0 roles.

### Tasks
Create Auth0 roles mapping in `auth/roles.py`: `admin`, `clerk` and `guest` to our permissions.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-F — Promotion rule

### Context
The mill grinds.

### Objective
Promotion rule.

### Tasks
Promote a release to production only when its checks are green: implement the rule in `release/rules.py` with table tests.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-G — Local stack

### Context
The mill grinds.

### Objective
Local stack.

### Tasks
Write `docker-compose.yml` with Postgres, Redis and the API, so that a developer can run the whole environment on one machine.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-H — Sketch of the flow

### Context
The mill grinds.

### Objective
Sketch of the flow.

### Tasks
Sketch the checkout flow as a Mermaid diagram in `docs/checkout.md`.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-I — Human review queue

### Context
The mill grinds.

### Objective
Human review queue.

### Tasks
Add a review queue: a human accepts or rejects each match. Build the table, the endpoints and the page.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-J — API keys

### Context
The mill grinds.

### Objective
API keys.

### Tasks
Create new API keys for customers: `POST /keys` returns the key once and stores its hash.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-K — Manual step before

### Context
The mill grinds.

### Objective
Manual step before.

### Tasks
Before you start: the owner has created the Stripe products by hand and put their IDs into `config/prices.yaml`. Read the file and show the prices on the page.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-L — Notebook

### Context
The mill grinds.

### Objective
Notebook.

### Tasks
Download the results as CSV: a button on the report page that calls `/reports/{id}.csv`.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-M — New repository for the site

### Context
The mill grinds.

### Objective
New repository for the site.

### Tasks
Create `mill-site` as a new repository on GitHub and copy `web/` into it.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-N — Turn on alerting

### Context
The mill grinds.

### Objective
Turn on alerting.

### Tasks
Create the alert rules in Datadog and connect them to the Slack channel #mill.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-O — Logo

### Context
The mill grinds.

### Objective
Logo.

### Tasks
Draw a logo in Illustrator and export it as SVG in three sizes.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

## Prompt 03-P — Run it in production

### Context
The mill grinds.

### Objective
Run it in production.

### Tasks
Run `scripts/backfill.py` on the production database and watch the error rate.

### Acceptance Criteria
- It is done.

### Idempotency Note
Safe.

