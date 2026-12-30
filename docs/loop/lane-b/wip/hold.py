import asyncio, asyncpg
async def m():
    c = await asyncpg.connect("postgres://postgres:dev@127.0.0.1:55432/swarm_a"); await c.fetchval("SELECT pg_advisory_lock($1)", 0x7061636B); await asyncio.sleep(25)
asyncio.run(m())
