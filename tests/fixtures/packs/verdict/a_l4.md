# Mill — build pack

Python and TypeScript.

## P1.1 — Feature flags

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Add a feature flag service in `flags.py`. Enable the flag `new_cart` for all users on staging by default in `flags.yaml`, and keep it off elsewhere.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.2 — Notification push

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Push a notification to the phone of the customer through the `Notifier` interface. Use the fake notifier in tests.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.3 — Move to the cloud provider interface

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Move the upload code into the `CloudProvider` interface with the methods `put` and `get`.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.4 — Environments

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Create an environment for each tenant in the sandbox module. An environment is a row with a name and a state.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.5 — Firebase messaging

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Set up Firebase Cloud Messaging in the app: the service worker, the token hook and the `MessagingProvider`. The project's keys are placeholders in `.env.example`.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.6 — Deploy button

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Add a deploy button to the admin page. Pressing it calls `POST /deployments`, which only writes a row.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.7 — Cached downloads

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Download the dataset lazily in `datasets.py`: a function `load(name)` with a cache directory. Tests use a local HTTP server.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.8 — Design tokens

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Generate CSS variables from `tokens/figma.json`, the file that was exported from Figma. Create a script for it.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.9 — Backup script

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Write `scripts/backup.sh` that dumps the database and uploads the dump to S3. Test it with a stubbed `aws` on the PATH.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.10 — CI on the repository

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Create a repository-level `Makefile` and a `repository_dispatch` trigger in the workflow.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.11 — Rollout plan

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Describe in `docs/rollout.md` how the feature goes live. Going live is the operator's job.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.12 — CloudFormation

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Create an S3 bucket, a queue and an IAM role in `template.yaml` (CloudFormation). Validate the template with `cfn-lint`.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.13 — Rotate the keys

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Log in to the AWS console and rotate the access keys of the two service users.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.14 — Check the rollout

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Check that all pods in the production cluster are healthy and attach a screenshot of Grafana.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.15 — Figma library

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Build the component library in Figma with variants for button, input and card.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.16 — Scrape

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** Scrape all product pages of mill-parts.example and store them in `data/raw/`.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

## P1.17 — OAuth client

**Context.** The mill grinds flour. We deploy to staging in the end.

**Your task.** In the Google Cloud console create an OAuth client and add the redirect URI. Put the client ID into `.env`.

**Constraints.** Do not deploy.

**Definition of done.** The change is complete.

