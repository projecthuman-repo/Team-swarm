import asyncio
import json
import os

import asyncpg
import nats
import outbox


def test_a_note_reaches_the_stream():
    async def run():
        db = await asyncpg.connect(os.environ["DATABASE_URL"])
        nc = await nats.connect(os.environ["NATS_URL"])
        try:
            # nobody used this database before: the first test of the run
            assert await db.fetchval("SELECT to_regclass('notes')") is None
            await db.execute(outbox.SCHEMA)
            js = nc.jetstream()
            await js.add_stream(name="NOTES", subjects=["notes.>"])
            assert (await js.stream_info("NOTES")).state.messages == 0

            await outbox.write(db, "near", "[1, 0, 0]")
            far = await outbox.write(db, "far", "[0, 0, 9]")
            assert await outbox.nearest(db, "[0, 0, 8]") == "far"

            assert await outbox.relay(db, js) == 2
            assert await outbox.relay(db, js) == 0
            heard = await js.pull_subscribe("notes.written", durable="reader")
            messages = await heard.fetch(2, timeout=5)
            assert json.loads(messages[-1].data) == {"id": far}
        finally:
            await nc.close()
            await db.close()

    asyncio.run(run())


def test_the_graph_beside_the_tables():
    async def run():
        db = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            await db.execute("CREATE EXTENSION IF NOT EXISTS age")
            await db.execute("LOAD 'age'; SET search_path = ag_catalog, public")
            await db.execute("SELECT create_graph('people')")
            await db.execute(
                "SELECT * FROM cypher('people', $$ CREATE (:Person {name: 'Ada'})"
                "-[:KNOWS]->(:Person {name: 'Lin'}) $$) AS (v agtype)"
            )
            known = await db.fetchval(
                "SELECT name::text FROM cypher('people', $$ MATCH (:Person {name: 'Ada'})"
                "-[:KNOWS]->(p) RETURN p.name $$) AS (name agtype)"
            )
            assert known == "Lin"
        finally:
            await db.close()

    asyncio.run(run())
