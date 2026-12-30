# conventions/

Optional project-specific rules, referenced from `AGENTS.md`. Add one file
per area (e.g. `python.md`, `api.md`, `frontend.md`) with the concrete
conventions agents must follow when editing that part of the target repo.

`checks-profile.md` is different: it documents `.swarm/checks.toml`, the
file each target repository carries to declare how its changes are judged
(code-quality round Q5). `evaluation.md` is the operator's: how a default
changes — only on an `ADOPT` from `make compare` (code-quality round Q13).
`extensions.d/` registers the pieces that somebody added to the swarm, one
file per group; `make conformance` holds them to their kind (`docs/EXTENDING.md`).

These files are the operator's main steering surface: when an agent
produces work you would reject, encode the correction here (teacher, not
doer) instead of hand-fixing the code.
