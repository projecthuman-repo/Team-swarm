"""Process 1 of a service beside the checks (PHC-fit round, lane D, D2).

    python3 -I serve.py <service>        a table of services.toml, beside this file
    python3 -I serve.py <service> --bake   while its image is built: start it once, stop it;
                                         what it left in /data becomes the image's /template

The container has no network at all: the service listens on the container's own
loopback, and the only way in is a unix socket in a volume the gates have, read-only.
It serves one run:

    {"lease": <seconds>}             the run begins. Answer {"token", "ports", "values"};
                                     the connection stays open as long as the run lasts, and
                                     each further line is answered with {"here": true} as long
                                     as the service runs. {"busy": true} while another run
                                     has it
    {"token": …, "port": <port>}     a connection to that port of the service follows

When the first connection ends, or its time is over, this process ends, and with it
every process and the tmpfs the service wrote to; the restart policy starts the next.

The code under test may do as it likes in the service (SQL can start programs), so the
service is another user than this process: root starts it as SERVICE, then becomes KEEPER,
who has no capability and alone may write to the socket's folder. What the service prints
is passed on up to OUTPUT bytes a run.
Standard library only, Python 3.11 or later: it runs in the services' own images.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import http.client
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("SERVICE_DATA", "/data")
SOCKET = os.environ.get("SERVICE_SOCKET", "/run/service/service.sock")
START_S = 180  # a service that is not ready by then ends, and the next one tries again
SERVICE, KEEPER = 10001, 10002  # user ids, and group ids
# not in an image's build, which is the service's user, nor in the tests, which may be root's
APART = os.geteuid() == 0 and not os.environ.get("SERVICE_ONE_USER")
OUTPUT = 1 << 15
# longer than agent/services.py waits for the other services and a run lasts, together
LEASE_S = int(os.environ.get("SERVICE_LEASE_S") or 18000)
# Docker waits twice as long before each start, up to a minute, unless the last one ran 10 s
SHORT_S, SHORTS = 10, 4
CHUNK = 1 << 16
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # a build has a proxy


def say(what: str) -> None:
    print(f"{time.strftime('%FT%TZ', time.gmtime())} {what}", flush=True)


def fetch(url: str, method: str = "GET", body: bytes | None = None,
         headers: dict | None = None) -> bytes:  # fmt: skip
    # the address is services.toml's own, on this container's loopback
    asked = urllib.request.Request(url, body, headers or {}, method=method)
    with DIRECT.open(asked, timeout=5) as said:  # nosec B310
        return said.read()


def s3(base: str, method: str, path: str, values: dict, body: bytes = b"") -> bytes:
    """One request signed as AWS's Signature Version 4 says."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    scope = f"{stamp[:8]}/{values['region']}/s3/aws4_request"
    digest = hashlib.sha256(body).hexdigest()
    signed = {"host": base.partition("://")[2], "x-amz-content-sha256": digest,
              "x-amz-date": stamp}  # fmt: skip
    names = ";".join(signed)
    lines = "".join(f"{k}:{v}\n" for k, v in signed.items())
    request = f"{method}\n{path}\n\n{lines}\n{names}\n{digest}"
    text = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{hashlib.sha256(request.encode()).hexdigest()}"
    key = b"AWS4" + values["secret_key"].encode()
    for part in (*scope.split("/"), text):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    given = f"AWS4-HMAC-SHA256 Credential={values['access_key']}/{scope}, "
    given += f"SignedHeaders={names}, Signature={key.hex()}"
    del signed["host"]  # urllib's own
    return fetch(base + path, method, body or None, {**signed, "Authorization": given})


def answers(check: dict, values: dict) -> bool:
    try:
        if "http" in check:
            fetch(check["http"], headers=check.get("headers"))
            return True
        if "s3" in check:
            base, bucket = check["s3"], "/swarm-ready"
            with contextlib.suppress(urllib.error.HTTPError):  # there, from the last try
                s3(base, "PUT", bucket, values)
            s3(base, "PUT", bucket + "/object", values, b"ready")
            read = s3(base, "GET", bucket + "/object", values)
            s3(base, "DELETE", bucket + "/object", values)
            s3(base, "DELETE", bucket, values)
            return read == b"ready"
        if "tcp" in check:
            import socket

            socket.create_connection(("127.0.0.1", check["tcp"]), 2).close()
            return True
        return not subprocess.run(check["command"], stdout=subprocess.DEVNULL, timeout=15,
                                  stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                  cwd=DATA, **as_service()).returncode  # fmt: skip
    except (OSError, subprocess.TimeoutExpired, http.client.HTTPException):
        return False


def as_service() -> dict:
    """How a child is started: as the service's user, where this process may choose."""
    if not APART:
        return {}
    return {"user": SERVICE, "group": SERVICE, "extra_groups": []}


def pass_on(source: Any) -> None:
    left = OUTPUT
    while data := source.read1(CHUNK):  # to its end: the service never waits for a reader
        if left > 0:
            sys.stdout.buffer.write(data[:left])
            sys.stdout.buffer.flush()
        left -= len(data)


def start(service: dict) -> subprocess.Popen:
    """The service, ready to be used; SystemExit when it is not."""
    since = time.monotonic()
    prepare = service.get("prepare", [])
    if os.path.isdir("/template"):  # its entries: /data itself is the tmpfs, not ours
        there = [os.path.join("/template", entry) for entry in os.listdir("/template")]
        prepare = [["cp", "-a", *there, DATA]]
    for command in prepare:
        subprocess.run(command, check=True, cwd=DATA, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, **as_service())  # fmt: skip
    process = subprocess.Popen(service["run"], cwd=DATA, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               **as_service())  # fmt: skip
    threading.Thread(target=pass_on, args=(process.stdout,), daemon=True).start()
    for check in service["ready"]:
        while not answers(check, service.get("values", {})):
            if process.poll() is not None:
                raise SystemExit(f"it ended with {process.returncode} before it was ready")
            if time.monotonic() - since > START_S:
                raise SystemExit(f"not ready after {START_S} s: {check}")
            time.sleep(0.05)
    say(f"ready after {time.monotonic() - since:.1f} s")
    return process


async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
        writer.write_eof()


async def splice(a: tuple, b: tuple) -> None:
    """Both directions, until both are over."""
    try:
        await asyncio.gather(copy(a[0], b[1]), copy(b[0], a[1]))
    finally:
        for _, writer in (a, b):
            writer.close()


class Lease:
    def __init__(self, service: dict, over: asyncio.Event, process: Any = None) -> None:
        self.ports = {"port": service["port"], **service.get("ports", {})}
        self.values = service.get("values", {})
        self.over = over
        self.process = process
        self.token = ""

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), 30)
            asked = json.loads(line)
            if "lease" in asked:
                await self.take(int(asked["lease"]), reader, writer)
                return
            known = self.token and secrets.compare_digest(str(asked.get("token")), self.token)
            if not known or asked.get("port") not in self.ports.values():
                return
            there = await asyncio.open_connection("127.0.0.1", asked["port"])
            await splice((reader, writer), there)
        except (OSError, ValueError, TypeError, AttributeError, TimeoutError):
            pass  # whoever it was hears nothing
        finally:
            writer.close()

    async def take(self, seconds: int, reader: asyncio.StreamReader,
                   writer: asyncio.StreamWriter) -> None:  # fmt: skip
        if self.token:
            writer.write(b'{"busy": true}\n')
            await writer.drain()
            return
        self.token = secrets.token_hex(16)
        try:
            said = {"token": self.token, "ports": self.ports, "values": self.values}
            writer.write(json.dumps(said).encode() + b"\n")
            await writer.drain()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.answer(reader, writer), min(seconds, LEASE_S))
        finally:
            self.over.set()

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while await reader.readline():
            here = self.process.poll() is None
            writer.write(json.dumps({"here": here}).encode() + b"\n")
            await writer.drain()


def empty(directory: str) -> int:
    """The socket's folder outlives this container; nothing of the last one stays but how
    many short lives there were in a row, which is returned."""
    if APART and os.geteuid() == 0:  # without CAP_DAC_OVERRIDE root may not write there either
        os.seteuid(KEEPER)
        try:
            return empty(directory)
        finally:
            os.seteuid(0)
    os.chmod(directory, 0o755)
    shorts = 0
    with contextlib.suppress(OSError, ValueError), open(os.path.join(directory, "shorts")) as f:
        shorts = int(f.read())
    for entry in os.scandir(directory):
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        else:
            os.unlink(entry.path)
    return shorts


def rest(directory: str, shorts: int, lived: float) -> None:
    """Before this process ends: after a row of short lives it stays for ten seconds, or the
    next start would wait up to a minute."""
    shorts = shorts + 1 if lived < SHORT_S else 0
    if shorts > SHORTS:
        time.sleep(SHORT_S + 0.5 - lived)
        shorts = 0
    with open(os.path.join(directory, "shorts"), "w") as f:
        f.write(str(shorts))


def step_down() -> None:
    if APART:
        os.setgroups([])
        os.setresgid(KEEPER, KEEPER, KEEPER)
        os.setresuid(KEEPER, KEEPER, KEEPER)  # and with it every capability is gone


def not_dumpable() -> None:
    """Nobody reads this process's memory, where the run's token is."""
    import ctypes

    if ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_DUMPABLE, 0)")


async def serve(service: dict, process: subprocess.Popen) -> str:
    over = asyncio.Event()
    lease = Lease(service, over, process)
    # connections of the run itself go on beside the lease; the socket is there only now
    server = await asyncio.start_unix_server(lease.handle, SOCKET + ".new")
    os.chmod(SOCKET + ".new", 0o666)  # the gates have other uids; the volume is theirs alone
    os.rename(SOCKET + ".new", SOCKET)
    try:
        while not over.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(over.wait(), 0.5)
            if process.poll() is not None:
                return f"the service ended with {process.returncode}"
        return "the run is over"
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(SOCKET)
        server.close()


def main(argv: list[str]) -> int:
    with open(os.path.join(HERE, "services.toml"), "rb") as f:
        service = tomllib.load(f)[argv[1]]
    if argv[2:] == ["--bake"]:
        process = start(service)
        process.send_signal(signal.SIGINT)  # Postgres: a fast shutdown, everything written
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(20)
        process.kill()
        return 0
    born = time.monotonic()
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    folder = os.path.dirname(SOCKET)
    shorts = empty(folder)
    process = start(service)
    step_down()
    not_dumpable()
    say(asyncio.run(serve(service, process)))
    if os.getpid() == 1:
        rest(folder, shorts, time.monotonic() - born)
        os._exit(0)  # the kernel ends every other process of the container with this one
    process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
