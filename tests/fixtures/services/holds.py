"""In an agent's container (scripts/lane_d_proofs.sh services): a program one task left
behind holds Valkey in secret, and the next run has it all the same."""

import asyncio
import os
import sys
import time
import types

from agent import sandbox, services

HOLDS = """
import os, socket, sys, time
if os.fork(): sys.exit()
os.setsid()
if os.fork(): sys.exit()
nothing = os.open("/dev/null", os.O_RDWR)
for i in 0, 1, 2: os.dup2(nothing, i)
while True:
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect("/run/services/valkey/service.sock")
        s.sendall(b'{"lease": 18000}\\n')
        if b"token" in s.recv(4096):
            open("/tmp/held", "w").close()
            time.sleep(18000)
    except OSError:
        time.sleep(0.05)
"""


async def main():
    env = {"PATH": os.environ["PATH"]}
    services.want(types.SimpleNamespace(services={"valkey": {"URL": "{host}:{port}"}}))
    with sandbox.own_process_groups():
        wait = "until [ -e /tmp/held ]; do sleep 0.05; done"
        await sandbox._run(["sh", "-c", f'python3 -c "$1"; {wait}', "_", HOLDS], "/", env, 60)
        since = time.monotonic()
        async with services.beside(env) as beside:
            host, port = beside["URL"].split(":")
            _, writer = await asyncio.open_connection(host, int(port))
            writer.close()
    print(f"a program that held a service in secret is ended: the next run had it after "
          f"{time.monotonic() - since:.1f} s")  # fmt: skip


sys.exit(asyncio.run(main()))
