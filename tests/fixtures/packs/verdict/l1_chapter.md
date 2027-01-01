# Lichen — Development plan for the observation lane

## 1. Purpose
Observers note lichen on walls.

## 2. Architecture
Everything is deployed to a k3s cluster on two Raspberry Pis in the basement.

## 9. Risks
The network in the basement is weak.

## 10. Prompt Pack for Agentic Swarm

### Pack L9-00 — Lane bootstrap

## Context
The lane has no code.

## Objective
Create the lane's directory layout and the CI job.

## Tasks
1. Create `lanes/observe/` with `pyproject.toml`, `src/` and `tests/`.
2. Add a CI job `observe-test` to `.github/workflows/ci.yml`.
3. Add a `Dockerfile` with a non-root user.

## Acceptance Criteria
- `pytest lanes/observe` runs.

## Idempotency Note
Nothing is created twice.

### Pack L9-01 — Neighbour network

## Context
Patches of lichen touch.

## Objective
Model the patches as a network and find the connected components.

## Tasks
1. Build the network from the patches in `patches.csv`.
2. Run a breadth-first search on the network.
3. Publish the component sizes as a metric.

## Acceptance Criteria
- The network of the fixture has four components.

## Idempotency Note
Pure function.

### Pack L9-02 — Basement rollout

## Context
The two Raspberry Pis are in the basement.

## Objective
Get the lane running on the Pis.

## Tasks
1. Flash both SD cards with the image from `images/`.
2. Boot the Pis and join them to the k3s cluster.
3. Deploy the lane with Argo CD.

## Acceptance Criteria
- Both nodes are Ready.

## Idempotency Note
Flashing again is harmless.

### Pack L9-03 — Argo CD application

## Context
GitOps.

## Objective
Write the Argo CD Application manifest for the lane.

## Tasks
1. Create `gitops/observe/application.yaml` with automated sync.
2. Point it to the chart in `charts/observe`.
3. Validate it with `kubeconform`.

## Acceptance Criteria
- `kubeconform` is green.

## Idempotency Note
Declarative.
