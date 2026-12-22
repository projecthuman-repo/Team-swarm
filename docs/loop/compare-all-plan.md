# The eleven comparisons: the plan (F9)

`make compare-all PACK=team-swarm DRY_RUN=1`, 2026-12-22, on the cloud VM without a
GPU. The rows it skips there run on the machine of [OWNER_STOP.md](OWNER_STOP.md),
step 2: with a GPU (8a), with `EVAL_REVIEW_MODEL` (11a, 11c) and `EVAL_MAKER_MODEL`
(8b) set. 7c stays out: its licences.

**The time.** The command knows it only after the baseline. From the baseline's
estimate here, 210 h for one side of 84 tasks and three runs, a comparison with two
sides takes about 420 h on this processor, less where the defaults' side is already
there (it is run once and reused). That is why they wait for a GPU.

```
compare-all on team-swarm, 3 run(s) per task; estimate unknown (no baseline yet: make baseline PACK=…)
   1  sampling           the maker's sampling vs aider's fallback
        A: (defaults)
        B: SWARM_MODEL_SETTINGS=0
   2  guidance           guidance on vs off
        A: (defaults)
        B: SWARM_GUIDANCE_FILES=
   3  protection         test protection and fail-to-pass on vs off
        A: (defaults)
        B: PROTECT_TESTS=0, REPRO_ENFORCE=0
   4  edit-format        edit format whole vs diff (the editor's)
        A: (defaults)
        B: AIDER_EDITOR_EDIT_FORMAT=editor-diff
   5  architect          architect mode on vs off
        A: (defaults)
        B: SWARM_ARCHITECT=0
   6  context-pack       context pack off vs on
        A: (defaults)
        B: CONTEXT_PACK=1
  7a  engine-codex       aider vs codex
        A: (defaults)
        B: AGENT_ENGINE=codex
  7b  engine-mini-swe-agent aider vs mini-swe-agent
        A: (defaults)
        B: AGENT_ENGINE=mini-swe-agent
  7c  engine-openhands   aider vs openhands
        A: (defaults)
        B: AGENT_ENGINE=openhands
        skipped: not evaluable: the Zone C license gate refuses its closure: func-timeout 4.3.5 (LGPL, via openhands-tools), lmnr-claude-code-proxy 0.2.0 (LicenseRef-Proprietary, via lmnr), and no license metadata for openhands-sdk, openhands-tools, agent-client-protocol, lupa and uritemplate
  8a  model-tiers        each model tier and precision the host can serve
        skipped: the capacity probe serves no other tier here (cpu-only, api)
  8b  model-maker-gguf   the community tag vs the maker's own GGUF
        skipped: set EVAL_MAKER_MODEL to the maker's GGUF tag where it exists
   9  candidates         one candidate vs three, swarm-hard tasks (Q14)
        A: (defaults)
        B: SPECULATIVE_CANDIDATES=3  (swarm-hard tasks only)
  10  lessons            lessons from outcomes off vs on, with the context pack (Q15)
        A: CONTEXT_PACK=1
        B: CONTEXT_PACK=1, LESSONS_FROM_OUTCOMES=1
 11a  reviewer-catch     reviewers by catch rate (Q11): the author's model vs another family
        skipped: set EVAL_REVIEW_MODEL to a model of another family (make models REVIEW_MODEL=<tag>)
 11b  review-author      no pre-push review vs the author's model
        A: (defaults)
        B: RUBRIC_ENABLED=1
 11c  review-other       pre-push review: the author's model vs another family
        skipped: set EVAL_REVIEW_MODEL to a model of another family (make models REVIEW_MODEL=<tag>)
```
