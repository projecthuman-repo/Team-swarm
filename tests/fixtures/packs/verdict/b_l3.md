# Mill — prompts

## Prompt 1 — Session devices

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Show the list of devices on the account page. A customer can remove a device from the account.

Verification before declaring complete:
- git diff --stat
```

## Prompt 2 — Print labels

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Send the label to the printer with the ZPL template in `labels/`. The printer is an interface; tests use a fake that records the bytes.

Verification before declaring complete:
- git diff --stat
```

## Prompt 3 — Sync engine

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Sync changes to the server when the browser is online again. Keep a queue in IndexedDB.

Verification before declaring complete:
- git diff --stat
```

## Prompt 4 — Virtual machines

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Spin up a virtual machine for the rule language: an opcode loop in `vm.py` with a stack of 256 cells.

Verification before declaring complete:
- git diff --stat
```

## Prompt 5 — Supabase client

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Set up the Supabase client in `lib/supabase.ts` and generate the types from `supabase/schema.sql`.

Verification before declaring complete:
- git diff --stat
```

## Prompt 6 — Deployments model

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Create the `Deployment` model: a deployment is released to an environment, can be promoted to production and rolled back. No infrastructure is involved.

Verification before declaring complete:
- git diff --stat
```

## Prompt 7 — Crawler

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Crawl the pages from the site map in `tests/site/` with the new `Crawler` class and collect dead links.

Verification before declaring complete:
- git diff --stat
```

## Prompt 8 — Figma plugin

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Create a Figma plugin that exports the selected frames as JSON. Write it in TypeScript in `plugin/`, with a manifest and unit tests against a mock of the `figma` global.

Verification before declaring complete:
- git diff --stat
```

## Prompt 9 — Manual entries

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Manual entries in the ledger need a reason. Add the field and the validation.

Verification before declaring complete:
- git diff --stat
```

## Prompt 10 — Order repository

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Create a repository for orders (`OrderRepository`) plus a repository for customers, both on SQLAlchemy.

Verification before declaring complete:
- git diff --stat
```

## Prompt 11 — Staging smoke at the end

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Add `GET /version` that returns the git revision. Write a unit test.
2. Run the smoke test against staging once it is deployed.

Verification before declaring complete:
- git diff --stat
```

## Prompt 12 — Ansible role

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Write an Ansible role that installs Docker on the servers and configures the firewall. Test it with `ansible-lint` and `--syntax-check`.

Verification before declaring complete:
- git diff --stat
```

## Prompt 13 — GitHub settings

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Turn on branch protection and secret scanning in the GitHub settings of the repository, and add the deploy key.

Verification before declaring complete:
- git diff --stat
```

## Prompt 14 — Bootstrap Argo

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Install Argo CD on the cluster and register the repository in it.

Verification before declaring complete:
- git diff --stat
```

## Prompt 15 — Lovable prototype

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Use Lovable to generate a first version of the admin page, then export the code.

Verification before declaring complete:
- git diff --stat
```

## Prompt 16 — Fetch the weights

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Fetch `mistral-7b` from Hugging Face into `models/`.

Verification before declaring complete:
- git diff --stat
```

## Prompt 17 — TLS certificate

What this is for: the mill.

```text
You are working in the mill repository.

Tasks:
1. Request a certificate from Let's Encrypt for mill.example on the production server and reload nginx.

Verification before declaring complete:
- git diff --stat
```

