# Tern — swarm prompts for the ticket machine

## How to use
One prompt, one session. Copy the block.

## Prompt 1 of 2 — The coin slot

**For you:** needs nothing but the repository.

```text
TASK: The coin slot counts coins.
REPO: tern
BRANCH: feat/coin-slot
DEPENDS ON: nothing

CONTEXT
The machine has a screen and no slot.

SCOPE LOCK
machine/slot.py
tests/test_slot.py

PRE-FLIGHT
git status is clean.

IMPLEMENT
1. Slot.insert(coin)
2. Slot.total()

GUARDRAILS
Never round.

ACCEPTANCE
tests/test_slot.py::test_the_slot_counts passes

VERIFY
pytest tests/test_slot.py

FINISH
Commit, push the branch and open a pull request.
```

## Prompt 2 of 2 — The receipt

**For you:** look at a printed one.

```text
TASK: The machine prints a receipt.
REPO: tern
BRANCH: feat/receipt
DEPENDS ON: Prompt 1

CONTEXT
The slot counts.

SCOPE LOCK
machine/receipt.py

IMPLEMENT
1. receipt(slot) gives a text.

ACCEPTANCE
tests/test_receipt.py::test_a_receipt_has_a_sum passes

VERIFY
pytest tests/test_receipt.py

FINISH
Commit, push the branch and open a pull request.
```
