# FJORD — Swarm Pack 04: Harbour desk

```yaml
pack: 04
title: Harbour desk v0 — the booking service: one berth, one boat
repo: fjord
depends-on: [00, 01, 02, 03]
invariants-in-scope:
  - FJO-004 (a berth is booked once at a time) — introduced here, active
adrs-delivered:
  - ADR-0007 (booking)
gates-introduced:
  - booking-check
gate-stack-at-close (6): lint, typecheck, unit, license-gate, schema-lint, booking-check
prompts: 9 (P04-A..P04-I), one prompt = one PR
```

## Prompt P04-A — Booking aggregate

**Context.** Skippers book berths by phone today.

**Task.** Implement the booking aggregate and its repository. Create a repository class `BookingRepository` with an in-memory and a Postgres implementation.

**Constraints (by ID).** FJO-004.

**Acceptance criteria.** Two bookings of one berth at one time are refused.

**Idempotency.** Safe to run again.

## Prompt P04-B — Publish the booking event

**Context.** Other services listen.

**Task.** Publish `BookingConfirmed` to the outbox in the same transaction as the booking. Deploying the relay is the business of Pack 06.

**Acceptance criteria.** The event is published exactly once.

## Prompt P04-C — Customer accounts

**Context.** A skipper has an account.

**Task.** Create an account for each customer on first booking, and register the account in the ledger with an opening balance of zero. Add `GET /accounts/{id}`.

**Acceptance criteria.** A second booking reuses the account.

## Prompt P04-D — Device table

**Context.** Skippers sign in from several devices.

**Task.** Add a `devices` table (id, customer_id, push_token, last_seen). Register a device on sign-in, and attach the device to the session. Pair a device with a six-digit code.

**Acceptance criteria.** A device that was revoked cannot sign in.

## Prompt P04-E — Payments

**Context.** Berths are paid in advance.

**Task.** Call the Stripe API to create a PaymentIntent when a booking is confirmed. Use the official client; all HTTP is mocked in tests with `respx`, and no real key is needed.

**Acceptance criteria.** A declined card leaves the booking unpaid.

## Prompt P04-F — Stripe account and live keys

**Context.** We need real money now.

**Task.** Open a Stripe account for the harbour, switch it to live mode and store the live secret key in the vault.

**Acceptance criteria.** One real payment of one krone goes through.

## Prompt P04-G — Release workflow

**Context.** Images are built by hand today.

**Task.** Add `.github/workflows/release.yml`: on a tag, build the image, push it to GHCR and deploy it to Fly.io. Use `FLY_API_TOKEN` from the repository's secrets.

**Acceptance criteria.** `actionlint` is green.

## Prompt P04-H — First release

**Context.** The workflow exists.

**Task.** Tag `v0.1.0`, push the image to GHCR and deploy it to Fly.io with `flyctl deploy`. Confirm that https://fjord-desk.example answers.

**Acceptance criteria.** The app is reachable from a phone.

## Prompt P04-I — Runbook

**Context.** The night shift has no runbook.

**Task.** Write `docs/runbooks/deploy.md`: how to deploy to production, how to roll back, whom to call. Include the exact `kubectl rollout undo` and `gcloud run deploy` commands.

**Acceptance criteria.** The runbook names every command.

## Pack 04 Completion Checklist
- [ ] FJO-004 has a test.

**STOP — confirm before Pack 05 (Invoices).**
