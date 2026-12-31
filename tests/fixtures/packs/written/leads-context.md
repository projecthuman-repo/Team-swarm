# Tern night boat — build pack for Claude Code

## Overview of the phases
P1 builds the boat, P2 the light.

## P1.1 — Boat repository

**Context for Claude Code.** The harbour has berths. A boat is a name and a length.

**Your task.** Write `boats/repository.py` with a class `BoatRepository`.

It keeps boats in a dictionary. `add` refuses a second boat of the same name.

**Constraints.** Standard library only. No boat is longer than 40 metres.

**Definition of done.** `make lint` exits successfully. `tests/test_boats.py` passes.

**Stop and ask if.** The harbour already has a class for boats.

## P1.2 — Boat service

**Context for Claude Code.** `BoatRepository` exists.

**Your task.** Write `boats/service.py`: `launch(name, length)`.

**Constraints.** The service never touches the dictionary.

**Definition of done.** `tests/test_service.py` passes.

**Stop and ask if.** A boat without a name should be allowed.

## P2.1 — The light

**Context for Claude Code.** Boats are launched.

**Your task.** `boats/light.py` switches the light on after 22:00.

**Constraints.** Time comes in as an argument.

**Definition of done.** `tests/test_light.py` passes.

**Stop and ask if.** Two time zones are needed.
