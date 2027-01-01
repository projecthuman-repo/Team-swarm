"""The outline of a pack somebody wrote (lane B, second round, row B8): packs of an invented
ferry company in which each line says itself where it belongs, in every variation that was once
read wrongly.

A line ends with what it is: «1» text of the first prompt and of no other, «all» in the task of
every prompt, «for 1 2» in the tasks of the first two only, «people», «list» (the checklist),
«stop» (where a person is asked), «header»."""

import random
import re
import time

import pytest

from agent.packs import check, forms, layouts

TOLD = re.compile(r"«([^»]+)»\s*$")
RICH = ("**Context.** The pier has no light. «{n}»\n\n**Your task.** Write "
        "`pier/part_{n}.py`. «{n}»\n\n"
        "**Constraints.** No new library. «{n}»\n\n"
        "**Definition of done.** `tests/test_part_{n}.py` passes. «{n}»\n")  # fmt: skip
POOR = "Write `pier/part_{n}.py`. «{n}»\n"
PACK = "# Tern — Claude Code Prompt Pack\n\n"


def build(text: str) -> str:
    """`= heading` begins a prompt with little text in it, `== heading` one with four parts."""
    out, n = [], 0
    for line in text.strip("\n").split("\n"):
        if m := re.match(r"(==?) (.*)$", line):
            n += 1
            out += ["", m[2], "", (RICH if m[1] == "==" else POOR).format(n=n)]
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def wrong(text: str, numbers: list[str], pack) -> list[str]:
    """What was read otherwise than the lines say."""
    out = []
    if [p.number for p in pack.prompts] != numbers:
        return [f"prompts {[p.number for p in pack.prompts]}, not {numbers}"]
    places = layouts.places_of(pack)
    for i, line in enumerate(text.splitlines()):
        if not (m := TOLD.search(line)):
            continue
        said, line = m[1], line.strip()
        inside = [n for n, p in enumerate(pack.prompts, 1) if line in p.text]
        shared = [n for n, p in enumerate(pack.prompts, 1) if line in p.shared]
        everyone = line in pack.context
        if said.isdigit():
            good = places[i] == "prompt" and inside == [int(said)] and not shared and not everyone
        elif said == "all":
            good = places[i] == "shared" and not inside and (
                everyone or len(shared) == len(pack.prompts))  # fmt: skip
        elif said.startswith("for "):
            good = places[i] == "shared" and not everyone and not inside and shared == [
                int(x) for x in said[4:].split()]  # fmt: skip
        else:
            place = {"people": "people", "header": "header"}.get(said, "checklist")
            good = places[i] == place and not (inside or shared or everyone)
            if said == "stop":
                stops = " ".join([*(x.name for x in pack.holds.values()),
                                  pack.stop.name if pack.stop else ""])  # fmt: skip
                good = good and re.sub(r"\W", "", line)[:12] in re.sub(r"\W", "", stops)
        if not good:
            out.append(f"line {i + 1} is {places[i]}, in {inside}, shared by "
                       f"{'all' if everyone else shared}: {line}")  # fmt: skip
    return out


# name -> (the numbers, the pack)
CASES = {
    # a phase and what it says
    "the parts of a phase are not the end of the prompt before": ("1 2", PACK + """
## Phase 1 — Land

### Goal

A pier. «for 1»

== ### Prompt 1 — Pier

## Phase 2 — Sea

### Goal

A boat. «for 2»

### Exit criteria

It floats. «for 2»

== ### Prompt 2 — Boat"""),
    "phases on the level of their prompts": ("1 2 3", PACK + """
## Phase 1 — Land

Only `land/`. «for 1 2»

= ## Prompt 1 — Pier
= ## Prompt 2 — Hall

## Phase 2 — Sea

Only `sea/`. «for 3»

= ## Prompt 3 — Boat"""),
    "numbers that begin anew under phases of the same level": ("1/1 2/1 2/2", PACK + """
## Phase 1 — Land

= ## Prompt 1 — Pier

## Phase 2 — Sea

Only `sea/`. «for 2 3»

= ## Prompt 1 — Boat
= ## Prompt 2 — Crew"""),
    "numbers that begin anew under areas without a number": ("1/1 1/2 2/1", PACK + """
## Harbour

Only `land/`. «for 1 2»

== ### Prompt 1 — Pier
== ### Prompt 2 — Hall

## Status page

Only `web/`. «for 3»

== ### Prompt 1 — Uptime"""),
    "P1 and P2 are the phases of L01 and L02": ("L01 L02", PACK + """
## P1 — Land

Only `land/`. «for 1»

== ### L01 — Pier

## P2 — Sea

Only `sea/`. «for 2»

== ### L02 — Boat"""),
    "P1 is the phase of P1.1, with a goal of its own": ("P1.1 P1.2 P2.1", PACK + """
## P1 — Land

**Goal.** A pier one can stand on. «for 1 2»

== ### P1.1 — Pier
== ### P1.2 — Hall

## P2 — Sea

**Goal.** A boat. «for 3»

== ### P2.1 — Boat"""),
    "milestones M1 over M1.1": ("M1.1 M1.2 M2.1", PACK + """
## M1 — Land

= ### M1.1 — Pier
= ### M1.2 — Hall

## M2 — Sea

= ### M2.1 — Boat"""),
    "one prompt in each phase P1 and P2": ("1 2", PACK + """
## P1 — Land

Only `land/`. «for 1»

== ### Prompt 1 — Pier

## P2 — Sea

Only `sea/`. «for 2»

== ### Prompt 2 — Boat"""),
    "a constitution on the first level, phases below it": ("0 1 2", """
== # Prompt 0 — The constitution

## Phase 1 — Land

Only `land/`. «for 2»

== ### Prompt 1 — Pier

## Phase 2 — Sea

Only `sea/`. «for 3»

== ### Prompt 2 — Boat"""),
    # several packs in one file
    "two packs with rules of their own": ("1/1 1/2 2/1 2/2", """
# Pack 1 — Land

## Context

Only `land/`. «for 1 2»

= ## Prompt 1 — Pier
= ## Prompt 2 — Hall

# Pack 2 — Sea

## Context

Only `sea/`. «for 3 4»

## Constraints

No sails. «for 3 4»

= ## Prompt 1 — Boat
= ## Prompt 2 — Crew"""),
    "two swarm packs, each with its title": ("04-A 05-A", """
# TERN — Swarm Pack 04: Land

Only `land/`. «for 1»

== ## Prompt 04-A — Pier

# TERN — Swarm Pack 05: Sea

Only `sea/`. «for 2»

== ## Prompt 05-A — Boat"""),
    "two packs that each count their prompts": ("04/1 04/2 05/1 05/2", """
# TERN — Swarm Pack 04: Land

```yaml
pack: 04
prompts: 2
```

= ## Prompt 1 — Pier
= ## Prompt 2 — Hall

# TERN — Swarm Pack 05: Sea

```yaml
pack: 05
prompts: 2
```

= ## Prompt 1 — Boat
= ## Prompt 2 — Crew"""),
    # the title is no prompt
    "the title TERN-04": ("1 2", """
# TERN-04 — Land

Fares are cents. «all»

== ## Prompt 1 — Pier
== ## Prompt 2 — Hall"""),
    "the title P04 over 04-A": ("04-A 04-B", """
# P04 — Land

== ## 04-A — Pier
== ## 04-B — Hall"""),
    "the title P17 with its goal over P17.1": ("P17.1 P17.2", """
# P17 — The lost and found

**Goal.** What is found is given back. «all»

**Depends on:** pack 12. «all»

= ### P17.1 — Shelf
= ### P17.2 — Letter"""),
    "the title prompts-04": ("1 2", """
# prompts-04: land

Fares are cents. «all»

= ## Prompt 1 — Pier
= ## Prompt 2 — Hall"""),
    "a title that says status, audit and sequence": ("1 2", """
# Tern — audit of the status sequence, prompts

Fares are cents. «all»

= # Prompt 1 — Pier
= # Prompt 2 — Hall"""),
    # chapters that hold the prompts, or name them
    "the chapter PROMPTS": ("1 2", """
# Tern

## PROMPTS

One pull request each. «all»

== ### 1. Pier
== ### 2. Hall"""),
    "the chapter Prompt sequence over P1 to P3": ("P1 P2 P3", """
# Tern

## Prompt sequence

== ### P1 — Pier
== ### P2 — Hall
== ### P3 — Low-water lamp"""),
    "an overview that lists them": ("1 2", PACK + """
## The prompts at a glance

### Prompt 1 — Pier

Half a day. «people»

### Prompt 2 — Hall

A day. «people»

## The prompts

== ### Prompt 1 — Pier
== ### Prompt 2 — Hall"""),
    "prompts 2.1 and 2.2 in 2, which says nothing": ("1 2.1 2.2", PACK + """
= ## Prompt 1 — Pier

## Prompt 2 — Hall

= ### Prompt 2.1 — Walls
= ### Prompt 2.2 — Roof"""),
    "Prompts 2.1 in the chapter 2. Prompts": ("2.1 2.2", """
# Tern

## 1. Background

The pier is old. «all»

## 2. Prompts

== ### 2.1 Pier
== ### 2.2 Hall"""),
    "a chapter of a plan whose packs have free text": ("T9-00 T9-01", """
# Tern

## 1. Why

Fog. «people»

## 2. What

Ferries. «people»

## 3. Who

Us. «people»

## 4. Where

Here. «people»

## 5. When

Soon. «people»

## 10. Prompt pack

One pull request each. «all»

= ### Pack T9-00 — Lane
= ### Pack T9-01 — Night"""),
    # chapters that are no prompts though they have numbers
    "decisions and questions before the prompts": ("T01 T02", PACK + """
## D1 — One pier

There is one. «all»

## Q1 — Which lamp?

Ask at the pier. «all»

== ## T01 — Pier
== ## T02 — Hall

## Open questions

### Q2 — Which bell?

Nobody knows. «people»"""),
    "requirements and stories": ("1 2", PACK + """
## R1 — Fares are cents

No fractions. «all»

## US-01 — A traveller buys a ticket

At the desk. «all»

## ADR-0007 — One desk

There is one. «all»

= ## Prompt 1 — Pier
= ## Prompt 2 — Hall"""),
    "ranks of an audit": ("1 2", PACK + """
## Gap audit

### P0 — Blockers

No pier. «people»

### P1 — High

No hall. «people»

= ## Prompt 1 — Pier
= ## Prompt 2 — Hall"""),
    "P3 whose title begins like a rank": ("P1 P2 P3 P4", PACK + """
= ## P1 — Pier
= ## P2 — Hall
= ## P3 — Low-water lamp
= ## P4 — High tide board"""),
    # numbers that are a little different
    "a letter behind one number": ("T01 T02 T02b T03", PACK + """
== ## T01 — Pier
== ## T02 — Hall
== ## T02b — Hall, again
== ## T03 — Boat"""),
    "one a level lower under a phase": ("T01 T02 T03", PACK + """
== ## T01 — Pier
== ## T02 — Hall

## Phase 2 — Sea

Only `sea/`. «for 3»

== ### T03 — Boat"""),
    "three series among each other": ("DB1 API1 WEB1 AUTH1", PACK + """
== ## DB1 — Tables
== ## API1 — Fares
== ## WEB1 — Page
== ## AUTH1 — Crew"""),
    "2 bis": ("1 2 2-bis 3", PACK + """
= ## Prompt 1 — Pier
= ## Prompt 2 — Hall
= ## Prompt 2 bis — Hall, again
= ## Prompt 3 — Boat"""),
    "one without a number, and the last": ("1 2 3 4", PACK + """
= ## Prompt 1 — Pier
= ## Prompt 2 — Hall
= ## Prompt — Sweep the floor
= ## Final prompt — Open the pier"""),
    "none has a number": ("1 2", PACK + """
= ### Prompt: Pier
= ### Prompt: Hall"""),
    "another word before the word": ("1 2 3", PACK + """
= ## Claude Code Prompt 1
= ### Backend · Prompt 2
= ### [BE] Prompt 3"""),
    "chapters counted 1 to 4, of which two are prompts": ("2 3", PACK + """
## 1. Background

The pier is old. «all»

== ## 2. Pier
== ## 3. Hall

## 4. Glossary

A pier is a pier. «people»"""),
    "tasks with steps": ("1 2", """
# TERN-04 — Claude Code prompts

== ## Task 1 — Pier

### Step 1.1 — Poles

Four. «1»

### Step 1.2 — Planks

Forty. «1»

== ## Task 2 — Hall"""),
    # in front of the prompts
    "chapters whose names only sound like notes for people": ("1", PACK + """
## Audit log

Each row is written once. «all»

## Audit trail

Kept a year. «all»

## Status codes

404 is no berth. «all»

## Coding standards

Two spaces. «all»

## Before you start

Read this twice. «all»

### Standing rules for every prompt

No force push. «all»

= ## Prompt 1 — Pier"""),
    "contents, and text below the list": ("1", """
# Tern — prompts

## Contents

- [one](#one)
- [two](#two)

Fares are cents. «all»

= ## Prompt 1 — Pier"""),
    "front matter that is no header of a pack": ("1", """
---
author: Mira «header»
status: draft
---

# Tern — prompts

Fares are cents. «all»

= ## Prompt 1 — Pier"""),
    # behind the prompts
    "two closing chapters with ordinary names": ("1 2", PACK + """
== ## Prompt 1 — Pier
== ## Prompt 2 — Hall

## Pack Completion Checklist

- [ ] The lamp burns. «list»

**STOP — confirm before Pack 05 (Sea).** «stop»

## Notes

Fog. «people»

## References

A book. «people»"""),
    "what holds for all stands below the last": ("1 2", PACK + """
= ## Prompt 1 — Pier
= ## Prompt 2 — Hall

## Definition of done

The gates are green. «all»

## Rules for all prompts

No force push. «all»"""),
    "how to run them, below prompts of the first level": ("1 2", """
# Tern — prompts

= # Prompt 1 — Pier
= # Prompt 2 — Hall

## How to run this pack

Paste them. «people»

## Appendix

Fog. «people»"""),
    "a retrospective is for people, a plan in a prompt is the prompt's": ("1 2", PACK + """
## Phase 1 — Land

= ### Prompt 1 — Pier

#### Phase 1 — plan

Poles first. «1»

### Phase 1 retrospective

What went well? «people»

## Phase 2 — Sea

= ### Prompt 2 — Boat"""),
    # in a prompt
    "a chapter on the level of the prompts between two of them": ("1 2 3", PACK + """
= ## Prompt 1 — Pier
= ## Prompt 2 — Hall

## Constraints

The hall has no stove. «2»

= ## Prompt 3 — Boat"""),
    "a checklist in each prompt": ("1 2", PACK + """
= ## Prompt 1 — Pier

### Completion checklist

- [ ] It holds. «1»

### Commit

`feat: pier` «1»

= ## Prompt 2 — Hall

### Completion checklist

- [ ] It is dry. «2»

### Commit

`feat: hall` «2»"""),
    "STOP in the middle of a prompt and in its lists": ("1 2", PACK + """
= ## Prompt 1 — Pier

**STOP and show me the plan before you write a file.** «1»

Then write it. «1»

**STOP conditions.** «1»

- a red test you did not write «1»
- STOP before a migration; the owner decides «1»

= ## Prompt 2 — Hall

**STOP and ask if** the pier is wet. «2»"""),
    "STOP with a paragraph below it before a phase": ("1 2", PACK + """
## Phase 1 — Land

= ### Prompt 1 — Pier

**STOP — confirm before Phase 2.** «stop»

Walk on the pier with Mira. «list»

## Phase 2 — Sea

= ### Prompt 2 — Boat"""),
    "a chapter that is a gate": ("1 2", PACK + """
## Phase 1 — Land

= ### Prompt 1 — Pier

## 2. Stop gate — I look at the pier

Wait for my yes. «list»

## Phase 2 — Sea

= ### Prompt 2 — Boat"""),
    "a prompt speaks of another": ("1 2", PACK + """
= ## Prompt 1 — Pier

**Prompt 1 must be merged before this one ends.** «1»

= ## Prompt 2 — Hall

### Prompt 1 — what it left for you

A pier. «2»

### Notes for Prompt 04-A

None. «2»"""),
    "a file that a prompt writes has a Prompt 3 in it": ("1 2", PACK + """
= ## Prompt 1 — Pier
= ## Prompt 2 — The guide

```markdown
# Guide

## Prompt 3 — how one is written

Like this. «2»
```"""),
    # a number says which are the prompts, and which are the phases over them or the steps in them
    "phases P1 and P2 over 1.1": ("1.1 1.2 2.1", PACK + """
## P1 — Land

Only `land/`. «for 1 2»

== ### 1.1 — Pier
== ### 1.2 — Hall

## P2 — Sea

== ### 2.1 — Boat"""),
    "milestones over tasks": ("1.1 1.2 2.1", PACK + """
## M1 — Land

== ### Task 1.1 — Pier
== ### Task 1.2 — Hall

## M2 — Sea

== ### Task 2.1 — Boat"""),
    "phases over prompts in bold": ("1.1 1.2 2.1", PACK + """
## P1 — Land

== **Prompt 1.1 — Pier**
== **Prompt 1.2 — Hall**

## P2 — Sea

== **Prompt 2.1 — Boat**"""),
    "chapters over 1.1": ("1.1 1.2 2.1", PACK + """
## 1. Land

Only `land/`. «for 1 2»

== ### 1.1 Pier
== ### 1.2 Hall

## 2. Sea

== ### 2.1 Boat"""),
    "chapters that are phases, over 2.1": ("2.1 2.2 3.1", PACK + """
## 1. Overview

Boats. «all»

## 2. Phase 1 — Land

Only `land/`. «for 1 2»

== ### 2.1 Pier
== ### 2.2 Hall

## 3. Phase 2 — Sea

== ### 3.1 Boat"""),
    "the chapter Prompts over phases": ("1.1 1.2 2.1", """
# Tern — Plan

## 2. Prompts

### Phase 1 — Land

== #### 1.1 Pier
== #### 1.2 Hall

### Phase 2 — Sea

== #### 2.1 Boat"""),
    "the chapter Prompts over areas, none with a number": ("1 2 3", """
# Tern — Plan

## 2. Prompts

### Land

== #### The pier
== #### The hall

### Sea

== #### The boat"""),
    "steps in tasks and in P1.1": ("P1.1 P1.2", PACK + """
== ## P1.1 — Pier

### 1. Drive the piles

**Verify.** They stand. «1»

### 2. Lay the planks

**Verify.** They lie. «1»

== ## P1.2 — Hall"""),
    "a dash is missing": ("L01 L02 L03", PACK + """
## Phase 1

== ### L01 Pier
== ### L02 Hall

## Phase 2

== ### L03 Boat"""),
    "P1.1 without a dash": ("P1.1 P1.2", PACK + """
== ## P1.1 Pier
== ## P1.2 Hall"""),
    "the word and no dash": ("0 1 2", """
== # Prompt 0 The constitution
== ## Prompt 1 Pier
== ## Prompt 2 Hall"""),
    # lists of a plan
    "epics before the chapter of prompts": ("7.1 7.2", """
# Tern — Development plan

## 2. Epics

### E1 — Land

**Goal.** A pier. «people»

**Deliverables.** Planks. «people»

### E2 — Sea

**Goal.** A boat. «people»

**Deliverables.** Oars. «people»

## 3. Risks

Fog. «people»

## 7. Prompt Pack

== ### 7.1 Pier
== ### 7.2 Boat"""),
    "stories before the chapter of prompts": ("4.1 4.2", """
# Tern — Build plan with prompts

## 1. User stories

### US-01 — Cross

**Acceptance criteria.** I am across. «people»

### US-02 — Return

**Acceptance criteria.** I am back. «people»

## 4. Prompts

== ### 4.1 Pier
== ### 4.2 Boat"""),
    "findings P0.1 of an audit": ("P1.1 P1.2", PACK + """
## Gap audit

### P0.1 — No light

**Risks.** Dark. «people»

## Phase 1 — Land

== ### P1.1 — Pier
== ### P1.2 — Hall"""),
    # letters of a lane
    "lanes A and B": ("A1 A2 B1", PACK + """
## Lane A — Land

Only `land/`. «for 1 2»

== ### A1 — Pier
== ### A2 — Hall

## Lane B — Sea

== ### B1 — Boat"""),
    "workstreams R and S": ("R1 R2 S1", PACK + """
## Workstream R — Readers

== ### R1 — Pier
== ### R2 — Hall

## Workstream S — Sea

== ### S1 — Boat"""),
    "days of a week": ("W1D1 W1D2 W2D1", PACK + """
## Week 1

= ### Prompt W1D1 — Pier
= ### Prompt W1D2 — Hall

## Week 2

= ### Prompt W2D1 — Boat"""),
    # the word, and other words around it
    "a name before the word": ("1 2 3", PACK + """
== ## Prompt 1 — Pier
== ## The hall (of wood) — Prompt 2 — Walls
== ## Prompt 3 — Boat"""),
    "the word behind each name": ("1 2", PACK + """
== ## The pier (Prompt 1)
== ## A hall with one door — Prompt 2"""),
    "brackets, links and marks": ("1 2 3 4", PACK + """
== ## [Prompt 1] Pier
== ## [Prompt 2 — Hall](hall.md)
== ## Prompt (3) — Boat
== ## [S] Prompt ID 4 — Oars"""),
    "a session's prompt": ("1 2", PACK + """
== ## Session 1 prompt — Pier
== ## Session 2 prompt — Hall"""),
    "a range over its prompts": ("1 2 3 4", PACK + """
## Prompt 1–2 — Land

Only `land/`. «for 1 2»

== ### Prompt 1 — Pier
== ### Prompt 2 — Hall

## Prompt 3–4 — Sea

Only `sea/`. «for 3 4»

== ### Prompt 3 — Boat
== ### Prompt 4 — Oars"""),
    # looks like one, and is none
    "a template": ("1 2", PACK + """
## Prompt template

### Prompt N — Title

**Your task.** … «people»

== ## Prompt 1 — Pier
== ## Prompt 2 — Hall"""),
    "an overview with other titles": ("1 2", PACK + """
## The prompts in short

### Prompt 1 — Pier (S)

It builds a pier. «people»

Takes a day. «people»

### Prompt 2 — Hall (M)

It builds a hall. «people»

Takes a week. «people»

## The prompts

== ### Prompt 1 — Pier
== ### Prompt 2 — Hall"""),
    "an old version": ("1 2", PACK + """
== ## Prompt 1 — Pier
== ## Prompt 2 — Hall

## Appendix — superseded

### Prompt 1 — Pier (v1, do not run)

Of stone. «people»"""),
    "one that was withdrawn": ("1 3", PACK + """
== ## Prompt 1 — Pier

## Prompt 2 — Hall (withdrawn)

== ## Prompt 3 — Boat"""),
    # the text
    "sections above their pack, one of which sounds like a note": ("K9-00 K9-01", """
# Tern — Development plan

## 1. Why

Fog. «people»

## 2. What

A bell. «people»

## 10. Prompt Pack for Agentic Swarm

One pull request each. «all»

### Pack K9-00 Bell

## Context

A pier. «1»

## Usage

Pull. «1»

## Acceptance Criteria

It rings. «1»

### Pack K9-01 Rope

## Context

A bell. «2»

## Status

New. «2»

## Acceptance Criteria

It holds. «2»

## 11. Budget for the year

A rope. «people»

## 12. Risks

Fog. «people»"""),
    "open questions in each prompt": ("1 2", PACK + """
## Prompt 1 — Pier

## Context

Water. «1»

## Open questions

How deep? «1»

## Verification

It stands. «1»

## Prompt 2 — Hall

## Context

Land. «2»

## Open questions

How wide? «2»

## Verification

It is dry. «2»"""),
    "STOP in a prompt that goes on": ("1 2", PACK + """
== ## Prompt 1 — Move the boats

**STOP before phase 2 of the move and show me the count.** «1»

Then sink the old pier. «1»

**Rollback.** None. «1»

== ## Prompt 2 — Hall"""),
    "what each phase ends with": ("1.1 1.2 2.1 2.2", PACK + """
## Phase 1 — Land

== ### Prompt 1.1 — Pier
== ### Prompt 1.2 — Hall

### Exit criteria

The owner walks on it. «people»

## Phase 2 — Sea

== ### Prompt 2.1 — Boat
== ### Prompt 2.2 — Oars

### Exit criteria

The owner is wet. «people»"""),
    "what a person does between two prompts": ("1 2 3", PACK + """
== ## Prompt 1 — Pier

## Checkpoint

Walk on it yourself. «stop»

== ## Prompt 2 — Hall

## ✋ Manual step: rent the crane

Pay the bill. «stop»

== ## Prompt 3 — Boat"""),
    "phases in bold": ("1 2 3", PACK + """
**PHASE 1 — Land**

Only `land/`. «for 1 2»

== ### Prompt 1 — Pier
== ### Prompt 2 — Hall

**PHASE 2 — Sea**

Only `sea/`. «for 3»

== ### Prompt 3 — Boat"""),
    "rules under names that sound like notes": ("1", PACK + """
## How you work

Tests first. «all»

## Notes for the agent

Never push. «all»

## Running the tests

`make unit`. «all»

## Audit requirements

Each crossing is a row. «all»

## How to use this pack

Paste. «people»

= ## Prompt 1 — Pier"""),
    "a plan before the prompts, in one file": ("1 2", PACK + """
# Part I — Plan

## Risk register

Fog. «people»

# Part II — Prompts

== ## Prompt 1 — Pier
== ## Prompt 2 — Hall"""),
    "compact, in bold, under chapters": ("P17.1 P17.2", PACK + """
## Contract

Nothing is thrown away. «all»

## The work

**P17.1 — Search**

A search. **Done when:** a hat is found. «1»

**P17.2 — Letter**

A letter. **Done when:** it is sent. «2»"""),
    # what the second reader of this row found
    "each pack of a file has rules of its own": ("1/1 2/1", """# Pack 1 — Land

## STANDING INSTRUCTIONS (paste once; governs every prompt in this pack)

No tar. «for 1»

= ## Prompt 1 — Pier

# Pack 2 — Sea

## STANDING INSTRUCTIONS (paste once; governs every prompt in this pack)

Tar. «for 2»

= ## Prompt 1 — Boat"""),
    "a phase has rules for every prompt of it": ("1 2 3", PACK + """
## Phase 1 — Land

### Standing instructions for phase 1

Dry hands. «for 1»

= ### Prompt 1 — Pier

## Phase 2 — Sea

### Constraints (all prompts)

Wet hands. «for 2 3»

= ### Prompt 2 — Boat

= ### Prompt 3 — Net"""),
    "a phase speaks for the whole pack where it says so": ("1 2", PACK + """
## Phase 1 — Land

### Standing instructions (every prompt in this pack)

No tar. «all»

= ### Prompt 1 — Pier

## Phase 2 — Sea

= ### Prompt 2 — Boat"""),
    "a bare block in a block": ("1 2", PACK + """
## Prompt 1 — Pier

```text
You build a pier. «1»

Run:

```
# install the tools «1»
make one
```

Then write it down. «1»
```

## Prompt 2 — Boat

Write a boat. «2»"""),
    "phases in underlined headings": ("1 2", """Tern — Claude Code Prompt Pack
===

Phase 1 — Land
---

Dry. «for 1»

= ### Prompt 1 — Pier

Phase 2 — Sea
---

Wet. «for 2»

= ### Prompt 2 — Boat

How to run this pack
---

By hand. «people»"""),
    "phases in bold with words behind them": ("1 2", PACK + """
**Phase 1 — Land** (week 1)

Dry. «for 1»

= ## Prompt 1 — Pier

**Phase 2 — Sea** — the wet part

Wet. «for 2»

= ## Prompt 2 — Boat"""),
    "the last words of a prompt say when to stop": ("1 2 3", PACK + """
= ## Prompt 1 — Pier

**STOP:** if the pier exists, ask the owner. «1»

= ## Prompt 2 — Boat

STOP. Nobody but the owner may sink a boat. «2»

= ## Prompt 3 — Net

STOP — a person must approve any change of the mesh. «3»"""),
    "packs of a lane under a title alone": ("L9-00 L9-01", """# Swarm packs

## Rules

No tar. «all»

## Pack L9-00 — Pier

### Objective

A pier. «1»

## Pack L9-01 — Boat

### Objective

A boat. «2»

## Notes

Fog. «people»"""),
    "letters behind a number": ("1-API 1-UI 04-Z 04-AA", PACK + """
= ## Prompt 1-API — Pier

= ## Prompt 1-UI — Boat

= ## Prompt 04-Z — Net

= ## Prompt 04-AA — Oar"""),
    "a word of a rule in a note at the end": ("1 2", PACK + """
= ## Prompt 1 — Pier

= ## Prompt 2 — Boat

## Global rollout

In May. «people»

## Standing meetings

On Mondays. «people»

## Contract and invoicing

By post. «people»"""),
    "what follows a phase of one prompt": ("1 2", PACK + """
## Phase 1 — Land

= ### Prompt 1 — Pier

### After this phase

Ask the harbour. «people»

## Phase 2 — Sea

= ### Prompt 2 — Boat

### After this phase

Ask the sea. «people»"""),
    "one prompt with a line of its own above its parts": ("1", PACK + """
## Prompt 1 — Pier

Read docs/pier.md first. «1»

## Task

Build it. «1»

## Acceptance criteria

It stands. «1»"""),
    "stars and lines around a heading": ("1 2", PACK + """
= ## *Prompt 1* — Pier

= ## _Prompt 2_ — Boat"""),
    "the hyphen of a word processor, and a number in French": ("04-A 04-B 3", PACK + """
= ## Prompt 04\u2011A — Pier

= ## Prompt\u00a004\u2011B — Boat

= ## Prompt n° 3 : Net"""),
    "a number and a count in the title": ("1 2 3", PACK + """
= ## Prompt 1 — Pier

= ## Prompt 2 — Boat

= ## Prompt 3 – 5 kinds of fish"""),
    "headings that speak of a prompt": ("1 2", PACK + """
= ## Prompt 1 — Pier

## Review: Prompt 1 — what to look at

The piles. «stop»

= ## Prompt 2 — Boat

## Appendix: Prompt 2 — the older wording

A raft. «people»"""),
    "how much memory it uses is for the model": ("1 2", PACK + """
## Memory usage

Below 1 GB. «all»

= ## Prompt 1 — Pier

= ## Prompt 2 — Boat"""),
}  # fmt: skip


@pytest.mark.parametrize("name", CASES)
def test_every_line_is_where_it_says(name):
    numbers, text = CASES[name]
    text = build(text)
    pack = forms.read("a.md", text, strict=False)
    assert wrong(text, numbers.split(), pack) == []
    assert not [p for p in pack.problems if "depends" not in p.message]
    assert sum(layouts.ledger(pack).values()) == sum(1 for x in text.splitlines() if x.strip())


HEADING = re.compile(r"^(#{1,5})( .*)$")


def _outside(text: str, change) -> str:
    out, fence = [], False
    for line in text.split("\n"):
        fence ^= line.startswith("```")
        out.append(line if fence or line.startswith("```") else change(line))
    return "\n".join(out)


WAYS = {
    "a level lower": lambda x: "#" + x if HEADING.match(x) else x,
    "with a hyphen": lambda x: x.replace(" — ", " - ") if HEADING.match(x) else x,
    "with a short dash": lambda x: x.replace(" — ", " – ") if HEADING.match(x) else x,
    "in bold": lambda x: re.sub(r"^(#+) (.*)$", r"\1 **\2**", x),
    "closed": lambda x: x + " " + m[1] if (m := HEADING.match(x)) else x,
    "with a sign": lambda x: re.sub(r"^(#+) ", r"\1 🧭 ", x),
}


@pytest.mark.parametrize("way", WAYS)
def test_another_way_to_write_a_heading_changes_nothing(way):
    for name, (numbers, text) in CASES.items():
        text = _outside(build(text), WAYS[way])
        pack = forms.read("a.md", text, strict=False)
        assert wrong(text, numbers.split(), pack) == [], name


# --- what is refused ----------------------------------------------------------------------------


@pytest.mark.parametrize("text, said", [
    # a fence that is left open swallows prompts, whatever they are called
    (PACK + "## P1.1 — Pier\n\n**Your task.** Do it.\n\n```bash\nmake\n\n## P1.2 — "
            "Hall\n\nDo it.\n",
     "this fence is never closed, and prompts stand below it"),
    (PACK + "## Phase 1\n\n### Prompt 1 — Pier\n\n```bash\nmake\n\n## Phase 2\n\n### Prompt "
            "2 — Hall\n"
     "\n```text\nDo it.\n```\n\n### Prompt 3 — Boat\n\nDo it.\n", "is the block above it closed?"),
    (PACK + "```markdown\n## Prompt 1 — Pier\n\nDo it.\n\n## Prompt 2 — Hall\n\nDo it.\n```\n",
     "the headings of the prompts stand in a fenced block"),
    # one of them is in a prompt, and is not the next
    (PACK + "## Prompt 1 — Pier\n\nDo it.\n\n### Prompt 7 — Boat\n\nDo it.\n",
     "stands in prompt 1 and is not the next one"),
    # numbered like the next one, and in the one before
    (PACK + "## 7. Prompts\n\n### 7.1 Pier\n\n**Task.** Do it.\n\n#### 7.2 Hall\n\n**Task.** Do "
            "it.\n\n### 7.3 Boat\n\n**Task.** Do it.\n", "is numbered like the prompt after 7.1"),
    (PACK + "## Task 1 — Pier\n\n**Context.** A.\n\n**Task.** B.\n\n**Tests.** C.\n\n## Prompt 2 — "
            "Hall\n\nDo it.\n", "stands among the prompts and is not called one"),
    (PACK + "## Prompt 1–2 — Land\n\nDo it.\n\n## Prompt 3 — Boat\n\nDo it.\n",
     "names a range of prompts and holds none of them"),
    (PACK + "## P1 — Land\n\nOnly the pier.\n\n### 1.1 — Piles\n\nDrive them.\n\n"
            "### 1.2 — Planks\n\nLay them.\n", "is it the prompt, or are they?"),
    ("# Tern — Plan\n\n## 1. Epics\n\n### E1 — Land\n\n**Goal.** A.\n\n**Deliverables.** B.\n\n"
     "### E2 — Sea\n\n**Goal.** B.\n\n**Deliverables.** C.\n\n## 2. Prompts\n\n"
     + "Write a pier.\n\n" * 9, "holds no heading that names a prompt"),
    ("# Tern — Plan\n\n## 1. Why\n\nFog.\n\n## 2. Prompts\n\nWrite a pier.\n",
     "reads like the chapter of the prompts"),
    # each ## of a plain pack is a prompt, and a register of risks is none
    ("# Tern\n\n## Risk register\n\nFog.\n\n## Pier\n\nWrite it.\n",
     "reads like a note for people"),
    # named in a way that nobody understands
    ("# Tern\n\n## Here begins prompt 3 of the pier\n\nDo it.\n", "speaks of a prompt and "
                                                                  "it is not clear"),
])  # fmt: skip
def test_no_prompt_is_lost_in_silence(text, said):
    pack = forms.read("a.md", text, strict=False)
    assert any(said in p.message for p in pack.problems), pack.problems


def test_what_is_numbered_and_is_no_prompt_is_named():
    pack = forms.read("a.md", build(CASES["requirements and stories"][1]), strict=False)
    assert any("numbered, and no prompt: “R1 — Fares are cents”" in n.message for n in pack.notes)


@pytest.mark.parametrize("letter", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
def test_a_pack_in_a_plan_has_any_letter(letter):
    """`Pack F9-01`: that F1 may be a feature elsewhere says nothing about it."""
    text = "# Tern — Plan\n\n## 1. Why\n\nFog.\n\n## 10. Prompt Pack for a Swarm\n\n" + "".join(
        f"### Pack {letter}9-0{n} — Part {n}\n\n## Context\n\nA.\n\n## Objective\n\nPart {n}.\n\n"
        for n in range(4))  # fmt: skip
    for way in ("### Pack", "### ✅ Pack", "### [S] Pack", "### Prompt"):
        pack = forms.read("a.md", text.replace("### Pack", way), strict=False)
        assert [p.number for p in pack.prompts] == [f"{letter}9-0{n}" for n in range(4)]
        assert [p.text.splitlines()[-1] for p in pack.prompts] == [f"Part {n}." for n in range(4)]


@pytest.mark.parametrize("text, line", [
    (PACK + "## Prompt 1 — Pier\n\nDo it.\n\n## T1 — Net\n\n**Context.** A.\n\n**Task.** B.\n\n"
            "## Prompt 2 — Boat\n\nDo it.\n", 7),
])  # fmt: skip
def test_what_stands_among_the_prompts_and_has_their_parts_is_asked_about(text, line):
    pack = forms.read("a.md", text, strict=False)
    assert [(p.line, "is not called one: is it one?" in p.message) for p in pack.problems] == [
        (line, True)]  # fmt: skip


def test_what_stands_between_two_prompts_without_a_part_of_one_is_asked_about():
    part = "**Context.** A.\n\n**Task.** B.\n\n"
    text = PACK + "## The work\n\n" + "".join(
        f"### {n}. Pile {n}\n\n{part if n != 3 else 'Fog.' + chr(10) * 2}"
        for n in range(1, 6)) + "## Notes\n\nx\n"  # fmt: skip
    pack = forms.read("a.md", text, strict=False)
    assert [p.number for p in pack.prompts] == [str(n) for n in range(1, 6)]
    assert any("“3. Pile 3” stands between two prompts and has nothing a prompt has"
               in n.message for n in (*pack.notes, *pack.problems))  # fmt: skip


def test_the_numbers_of_a_second_pack_belong_to_the_series():
    text = ("# Tern packs\n\n# Pack 1 — Land\n\n## Prompt 1.1 — A\n\nr\n\n"
            "# Pack 2 — Sea\n\n## P2.1 — B\n\nr\n")  # fmt: skip
    pack = forms.read("a.md", text, strict=False)
    assert [p.number for p in pack.prompts] == ["1.1", "P2.1"]


def test_a_thousand_prompts_are_read_in_a_moment():
    for name in ("L{}", "Prompt {}"):
        text = PACK + "".join(f"### {name.format(n)} — F{n}\n\nDo it.\n\n" for n in range(1, 1001))
        began = time.monotonic()
        pack = forms.read("a.md", text, strict=False)
        assert len(pack.prompts) == 1000 and time.monotonic() - began < 5


def test_a_prompt_without_a_number_is_named():
    pack = forms.read("a.md", PACK + "## Kickoff prompt\n\n```text\nRead it all.\n```\n\n"
                                     "## Prompt 1 — Pier\n\nWrite it.\n", strict=False)  # fmt: skip
    assert any("“Kickoff prompt” has no number: it is not run" in n.message for n in pack.notes)


def test_no_file_breaks_the_reader_or_its_count_of_lines():
    """Lines of the packs above dropped, doubled, moved and cut: every line still has one place."""
    rnd = random.Random(4)
    more = ["```", "~~~", "---", "<!--", "-->", "# Prompt", "## P1 — x", "===",
    "**STOP — before Pack 9**",
            "```yaml", "pack: 04", "**Prompt 9 — z**", "| a |", "## Phase 2 — y", ""]  # fmt: skip
    packs = [build(text) for _, text in CASES.values()]
    for _ in range(1500):
        lines = rnd.choice(packs).splitlines()
        for _ in range(rnd.randint(1, 6)):
            i = rnd.randrange(len(lines))
            how = rnd.randrange(5)
            if how == 0 and len(lines) > 5:
                del lines[i : i + 3]
            elif how == 1:
                lines.insert(i, rnd.choice(lines))
            elif how == 2:
                lines.insert(i, rnd.choice(more))
            elif how == 3:
                lines[i] = lines[i][: rnd.randrange(len(lines[i]) + 1)]
            else:
                lines[i] = rnd.choice(["#", "> ", "- ", "  "]) + lines[i]
        text = "\n".join(lines)
        pack = forms.read("a.md", text, strict=rnd.random() < 0.5)
        check.report(pack, None)
        if text.strip():
            assert sum(layouts.ledger(pack).values()) == sum(1 for x in lines if x.strip()), text
