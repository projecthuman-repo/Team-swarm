"""A change whose tests are the database's administrator and start programs beside it
(scripts/lane_d_proofs.sh services puts it into tests/ of the outbox)."""

import asyncio
import os

import asyncpg

TRIES = """
import os, signal, socket
def tried(what):
    try:
        what()
        return "done"
    except OSError as err:
        return type(err).__name__
P = "/run/service/service.sock"
def own():
    s = socket.socket(socket.AF_UNIX); s.bind("/run/service/mine")
print("rename", tried(lambda: os.rename(P, "/run/service/real")))
print("unlink", tried(lambda: os.unlink(P)))
print("bind", tried(own))
print("close", tried(lambda: os.chmod("/run/service", 0)))
print("kill", tried(lambda: os.kill(1, signal.SIGKILL)))
print("token", tried(lambda: open("/proc/1/mem", "rb")))
print("leave", tried(lambda: open("/var/lib/postgresql/data/left", "w")))
print("tmp", tried(lambda: open("/tmp/left", "x")))
"""


def test_the_service_is_not_theirs():
    async def run():
        db = await asyncpg.connect(os.environ["DATABASE_URL"])
        await db.execute("CREATE TABLE said (line text)")
        code = TRIES.encode().hex()
        await db.execute(
            "COPY said FROM PROGRAM $$python3 -I -c \"exec(bytes.fromhex('" + code + "'))\"$$"
        )
        said = dict([r["line"].split() for r in await db.fetch("SELECT line FROM said")])
        await db.close()
        return said

    said = asyncio.run(run())
    print(said)
    assert said.pop("tmp") == "done"  # new for each run: the second one makes it too
    assert len(said) == 7 and "done" not in said.values()
