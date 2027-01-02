"""MODEL_SERVER=remote: an SSH tunnel to the machine the model runs on, and the forwarder of
deploy/model_forward.py in front of it (deploy/compose.ollama-remote.yaml).

One ssh, kept up: it forwards one port of this container's loopback to one port of that
machine's loopback, so the model server there listens to nobody but itself. A request that
comes while the tunnel is down waits for it, HOLD_S at most, and is then answered 503.
/tmp/tunnel says how it stands, for `make status` and `make doctor`: "up", or
"down since <time>: <what ssh said>". Standard library only.
"""

import asyncio
import contextlib
import os
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LOCAL = int(os.environ.get("TUNNEL_PORT") or 11435)  # the tunnel's end in here
os.environ.setdefault("MODEL_SERVER_HOST", "127.0.0.1")
REMOTE_PORT = int(os.environ.get("MODEL_SERVER_PORT") or 11434)
os.environ["MODEL_SERVER_PORT"] = str(LOCAL)

import model_forward  # noqa: E402

STATE = os.environ.get("TUNNEL_STATE", "/tmp/tunnel")  # nosec B108 - this container's own
HOLD_S = float(os.environ.get("MODEL_HOLD_S") or 900)
PAUSES = (1, 2, 5, 10, 30)  # between two tries; the last one goes on
AWAY = (b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
        b"Connection: close\r\n\r\n"
        b'{"error":"the tunnel to the machine with the model is down"}\n')  # fmt: skip


def command() -> list[str]:
    """ssh, told everything here: no configuration file is read and nobody is asked."""
    target, _, port = os.environ["MODEL_SSH"].partition(":")
    keys = os.environ.get("MODEL_SSH_DIR", "/ssh")
    return [
        "ssh", "-F", "/dev/null", "-N", "-T", "-i", f"{keys}/key", "-p", port or "22",
        "-L", f"127.0.0.1:{LOCAL}:127.0.0.1:{REMOTE_PORT}",
        *(x for option in (
            "BatchMode=yes", "IdentitiesOnly=yes", "ExitOnForwardFailure=yes",
            # the first answer is remembered, another key later is refused
            "StrictHostKeyChecking=accept-new", f"UserKnownHostsFile={keys}/known_hosts",
            "ConnectTimeout=15", "ServerAliveInterval=15", "ServerAliveCountMax=3",
            "PermitLocalCommand=no", "ForwardAgent=no", "ForwardX11=no", "ControlMaster=no",
        ) for x in ("-o", option)),
        "--", target,
    ]  # fmt: skip


def note(state: str) -> None:
    with open(f"{STATE}.new", "w") as f:
        f.write(state + "\n")
    os.replace(f"{STATE}.new", STATE)
    print(f"model_tunnel: {state}", flush=True)


class Tunnel:
    def __init__(self) -> None:
        self.up = asyncio.Event()
        self.since = self.said = ""

    async def answers(self) -> str:
        """`yes`; `closed`: ssh holds its end here, so it is signed in, and nobody listens
        over there; `connecting`: ssh does not hold its end yet."""
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", LOCAL)
        except OSError:
            return "connecting"
        try:
            writer.write(b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return "yes" if await asyncio.wait_for(reader.read(1), 20) else "closed"
        except TimeoutError:
            return "yes"  # somebody took the question there, and is slow
        except OSError:
            return "closed"
        finally:
            writer.close()

    def lost(self, why: str) -> None:
        """Down, since the first moment of it, however many tries come after."""
        self.up.clear()
        self.since = self.since or time.strftime("%H:%M:%S", time.gmtime())
        said = f"down since {self.since} UTC: {why}"
        if said != self.said:
            self.said = said
            note(said)

    def there(self) -> None:
        self.since, self.said = "", "up"
        self.up.set()
        note("up")

    async def once(self) -> str:
        """One ssh from its start to its end. -> why it ended"""
        ssh = await asyncio.create_subprocess_exec(
            *command(), stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        said: list[str] = []

        async def listen() -> None:
            assert ssh.stderr  # nosec B101 - for the type checker
            async for line in ssh.stderr:
                said.append(line.decode(errors="replace").strip())
                del said[:-5]

        listening = asyncio.create_task(listen())
        silent = 0
        try:
            while ssh.returncode is None:
                state = await self.answers()
                silent = 0 if state != "closed" else silent + 1
                if state == "yes" and not self.up.is_set():
                    self.there()
                elif silent >= 3:
                    self.lost(f"signed in; nothing answers on port {REMOTE_PORT} of that machine")
                try:
                    await asyncio.wait_for(ssh.wait(), 10 if self.up.is_set() else 2)
                except TimeoutError:
                    pass
            await listening
            return said[-1] if said else f"ssh ended with {ssh.returncode}"
        finally:
            if ssh.returncode is None:
                ssh.terminate()
                await ssh.wait()
            listening.cancel()

    async def keep(self) -> None:
        tries = 0
        while True:
            begun = time.monotonic()
            why = await self.once()
            tries = 0 if self.up.is_set() or time.monotonic() - begun > 60 else tries + 1
            self.lost(why)
            await asyncio.sleep(PAUSES[min(tries, len(PAUSES) - 1)])


async def main() -> None:
    tunnel = Tunnel()
    tunnel.lost("not connected yet")

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await asyncio.wait_for(tunnel.up.wait(), HOLD_S)
        except TimeoutError:
            writer.write(AWAY)
            writer.close()
            return
        await model_forward.serve(reader, writer)

    server = await asyncio.start_server(
        serve,
        "0.0.0.0",
        int(os.environ.get("LISTEN_PORT") or 11434),  # nosec B104 - swarm-internal
    )
    keeping = asyncio.gather(tunnel.keep(), server.serve_forever())
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, keeping.cancel)
    async with server:
        with contextlib.suppress(asyncio.CancelledError):
            await keeping


if __name__ == "__main__":
    asyncio.run(main())
