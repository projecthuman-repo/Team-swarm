"""Lane B, row B6: the model gateway's hosted routes — which are on, the ladder over them,
the caps that hold, the api tier and the hosted reviewer.

Everything here runs without LiteLLM, against stand-ins; what needs LiteLLM itself is in
tests/test_lane_b_gateway_real.py.
"""

import asyncio
import contextlib
import io
import json
import logging
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
import tomllib
import types
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
import yaml

from agent import gateway, openbao, review_gate, verifier
from agent.hosted import api_tier, routes_status
from ingest import forgejo_issue_sync as sync
from ingest import new_task
from scripts import forgejo_admin, lane_b_status
from tests.hosted_route_standins import StandIn
from tests.test_p1_commands import SPINE, Tree
from tests.test_r19_agent_limits import compose_cli

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LITELLM = os.path.join(ROOT, "deploy", "litellm")
sys.path.insert(0, LITELLM)

from swarm_gateway import ladder as ladders  # noqa: E402
from swarm_gateway import routes, start  # noqa: E402
from swarm_gateway.bao import Bao  # noqa: E402
from swarm_gateway.ledger import Ledger  # noqa: E402

ROUTES = os.path.join(LITELLM, "routes.toml")
D = Decimal


def text(*path):
    with open(os.path.join(ROOT, *path)) as f:
        return f.read()


# --- routes are data ------------------------------


def test_the_first_route_is_anthropic():
    first = routes.load(ROUTES)[0]
    assert (first.name, first.secret) == ("anthropic", "hosted-anthropic")
    assert first.model.startswith("anthropic/claude-") and set(first.uses) == {"api", "review"}


def test_one_more_provider_is_one_more_table(tmp_path):
    names = [r.name for r in routes.load(ROUTES)]
    assert names[:2] == ["anthropic", "openai"]
    more = tmp_path / "routes.toml"
    more.write_text(
        text("deploy", "litellm", "routes.toml")
        + """
[[route]]
name = "third"
provider = "mistral"
model = "mistral/some-model"
uses = ["review"]
input_usd_per_mtok = 1
output_usd_per_mtok = 3
max_input_bytes = 1000
max_output_tokens = 100
"""
    )
    assert [r.name for r in routes.load(more)] == [*names, "third"]
    states = routes.decide(routes.load(more), "third=1,openai=1", lambda name: "k-" + name)
    assert states[-1].key == "k-hosted-mistral"
    groups = {n: [s.route.name for s in behind] for n, behind in routes.groups(states).items()}
    assert groups == {"swarm-api": ["openai"], "swarm-review": ["openai", "third"],
                      "openai": ["openai"], "third": ["third"]}  # fmt: skip


def test_the_repository_turns_no_route_on():
    """A cap is the owner's: no file of the repository can give one."""
    assert "cap" not in {k for t in tomllib.loads(text("deploy", "litellm", "routes.toml"))["route"]
                         for k in t}  # fmt: skip
    override = yaml.safe_load(text("deploy", "compose.routes.yaml"))["services"]["litellm"]
    assert override["environment"]["HOSTED_ROUTE_CAPS"] == "${HOSTED_ROUTE_CAPS:-}"
    assert "#HOSTED_ROUTE_CAPS= " in text(".env.example")
    assert not any(s.live for s in routes.decide(routes.load(ROUTES), "", lambda name: "key"))


BAD = [
    ('name = "anthropic"', 'name = "swarm-api"', "is not a route's name"),
    ('name = "anthropic"', 'name = "openai"', "two routes have one name"),
    ("max_input_bytes = 2000000\n", "", "missing ['max_input_bytes']"),
    ("max_input_bytes = 2000000", "cap_usd = 5\nmax_input_bytes = 1", "unknown ['cap_usd']"),
    ("output_usd_per_mtok = 22.00", "output_usd_per_mtok = 0", "must be above zero"),
    ("output_usd_per_mtok = 22.00", 'output_usd_per_mtok = "x"', "must be above zero"),
    ('uses = ["api", "review"]', 'uses = ["chat"]', "uses are"),
    ("[[route]]", "[[route", "routes.toml"),
    ("[[route]]", "[route]", "routes.toml"),
    ('uses = ["api", "review"]', "uses = 5", "routes.toml"),
    ("output_usd_per_mtok = 22.00", "output_usd_per_mtok = nan", "routes.toml"),
    ("output_usd_per_mtok = 22.00", "output_usd_per_mtok = inf", "must be above zero"),
    ("[[route]]", "# \udcff\n[[route]]", "routes.toml"),  # a byte that is no UTF-8
]


@pytest.mark.parametrize("old, new, why", BAD)
def test_a_file_that_cannot_be_meant_turns_every_route_off(tmp_path, monkeypatch, capsys, old, new,
                                                           why):  # fmt: skip
    whole = text("deploy", "litellm", "routes.toml")
    assert old in whole
    bad = tmp_path / "routes.toml"
    bad.write_bytes(whole.replace(old, new, 1).encode(errors="surrogateescape"))
    with pytest.raises(routes.Unreadable, match=re.escape(why)):
        routes.load(bad)
    monkeypatch.setattr(start, "ROUTES", str(bad))
    states, _ = start.decided({"HOSTED_ROUTE_CAPS": "anthropic=5"})
    assert states == [] and "no hosted route" in capsys.readouterr().out


@pytest.mark.parametrize("caps, wants", [
    ("", {}), (" anthropic = 5 , openai=2.50,", {"anthropic": D(5), "openai": D("2.50")}),
    ("anthropic=0", {"anthropic": D(0)}),
])  # fmt: skip
def test_caps(caps, wants):
    assert routes.caps(caps, routes.load(ROUTES)) == wants


@pytest.mark.parametrize("caps", ["anthropic", "anthropic=", "anthropic=five", "anthropic=-1",
                                  "anthropic=nan", "anthropic=inf", "anthropic=1e9", "claude=5",
                                  "5", "anthropic=1,anthropic=2"])  # fmt: skip
def test_caps_that_cannot_be_read_turn_every_route_off(caps):
    states = routes.decide(routes.load(ROUTES), f"openai=1,{caps}", lambda name: "key")
    assert not any(s.live or s.key for s in states)
    assert all("HOSTED_ROUTE_CAPS" in s.why for s in states)


# --- which routes are on at the gateway's start ------------------------------


@pytest.fixture
def far():
    with StandIn() as standin:
        yield standin


@pytest.mark.parametrize("key, cap, on, why", [
    ("", "", False, "no cap"), ("k", "", False, "no cap"), ("k", "0", False, "no cap"),
    ("", "5", False, "no key in OpenBao at swarm/hosted-anthropic"), ("k", "5", True, ""),
])  # fmt: skip
def test_a_route_is_on_with_its_key_and_a_cap(far, key, cap, on, why):
    if key:
        far.secrets["hosted-anthropic"] = {"api_key": key}
    lease = Bao(far.url, far.token).lease
    caps = f"anthropic={cap}" if cap else ""
    first, second = routes.decide(routes.load(ROUTES), caps, lease)
    assert (first.live, first.key) == (on, key if on else "") and why in first.why
    assert not second.live
    assert routes.line(first).startswith("hosted route anthropic: " + ("on, " if on else "off, "))


@pytest.mark.parametrize("address, token", [("http://127.0.0.1:9", "bao-token"), (None, "wrong")])
def test_openbao_that_does_not_answer_turns_every_route_off(far, monkeypatch, capsys, address,
                                                            token):  # fmt: skip
    """Also the route whose key had come before OpenBao fell silent."""
    far.secrets["hosted-anthropic"] = {"api_key": "k"}
    monkeypatch.setattr(start, "WAIT_S", 0)
    monkeypatch.setattr(start, "postgres", lambda url: None)  # nothing is written either
    states, _ = start.decided({"HOSTED_ROUTE_CAPS": "anthropic=5,openai=5", "OPENBAO_TOKEN": token,
                               "OPENBAO_ADDR": address or far.url})  # fmt: skip
    assert not any(s.live or s.key for s in states)
    said = capsys.readouterr().out
    assert said.count("OpenBao does not answer") == 2

    def once(name):
        if name == "hosted-openai":
            raise OSError
        return "k"

    states = routes.decide(routes.load(ROUTES), "anthropic=5,openai=5", once)
    assert not any(s.live or s.key for s in states)


@contextlib.contextmanager
def answering(said):
    """The address of something that answers every connection with `said`, and closes it."""
    with socket.create_server(("127.0.0.1", 0)) as server:

        def serve():
            with contextlib.suppress(OSError):  # the test is over
                while True:
                    conn, _ = server.accept()
                    with conn:
                        conn.recv(65536)
                        conn.sendall(said)

        threading.Thread(target=serve, daemon=True).start()
        yield f"http://127.0.0.1:{server.getsockname()[1]}"


HTTP = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s"


@pytest.mark.parametrize("said", [
    HTTP % (500, b'{"data"'), b"no HTTP\r\n\r\n", b"", HTTP % (6, b"<html>"),
    HTTP % (2, b"\xff\xfe"),
])  # fmt: skip
def test_an_answer_that_is_none_of_openbaos_turns_every_route_off(monkeypatch, capsys, said):
    """Cut in the middle, or no HTTP, or no JSON: the gateway starts, with the local route."""
    monkeypatch.setattr(start, "WAIT_S", 0)
    monkeypatch.setattr(start, "postgres", lambda url: None)
    with answering(said) as address:
        states, _ = start.decided({"HOSTED_ROUTE_CAPS": "anthropic=5,openai=5",
                                   "OPENBAO_TOKEN": "t", "OPENBAO_ADDR": address})  # fmt: skip
        with pytest.raises(OSError, match="."):
            Bao(address, "t").store("gateway-agents", "sk-1")
    assert not any(s.live or s.key for s in states)
    assert capsys.readouterr().out.count("OpenBao does not answer") == 2


def test_a_file_that_is_not_there_turns_every_route_off(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(start, "ROUTES", str(tmp_path / "none.toml"))
    assert start.decided({"HOSTED_ROUTE_CAPS": "anthropic=5"})[0] == []
    assert "no hosted route" in capsys.readouterr().out


def test_openbao_is_waited_for_after_a_reboot(monkeypatch):
    monkeypatch.setattr(start.time, "sleep", lambda s: None)
    tries = iter([OSError, OSError, "k"])

    def lease(name):
        got = next(tries)
        if got is OSError:
            raise OSError
        return got

    assert start.patient(lease, 60)("x") == "k"


def test_a_key_is_in_no_text_of_a_state():
    state = routes.decide(routes.load(ROUTES), "anthropic=5", lambda name: "sk-very-secret")[0]
    assert state.key == "sk-very-secret"
    assert "secret" not in f"{state} {state!r} {[state]} {routes.line(state)}"


# --- the ledger ------------------------------


@contextlib.asynccontextmanager
async def ledger_of(pg, size=10):
    """A ledger as the gateway has one: every statement on a connection of its own."""
    import asyncpg

    from tests.conftest import DATABASE_URL

    schema = await pg.fetchval("SELECT current_schema()")
    settings = {"search_path": f"{schema}, public"}
    pool = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=size, server_settings=settings
    )
    try:
        yield Ledger(pool.fetchrow)
    finally:
        await pool.close()


async def test_a_hold_fits_under_the_cap_or_is_not_made(pg):
    async with ledger_of(pg) as ledger:
        assert await ledger.register("a", True, "", D(5)) == 0
        assert await ledger.reserve("a", D("5.000001"), D(5)) is None
        first = await ledger.reserve("a", D(3), D(5))
        assert await ledger.reserve("a", D("2.01"), D(5)) is None
        assert await ledger.used("a") == 3
        await ledger.settle(first, D("0.5"), 10, 20)
        await ledger.settle(first, D(4), 10, 20)  # a second word changes nothing
        await ledger.release(first)
        assert await ledger.used("a") == D("0.5")
        second = await ledger.reserve("a", D("4.5"), D(5))
        await ledger.release(second)
        await ledger.release(second)
        assert await ledger.used("a") == D("0.5")
        assert await ledger.reserve("unknown", D(1), D(5)) is None


async def test_holds_at_the_same_moment_do_not_pass_the_cap(pg):
    async with ledger_of(pg, 20) as ledger:
        await ledger.register("a", True, "", D(5))
        holds = await asyncio.gather(*(ledger.reserve("a", D(1), D(5)) for _ in range(40)))
        assert len([h for h in holds if h]) == 5 and await ledger.used("a") == 5


async def test_a_restart_forgets_nothing(pg):
    async with ledger_of(pg) as ledger:
        await ledger.register("a", True, "", D(5))
        await ledger.settle(await ledger.reserve("a", D(4), D(5)), D(3), 1, 1)
        await ledger.reserve("a", D(1), D(5))  # out when the gateway is stopped
    async with ledger_of(pg) as ledger:
        assert await ledger.register("a", True, "", D(5)) == 4
        assert await ledger.reserve("a", D("1.5"), D(5)) is None
        await ledger.register("a", True, "", D(6))  # the owner raised it
        assert await ledger.reserve("a", D("1.5"), D(6))


async def test_what_the_gateway_started_with_is_written_down(pg):
    states = routes.decide(routes.load(ROUTES), "anthropic=5", lambda name: "k")
    async with ledger_of(pg) as ledger:
        await ledger.register("gone", True, "", D(1))
        assert await start.written(ledger, states) == states
    rows = {
        r["name"]: (r["live"], r["reason"]) for r in await pg.fetch("SELECT * FROM hosted_routes")
    }
    assert rows["anthropic"] == (True, "") and rows["gone"] == (False, "not in routes.toml")
    assert not rows["openai"][0] and "no cap" in rows["openai"][1]


async def test_no_ledger_no_hosted_route():
    states = routes.decide(routes.load(ROUTES), "anthropic=5", lambda name: "k")

    class UndefinedTable(Exception):
        pass

    for err, says in ((UndefinedTable(), "make migrate"), (OSError(), "does not answer (OSError)")):

        async def first(*_, err=err):
            raise err

        after = await start.written(Ledger(first), states)
        assert not any(s.live or s.key for s in after) and says in after[0].why
        assert "no cap" in after[1].why


# --- the ladder ------------------------------


class RequestError(Exception):  # httpx's names, as LiteLLM's errors have them below
    pass


class ConnectError(RequestError):
    pass


class ReadTimeout(RequestError):
    pass


class HTTPStatusError(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.response = types.SimpleNamespace(status_code=status)


class ProviderError(Exception):
    """LiteLLM's error for a provider that answered `status`; `told` is the status LiteLLM
    gives it, which can be another."""

    def __init__(self, status, message="says no", told=None):
        super().__init__(message)
        self.status_code, self.message = told or status, message
        self.__cause__ = HTTPStatusError(status)


class Unreadable(Exception):
    """LiteLLM's error for HTTP 200 with a body it cannot read: no provider said that."""

    def __init__(self, told):
        super().__init__("unable to parse")
        self.status_code = told


class Far:
    """The providers, as `call` reaches them: what each does, and who was asked."""

    def __init__(self, **does):
        self.does, self.asked, self.delay = does, [], 0.0

    async def __call__(self, state, request, max_tokens):
        name = state.route.name
        self.asked.append((name, max_tokens, state.key))
        await asyncio.sleep(self.delay)
        what = self.does.get(name)
        if isinstance(what, Exception):
            raise what
        return self.stream(what) if request.stream else f"answer of {name}"

    async def stream(self, what):
        for chunk in what if isinstance(what, list) else ["a", "b"]:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


def states_of(caps="anthropic=5,openai=5"):
    return routes.decide(routes.load(ROUTES), caps, lambda name: f"key of {name}")


def ask(content="hello", **params):
    return ladders.request_of([{"role": "user", "content": content}], params)


@contextlib.asynccontextmanager
async def ladder_of(pg, far, caps="anthropic=5,openai=5", wait_s=0.0):
    states = states_of(caps)
    async with ledger_of(pg, 20) as ledger:
        await start.written(ledger, states)
        yield ladders.Ladder(routes.groups(states), ledger, far, wait_s)


async def used(pg):
    return {r["name"]: r["used_usd"] for r in await pg.fetch("SELECT * FROM hosted_routes")}


async def states_in(pg):
    rows = await pg.fetch("SELECT route, state FROM hosted_route_calls ORDER BY id")
    return [(r["route"], r["state"]) for r in rows]


async def test_the_first_route_answers_and_is_charged(pg):
    far = Far()
    async with ladder_of(pg, far) as ladder:
        answer = await ladder.ask("swarm-api", ask(max_tokens=1000))
        assert answer.value == "answer of anthropic"
        assert far.asked == [("anthropic", 1000, "key of hosted-anthropic")]
        held = (await used(pg))["anthropic"]
        assert held > D("0.022")  # a thousand tokens out, and the input
        await ladder.settle(answer, 10, 100)
        assert (await used(pg))["anthropic"] == D("0.002244")
    assert await states_in(pg) == [("anthropic", "settled")]


@pytest.mark.parametrize("error, after", [
    (ProviderError(503), "released"), (ProviderError(529), "released"),
    (ProviderError(529, told=500), "released"),  # what LiteLLM makes of Anthropic's 529
    (ProviderError(429), "released"), (ProviderError(400), "released"),
    (ProviderError(401), "released"), (ConnectError(), "released"),
    (ReadTimeout(), "held"), (ValueError("?"), "held"), (ProviderError(408), "held"),
    *((ProviderError(status), "held") for status in (500, 502, 504, 520, 524)),
    (Unreadable(500), "held"),  # an OpenAI route's
    (Unreadable(400), "held"),  # an Anthropic one's, when the text sounds like a refusal
])  # fmt: skip
async def test_an_error_on_the_first_goes_to_the_second(pg, error, after):
    """A provider that said no is not charged; an answer that was lost may be."""
    far = Far(anthropic=error)
    async with ladder_of(pg, far) as ladder:
        answer = await ladder.ask("swarm-api", ask())
    assert answer.value == "answer of openai" and [a[0] for a in far.asked] == [
        "anthropic",
        "openai",
    ]
    assert await states_in(pg) == [("anthropic", after), ("openai", "held")]


def test_a_wrapped_error_is_read_to_its_bottom():
    """LiteLLM gives a connection that was never made the status 500."""

    def wrapped(inner):
        try:
            try:
                raise inner
            except Exception as err:
                raise ProviderError(500) from err
        except ProviderError as outer:
            return outer

    assert ladders.failure(wrapped(ConnectError()))[:2] == (False, True)
    assert ladders.failure(wrapped(ReadTimeout()))[:2] == (True, False)
    # LiteLLM tries a connection that was refused once more: the second try is what counts
    for second, lost in ((ReadTimeout(), True), (HTTPStatusError(502), True),
                         (HTTPStatusError(429), False)):  # fmt: skip
        second.__context__ = ConnectError()
        assert ladders.failure(wrapped(second))[0] is lost
    # and a call that was cancelled within LiteLLM may have been out
    cancelled = ConnectError()
    cancelled.__cause__ = asyncio.CancelledError()
    assert ladders.failure(wrapped(cancelled))[0] is True


async def test_a_reached_cap_goes_to_the_next_and_after_the_last_it_is_said(pg):
    far = Far()
    async with ladder_of(pg, far, "anthropic=0.01,openai=0.02") as ladder:
        assert (await ladder.ask("swarm-api", ask(max_tokens=1000))).state.route.name == "openai"
        with pytest.raises(ladders.Refusal) as refused:
            await ladder.ask("swarm-api", ask(max_tokens=1000))
    assert refused.value.status == 402 and len(far.asked) == 1
    said = refused.value.text
    assert said.startswith("no hosted route is left for swarm-api. anthropic: its cap of $0.01")
    assert "openai: its cap of $0.02" in said and "HOSTED_ROUTE_CAPS" in said


@pytest.mark.parametrize("first, second, status", [
    (ProviderError(529), ProviderError(400), 503), (ConnectError(), ProviderError(401), 503),
    (ProviderError(400), ProviderError(401), 424), (ReadTimeout(), ReadTimeout(), 424),
    (ProviderError(500), ProviderError(400), 424), (Unreadable(500), Unreadable(500), 424),
    (ProviderError(529), ProviderError(524), 424), (Unreadable(500), ConnectError(), 424),
])  # fmt: skip
async def test_after_the_last_route_the_call_fails(pg, first, second, status):
    """503 is tried again by LiteLLM's router; a lost call is not: it may cost each time."""
    async with ladder_of(pg, Far(anthropic=first, openai=second)) as ladder:
        with pytest.raises(ladders.Refusal) as refused:
            await ladder.ask("swarm-api", ask())
    assert refused.value.status == status
    assert "anthropic: " in refused.value.text and "openai: " in refused.value.text


async def test_the_caps_hold_with_requests_at_the_same_moment(pg):
    far = Far()
    far.delay = 0.05
    async with ladder_of(pg, far, "anthropic=1,openai=1") as ladder:
        got = await asyncio.gather(
            *(ladder.ask("swarm-api", ask(max_tokens=10_000)) for _ in range(30)),
            return_exceptions=True)  # fmt: skip
        sent = [a[0] for a in far.asked]
        assert (sent.count("anthropic"), sent.count("openai")) == (4, 8)
        assert len([g for g in got if isinstance(g, ladders.Refusal)]) == 18
        assert all(v <= 1 for v in (await used(pg)).values())


class Slow(Far):
    """Providers whose calls are over when the test says so."""

    def __init__(self, **does):
        super().__init__(**does)
        self.go = asyncio.Event()

    async def __call__(self, state, request, max_tokens):
        name = state.route.name
        self.asked.append((name, max_tokens, state.key))
        await self.go.wait()
        if name in self.does:
            raise self.does[name]
        return f"answer of {name}"


async def until(true):
    for _ in range(500):
        if true():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not come to that")


async def test_what_calls_that_are_out_hold_is_waited_for(pg):
    """Four reviews of three lenses each under a cap that only two lenses fit at a time:
    all are answered, each at its price, and the cap holds at every moment."""
    far = Far()
    far.delay = 0.01
    async with ladder_of(pg, far, "anthropic=1", wait_s=60) as ladder:

        async def lens():
            answer = await ladder.ask("swarm-review", ask(max_tokens=16_000))
            assert await ladder.ledger.used("anthropic") <= 1
            await ladder.settle(answer, 1200, 40)

        await asyncio.gather(*(lens() for _ in range(12)))
        assert len(far.asked) == 12 and (await used(pg))["anthropic"] == 12 * D("0.00616")


async def test_the_wait_ends_and_then_it_is_said_what_holds_the_cap(pg):
    far = Slow()
    async with ladder_of(pg, far, "anthropic=1", wait_s=0.3) as ladder:
        first = asyncio.create_task(ladder.ask("swarm-api", ask(max_tokens=30_000)))
        await until(lambda: far.asked)
        with pytest.raises(ladders.Refusal) as refused:
            await ladder.ask("swarm-api", ask(max_tokens=30_000))
        assert refused.value.status == 402 and len(far.asked) == 1
        assert "calls that are out hold $0.66 of it" in refused.value.text
        assert "raise it" not in refused.value.text
        far.go.set()
        await first


@pytest.mark.parametrize("how", ["lost", "settled at its price", "of another gateway"])
async def test_nobody_waits_for_what_will_not_come_back(pg, how):
    """A lost call's hold stays: with it the cap is reached, now and later."""
    far = Slow(**({"anthropic": ReadTimeout()} if how == "lost" else {}))
    async with ladder_of(pg, far, "anthropic=1", wait_s=60) as ladder:
        if how == "of another gateway":  # the one before a restart
            await ladder.ledger.reserve("anthropic", D("0.7"), D(1))
        else:
            first = asyncio.create_task(ladder.ask("swarm-api", ask(max_tokens=30_000)))
            await until(lambda: far.asked)
        second = asyncio.create_task(ladder.ask("swarm-api", ask(max_tokens=30_000)))
        if how != "of another gateway":
            await asyncio.sleep(0.2)
            assert not second.done()  # it waits for the first
        far.go.set()
        if how == "lost":
            with pytest.raises(ladders.Refusal):
                await first
        elif how != "of another gateway":
            await ladder.settle(await first, 1000, 30_000)
        with pytest.raises(ladders.Refusal, match="raise it in HOSTED_ROUTE_CAPS"):
            await asyncio.wait_for(second, 10)
        assert len(far.asked) == (0 if how == "of another gateway" else 1)


async def test_the_next_route_is_asked_before_anybody_waits(pg):
    far = Slow()
    async with ladder_of(pg, far, "anthropic=1,openai=1", wait_s=60) as ladder:
        both = [asyncio.create_task(ladder.ask("swarm-api", ask(max_tokens=30_000)))
                for _ in range(2)]  # fmt: skip
        await until(lambda: len(far.asked) == 2)
        far.go.set()
        got = {a.state.route.name for a in await asyncio.gather(*both)}
    assert got == {"anthropic", "openai"}


async def test_a_wait_that_is_cancelled_holds_nothing(pg):
    far = Slow()
    async with ladder_of(pg, far, "anthropic=1", wait_s=60) as ladder:
        first = asyncio.create_task(ladder.ask("swarm-api", ask(max_tokens=30_000)))
        await until(lambda: far.asked)
        for call in (asyncio.create_task(ladder.ask("swarm-api", ask(max_tokens=30_000))), first):
            await asyncio.sleep(0.05)
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call
        assert ladder._out == {"anthropic": {}}
    assert await states_in(pg) == [("anthropic", "held")]  # the first, which was sent


async def test_without_a_ledger_nothing_is_sent():
    async def down(*_):
        raise OSError

    far = Far()
    ladder = ladders.Ladder(routes.groups(states_of()), Ledger(down), far)
    with pytest.raises(ladders.Refusal, match="the ledger of the caps does not answer"):
        await ladder.ask("swarm-api", ask())
    assert far.asked == []


async def test_a_ledger_that_falls_silent_after_the_call_keeps_the_hold():
    answers = [(1,)]

    async def first(sql, *args):
        if answers:
            return answers.pop()
        raise OSError

    ladder = ladders.Ladder(routes.groups(states_of()), Ledger(first), Far())
    answer = await ladder.ask("swarm-api", ask())
    await ladder.settle(answer, 1, 1)  # says so in the log, and the answer is given
    assert answer.value == "answer of anthropic"


async def test_a_cancelled_call_keeps_its_hold(pg):
    far = Far()
    far.delay = 30
    async with ladder_of(pg, far) as ladder:
        task = asyncio.create_task(ladder.ask("swarm-api", ask()))
        while not far.asked:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert await states_in(pg) == [("anthropic", "held")]


async def test_a_stream_moves_on_until_its_first_chunk(pg):
    far = Far(anthropic=[ReadTimeout()])
    async with ladder_of(pg, far) as ladder:
        answer = await ladder.ask("swarm-api", ask(stream=True))
        assert answer.first == "a" and [c async for c in answer.value] == ["b"]
    assert await states_in(pg) == [("anthropic", "held"), ("openai", "held")]


async def test_a_stream_without_an_answer_moves_on(pg):
    """It ended before anything came, and whoever began it may have been charged."""
    far = Far(anthropic=[])
    async with ladder_of(pg, far) as ladder:
        answer = await ladder.ask("swarm-api", ask(stream=True))
        assert answer.first == "a" and answer.state.route.name == "openai"
        far.does["openai"] = []
        with pytest.raises(ladders.Refusal) as refused:
            await ladder.ask("swarm-api", ask(stream=True))
    assert refused.value.status == 424 and "sent an empty answer" in refused.value.text
    assert {state for _, state in await states_in(pg)} == {"held"}


@pytest.mark.parametrize("prompt, words", [
    ("a private prompt", "messages.0: 'a  private prompt' is not allowed"),
    ("a private prompt with a long\ntail of text", "bad input: ...prompt with a long tail of te"),
])  # fmt: skip
def test_words_of_a_provider_that_quote_the_request_are_left_out(prompt, words):
    """LiteLLM writes a refusal's text to its log."""
    said = ladders.said(ProviderError(400, words), "k", ask(prompt))
    assert said == "its words quote the request and are left out"
    said = ladders.said(ProviderError(400, "credit too low, key k-1"), "k-1", ask(prompt))
    assert said == "credit too low, key [key]"


async def test_the_log_has_no_prompt_and_no_key(pg, caplog):
    caplog.set_level(logging.DEBUG)
    far = Far(anthropic=ProviderError(401, "bad key: key of hosted-anthropic"),
              openai=ProviderError(500))  # fmt: skip
    async with ladder_of(pg, far) as ladder:
        with pytest.raises(ladders.Refusal) as refused:
            await ladder.ask("swarm-api", ask("a private prompt"))
    assert "swarm-api: route anthropic passed over" in caplog.text
    for said in (caplog.text, refused.value.text):
        assert "key of hosted" not in said and "a private prompt" not in said


def test_a_route_that_is_not_on_is_not_asked():
    behind = routes.groups(states_of("openai=5"))
    assert sorted(behind) == ["openai", "swarm-api", "swarm-review"]
    ladder = ladders.Ladder(behind, Ledger(None), Far())
    with pytest.raises(ladders.Refusal, match="no hosted route is on for anthropic"):
        asyncio.run(ladder.ask("anthropic", ask()))


# --- what is sent, and what it can cost ------------------------------


def test_the_output_is_always_limited():
    state = states_of()[0]
    most = state.route.max_output_tokens
    assert ladders.output_limit(state, ask()) == most
    assert ladders.output_limit(state, ask(max_tokens=5)) == 5
    assert ladders.output_limit(state, ask(max_completion_tokens=7, max_tokens=9)) == 7
    assert ladders.output_limit(state, ask(max_tokens=10**9)) == most


@pytest.mark.parametrize("content", ["", "x", "né" * 50, "\u4e2d\u6587" * 100, "\n\t\"" * 30,
                                     "\ud800"])  # fmt: skip
def test_a_bound_is_above_a_token_for_every_byte(content):
    state = states_of()[0]
    size = len(content.encode("utf-8", "surrogatepass"))
    assert ladders.bound(state, ask(content, max_tokens=10)) >= state.route.cost(size + 500, 10)


async def test_a_request_too_long_for_a_route_goes_to_the_next(pg):
    far = Far()
    states = list(reversed(states_of("anthropic=50,openai=50")))  # openai takes 272,000 bytes
    async with ledger_of(pg) as ledger:
        await start.written(ledger, states)
        ladder = ladders.Ladder(routes.groups(states), ledger, far)
        await ladder.ask("swarm-api", ask("x" * 300_000))
    assert [a[0] for a in far.asked] == ["anthropic"]


@pytest.mark.parametrize("params", [
    {"tools": [{"type": "function"}]}, {"web_search_options": {"x": 1}}, {"n": 2},
    {"service_tier": "priority"}, {"max_tokens": 0}, {"max_tokens": "9"}, {"max_tokens": True},
    {"thinking": {"type": "enabled"}}, {"extra_body": {"speed": "fast"}},
])  # fmt: skip
def test_what_no_hold_covers_is_refused(params):
    with pytest.raises(ladders.Refusal) as refused:
        ask(**params)
    assert refused.value.status == 400


@pytest.mark.parametrize("messages", [
    None, [], ["x"], [{"role": "tool", "content": "x"}], [{"role": "user"}],
    [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "http://x"}}]}],
    [{"role": "assistant", "content": "x", "tool_calls": [{}]}],
])  # fmt: skip
def test_only_text_is_sent(messages):
    with pytest.raises(ladders.Refusal):
        ladders.request_of(messages, {})


def test_text_in_parts_is_text_and_sampling_is_left_out():
    parts = [{"type": "text", "text": "a", "cache_control": {"type": "ephemeral"}},
             {"type": "text", "text": "b"}]  # fmt: skip
    request = ladders.request_of([{"role": "user", "content": parts}],
                                 {"temperature": 0, "stream": True, "stop": ["x"]})  # fmt: skip
    assert request.messages == [{"role": "user", "content": "ab"}]
    assert request == ladders.Request(request.messages, True, None, ["x"])


# --- the gateway's start, and that local-only stays ------------------------------


def entry(tmp_path, **env):
    """entrypoint.sh with stand-ins for `litellm` and `python`; -> (its output, the
    configuration it made, the command it became)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("litellm", "python"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho "RUNS {name} $*"\nenv > "{tmp_path}/env"\n')
        (bin_dir / name).chmod(0o755)
    # /tmp first: the path of this checkout may have a /tmp/ in it
    script = text("deploy", "litellm", "entrypoint.sh").replace("/tmp/", f"{tmp_path}/")
    script = re.sub(r"/config(?=/|\$)", LITELLM, script)
    out = subprocess.run(["sh", "-c", script], capture_output=True, text=True,
                         env={"PATH": f"{bin_dir}:/usr/bin:/bin", **env})  # fmt: skip
    assert out.returncode == 0, out.stderr
    made = yaml.safe_load((tmp_path / "litellm-config.yaml").read_text())
    lines = (tmp_path / "env").read_text().splitlines()
    return out.stdout, made, dict(line.split("=", 1) for line in lines if "=" in line)


def test_the_gateway_is_local_only_without_the_switch(tmp_path):
    said, made, env = entry(tmp_path)
    assert "local-only routing" in said and "RUNS litellm --config" in said
    assert [m["model_name"] for m in made["model_list"]] == ["swarm-local", "swarm-local-35b"]
    assert "fallbacks" not in made["router_settings"] and "custom_provider_map" not in str(made)
    assert env["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"  # nothing is fetched at the start
    assert env["LITELLM_OFFLINE_MODE"] == "true"  # nor later


def test_the_fallback_drill_works_as_before(tmp_path):
    said, made, _ = entry(tmp_path, ROUTE_API_FALLBACK="1", FALLBACK_API_BASE="http://x/v1")
    assert "hosted API fallback ENABLED" in said
    assert "swarm-api-fallback" in [m["model_name"] for m in made["model_list"]]
    assert made["router_settings"] == {
        "routing_strategy": "simple-shuffle",
        "fallbacks": [{"swarm-local": ["swarm-api-fallback"]},
                      {"swarm-local-35b": ["swarm-api-fallback"]}]}  # fmt: skip


def test_the_switch_starts_the_gateway_with_routes(tmp_path):
    said, _, env = entry(tmp_path, HOSTED_ROUTES="1")
    assert "RUNS python -m swarm_gateway.start --config" in said
    assert env["PYTHONPATH"] == LITELLM


def test_kubernetes_stays_local_only():
    """Its ConfigMap has the two files the local gateway needs, and nothing sets the switch."""
    pod = text("deploy", "k8s", "litellm.yaml")
    assert "HOSTED_ROUTES" not in pod and "HOSTED_ROUTES" not in text("deploy", "k8s", "install.sh")
    assert "HOSTED_ROUTES" not in text("deploy", "compose.yaml")


def test_every_variable_of_the_row_is_documented():
    read = re.compile(r"(?:environ|env)(?:\.get\(|\[)\s*[\"']([A-Z][A-Z0-9_]+)[\"']")
    names = set()
    package = os.path.join("deploy", "litellm", "swarm_gateway")
    for path in [*(os.path.join(package, n) for n in os.listdir(os.path.join(ROOT, package))
                   if n.endswith(".py")),
                 "agent/hosted/api_tier.py", "agent/hosted/routes_status.py"]:  # fmt: skip
        names |= set(read.findall(text(path)))
    assert {"HOSTED_ROUTE_CAPS", "ROUTES_LEDGER_URL", "API_TIER_UP"} <= names
    example = text(".env.example")
    assert [n for n in sorted(names) if not re.search(rf"(?m)^#?{n}=", example)] == []


# --- compose, make and the commands ------------------------------


def rendered(*files, env=None):
    cmd = [compose_cli(), "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml")]
    for name in files:
        cmd += ["-f", os.path.join(ROOT, "deploy", name)]
    clean = {k: v for k, v in os.environ.items()
             if k not in ("AGENT_IMAGE", "AGENT_PIDS_LIMIT", "AGENT_MEM_LIMIT")}  # fmt: skip
    out = subprocess.run([*cmd, "--profile", "*", "config", "--format", "json"], cwd=ROOT,
                         env=clean | (env or {}), capture_output=True, text=True)  # fmt: skip
    assert out.returncode == 0, out.stderr[-500:]
    return json.loads(out.stdout)["services"]


def test_compose_passes_no_key_of_a_provider():
    plain, routed = rendered(), rendered("compose.routes.yaml")
    more = set(routed["litellm"]["environment"]) - set(plain["litellm"]["environment"])
    assert more - {"OPENBAO_TOKEN"} == {"HOSTED_ROUTES", "HOSTED_ROUTE_CAPS", "OPENBAO_ADDR",
                    "ROUTES_LEDGER_URL"}  # fmt: skip
    assert routed["litellm"]["environment"]["HOSTED_ROUTE_CAPS"] == ""
    for services in (plain, routed):  # and nothing else in the swarm changes
        services["litellm"].pop("environment")
    assert plain == routed


def test_the_agents_of_the_api_tier_are_agents_without_a_key(tmp_path):
    services = rendered("compose.api-tier.yaml", env={"LITELLM_MASTER_KEY": "sk-master"})
    ours = {n: s for n, s in services.items() if n.startswith("api-agent-")}
    assert {s["environment"]["AGENT_ROLE"] for s in ours.values()} \
        == {"backend", "frontend", "review", "triage"}  # fmt: skip
    for name, service in ours.items():
        like = services[f"agent-{service['environment']['AGENT_ROLE']}"]
        for field in ("networks", "read_only", "cap_drop", "security_opt", "tmpfs", "init"):
            assert service[field] == like[field], (name, field)
        assert list(service["networks"]) == ["swarm-internal"] and "ports" not in service
        assert "build" not in service and service["image"] == "swarm-agent:dev"
        env = service["environment"]
        assert (env["WORKER_TIERS"], env["AIDER_MODEL"]) == ("api", "openai/swarm-api")
        assert env["OPENAI_API_KEY"] == "none" and "sk-master" not in json.dumps(service)
        assert like["environment"]["WORKER_TIERS"] == "default"
    # what the engine and the reviewers of such a worker are pointed at
    code = ("from agent import sandbox, verifier\n"
            "print(sandbox.ENGINE, sandbox.MODEL, sandbox.EDITOR_MODEL, verifier.OPENAI_BASE,"
            " verifier.MODEL, verifier.api_key_header())")  # fmt: skip
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                         env={"PATH": os.environ["PATH"], **env})  # fmt: skip
    model, ours = "openai/swarm-api", "http://127.0.0.1:4001/v1"
    assert out.stdout.split() == ["aider", model, model, ours, "swarm-api", "{}"], out.stderr


@pytest.mark.parametrize("target, runs", [
    ("litellm-routes", "./scripts/litellm_routes.sh"),
    ("litellm-smoke", "./scripts/gateway_smoke.sh"),
    ("api-tier", "./scripts/api_tier.sh start"), ("api-tier-stop", "./scripts/api_tier.sh stop"),
])  # fmt: skip
def test_the_targets(target, runs):
    out = subprocess.run(["make", "-n", "--no-print-directory", target], cwd=ROOT,
                         capture_output=True, text=True)  # fmt: skip
    assert out.stdout.strip() == runs, out.stderr


def test_make_litellm_alone_knows_no_route():
    out = subprocess.run(["make", "-n", "--no-print-directory", "litellm"], cwd=ROOT,
                         capture_output=True, text=True)  # fmt: skip
    assert "routes" not in out.stdout and "--profile litellm up -d" in out.stdout


RUNTIME = """#!/bin/sh
# a container runtime with a started swarm; what it is asked is written down
echo "$*" >> "$LOG"
case "$1 $2" in
  "ps -q") for s in $UP; do case "$*" in *service=$s*) echo "id-$s" ;; esac; done ;;
  "ps "*) ;;
  "run --rm") printf '%b' "$HOSTED_NAMES"; exit "${RUN_EXIT:-0}" ;;
  "logs "*) printf 'litellm: hosted route anthropic: %s\\nnoise\\n' "$ROUTE" ;;
esac
"""


@pytest.fixture
def machine(tmp_path):
    """The commands of this checkout with stand-ins for the runtime, nats and curl."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("podman", RUNTIME), ("nats", '#!/bin/sh\necho "nats $*" >> "$LOG"\n'),
                       ("curl", "#!/bin/sh\nexit 0\n")):  # fmt: skip
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    tree = tmp_path / "tree"
    shutil.copytree(ROOT, tree, symlinks=True, ignore=lambda d, names: [
        n for n in names if d == ROOT and n not in ("scripts", "deploy", "mk", "Makefile")
        or n in (".secrets", ".local", ".env", "__pycache__")])  # fmt: skip
    (tree / "deploy/.secrets").mkdir()
    (tree / "deploy/.secrets/swarm-admin.token").write_text("s3cret\n")
    log = tmp_path / "log"

    def run(*command, **env):
        log.write_text("")
        base = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "LOG": str(log),
                "UP": "postgres openbao forgejo litellm"}  # fmt: skip
        out = subprocess.run(command, cwd=tree, env=base | env, capture_output=True, text=True)
        return out.returncode, out.stdout + out.stderr, log.read_text()

    return run


def test_api_tier_starts_only_with_a_route_on(machine):
    code, said, did = machine("scripts/api_tier.sh", "start", HOSTED_NAMES="swarm-review\\n")
    assert code == 1 and "no hosted route for tasks is on" in said and " up " not in did
    code, said, did = machine("scripts/api_tier.sh", "start", UP="postgres openbao forgejo")
    assert code == 1 and "the model gateway is not running: make litellm-routes" in said
    code, said, did = machine("scripts/api_tier.sh", "start", RUN_EXIT="1",
                              HOSTED_NAMES="no key of the model gateway in OpenBao")  # fmt: skip
    assert code == 1 and "no key of the model gateway in OpenBao" in said and " up " not in did
    code, said, did = machine("scripts/api_tier.sh", "start",
                              HOSTED_NAMES="swarm-api\\nanthropic\\n")  # fmt: skip
    assert code == 0, said
    assert "consumer edit SWARM_TASKS backend-api" in did  # its queue exists
    assert re.search(
        r"-f deploy/compose.api-tier.yaml up -d api-agent-backend .*api-agent-triage", did
    )
    assert "9b-q4" not in did
    # the label comes before who acts on it, and its token is in no argument
    assert did.index("forgejo_admin.py label tier:api ") < did.index(" up -d api-agent-backend")
    assert "s3cret" not in did


def test_api_tier_stops_with_the_swarm(machine):
    code, said, did = machine("scripts/api_tier.sh", "stop")
    assert (code, said) == (0, "") and " rm " not in did
    code, said, did = machine("scripts/api_tier.sh", "stop", UP="api-agent-review")
    assert (
        code == 0 and "-f deploy/compose.api-tier.yaml rm --stop --force api-agent-backend" in did
    )
    assert "./scripts/api_tier.sh stop # lane B" in text("scripts", "stop.sh")


def test_the_api_agents_are_renewed_or_stopped(machine):
    """Left as they are, they would go on in the repository that was active before."""
    code, said, did = machine("scripts/api_tier.sh", "renew", HOSTED_NAMES="swarm-api\\n")
    assert (code, said) == (0, "") and "api-agent-backend " not in did  # none runs: none starts
    up = "postgres openbao forgejo litellm api-agent-review"
    code, _, did = machine("scripts/api_tier.sh", "renew", UP=up, HOSTED_NAMES="swarm-api\\n")
    assert code == 0 and " up -d api-agent-backend" in did and " rm " not in did
    for off in ({"UP": up, "HOSTED_NAMES": "swarm-review\\n"},
                {"UP": up.replace("litellm ", "")}):  # fmt: skip
        code, said, did = machine("scripts/api_tier.sh", "renew", **off)
        assert code == 0 and "are stopped" in said and " up " not in did
        assert "rm --stop --force api-agent-backend" in did


@pytest.mark.parametrize("role", ["backend", "triage"])
def test_add_repo_takes_the_api_agents_along(tmp_path, role):
    """The command itself, to its end, on a machine of stand-ins."""
    tree = Tree(tmp_path)
    renew = tree.dir / "scripts/api_tier.sh"
    renew.write_text('#!/bin/sh\necho "api_tier $*, now $(cat deploy/.env)" >> "$STUB/calls"\n'
                     'exit "${RENEW_EXIT:-0}"\n')  # fmt: skip
    renew.chmod(0o755)
    for name in ("target_build", "forgejo_gates", "forgejo_setup"):  # what they reach is not here
        (tree.dir / f"scripts/{name}.sh").write_text("#!/bin/sh\n")
    repo = tree.repo()
    (repo / ".swarm").mkdir()
    (repo / ".swarm/checks.toml").write_text('[[full]]\nrun = ["true"]\n')
    tree.git(repo, "add", "-A")
    tree.git(repo, "commit", "-qm", "checks")
    tree.git(repo, "branch", "integration")
    with open(tree.tmp / "gitconfig", "a") as f:  # what Forgejo would give back
        f.write(f'[url "file://{repo}"]\ninsteadOf = http://localhost:3000/swarm/app.git\n')
    (tree.stub / "sha").write_text("1" * 40)
    tree.state(SPINE + "there\n")
    (tree.dir / "deploy/.local/repos").mkdir(parents=True)
    (tree.dir / "deploy/.local/repos/app").write_text(f"{repo}\n")
    assert tree.make("add-repo", f"SRC={repo}").returncode == 0
    assert "api_tier" not in tree.calls()
    tree.state(SPINE + f"there\nup api-agent-{role}\n")
    said = tree.make("add-repo", f"SRC={repo}")
    assert said.returncode == 0, said.stderr
    calls = tree.calls()
    assert calls.count("api_tier renew") == 1 and "FORGEJO_REPO=app" in calls
    # what cannot be renewed nor stopped is not passed over in silence
    assert tree.make("add-repo", f"SRC={repo}", RENEW_EXIT="1").returncode != 0


def test_start_takes_the_api_agents_along():
    """`make start` may have built their image again."""
    lines = text("scripts", "start.sh").splitlines()
    (at,) = [n for n, line in enumerate(lines) if "api_tier.sh renew || exit 1" in line]
    assert "in backend frontend review triage; do # lane B" in lines[at - 1]
    assert lines.index("logged swarm make --no-print-directory swarm") < at


class Forgejo:
    """What scripts/forgejo_admin.py asks: labels, three a page."""

    def __init__(self, *names):
        self.names = list(names)

    def __call__(self, method, path, missing_ok=False, json=None):
        assert path.startswith("/repos/swarm/sandbox-repo/labels")
        if method == "POST":
            return self.names.append(json["name"])
        page = int(path.rsplit("page=", 1)[1])
        return [{"name": n} for n in self.names[3 * (page - 1) : 3 * page]]


def test_the_label_is_made_once(capsys):
    forgejo = Forgejo("swarm-ready", "bug", "role:backend", "role:review")
    for _ in range(2):  # Forgejo itself would make a second one of the same name
        forgejo_admin.label(forgejo, "tier:api", "what it does")
    assert forgejo.names[4:] == ["tier:api"]
    assert capsys.readouterr().out == "changed: the label tier:api\n"


async def test_make_task_takes_the_label_of_the_api_tier(pg, monkeypatch, capsys):
    """From the command to the queue the agents of the tier listen to."""
    labels = ["swarm-ready", "role:backend", "tier:api"]
    opened, ingest = [], sync.ingest

    def call(method, path, token, **kw):
        if path == "/labels":
            return [{"id": n, "name": name} for n, name in enumerate(labels)]
        opened.append({"number": 7, "title": kw["json"]["title"], "body": kw["json"]["body"],
                       "html_url": "http://localhost:3000/i/7",
                       "labels": [{"name": labels[n]} for n in kw["json"]["labels"]]})  # fmt: skip
        return opened[-1]

    async def nothing(issues):
        return 0

    async def task_of(issue):
        return "0a1b"

    class Pool:
        def acquire(self):
            return contextlib.nullcontext(pg)

        async def close(self):
            pass

    async def create_pool(*_, **__):
        return Pool()

    for where, name, what in ((new_task, "_call", call), (new_task, "task_of", task_of),
                              (sync, "ingest", nothing), (sync.asyncpg, "create_pool", create_pool),
                              (sync, "fetch_swarm_ready_issues", lambda token: []),
                              (openbao, "lease_secret", lambda name: "t"),
                              (sys, "stdin", io.StringIO("how"))):  # fmt: skip
        monkeypatch.setattr(where, name, what)
    monkeypatch.setenv("TASK_TITLE", "do it")
    monkeypatch.setenv("TASK_LABELS", "tier:api")
    monkeypatch.delenv("TASK_ROLE", raising=False)
    await asyncio.to_thread(new_task.main)
    assert "task 0a1b" in capsys.readouterr().out
    assert await ingest(opened) == 1
    assert await pg.fetchval("SELECT subject FROM outbox") == "swarm.tasks.backend.api"
    # without the label the command says what makes it; no other tier has a worker
    labels.remove("tier:api")
    with pytest.raises(SystemExit, match="make api-tier makes tier:api"):
        await asyncio.to_thread(new_task.main)
    for other in ("tier:35b-q4", "tier:api2", "tier:"):
        monkeypatch.setenv("TASK_LABELS", other)
        with pytest.raises(SystemExit, match="no worker here listens"):
            new_task.request()


def test_make_task_says_when_nobody_takes_it(tmp_path):
    tree = Tree(tmp_path)
    for running, labels, says in (("", "tier:api", True), ("", "bug,tier:api", True),
                                  ("", "bug", False),
                                  ("up api-agent-backend\n", "bug tier:api", False)):  # fmt: skip
        tree.state(SPINE + running)
        said = tree.make("task", "TITLE=x", f"LABELS={labels}")
        assert said.returncode == 0, said.stderr
        assert ("no agent takes tier:api now" in said.stdout) is says, (running, labels)


def test_reviews_that_are_not_switched_on_are_said(machine):
    """REVIEW_ROUTE says who reads; RUBRIC_ENABLED and CODEX_REVIEW say whether anybody does."""
    note = "REVIEW_ROUTE is set, but no review is switched on"
    for env, says in (({}, False), ({"REVIEW_ROUTE": "swarm-review"}, True),
                      ({"REVIEW_ROUTE": "swarm-review", "RUBRIC_ENABLED": "1"}, False),
                      ({"REVIEW_ROUTE": "swarm-review", "CODEX_REVIEW": "1"}, False)):  # fmt: skip
        for route in ("on, model", "off, no cap"):
            code, said, _ = machine("scripts/litellm_routes.sh", ROUTE=route, **env)
            assert code == 0 and (note in said) is says, env
    for said in (text("deploy", "agent-settings.toml"), text(".env.example"),
                 text("scripts", "litellm_routes.sh")):  # fmt: skip
        (line,) = [x for x in said.splitlines() if "swarm-review" in x]
        assert "RUBRIC_ENABLED=1" in line and "CODEX_REVIEW=1" in line


def test_litellm_routes_says_which_are_on(machine):
    code, said, did = machine("scripts/litellm_routes.sh", ROUTE="on, model")
    assert code == 0 and "hosted route anthropic: on, model" in said and "make api-tier" in said
    assert "noise" not in said
    assert re.search(r"compose.routes.yaml --profile litellm up -d --force-recreate litellm\n", did)
    assert "sk-" not in did and "Bearer" not in did  # the key is in no argument
    code, said, _ = machine("scripts/litellm_routes.sh", ROUTE="off, no cap")
    assert code == 0 and "with the local model only" in said


def test_the_scripts_can_be_run():
    for name in ("litellm_routes.sh", "gateway_smoke.sh", "api_tier.sh"):
        assert os.stat(os.path.join(ROOT, "scripts", name)).st_mode & stat.S_IXUSR


# --- a gateway for the agent's side ------------------------------


class Gate(ThreadingHTTPServer):
    """The gateway as an agent meets it: checks the agents' key, answers with `reply`."""

    daemon_threads = True

    def __init__(self, address=("127.0.0.1", 0)):
        super().__init__(address, GateHandler)
        self.reply, self.asked = (200, "VERDICT: PASS"), []
        self.models = ["swarm-local", "swarm-local-35b", "swarm-api", "anthropic"]

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}/v1"


class GateHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def answer(self, status, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health/liveliness":
            return self.answer(200, "alive")
        if self.headers["authorization"] != "Bearer sk-agents-1":
            return self.answer(401, {"error": {"message": "this is not a key of the gateway"}})
        return self.answer(200, {"data": [{"id": n} for n in self.server.models]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.asked.append((self.path, self.headers["authorization"], body))
        status, said = self.server.reply
        if status != 200:
            return self.answer(status, {"error": {"message": said}})
        return self.answer(200, {"choices": [{"message": {"content": said}}],
                                 "usage": {"completion_tokens": 3}})  # fmt: skip


@pytest.fixture
def gate(monkeypatch, far):
    server = Gate()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    far.secrets["gateway-agents"] = {"api_key": "sk-agents-1"}
    monkeypatch.setattr(openbao, "OPENBAO_ADDR", far.url)
    monkeypatch.setattr(openbao, "OPENBAO_TOKEN", far.token)
    monkeypatch.setenv("GATEWAY_URL", server.url)
    for name in ("VERIFIER_API_BASE", "VERIFIER_MODEL", "REVIEW_ROUTE", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    # the local model: nobody may fall back to it without being seen
    monkeypatch.setattr(verifier, "OPENAI_BASE", "http://127.0.0.1:9/local")
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("route", ["swarm-review", "anthropic"])
def test_a_reviewer_reads_through_the_route(gate, monkeypatch, route):
    monkeypatch.setenv("REVIEW_ROUTE", route)
    assert verifier.review_with_lens("security", "the diff")["verdict"] == "PASS"
    gate.reply = (200, "SCORE: 4/4")
    assert verifier.grade_rubric("the diff")["verdict"] == "HIT"
    for path, sent_key, body in gate.asked:
        assert (path, sent_key) == ("/v1/chat/completions", "Bearer sk-agents-1")
        assert body["model"] == route and "the diff" in body["messages"][0]["content"]
        assert body["max_tokens"] == gateway.REVIEW_TOKENS
    assert len(gate.asked) == 2


def test_three_lenses_fit_under_a_small_cap_together():
    """What each may cost is held while they are out: with the diff, less than $5 for four
    reviews at once."""
    route = routes.load(ROUTES)[0]
    request = ask("x" * 10_000, max_tokens=gateway.REVIEW_TOKENS)
    assert 12 * ladders.bound(routes.State(route, D(5), "k", ""), request) < 5


def test_without_the_setting_the_local_model_reads(gate, monkeypatch):
    sent = []

    def post(url, json=None, timeout=None):  # no header: as before
        sent.append(url)
        raise requests.ConnectionError("local")

    monkeypatch.setattr(verifier.requests, "post", post)
    assert verifier.review_with_lens("qa", "d")["verdict"] == "ERROR"
    assert sent == ["http://127.0.0.1:9/local/chat/completions"] and gate.asked == []


@pytest.mark.parametrize("name", ["VERIFIER_API_BASE", "VERIFIER_MODEL"])
def test_the_verifiers_own_settings_win(gate, monkeypatch, name):
    monkeypatch.setenv("REVIEW_ROUTE", "swarm-review")
    monkeypatch.setenv(name, "something")
    assert verifier.review_with_lens("qa", "d")["verdict"] == "ERROR"  # the local one, not there
    assert gate.asked == []


@pytest.mark.parametrize("reply, says", [
    ((402, "no hosted route is left for swarm-review. anthropic: its cap of $5"), "its cap of $5"),
    ((403, "no hosted route is on for 'swarm-review'"), "no hosted route is on"),
    ((200, None), "gave no text"), ((200, "  "), "gave no text"),
])  # fmt: skip
def test_a_reviewer_without_an_answer_does_not_approve(gate, monkeypatch, reply, says):
    """Off, capped or empty: an ERROR, which blocks, and no other model is asked instead."""
    monkeypatch.setenv("REVIEW_ROUTE", "swarm-review")
    gate.reply = reply
    found = verifier.verify("the diff", ["architect", "qa"])
    assert found["verdict"] == "BLOCK" and len(gate.asked) == 2
    assert all(f["verdict"] == "ERROR" and says in f["notes"] for f in found["findings"])
    graded = verifier.grade_rubric("the diff")
    assert graded["verdict"] == "MISS" and graded["error"] and says in graded["notes"]


def test_a_gateway_or_openbao_that_is_down_does_not_approve(gate, far, monkeypatch):
    monkeypatch.setenv("REVIEW_ROUTE", "swarm-review")
    del far.secrets["gateway-agents"]
    found = verifier.review_with_lens("qa", "d")
    assert found["verdict"] == "ERROR" and "make litellm-routes" in found["notes"]
    far.secrets["gateway-agents"] = {"api_key": "sk-agents-1"}
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:9/v1")
    assert verifier.review_with_lens("qa", "d")["verdict"] == "ERROR"


def test_the_gate_before_the_push_blocks_on_a_capped_reviewer(gate, monkeypatch):
    """And REVIEW_ROUTE changes who reads, not what is reviewed."""
    before = [review_gate.wanted(hard) for hard in (True, False)]
    monkeypatch.setenv("REVIEW_ROUTE", "swarm-review")
    assert [review_gate.wanted(hard) for hard in (True, False)] == before
    assert review_gate.review("the diff", hard=True)["verdict"] == "PASS"
    gate.reply = (402, "its cap is reached")
    assert review_gate.review("the diff", hard=True)["verdict"] == "BLOCK"


def test_the_names_that_are_on(gate, far, capsys):
    assert gateway.main() == 0 and capsys.readouterr().out == "swarm-api\nanthropic\n"
    far.secrets["gateway-agents"] = {"api_key": "old"}
    assert gateway.main() == 1 and "not a key of the gateway" in capsys.readouterr().err


def smoke(url, key="sk-agents-1"):
    out = subprocess.run(
        [os.path.join(ROOT, "scripts", "gateway_smoke.sh")], capture_output=True, text=True,
        env={"PATH": os.environ["PATH"], "GATEWAY": url, "LITELLM_MASTER_KEY": key})  # fmt: skip
    lines = out.stdout.splitlines()
    return out.returncode, [line.split()[0] for line in lines], out.stdout


def test_litellm_smoke(gate):
    """Against the running gateway; the live proof runs the same script."""
    url = gate.url.removesuffix("/v1")
    code, marks, said = smoke(url)
    assert (code, marks) == (1, ["ok", "ok", "ok", "FAIL", "ok", "FAIL"])
    assert "no hosted route is on: swarm-api anthropic" in said
    gate.models = ["swarm-local", "swarm-local-35b"]
    assert smoke(url)[:2] == (0, ["ok"] * 5 + ["PASS"])
    assert gate.asked[-1][2]["model"] == "swarm-local"
    gate.reply = (500, "no model server")
    code, marks, said = smoke(url)
    assert (code, marks[-2:]) == (1, ["FAIL", "FAIL"]) and "no model server" in said
    code, marks, said = smoke(url, key="wrong")
    assert (code, marks) == (1, ["ok", "ok", "FAIL", "FAIL", "FAIL", "FAIL"])
    assert smoke("http://127.0.0.1:9")[:2] == (1, ["FAIL", "FAIL"])


def nobody_at(address):
    with socket.socket() as port:
        port.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            port.bind((address, 4000))
        except OSError:
            pytest.skip("a gateway of this machine answers on every address (SWARM_BIND_ADDR)")


def test_litellm_smoke_waits_for_a_gateway_that_starts(gate, tmp_path):
    """`make litellm` ends when the container is started; LiteLLM listens half a minute later."""
    nobody_at("127.0.0.77")
    runtime = tmp_path / "podman"
    runtime.write_text('#!/bin/sh\ncase "$*" in *service=litellm*) echo 0123 ;; esac\n')
    runtime.chmod(0o755)
    late = []

    def comes():
        time.sleep(8)
        late.append(Gate(("127.0.0.77", 4000)))
        late[0].models = ["swarm-local"]
        late[0].serve_forever()

    threading.Thread(target=comes, daemon=True).start()
    out = subprocess.run(
        [os.path.join(ROOT, "scripts", "gateway_smoke.sh")], capture_output=True, text=True,
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "SWARM_BIND_ADDR": "127.0.0.77",
             "LITELLM_MASTER_KEY": "sk-agents-1"})  # fmt: skip
    for one in late:
        one.shutdown()
        one.server_close()
    assert out.returncode == 0 and out.stdout.endswith("PASS\n"), out.stdout + out.stderr


def test_litellm_smoke_names_a_container_that_never_answers(tmp_path):
    """It waits by the clock and while the container is there; then it says which log to read."""
    nobody_at("127.0.0.78")
    runtime = tmp_path / "podman"
    runtime.write_text('#!/bin/sh\ncase "$*" in *service=litellm*) echo 0123 ;; esac\n')
    late = tmp_path / "date"  # three minutes pass between two looks at the clock
    late.write_text(f"#!/bin/sh\necho x >> {tmp_path}/n\necho $(($(wc -l < {tmp_path}/n) * 100))\n")
    for program in (runtime, late):
        program.chmod(0o755)
    out = subprocess.run(
        [os.path.join(ROOT, "scripts", "gateway_smoke.sh")], capture_output=True, text=True,
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "SWARM_BIND_ADDR": "127.0.0.78",
             "LITELLM_MASTER_KEY": "sk-agents-1"})  # fmt: skip
    assert out.returncode == 1 and "is there and does not answer: podman logs 0123" in out.stdout


# --- the api tier's desk ------------------------------


@pytest.fixture
def desk(gate):
    server = api_tier.desk(("127.0.0.1", 0))
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()
    server.server_close()


def test_the_desk_adds_the_key_the_engine_does_not_have(gate, desk, monkeypatch):
    body = {"model": "swarm-api", "messages": [{"role": "user", "content": "x"}]}
    resp = requests.post(f"{desk}/chat/completions", json=body, timeout=10,
                         headers={"Authorization": "Bearer none"})  # fmt: skip
    assert resp.json()["choices"][0]["message"]["content"] == "VERDICT: PASS"
    assert gate.asked == [("/v1/chat/completions", "Bearer sk-agents-1", body)]
    assert "sk-agents-1" not in os.environ.values()
    gate.reply = (402, "no hosted route is left")
    resp = requests.post(f"{desk}/chat/completions", json=body, timeout=10)
    assert resp.status_code == 402 and "no hosted route is left" in resp.text
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:9/v1")
    resp = requests.post(f"{desk}/chat/completions", json=body, timeout=10)
    assert resp.status_code == 502 and "does not answer" in resp.json()["error"]["message"]


def test_the_desk_does_one_thing(gate, desk):
    assert requests.post(f"{desk}/embeddings", json={}, timeout=10).status_code == 404
    assert requests.get(f"{desk}/models", timeout=10).status_code == 501
    assert gate.asked == []


@pytest.mark.parametrize("base", ["", "http://litellm:4000/v1", "http://127.0.0.1/v1"])
def test_the_desk_is_on_the_containers_own_loopback(monkeypatch, base):
    monkeypatch.setenv("OPENAI_API_BASE", base)
    with pytest.raises(SystemExit, match="OPENAI_API_BASE"):
        api_tier.main()


# --- make status ------------------------------


async def add_task(pg, labels, status="pending", engine=""):
    await pg.execute(
        "INSERT INTO tasks(task_id, role, status, budget_tokens, labels, engine) "
        "VALUES(gen_random_uuid(), 'backend', $1, 1, $2, $3)", status, labels, engine)  # fmt: skip


async def test_status_says_nothing_on_a_machine_without_routes(pg):
    assert "agent.hosted.routes_status" in lane_b_status.PARTS
    await add_task(pg, ["bug"])
    assert await routes_status.brief(pg) == []


async def test_status_tells_what_waits_and_what_is_spent(pg, monkeypatch):
    monkeypatch.delenv("API_TIER_UP", raising=False)
    await add_task(pg, ["tier:api"])
    await add_task(pg, ["tier:api"], "done")
    await add_task(pg, ["tier:api"], engine="claude")  # the engine lane's
    (line,) = await routes_status.brief(pg)
    assert "1 task(s) labelled tier:api wait" in line and "make api-tier" in line
    monkeypatch.setenv("API_TIER_UP", "1")
    assert await routes_status.brief(pg) == ["api tier: its agents are up, 1 task(s) wait"]

    async with ledger_of(pg) as ledger:
        await start.written(ledger, states_of("anthropic=5"))
        await ledger.settle(await ledger.reserve("anthropic", D(1), D(5)), D("0.25"), 1, 1)
        await ledger.reserve("anthropic", D("0.5"), D(5))
    monkeypatch.setattr(routes_status, "answering", lambda: ["swarm-api"])
    said = (await routes_status.brief(pg))[0]
    assert said == ("hosted route anthropic: on; $0.75 of $5.00 used, $0.50 of it held for calls "
                    "that are out or were lost")  # fmt: skip
    monkeypatch.setattr(routes_status, "answering", list)  # `make litellm` since then
    assert "off, the gateway does not run with its routes now" in (await routes_status.brief(pg))[0]
