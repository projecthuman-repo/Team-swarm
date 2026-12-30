#!/usr/bin/env python3
"""Lane B's part of `make status` (scripts/lane_b_status.sh): the packs, and the engine
lanes. Runs in the agent image; reads only. A part is a module with
`async def brief(conn) -> list[str]`; one that fails says so and the others go on."""

from __future__ import annotations

import asyncio
import importlib
import os
import sys

import asyncpg

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@postgres:5432/swarm")
PARTS = ("agent.packs.status", "agent.hosted.status", "agent.hosted.routes_status")


async def lines(conn) -> list[str]:
    said: list[str] = []
    for part in PARTS:
        try:
            said += await importlib.import_module(part).brief(conn)
        except asyncpg.UndefinedTableError:
            pass  # a database from before 4.5: `make start` brings the tables
        except Exception as err:  # noqa: BLE001 - the status goes on without this part
            said.append(f"{part.split('.')[1]}: unknown ({type(err).__name__}: {err})")
    return said


async def main() -> int:
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        for line in await lines(conn):
            print(line)
    finally:
        await conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
