"""Services beside the checks (PHC-fit round, lane D, D2; docs/STACKS.md).

    [services]
    nats = {}                          # with the connection settings of services.toml
    [services.postgres]                # or with settings of the profile's own
    env = { DATABASE_URL = "postgresql://{user}:{password}@{host}:{port}/{database}" }

A profile that names services gets them in the full stage, whose commands share them, in
the verify command and in every other run of the tests: each run its own, fresh, and gone
when the run ends. The services are containers without a network
(deploy/services/serve.py); a gate reaches one through a unix socket in
/run/services/<name>, a volume it has read-only, so a gate without a network has none
afterwards either. For the length of a run this module holds the service and listens on
127.0.0.1 for it: on the service's usual port, or on a free one when that is taken; the
settings say which.

A service that cannot be had, or that goes away before the run is over, is never a green
run and no verdict on the change: ServicesUnavailable, which the worker takes as a failure
of the machine (the task is tried again).

An agent's container lives on after a run, and a program the code under test left running
there could take the next run's services: agent/strays.py ends those first.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import os
import re
import string
import sys
import time
import tomllib
from collections.abc import AsyncIterator
from typing import Any

from agent import strays

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CATALOG = os.path.join(ROOT, "deploy", "services", "services.toml")
DIRECTORY = "/run/services"
VOLUME = "deploy_check-{}"  # deploy/compose.services.yaml, project `deploy`
ABSENT_S = 180  # nobody listens: it is not running, or it starts again just now
BUSY_S = 7200  # another run has it, for as long as a run may last
LEASE_S = 18000  # one is held while the others are waited for, and then for the run
CHUNK = 1 << 16


class ServicesError(ValueError):
    """`[services]` of a profile is not in the form this module reads."""


class ServicesUnavailable(Exception):
    """A service the profile names could not be had: nothing was judged."""


def catalog(path: str = "") -> dict[str, dict]:
    with open(path or CATALOG, "rb") as f:
        return tomllib.load(f)


def _names(template: str) -> set[str]:
    try:
        parts = [p[1:] for p in string.Formatter().parse(template) if p[1] is not None]
    except ValueError as err:
        raise ServicesError(f"{template!r}: {err}") from err
    if any(spec or conversion for _, spec, conversion in parts):
        raise ServicesError(f"{template!r}: a name in braces has no format; {{{{ is a brace")
    return {name or "" for name, _, _ in parts}


def parse(table: Any) -> dict[str, dict[str, str]]:
    """Judge a profile's `[services]`. -> service -> its connection settings"""
    if not isinstance(table, dict):
        raise ServicesError("[services] must be a table")
    if not table:
        return {}
    known = catalog()
    out: dict[str, dict[str, str]] = {}
    seen: dict[str, str] = {}
    for name, given in table.items():
        if name not in known:
            raise ServicesError(f"[services] {name}: there are {', '.join(sorted(known))}")
        if not isinstance(given, dict) or set(given) - {"env"}:
            raise ServicesError(f"[services] {name} has `env` only: {name} = {{}} is enough")
        env = given.get("env", known[name].get("env", {}))
        if not isinstance(env, dict):
            raise ServicesError(f"[services] {name}: `env` is a table of settings")
        says = {"host", "port", *known[name].get("ports", {}), *known[name].get("values", {})}
        for key, template in env.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or not isinstance(template, str):
                raise ServicesError(f"[services] {name}: `{key}` is a setting's name with a text")
            if _names(template) - says:
                raise ServicesError(f"[services] {name}: {key} may name "
                                    + ", ".join("{" + s + "}" for s in sorted(says)))  # fmt: skip
            if key in seen:
                raise ServicesError(f"[services] {seen[key]} and {name} both set {key}: give one "
                                    "another name in its `env`")  # fmt: skip
            seen[key] = name
        out[name] = dict(env)
    return out


# --- one run -----------------------------------------------------------------------------------

# what the profile at the base names (want), and that the run around this one has it
_WANTED: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "check_services", default=None
)
_HELD: contextvars.ContextVar[bool] = contextvars.ContextVar("check_services_held", default=False)


def want(profile: Any) -> None:
    """The runs that follow in this task are of this profile (None: of no profile)."""
    _WANTED.set(getattr(profile, "services", None) or {})


async def _line(reader: asyncio.StreamReader) -> dict:
    said = json.loads(await asyncio.wait_for(reader.readline(), 30) or b"{}")
    return said if isinstance(said, dict) else {}


# how long this process has waited for services, for a gate with a time limit of its own; and
# how long it may in all, where the gate's end is not told how long that was (sealed_gate.py)
waited = 0.0
budget: float | None = None


async def _swept() -> None:
    if not await strays.sweep():
        raise ServicesUnavailable("programs an earlier run left here do not end")


async def _lease(name: str, since: float) -> tuple[dict, asyncio.StreamReader, Any]:
    """Hold the service: (what it said, the connection that holds it)."""
    path = os.path.join(DIRECTORY, name, "service.sock")
    begun = absent = time.monotonic()
    while True:
        try:
            reader, writer = await asyncio.open_unix_connection(path)
        except OSError as err:
            if time.monotonic() - absent > ABSENT_S or not os.path.isdir(os.path.dirname(path)):
                raise ServicesUnavailable(
                    f"the service {name}, which the checks profile names, does not answer "
                    f"({type(err).__name__}); scripts/services.sh up starts it"
                ) from err
        else:
            said: dict = {}
            with contextlib.suppress(OSError, ValueError, TimeoutError):
                writer.write(json.dumps({"lease": LEASE_S}).encode() + b"\n")
                await writer.drain()
                said = await _line(reader)
            if said.get("token"):
                return said, reader, writer
            writer.close()
            if said.get("busy"):
                absent = time.monotonic()  # it is there, with somebody else
            now = time.monotonic()
            if now - since > BUSY_S or (budget is not None and waited + now - begun > budget):
                raise ServicesUnavailable(
                    f"the service {name} was with other runs for {now - begun:.0f} s"
                )
        await asyncio.sleep(0.2)


async def _still(held: dict[str, tuple]) -> None:
    """The services say that they were there to the end, or ServicesUnavailable."""
    for name, (reader, writer) in held.items():
        said: dict = {}
        with contextlib.suppress(OSError, ValueError, TimeoutError):
            writer.write(b"{}\n")
            await writer.drain()
            said = await _line(reader)
        if not said.get("here"):
            raise ServicesUnavailable(
                f"the service {name} ended before the run did, so the result says nothing about "
                f"the change; the log of its container, check-{name}, may say why"
            )


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
        writer.write_eof()


def _forward(name: str, token: str, port: int) -> Any:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        there = None
        try:
            path = os.path.join(DIRECTORY, name, "service.sock")
            back, there = await asyncio.open_unix_connection(path)
            there.write(json.dumps({"token": token, "port": port}).encode() + b"\n")
            await asyncio.gather(_copy(reader, there), _copy(back, writer))
        except OSError:
            pass  # the service is gone: the client sees its connection end
        finally:
            writer.close()
            if there is not None:
                there.close()

    return handle


async def _listen(handle: Any, port: int) -> tuple[Any, int]:
    try:
        server = await asyncio.start_server(handle, "127.0.0.1", port)
    except OSError:  # taken in here: a database of the agent's own container, another run
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


@contextlib.asynccontextmanager
async def beside(env: dict) -> AsyncIterator[dict]:
    """The environment for one run of the checks, with the services it names beside it;
    `env` itself when there are none, or when the run around this one has them."""
    wanted = _WANTED.get()
    if not wanted or _HELD.get():
        yield env
        return
    global waited
    known = catalog()
    servers, out = [], dict(env)
    held: dict[str, tuple] = {}
    mark = _HELD.set(True)
    since = time.monotonic()
    try:
        await _swept()
        for name in sorted(wanted):  # in one order: two runs never wait for each other
            begun = time.monotonic()
            try:
                said, reader, writer = await _lease(name, since)
            finally:
                waited += time.monotonic() - begun
            held[name] = (reader, writer)
            values = {**known[name].get("values", {}), **said.get("values", {})}
            values["host"] = "127.0.0.1"
            for label, port in said["ports"].items():
                server, values[label] = await _listen(_forward(name, said["token"], port), port)
                servers.append(server)
            out.update({key: t.format(**values) for key, t in wanted[name].items()})
        try:
            yield out
        except Exception:  # a time limit, for one: was it the service?
            await _still(held)
            raise
        await _still(held)
    finally:
        _HELD.reset(mark)
        try:
            await _swept()  # first: nothing of this run is there when the next one begins
        finally:
            for _, writer in held.values():  # the end of the run: a new service comes
                writer.close()
            for server in servers:
                server.close()


# --- for the scripts ------------------------------------------------------------------------------


def mounts(names: str) -> list[str]:
    """The flags that give a container the sockets of `names` (CHECK_SERVICES)."""
    out = []
    for name in names.replace(",", " ").split():
        out += ["-v", f"{VOLUME.format(name)}:{DIRECTORY}/{name}:ro"]
    return out


def main(argv: list[str]) -> int:
    """python -m agent.services <checkout>: the services its profile names, one a line"""
    from agent import checks_profile

    try:
        with open(os.path.join(argv[1], checks_profile.PATH), "rb") as f:
            print("\n".join(checks_profile.parse(f.read().decode()).services))
    except FileNotFoundError:
        return 0
    except checks_profile.ProfileError as err:
        print(f"services: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
