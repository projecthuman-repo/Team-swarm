# Mill — Claude Code Prompt Pack

## PHASE 1 — All

### PROMPT-M01 — Event bus

Publish the event to the live channel `orders.live` when the order is placed.

### PROMPT-M02 — Server rendering

Move the price calculation to the server and delete the client's copy.

### PROMPT-M03 — Order servers

Order a server's rooms by size, and show the number of free instances by room.

### PROMPT-M04 — Sentry

Connect Sentry to the error boundary; the DSN comes from the environment and is empty in tests.

### PROMPT-M05 — Render service

Create a render service that turns Markdown into HTML.

### PROMPT-M06 — Data migration

Migrate the existing orders to the new schema on the server side with a reversible Alembic migration.

### PROMPT-M07 — Model registry

Register the model on the server's registry object and download the weights from the fake hub in the tests.

### PROMPT-M08 — Framer Motion

Animate the drawer with Framer Motion. Create the transitions in Framer Motion variants.

### PROMPT-M09 — Git hygiene

Set up the git repository: `.gitignore`, `.editorconfig`, pre-commit hooks and a `CODEOWNERS` file.

### PROMPT-M10 — Live server test

Run the browser tests against the live server fixture (`live_server`) of pytest-django.

### PROMPT-M11 — Pulumi program

Provision an EKS cluster and two node groups in the Pulumi program `infra/index.ts`. Unit-test it with Pulumi's mocks; `pulumi up` is run by the operator.

### PROMPT-M12 — Put it online

Make the site available at mill.example: set up hosting, HTTPS and the DNS entry.

### PROMPT-M13 — Secrets in the cluster

Create the secret `mill-db` in the cluster with `kubectl create secret generic` and restart the deployment.

### PROMPT-M14 — Calibrate

Calibrate the load cell with the 5 kg weight and write the factor into `config/cell.toml`.

### PROMPT-M15 — Record the fixtures

Call the real Companies House API with our key for ten companies and save the answers as fixtures.

### PROMPT-M16 — Manual QA

[HUMAN] Click through the app and sign off the release.

