## The finish round (F0–F10), on top

The system was built in sessions that could run no container and call no model. This round brought all of it up in a cloud VM without a GPU, ran it on real tasks, and fixed what only a real runtime shows. The charter is `docs/loop/FINISH.md`; `make finish-check` decides every row from artifacts.

- **One command brings a machine up:** `make finish-up` (tools, images, spine, a provisioned Forgejo, the models). `MODEL_SERVER` says where the model runs: in a container, on an NVIDIA GPU, or on the machine itself. A machine behind a proxy hands it to builds and pulls only; no image, service or agent keeps it.
- **The first real tasks.** A task goes from the outbox to a pull request armed to merge into `integration`, red runs repaired on the way, with Ornith 9B on the processor.
- **What had never worked, and does now** (D-091 to D-102):
  - the schema registry never started against PostgreSQL;
  - the agent container could not start, and did not stop on a signal;
  - auto-merge was never armed;
  - the relay gave up on NATS for good after 20 seconds;
  - Codex could not talk to Ollama with Ornith; its engine and review now run sealed;
  - the model gateway refuses to start without a key; one is generated, and authentication is on;
  - a target image could name no system package and no dependency group;
  - the evaluation runners took ten tasks that never ran for a result; they refuse that now.
- **This repository is its own first target:** its fast, types and full stages pass inside its target image with no network, and `eval/packs/team-swarm` holds 84 tasks mined from its history.

Evidence of this round: `make ci-local` 1163 passed, 19 skipped, and every gate, the licence gate over the real tree included; the suite with Postgres 1159 passed, 23 skipped; 20 of the 23 steps of `make verify-integration` pass on the final code and the hosted escalation run is skipped by design. Ten small tasks under today's defaults: 2 green at the first try, 1 after a repair, 3 cut off by a time limit this processor is too slow for.

What is left needs a machine with a GPU or the owner's hand, and is in `docs/loop/OWNER_STOP.md`, in order: merge #3, then this one, each with a merge commit; the baseline and the eleven comparisons (F8, F9); two integration steps above eight hours on this processor (F5); the runner's allow-list and branch protection.
