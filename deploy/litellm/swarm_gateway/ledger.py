"""What the hosted routes have spent, in the swarm's Postgres (migration 019), so that a
restart of the gateway forgets nothing.

The most a request can cost is held before it is sent, in one compare-and-set statement:
two requests at the same moment cannot both take what is left. Afterwards it is settled
with what the call cost, or released when the provider refused it. A hold nobody settles
— the gateway was stopped, the answer was lost — stays, and counts.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from decimal import Decimal

REGISTER = """
INSERT INTO hosted_routes (name, live, reason, cap_usd, started_at)
VALUES ($1::text, $2::boolean, $3::text, $4::numeric, now())
ON CONFLICT (name) DO UPDATE SET live=$2::boolean, reason=$3::text, cap_usd=$4::numeric,
  started_at=now()
RETURNING used_usd
"""
FORGET = """
UPDATE hosted_routes SET live=false, reason='not in routes.toml' WHERE name <> ALL($1::text[])
"""
RESERVE = """
WITH room AS (
  UPDATE hosted_routes SET used_usd = used_usd + $2::numeric
  WHERE name = $1::text AND used_usd + $2::numeric <= $3::numeric
  RETURNING name)
INSERT INTO hosted_route_calls (route, reserved_usd) SELECT name, $2::numeric FROM room
RETURNING id
"""
# only a call that is still held changes the sum, so a second settle or release does nothing
SETTLE = """
WITH call AS (
  UPDATE hosted_route_calls SET state='settled', cost_usd=$2::numeric, tokens_in=$3::bigint,
    tokens_out=$4::bigint, ended_at=now()
  WHERE id = $1::bigint AND state = 'held' RETURNING route, reserved_usd)
UPDATE hosted_routes r SET used_usd = r.used_usd - call.reserved_usd + $2::numeric
FROM call WHERE r.name = call.route RETURNING r.used_usd
"""
RELEASE = """
WITH call AS (
  UPDATE hosted_route_calls SET state='released', ended_at=now()
  WHERE id = $1::bigint AND state = 'held' RETURNING route, reserved_usd)
UPDATE hosted_routes r SET used_usd = r.used_usd - call.reserved_usd
FROM call WHERE r.name = call.route RETURNING r.used_usd
"""
USED = "SELECT used_usd FROM hosted_routes WHERE name = $1::text"


class Ledger:
    """`first(sql, *args)` runs one statement in a transaction of its own and gives its
    first row, or None: psycopg in the gateway, asyncpg in the tests."""

    def __init__(self, first: Callable[..., Awaitable]):
        self._first = first

    async def register(self, name: str, live: bool, reason: str, cap: Decimal) -> Decimal:
        """Write down what the gateway started with (`make status`); -> what is used."""
        return (await self._first(REGISTER, name, live, reason, cap))[0]

    async def forget_all_but(self, names: list[str]) -> None:
        await self._first(FORGET, names)

    async def reserve(self, name: str, amount: Decimal, cap: Decimal) -> int | None:
        """Hold `amount`; None when it does not fit under `cap`."""
        row = await self._first(RESERVE, name, amount, cap)
        return row[0] if row else None

    async def settle(self, hold: int, cost: Decimal, tokens_in: int, tokens_out: int) -> None:
        await self._first(SETTLE, hold, cost, tokens_in, tokens_out)

    async def release(self, hold: int) -> None:
        await self._first(RELEASE, hold)

    async def used(self, name: str) -> Decimal:
        return (await self._first(USED, name))[0]
