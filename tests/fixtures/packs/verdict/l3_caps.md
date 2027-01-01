# Dovecote — pigeon post, prompts for Claude Code

## Prompt 1 — Message queue

Explanation for you: this is plain code.

```text
TASK: Implement the outgoing message queue
REPO: dovecote
BRANCH: feat/queue
DEPENDS ON: none

CONTEXT
Messages wait for a pigeon. The service will run on ECS one day.

SCOPE LOCK
- src/queue/**
- tests/queue/**

PRE-FLIGHT
- git status is clean

IMPLEMENT
1. A `Queue` interface with `push`, `pop` and `ack`.
2. An SQS adapter behind it, tested against `moto`.
3. Push a message to the queue when a letter is handed in.

GUARDRAILS
- Do not create AWS resources.
- Do not deploy.

ACCEPTANCE
- A message that is not acknowledged comes back.

VERIFY
- pytest tests/queue

FINISH
- Open a pull request.
```

## Prompt 2 — SQS for real

```text
TASK: Create the production queue
REPO: dovecote
BRANCH: ops/queue
DEPENDS ON: Prompt 1

CONTEXT
The adapter is written.

PRE-FLIGHT
- `aws sts get-caller-identity` shows the dovecote account

IMPLEMENT
1. Create the SQS queue `dovecote-out` and its dead-letter queue in eu-north-1.
2. Create an IAM user for the service and store its keys in Secrets Manager.
3. Send one test message and read it back.

GUARDRAILS
- Do not touch other queues.

ACCEPTANCE
- The test message was received.

VERIFY
- aws sqs get-queue-attributes --queue-url "$URL"

FINISH
- Write the queue's ARN into docs/aws.md.
```

## Prompt 3 — CI pipeline

```text
TASK: Add the GitHub Actions pipeline
REPO: dovecote
BRANCH: ci/pipeline
DEPENDS ON: Prompt 1

CONTEXT
There is no CI.

IMPLEMENT
1. `.github/workflows/ci.yml`: lint, type check, tests.
2. `.github/workflows/deploy.yml`: on a tag, assume the deploy role by OIDC, push the image to ECR and update the ECS service.
3. Document the secrets that the owner has to set.

GUARDRAILS
- The deploy job must need the test job.

ACCEPTANCE
- Both files are valid YAML.

VERIFY
- actionlint

FINISH
- Open a pull request.
```

## Prompt 4 — Another house

```text
TASK: Add the ring scanner page
REPO: dovecote-web
BRANCH: feat/rings
DEPENDS ON: Prompt 1

CONTEXT
The page lives in the web repository.

IMPLEMENT
1. A page `/rings` that lists the rings.
2. A search box.

ACCEPTANCE
- The search finds a ring by its number.

VERIFY
- npm test

FINISH
- Open a pull request.
```
