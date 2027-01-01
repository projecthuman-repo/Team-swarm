# Bellows — Claude Code Prompt Pack

Repository: `organ/bellows`

## Gap audit
The organ has no software.

## PHASE 1 — Foundations (weeks 1–2)

We work against the staging environment from week 3 on.

### PROMPT-B01 — Pipe schema

Create the Pydantic models `Pipe`, `Rank` and `Stop`. Store them in SQLite. Write unit tests for every validation rule.

Acceptance: `tests/test_models.py` passes.

### PROMPT-B02 — MIDI device abstraction

Define a `MidiDevice` protocol with `open`, `close` and `send`. Write a `FakeDevice` for the tests. Connect to the device by name; raise `DeviceNotFound` if it is missing. Real hardware is not needed: everything runs against the fake.

Acceptance: `tests/test_device.py` passes.

### PROMPT-B03 — Bring up the board

Flash the STM32 board with the firmware in `fw/`, connect it to the pipe driver with the ribbon cable and measure the latency with the oscilloscope. Note the numbers in `docs/latency.md`.

Acceptance: latency is under 4 ms.

## PHASE 2 — Service

### PROMPT-B04 — Tuner API

Build a FastAPI service with `POST /tune`. Deploy a stub tuner inside the test fixture so that the tests need nothing from outside.

Acceptance: `tests/test_api.py` passes.

### PROMPT-B05 — Tuner API on Cloud Run

Create a GCP project `bellows-prod`, enable the Cloud Run API, and deploy the service there. Map the domain `tune.bellows.example` to it.

Acceptance: `curl https://tune.bellows.example/health` returns 200.

### PROMPT-B06 — Container image

Write a multi-stage `Dockerfile` for the tuner. The image must run as a non-root user and be smaller than 200 MB. Add a `make image` target. Do not push it anywhere.

Acceptance: `hadolint Dockerfile` is clean.

### PROMPT-B07 — Training the tuner model

Train the pitch model on the GPU box in the workshop with the full recordings (about 300 GB, on the NAS). Save the weights to `models/pitch.pt`.

Acceptance: the error is under 2 cents.

### PROMPT-B08 — GPU column

Add a `gpu` field to the `jobs` table and schedule jobs with `gpu = true` on the worker that has one. Update the scheduler's tests.

Acceptance: a GPU job never lands on a CPU worker.

## Running this pack

Paste one prompt after the other.
