"""A note is written with its event in one transaction; `relay` hands the events on."""

import json

import asyncpg
from nats.js import JetStreamContext

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS age;
CREATE TABLE IF NOT EXISTS notes (id bigserial PRIMARY KEY, body text NOT NULL,
                                  meaning vector(3) NOT NULL);
CREATE TABLE IF NOT EXISTS outbox (id bigserial PRIMARY KEY, subject text NOT NULL,
                                   body jsonb NOT NULL, sent_at timestamptz);
"""


async def write(db: asyncpg.Connection, body: str, meaning: str) -> int:
    async with db.transaction():
        note = await db.fetchval(
            "INSERT INTO notes (body, meaning) VALUES ($1, $2::text::vector) RETURNING id",
            body,
            meaning,
        )
        await db.execute(
            "INSERT INTO outbox (subject, body) VALUES ('notes.written', $1)",
            json.dumps({"id": note}),
        )
    return note


async def nearest(db: asyncpg.Connection, meaning: str) -> str:
    return await db.fetchval(
        "SELECT body FROM notes ORDER BY meaning <-> $1::text::vector LIMIT 1", meaning
    )


async def relay(db: asyncpg.Connection, js: JetStreamContext) -> int:
    sent = 0
    async with db.transaction():
        for row in await db.fetch(
            "SELECT id, subject, body FROM outbox WHERE sent_at IS NULL ORDER BY id FOR UPDATE"
        ):
            await js.publish(
                row["subject"], row["body"].encode(), headers={"Nats-Msg-Id": str(row["id"])}
            )
            await db.execute("UPDATE outbox SET sent_at = now() WHERE id = $1", row["id"])
            sent += 1
    return sent
