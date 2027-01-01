# QUARRY — Swarm Pack 02: Haulage

```yaml
pack:
  number: "02"
  title: "Haulage"
  depends-on: ["01"]
  repo-paths-touched:
    - "services/haulage/"
  invariants-in-scope:
    - "QRY-002"   # a truck carries one load
  adrs-introduced:
    - "0003"
```

## Prompt 02-A — Truck schema

### Context
The haulage service keeps trucks and loads. The production database already holds twelve trucks.

### Task
Add a migration that creates `trucks` and `loads`. Run the migration against the test database and check that it can be rolled back.

### Acceptance Criteria
- `tests/test_schema.py::test_rollback` passes.

### Idempotency Note
Running this twice changes nothing.

## Prompt 02-B — Cluster the stops

### Context
Stops lie close together.

### Task
Implement `cluster_stops(points, eps)` in `services/haulage/cluster.py` with DBSCAN. Run it on the cluster of points in `tests/data/stops.csv` and compare the labels.

### Acceptance Criteria
- Each cluster has at least three points.
- No point is in two clusters.

## Prompt 02-C — Deploy the haulage service to the cluster

### Context
The chart is there since pack 01.

### Task
Install the chart into the `quarry-staging` namespace and wait until all pods are ready. Paste the output of `kubectl get pods` into the pull request.

### Acceptance Criteria
- All pods are `Running`.
- The health endpoint answers on the cluster's ingress.

## Prompt 02-D — Helm chart for haulage

### Context
We deploy to Kubernetes later, in pack 05.

### Task
Create a Helm chart in `deploy/haulage/` with a Deployment, a Service and a ConfigMap. `helm lint` and `helm template` must succeed. Do not install it on any cluster.

### Acceptance Criteria
- `helm template deploy/haulage` renders three objects.

## Prompt 02-E — Terraform for the map bucket

### Context
Maps are large files.

### Task
Write a Terraform module in `infra/maps` that provisions an S3 bucket, a CloudFront distribution and an IAM role for the service. Provide variables for the region and the account ID.

### Acceptance Criteria
- `terraform validate` passes.
- No cloud resources are created by this prompt.

## Prompt 02-F — Apply the map infrastructure

### Context
The module was written in the prompt before.

### Task
Run `terraform init` and `terraform apply` in `infra/maps` with the quarry AWS profile. Save the outputs to `infra/maps/outputs.json`.

### Acceptance Criteria
- The bucket exists.

## Pack 02 Completion Checklist
- [ ] Every test is green.

**STOP — confirm before Pack 03 (Weighing).**
