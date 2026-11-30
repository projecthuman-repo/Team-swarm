# AGENTS.md — the shared cross-tool constitution (v4.2 T7.5)

`AGENTS.md` is an open, cross-tool convention (8+ tools). In this swarm it
is the single constitution that governs every engine identically:

- **aider** reads it and the four imports as `--read` files, by absolute
  path, which the sandbox passes on every run (code-quality round Q2,
  `SWARM_GUIDANCE_FILES`; set it empty for none). `.aider.conf.yml`'s
  `read:` is not what does it: aider looks for that file in the cloned
  repository and the home directory, never in `/app`. The target
  repository's own `AGENTS.md` is read too when its base commit has one.
- **Codex** reads project instructions from `AGENTS.override.md` /
  `AGENTS.md` at the project root (`AGENT_ENGINE=codex`); the sandbox writes
  the same files, then the target's own `AGENTS.md`, to an untracked,
  git-excluded `AGENTS.override.md` in the clone (the override shadows
  `AGENTS.md` in Codex's lookup).
- **the API-fallback lane** (Claude Agent SDK escalation) is handed the
  same file as context.

## The contract

1. **One file, one behavior.** A change to how agents behave goes in
   `AGENTS.md` (or an import / `conventions/` file it references), never
   in per-engine config. If two engines behave differently on the same
   task, the fix is here, not in a wrapper.
2. **Size cap.** Keep `AGENTS.md` **≤ 32 KiB** — Codex's
   `project_doc_max_bytes` default. Beyond that Codex truncates and the
   constitution diverges across engines. `make agents-md-check` (and the
   CI gate) enforce this; the sandbox gives an engine the guidance files
   only while their total stays within 32 KiB (a file that would pass it
   is left out, with a warning).
3. **Imports stay small.** `identity.md`, `user.md`, `guardrails.md`,
   `karpathy-guidelines.md` are imported; detailed area rules live in
   `conventions/` and are pulled in as needed, not inlined.

## Verify

`make agents-md-check` passes (file ≤ 32 KiB); the same `AGENTS.md`
produces the same behavior on an aider run and a Codex run of a fixture
task (T7.5 acceptance).
