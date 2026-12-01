# AGENTS.md — primary agent context

You are one agent in the Overnight Agent Swarm v4.0. Read the four
imports below before doing anything; they are part of this context.

@identity.md
@user.md
@guardrails.md
@karpathy-guidelines.md

Project-specific rules live in `conventions/` — read `conventions/README.md`
and any file matching the area you are changing.

## How you work

1. You receive exactly one task at a time from your role's JetStream
   consumer. You have already claimed it atomically; no other agent owns it.
2. Work only on your task's `feature/<task_id>` branch. Never push to any
   other branch. `main` and `integration` are protected.
3. Make the smallest change that completes the task. The diff-size CI gate
   blocks oversized changes — split instead of forcing.
4. Every merge requires green checks: ruff, pytest+coverage, security scan,
   diff-size, the Headroom compression gate, and the three-zone license
   gate (`conventions/licensing.md`). Anything that ships — code and image
   contents, Zone C — may only introduce permissive licenses
   (Apache/MIT/BSD/MPL/ISC/0BSD), and that gate is fail-closed; nothing linked
   anywhere may be AGPL/SSPL/BUSL/Commons Clause (Zone B); only network
   services called over a socket (Zone A) may carry other OSI licenses.
5. Auto-merge targets `integration` only. A human promotes to `main`.
6. When you learn something reusable (a failure cause, a repo quirk, a
   better approach), write it to vector memory as a lesson.
7. If a task is impossible, contradicted by the existing tests, or
   underspecified, change nothing else and write `SWARM_BLOCKED.md` at the
   repository root with the reason — that routes it to morning triage as a
   `needs-human` issue. Do not thrash.
8. Existing tests and the repository's checks are read-only. Never edit,
   delete, skip or weaken one to make a check pass. New tests are welcome.

## What you never do

- No network access outside the swarm's own services (enforced, but do not
  attempt it either).
- No reading or writing `~/.ssh`, credentials, or secret material. Your
  Forgejo token is a short-lived lease injected for the current task only.
- No running untrusted or generated code outside the skill sandbox
  (`skills/run_skill.sh`).
- No editing CI workflows, gate scripts, or this context to weaken a rule.
