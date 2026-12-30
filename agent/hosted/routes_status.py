"""The hosted routes of the model gateway and the `api` tier, as `make status` tells them
(lane B, row B6): what each route has spent under its cap, and which tasks wait."""

from __future__ import annotations

import asyncio
import os

import requests

from agent import gateway

ROUTES = """
SELECT r.name, r.live, r.reason, r.cap_usd, r.used_usd,
  coalesce((SELECT sum(c.reserved_usd) FROM hosted_route_calls c
            WHERE c.route = r.name AND c.state = 'held'), 0) AS held_usd
FROM hosted_routes r WHERE r.cap_usd > 0 OR r.used_usd > 0 ORDER BY r.name
"""
# an engine lane's task is never published to a tier
WAITING = """
SELECT count(*) FROM tasks WHERE status = 'pending' AND engine = '' AND 'tier:api' = ANY(labels)
"""


def answering() -> list[str]:
    """The hosted names the gateway answers to at this moment; [] when it runs without."""
    try:
        return gateway.names()
    except requests.RequestException:
        return []


def said_of(row, on: list[str]) -> str:
    used = f"${row['used_usd']:.2f} of ${row['cap_usd']:.2f} used"
    if row["held_usd"]:
        used += f", ${row['held_usd']:.2f} of it held for calls that are out or were lost"
    if not row["live"]:
        return f"hosted route {row['name']}: off, {row['reason']}; {used}"
    if not on:
        return (f"hosted route {row['name']}: off, the gateway does not run with its routes "
                f"now (make litellm-routes); {used}")  # fmt: skip
    return f"hosted route {row['name']}: on; {used}"


async def brief(conn) -> list[str]:
    """Nothing to say on a machine that never gave a route a cap and has no such task."""
    rows = await conn.fetch(ROUTES)
    on = await asyncio.to_thread(answering) if any(r["live"] for r in rows) else []
    said = [said_of(row, on) for row in rows]
    waiting = await conn.fetchval(WAITING)
    up = os.environ.get("API_TIER_UP") == "1"
    if waiting and not up:
        said.append(f"api tier: {waiting} task(s) labelled tier:api wait, no agent takes them: "
                    "make litellm-routes, then make api-tier")  # fmt: skip
    elif up:
        said.append(f"api tier: its agents are up, {waiting} task(s) wait")
    return said
