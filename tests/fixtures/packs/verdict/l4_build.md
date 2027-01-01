# Kestrel — watch tower build pack

## STANDING INSTRUCTIONS (paste once; governs every prompt in this pack)

- Never run `terraform apply` or `kubectl apply`. A person does that.
- Never push to `main`.
- Do not create repositories.

### Prompt 0.1 — Monorepo bootstrap

**Implements:** K-1
**Read first:** `docs/plan.md`
**Build:** Initialise the monorepo in this repository: `apps/`, `packages/`, `infra/`. Set up pnpm workspaces, Turborepo and a shared tsconfig. Create a `README.md` in every package.
**Constraints:** Node 22.
**Acceptance:** `pnpm -r build` succeeds.
**Done:** merged.

### Prompt 0.2 — Kubernetes manifests

**Implements:** K-2
**Read first:** `docs/plan.md`
**Build:** Kustomize base and overlays for `staging` and `production` in `infra/k8s`. Roll out with `maxUnavailable: 0`. Apply resource limits to every container and network policies to every namespace.
**Constraints:** no secrets in git.
**Acceptance:** `kustomize build infra/k8s/overlays/production` renders.
**Done:** merged.

### Prompt 0.3 — Staging cluster

**Implements:** K-3
**Read first:** `infra/k8s`
**Build:** Spin up a three-node EKS cluster with `eksctl`, install cert-manager and ingress-nginx, and create the DNS records for `*.staging.kestrel.example`.
**Constraints:** eu-central-1.
**Acceptance:** `kubectl get nodes` shows three nodes.
**Done:** the cluster is up.

### Prompt 0.4 — Service mesh demo

**Implements:** K-4
**Read first:** `infra/k8s`
**Build:** Write an integration test that creates a kind cluster in CI, installs the chart and waits for the rollout. The job runs on GitHub's runners; here only the workflow and the test script are written.
**Constraints:** none.
**Acceptance:** `actionlint` and `shellcheck` are clean.
**Done:** merged.

### Prompt 0.5 — Provisioning API

**Implements:** K-5
**Read first:** `apps/api`
**Build:** `POST /tenants` provisions a tenant: it creates a schema, a storage account record and a service user. Provision a new environment row for each tenant and enqueue the set-up job. Tests use the local Postgres container of the suite.
**Constraints:** idempotent by tenant slug.
**Acceptance:** a second call returns the same tenant.
**Done:** merged.
