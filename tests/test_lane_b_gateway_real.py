"""Lane B, row B6, against the real LiteLLM: the image deploy/compose.yaml pins, started
with the repository's own entrypoint and configuration. The providers, OpenBao and the
local model server are stand-ins on this machine; the ledger is a schema of the test
database. Nothing here reaches the internet.

Skipped, with the reason, where docker, the image or Postgres is missing:
    docker pull <the image of deploy/compose.yaml's litellm service>
"""

import asyncio
import concurrent.futures
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from decimal import Decimal

import pytest
import requests
import yaml

from agent import gateway, openbao, verifier
from agent.hosted import api_tier
from tests.conftest import DATABASE_URL
from tests.hosted_route_standins import TEXT, StandIn

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER = "sk-master-of-the-test"
KEYS = {"anthropic": "sk-ant-key-of-the-test", "openai": "sk-oai-key-of-the-test"}
PROMPT = "a-prompt-nobody-may-find-in-a-log"


def pinned_image() -> str:
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        return yaml.safe_load(f)["services"]["litellm"]["image"]


def docker(*args, check=True):
    out = subprocess.run(["docker", *args], capture_output=True, text=True)
    assert not check or out.returncode == 0, out.stderr[-1000:]
    return out.stdout + out.stderr


async def sql(statement, schema, *args):
    import asyncpg

    conn = await asyncpg.connect(DATABASE_URL, server_settings={"search_path": schema})
    try:
        return await conn.fetch(statement, *args)
    finally:
        await conn.close()


class Gateway:
    """The gateway in its container, on this machine's network."""

    def __init__(self, config, far, schema):
        self.config, self.far, self.schema = config, far, schema
        self.name = f"lane-b-gateway-{uuid.uuid4().hex[:8]}"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        entry = config / "entrypoint.sh"  # its port, and nothing else, is the test's
        entry.write_text(entry.read_text().replace("4000 --host 0.0.0.0",
                                                   f"{self.port} --host 127.0.0.1"))  # fmt: skip
        self.url = f"http://127.0.0.1:{self.port}"

    def start(self, caps, **more):
        self.stop()
        ledger = f"{DATABASE_URL}?options={urllib.parse.quote('-csearch_path=' + self.schema)}"
        env = {
            "OLLAMA_OPENAI_BASE": f"{self.far.url}/v1", "VLLM_OPENAI_BASE": f"{self.far.url}/v1",
            "ROUTE_API_FALLBACK": "0", "LITELLM_MASTER_KEY": MASTER, "HOSTED_ROUTES": "1",
            "HOSTED_ROUTE_CAPS": caps, "OPENBAO_ADDR": self.far.url,
            "OPENBAO_TOKEN": self.far.token, "ROUTES_LEDGER_URL": ledger,
        } | more  # fmt: skip
        docker("run", "-d", "--name", self.name, "--network", "host",
               "-v", f"{self.config}:/config:ro", *(f"-e{k}={v}" for k, v in env.items()),
               "--entrypoint", "/bin/sh", pinned_image(), "/config/entrypoint.sh")  # fmt: skip
        for _ in range(120):
            try:
                if requests.get(f"{self.url}/health/liveliness", timeout=2).ok:
                    return
            except requests.RequestException:
                time.sleep(1)
        raise AssertionError(self.logs()[-3000:])

    def stop(self):
        docker("rm", "-f", self.name, check=False)

    def logs(self):
        return docker("logs", self.name)

    def chat(self, model="swarm-api", key=MASTER, **more):
        body = {"model": model, "messages": [{"role": "user", "content": PROMPT}]} | more
        return requests.post(f"{self.url}/v1/chat/completions", json=body, timeout=90,
                             headers={"Authorization": f"Bearer {key}"})  # fmt: skip

    def ledger(self):
        rows = asyncio.run(sql("SELECT name, used_usd FROM hosted_routes", self.schema))
        return {r["name"]: r["used_usd"] for r in rows}

    def states(self):
        rows = asyncio.run(sql("SELECT route, state FROM hosted_route_calls ORDER BY id",
                               self.schema))  # fmt: skip
        return [(r["route"], r["state"]) for r in rows]


@pytest.fixture(scope="module")
def far():
    with StandIn() as standin:
        standin.keys = dict(KEYS)
        for provider, key in KEYS.items():
            standin.secrets[f"hosted-{provider}"] = {"api_key": key}
        yield standin


def configuration(directory):
    config = directory / "config"
    shutil.copytree(os.path.join(ROOT, "deploy", "litellm"), config,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    config.chmod(0o755)
    return config


@pytest.fixture(scope="module")
def running(far, tmp_path_factory):
    if not shutil.which("docker"):
        pytest.skip("no docker to run the LiteLLM image with")
    if subprocess.run(
        ["docker", "image", "inspect", pinned_image()], capture_output=True
    ).returncode:
        pytest.skip(f"the LiteLLM image is not here: docker pull {pinned_image()}")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    try:
        asyncio.run(sql(f"CREATE SCHEMA {schema}", "public"))
    except OSError as err:
        if os.environ.get("REQUIRE_POSTGRES") == "1":
            pytest.fail(f"REQUIRE_POSTGRES=1 but Postgres is not reachable: {err}")
        pytest.skip(f"Postgres not reachable at DATABASE_URL ({err})")
    config = configuration(tmp_path_factory.mktemp("gateway"))
    table = (config / "routes.toml").read_text()
    for name, base in (("anthropic", far.url), ("openai", f"{far.url}/v1")):
        table = table.replace(
            f'provider = "{name}"\n', f'provider = "{name}"\napi_base = "{base}"\n'
        )
    (config / "routes.toml").write_text(table)
    one = Gateway(config, far, schema)
    try:
        with open(os.path.join(ROOT, "db", "migrations", "019_hosted_routes.sql")) as f:
            for statement in f.read().split(";\n"):
                if statement.strip():
                    asyncio.run(sql(statement, schema))
        one.start("anthropic=1,openai=1")
        yield one
    finally:
        one.stop()
        asyncio.run(sql(f"DROP SCHEMA {schema} CASCADE", "public"))


@pytest.fixture
def gate(running, far):
    """The gateway with nothing spent and providers that answer."""
    asyncio.run(sql("DELETE FROM hosted_route_calls", running.schema))
    asyncio.run(sql("UPDATE hosted_routes SET used_usd = 0", running.schema))
    far.answers = {"anthropic": "ok", "openai": "ok"}
    far.calls.clear()
    far.delay, far.text, far.usage = 0.0, TEXT, (1200, 340)
    return running


def asked(far):
    return [c["provider"] for c in far.calls]


def streamed(resp):
    lines = [line[6:] for line in resp.iter_lines(decode_unicode=True) if line.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    return [json.loads(line) for line in lines[:-1]]


def test_the_local_route_is_as_it_was(gate, far):
    assert requests.get(f"{gate.url}/v1/models", timeout=10).status_code == 401
    assert gate.chat("swarm-local", key="sk-wrong").status_code == 401
    answer = gate.chat("swarm-local", max_tokens=20, temperature=0.3).json()
    assert answer["choices"][0]["message"]["content"] == TEXT
    assert answer["usage"]["total_tokens"] == 1540
    chunks = streamed(gate.chat("swarm-local", stream=True, stream_options={"include_usage": True}))
    assert chunks[-1]["usage"]["completion_tokens"] == 340
    assert asked(far) == ["local", "local"] and gate.states() == []
    assert far.calls[0]["body"]["temperature"] == 0.3
    assert far.calls[0]["body"]["model"] == "maxwell1500/ornith-9b:Q4_K_M"


def test_make_litellm_is_local_only_and_its_drill_works(gate, far, tmp_path):
    """The gateway without the switch, as `make litellm` starts it: the smoke command's
    checks pass, keys and caps change nothing; and the RUNBOOK's fallback drill."""
    alone = Gateway(configuration(tmp_path), far, gate.schema)
    try:
        alone.start("anthropic=1,openai=1", HOSTED_ROUTES="0")
        out = subprocess.run(
            [os.path.join(ROOT, "scripts", "gateway_smoke.sh")], capture_output=True, text=True,
            env={"PATH": os.environ["PATH"], "GATEWAY": alone.url, "LITELLM_MASTER_KEY": MASTER,
                 "HOME": str(tmp_path)})  # fmt: skip
        assert out.stdout.splitlines()[-1] == "PASS", out.stdout + out.stderr
        assert "Traceback" not in alone.logs() and asked(far) == ["local"]
        alone.start("", HOSTED_ROUTES="0", ROUTE_API_FALLBACK="1", FALLBACK_API_MODEL="openai/any",
                    FALLBACK_API_BASE=f"{far.url}/v1", FALLBACK_API_KEY=KEYS["openai"],
                    OLLAMA_OPENAI_BASE="http://127.0.0.1:9/v1",
                    VLLM_OPENAI_BASE="http://127.0.0.1:9/v1")  # fmt: skip
        resp = alone.chat("swarm-local")
        assert resp.json()["choices"][0]["message"]["content"] == TEXT, resp.text
        assert asked(far) == ["local", "openai"] and far.calls[1]["key"] == KEYS["openai"]
    finally:
        alone.stop()


def test_the_gateway_says_which_routes_are_on(gate):
    said = [line for line in gate.logs().splitlines() if line.startswith("litellm: hosted route")]
    assert len(said) == 2 and all(": on, " in line for line in said)
    listed = requests.get(f"{gate.url}/v1/models", timeout=10,
                          headers={"Authorization": f"Bearer {MASTER}"}).json()  # fmt: skip
    assert [m["id"] for m in listed["data"]] == ["swarm-local", "swarm-local-35b", "swarm-api",
                                                 "swarm-review", "anthropic", "openai"]  # fmt: skip


def test_the_first_route_answers_with_its_own_key(gate, far):
    resp = gate.chat(max_tokens=2000, temperature=0)
    assert resp.status_code == 200, resp.text
    assert resp.json()["choices"][0]["message"]["content"] == TEXT
    (call,) = far.calls
    assert (call["provider"], call["path"], call["key"]) == ("anthropic", "/v1/messages",
                                                             KEYS["anthropic"])  # fmt: skip
    # what the newest models refuse is not in it
    assert set(call["body"]) == {"model", "messages", "max_tokens"}
    assert (call["body"]["model"], call["body"]["max_tokens"]) == ("claude-opus-5-6", 2000)
    # 1200 in and 340 out, at the file's prices
    assert gate.ledger() == {"anthropic": Decimal("0.01276"), "openai": Decimal(0)}


@pytest.mark.parametrize("stream", [False, True])
def test_an_error_on_the_first_goes_to_the_second(gate, far, stream):
    """Once each: a retry in LiteLLM behind the ladder would be a call without a hold."""
    far.answers["anthropic"] = "529"
    resp = gate.chat(stream=stream)
    assert resp.status_code == 200, resp.text
    assert asked(far) == ["anthropic", "openai"] and far.calls[1]["key"] == KEYS["openai"]
    assert far.calls[1]["body"]["max_completion_tokens"] == 32000
    assert gate.states() == [("anthropic", "released"), ("openai", "settled")]
    assert gate.ledger() == {"anthropic": Decimal(0), "openai": Decimal("0.00704")}


def test_an_answer_that_was_lost_stays_held(gate, far):
    far.answers["anthropic"] = "cut"
    assert gate.chat().status_code == 200 and asked(far) == ["anthropic", "openai"]
    assert gate.states() == [("anthropic", "held"), ("openai", "settled")]
    assert gate.ledger()["anthropic"] > Decimal("0.7")


OPENAI_HOLD = Decimal("0.35")  # 32,000 tokens out at 11.00 a million, and the prompt


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("how, state", [
    ("garbage", "held"), ("empty", "held"),  # HTTP 200: it did the work, and bills it
    ("500", "held"), ("502", "held"), ("520", "held"), ("524", "held"),
    ("503", "released"), ("529", "released"),
])  # fmt: skip
def test_only_what_a_provider_surely_refused_is_free(gate, far, how, state, stream):
    """Whatever status LiteLLM makes of it. Each route is asked once: a call that may have
    been charged is not sent again, however often LiteLLM's router tries a 503."""
    far.answers = {"anthropic": how, "openai": how}
    resp = gate.chat(stream=stream)
    tries = 1 if state == "held" else 4  # `num_retries: 3` of config.yaml
    assert resp.status_code == (424 if state == "held" else 503), resp.text
    assert asked(far) == ["anthropic", "openai"] * tries
    assert gate.states() == [("anthropic", state), ("openai", state)] * tries
    if state == "held":
        assert gate.ledger()["anthropic"] > Decimal("0.7") and gate.ledger()["openai"] > OPENAI_HOLD
    else:
        assert set(gate.ledger().values()) == {Decimal(0)}


def test_unreadable_answers_cannot_pass_the_cap(gate, far):
    far.answers = {"anthropic": "401", "openai": "garbage"}
    got = [gate.chat("openai").status_code for _ in range(6)]
    assert got == [424, 424, 402, 402, 402, 402] and asked(far) == ["openai", "openai"]


@pytest.mark.parametrize("how", ["empty", "start", "garbage"])
@pytest.mark.parametrize("first", ["anthropic", "openai"])
def test_a_stream_without_an_answer_goes_to_the_next(gate, far, how, first):
    """LiteLLM closes such a stream with a `stop` it made up."""
    far.answers[first] = how
    if first == "openai":
        resp = gate.chat("openai", stream=True)
        assert resp.status_code == 424 and "what it may cost stays held" in resp.text, resp.text
        assert gate.states() == [("openai", "held")]
        return
    chunks = streamed(gate.chat(stream=True))
    said = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks if c["choices"])
    assert said == TEXT and asked(far) == ["anthropic", "openai"]
    assert gate.states() == [("anthropic", "held"), ("openai", "settled")]


@pytest.mark.parametrize("model", ["anthropic", "openai"])
def test_a_streamed_refusal_is_an_answer(gate, far, model):
    """It has no text, and an end and a count of the provider's own."""
    far.answers["anthropic"], far.text = "refusal", "" if model == "openai" else TEXT
    chunks = streamed(gate.chat(model, stream=True))
    assert not any(c["choices"][0]["delta"].get("content") for c in chunks if c["choices"])
    assert gate.states() == [(model, "settled")]


@pytest.mark.parametrize("how, stream", [("nousage", True), ("endcut", True), ("nousage", False)])
def test_without_the_providers_count_the_hold_stays(gate, far, how, stream):
    """LiteLLM puts a guess of its own where the count is missing in a stream; what the
    model thought is not in it."""
    far.answers["openai"] = how
    resp = gate.chat("openai", stream=stream, **(
        {"stream_options": {"include_usage": True}} if stream else {}))  # fmt: skip
    assert resp.status_code == 200, resp.text
    if stream:
        said = "".join(c["choices"][0]["delta"].get("content") or ""
                       for c in streamed(resp) if c["choices"])  # fmt: skip
        assert said == TEXT  # the answer itself is whole
    assert gate.states() == [("openai", "held")] and gate.ledger()["openai"] > OPENAI_HOLD
    assert "openai gave no usage; what was held stays" in gate.logs()


def test_a_provider_that_is_not_there_is_not_charged(gate, far):
    """No connection at all: LiteLLM reports it like an error of the provider's."""
    from tests.hosted_route_standins import StandIn as Other

    gone = Other()
    gone.server_close()
    code = (
        "import asyncio, sys; sys.path.insert(0, '/config')\n"
        "from swarm_gateway import ladder, routes, server\n"
        f"state = [routes.State(r, 1, 'k', '') for r in routes.load('/config/routes.toml')]\n"
        "import dataclasses\n"
        "for s in state:\n"
        f"    r = dataclasses.replace(s.route, api_base='{gone.url}')\n"
        "    req = ladder.Request([{'role': 'user', 'content': 'x'}])\n"
        "    try: asyncio.run(server.call(routes.State(r, 1, 'k', ''), req, 5))\n"
        "    except Exception as err: print('FAILURE', ladder.failure(err)[:2])\n"
    )
    out = docker("run", "--rm", "--network", "host", "-v", f"{gate.config}:/config:ro",
                 "-e", "LITELLM_LOCAL_MODEL_COST_MAP=True", "--entrypoint", "python",
                 pinned_image(), "-c", code)  # fmt: skip
    assert out.count("FAILURE (False, True)") == 2, out[-2000:]


INSIDE = """
import sys, types
sys.path.insert(0, "/config")
from swarm_gateway import start

class Bao:
    def __init__(self, *_): pass
    def lease(self, name): return "k"
    def store(self, name, value): pass

async def written(ledger, states): return states

def proxy_server():  # where `python -m swarm_gateway.start` becomes LiteLLM's own command
    import litellm.proxy.proxy_server
    print("ENTERPRISE", [m for m, v in sys.modules.items() if v and "litellm_enterprise" in m])

start.Bao, start.written = Bao, written
sys.modules["litellm_cli.main"] = types.SimpleNamespace(proxy_server=proxy_server)
import shutil
shutil.copy("/config/config.yaml", "/tmp/c.yaml")
start.main(["--config", "/tmp/c.yaml"])
"""


@pytest.mark.parametrize("caps", ["anthropic=5", ""])
def test_nothing_of_litellms_enterprise_code_is_loaded(gate, caps):
    """Its licence is not one the swarm may use, and `import litellm` loads it."""
    out = docker("run", "--rm", "--network", "none", "-v", f"{gate.config}:/config:ro",
                 "-e", "LITELLM_LOCAL_MODEL_COST_MAP=True", "-e", "LITELLM_MASTER_KEY=sk-x",
                 "-e", f"HOSTED_ROUTE_CAPS={caps}", "--entrypoint", "python", pinned_image(),
                 "-c", INSIDE)  # fmt: skip
    assert ("route anthropic: on" in out) is bool(caps) and "ENTERPRISE []" in out, out[-2000:]


def test_the_gateway_fetches_nothing_of_its_own(gate, far, tmp_path):
    """No price list, no list of a provider's headers, no news: with a proxy that writes
    down who is asked for, nobody is but the providers of the routes."""
    wanted = []
    with socket.create_server(("127.0.0.1", 0)) as proxy:

        def listen():
            with contextlib.suppress(OSError):  # the test is over
                while True:
                    conn, _ = proxy.accept()
                    with conn:
                        wanted.append(conn.recv(200).split(b"\r\n")[0])

        threading.Thread(target=listen, daemon=True).start()
        address = f"http://127.0.0.1:{proxy.getsockname()[1]}"
        alone = Gateway(configuration(tmp_path), far, gate.schema)
        shutil.copy(gate.config / "routes.toml", alone.config / "routes.toml")
        try:
            alone.start("anthropic=1,openai=1", HTTPS_PROXY=address, HTTP_PROXY=address,
                        NO_PROXY="127.0.0.1")  # fmt: skip
            assert alone.chat("anthropic").status_code == 200
            assert alone.chat("openai", stream=True).status_code == 200
            assert alone.chat("swarm-local").status_code == 200
        finally:
            alone.stop()
    assert wanted == [] and asked(far) == ["anthropic", "openai", "local"]


def test_a_stream_through_the_ladder(gate, far):
    chunks = streamed(gate.chat(stream=True, stream_options={"include_usage": True}))
    said = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks if c["choices"])
    assert said == TEXT
    assert [c["choices"][0]["finish_reason"] for c in chunks if c["choices"]][-1] == "stop"
    assert asked(far) == ["anthropic"] and gate.states() == [("anthropic", "settled")]
    assert gate.ledger()["anthropic"] == Decimal("0.01276")


@pytest.mark.parametrize("how", ["cut", "quiet"])
def test_a_stream_that_breaks_off_is_not_an_answer(gate, far, how):
    far.answers["anthropic"] = how
    chunks = streamed(gate.chat(stream=True))
    assert "broke off" in chunks[-1]["error"]["message"]
    assert asked(far) == ["anthropic"] and gate.states() == [("anthropic", "held")]


def test_the_caps_hold_with_requests_at_the_same_moment_and_over_a_restart(gate, far):
    """$1 each: four requests of $0.22 and more fit the first route, eight of $0.11 the
    second; the others are told so. A restart changes nothing; a higher cap does."""
    far.delay = 1.0  # all of them are out together
    far.usage = (1000, 10_000)  # and cost what was held, nearly
    with concurrent.futures.ThreadPoolExecutor(24) as pool:
        got = list(pool.map(lambda _: gate.chat(max_tokens=10_000), range(24)))
    assert (asked(far).count("anthropic"), asked(far).count("openai")) == (4, 8)
    refused = [r for r in got if r.status_code != 200]
    assert len(refused) == 12 and {r.status_code for r in refused} == {402}
    assert "no hosted route is left for swarm-api" in refused[0].text
    assert "its cap of $1 leaves no room" in refused[0].text
    spent = gate.ledger()
    assert all(Decimal("0.8") < v <= 1 for v in spent.values()), spent

    far.calls.clear()
    gate.start("anthropic=1,openai=1")
    assert gate.ledger() == spent
    assert gate.chat(max_tokens=10_000).status_code == 402 and far.calls == []
    gate.start("anthropic=2,openai=1")
    assert gate.chat(max_tokens=10_000).status_code == 200 and asked(far) == ["anthropic"]


def agents_key(far):
    return far.secrets["gateway-agents"]["api_key"]


def test_the_agents_key_opens_a_hosted_chat(gate, far):
    key = agents_key(far)
    assert key.startswith("sk-agents-") and MASTER not in key
    assert gate.chat("swarm-review", key=key, temperature=0, stream=False).status_code == 200
    assert gate.chat("openai", key=key).status_code == 200
    assert asked(far) == ["anthropic", "openai"]


IMAGE = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "http://x/"}}]}]


@pytest.mark.parametrize("path, body, headers, status", [
    ("/v1/chat/completions", {"model": "swarm-local"}, {}, 403),
    ("/v1/chat/completions", {"model": "openai/gpt-x"}, {}, 403),
    ("/v1/chat/completions", {"api_base": "http://elsewhere"}, {}, 401),
    ("/v1/chat/completions", {"fallbacks": ["swarm-local"]}, {}, 400),
    ("/v1/chat/completions", {"extra_headers": {"a": "b"}}, {}, 400),
    ("/v1/chat/completions", {"metadata": {"a": "b"}}, {}, 400),
    ("/v1/chat/completions", {"messages": IMAGE}, {}, 400),
    ("/v1/chat/completions?api_base=http://elsewhere", {}, {}, 401),
    ("/v1/chat/completions", {}, {"x-litellm-tags": "a"}, 403),
    ("/v1/chat/completions", {}, {"content-type": "text/plain"}, 400),
    ("/v1/messages", {}, {}, 403), ("/v1/responses", {}, {}, 403),
    ("/v1/embeddings", {}, {}, 403), ("/health/test_connection", {}, {}, 403),
    ("/anthropic/v1/messages", {}, {}, 403), ("/model/new", {}, {}, 403),
    ("/config/update", {}, {}, 403), ("/key/generate", {}, {}, 403),
])  # fmt: skip
def test_the_agents_key_opens_nothing_else(gate, far, path, body, headers, status):
    """The gateway has a way out: what an agent sends must not steer it. (401: LiteLLM
    itself refuses an address in a request before the swarm's check is asked.)"""
    whole = {"model": "swarm-api", "messages": [{"role": "user", "content": "x"}]} | body
    resp = requests.post(f"{gate.url}{path}", data=json.dumps(whole), timeout=30, headers={
        "Authorization": f"Bearer {agents_key(far)}", "content-type": "application/json",
        **headers})  # fmt: skip
    assert resp.status_code == status, resp.text
    assert far.calls == []


@pytest.mark.parametrize("path", ["/health", "/health/readiness/details", "/get/config/callbacks",
                                  "/model/info", "/v1/model/info", "/spend/logs"])  # fmt: skip
def test_the_agents_key_reads_nothing_else(gate, far, path):
    resp = requests.get(f"{gate.url}{path}", timeout=30,
                        headers={"Authorization": f"Bearer {agents_key(far)}"})  # fmt: skip
    assert resp.status_code in (403, 404), resp.text
    assert far.calls == []


def test_the_master_key_cannot_go_round_the_caps(gate, far):
    """The ladder is the only code with a provider's key. A request that names a provider,
    or an address of its own, finds no key and no model."""
    for path, body in (
        ("/v1/chat/completions", {"model": "anthropic/claude-opus-5-6"}),
        ("/v1/messages", {"model": "claude-opus-5-6", "max_tokens": 5}),
        ("/anthropic/v1/messages", {"model": "claude-opus-5-6", "max_tokens": 5}),
        ("/v1/chat/completions", {"model": "swarm-api", "tools": [{"type": "function", "function": {
            "name": "f", "parameters": {}}}]}),
    ):  # fmt: skip
        whole = {"messages": [{"role": "user", "content": "x"}]} | body
        resp = requests.post(f"{gate.url}{path}", json=whole, timeout=30,
                             headers={"Authorization": f"Bearer {MASTER}"})  # fmt: skip
        assert resp.status_code >= 400, resp.text
    assert not any(c["key"] in KEYS.values() for c in far.calls)
    # the Messages API of the gateway's own reaches the same ladder
    whole = {"model": "swarm-api", "max_tokens": 50, "messages": [{"role": "user", "content": "x"}]}
    resp = requests.post(f"{gate.url}/v1/messages", json=whole, timeout=30,
                         headers={"Authorization": f"Bearer {MASTER}"})  # fmt: skip
    if resp.ok:
        assert asked(far) == ["anthropic"] and gate.states() == [("anthropic", "settled")]


def test_no_key_and_no_prompt_is_to_be_seen(gate, far):
    """After an answer, a refusal that repeats the key, a broken stream: not in the log, the
    container's settings, its command lines, its environment or its files."""
    gate.chat()
    far.keys = {"anthropic": "another", "openai": "another"}  # `invalid key <key>`
    try:
        resp = gate.chat()
    finally:
        far.keys = dict(KEYS)
    assert resp.status_code == 424 and "[key]" in resp.text
    far.answers = {"anthropic": "quote", "openai": "quote"}  # a refusal with the prompt in it
    quoted = gate.chat()
    assert quoted.status_code == 424 and PROMPT not in quoted.text
    far.answers = {"anthropic": "cut", "openai": "500"}
    gate.chat(stream=True)
    far.answers = {"anthropic": "500", "openai": "cut"}
    gate.chat()
    log = gate.logs()
    assert "answered by anthropic, 1200 tokens in" in log and PROMPT not in log
    seen = {
        "log": log, "inspect": docker("inspect", gate.name), "answer": resp.text,
        "arguments": docker("top", gate.name, "-o", "pid,args"),
        "environment": docker("exec", gate.name, "sh", "-c", "cat /proc/[0-9]*/environ"),
        "files": docker("exec", gate.name, "sh", "-c", "cat /tmp/litellm-config.yaml; "
                        "grep -r key-of-the-test /tmp /config; true"),
    }  # fmt: skip
    assert "swarm_gateway.server.hosted" in seen["files"]
    for where, what in seen.items():
        assert not re.search("key-of-the-test", what), where


def test_a_reviewer_reads_through_the_gateway(gate, far, monkeypatch):
    monkeypatch.setattr(openbao, "OPENBAO_ADDR", far.url)
    monkeypatch.setattr(openbao, "OPENBAO_TOKEN", far.token)
    monkeypatch.setenv("GATEWAY_URL", f"{gate.url}/v1")
    monkeypatch.setenv("REVIEW_ROUTE", "swarm-review")
    for name in ("VERIFIER_API_BASE", "VERIFIER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert gateway.names() == ["swarm-api", "swarm-review", "anthropic", "openai"]
    far.text = "VERDICT: PASS"
    assert verifier.review_with_lens("security", "the diff")["verdict"] == "PASS"
    far.answers = {"anthropic": "refusal", "openai": "ok"}  # HTTP 200 without a word
    found = verifier.review_with_lens("security", "the diff")
    assert found["verdict"] == "ERROR" and "gave no text" in found["notes"]
    asyncio.run(sql("UPDATE hosted_routes SET used_usd = 100", gate.schema))
    found = verifier.review_with_lens("security", "the diff")
    assert found["verdict"] == "ERROR" and "HOSTED_ROUTE_CAPS" in found["notes"]


def test_reviews_at_the_same_moment_wait_for_each_other(gate, far, monkeypatch):
    """Nine lenses under a cap of $1, two of which can be out at a time: all are read, and
    what they cost is a few cents."""
    monkeypatch.setattr(openbao, "OPENBAO_ADDR", far.url)
    monkeypatch.setattr(openbao, "OPENBAO_TOKEN", far.token)
    monkeypatch.setenv("GATEWAY_URL", f"{gate.url}/v1")
    monkeypatch.setenv("REVIEW_ROUTE", "anthropic")
    for name in ("VERIFIER_API_BASE", "VERIFIER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    far.text, far.usage, far.delay = "VERDICT: PASS", (1200, 40), 0.3
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        found = list(pool.map(verifier.verify, ["the diff"] * 3))
    assert [f["verdict"] for f in found] == ["PASS"] * 3, found
    assert gate.states() == [("anthropic", "settled")] * 9
    assert gate.ledger()["anthropic"] == 9 * Decimal("0.00616")
    assert {c["body"]["max_tokens"] for c in far.calls} == {gateway.REVIEW_TOKENS}


def test_an_engine_of_the_api_tier_reaches_a_route(gate, far, monkeypatch):
    """engine -> its worker's desk -> the gateway -> a provider, streamed, without a key."""
    monkeypatch.setattr(openbao, "OPENBAO_ADDR", far.url)
    monkeypatch.setattr(openbao, "OPENBAO_TOKEN", far.token)
    monkeypatch.setenv("GATEWAY_URL", f"{gate.url}/v1")
    desk = api_tier.desk(("127.0.0.1", 0))
    try:
        resp = requests.post(
            f"http://127.0.0.1:{desk.server_address[1]}/v1/chat/completions", timeout=60,
            headers={"Authorization": "Bearer none"},
            json={"model": "swarm-api", "stream": True, "temperature": 0,
                  "messages": [{"role": "user", "content": "x"}]})  # fmt: skip
        said = "".join(c["choices"][0]["delta"].get("content") or "" for c in streamed(resp))
    finally:
        desk.shutdown()
        desk.server_close()
    assert said == TEXT and asked(far) == ["anthropic"]


def test_aider_edits_a_file_through_a_hosted_route(gate, far, monkeypatch, tmp_path):
    """The engine itself, with the command the worker gives it, the settings of
    deploy/compose.api-tier.yaml and no way out but its worker's desk."""
    aider = os.path.join(os.path.dirname(sys.executable), "aider")
    if not os.path.exists(aider):
        pytest.skip("aider is not installed beside this Python")
    monkeypatch.setattr(openbao, "OPENBAO_ADDR", far.url)
    monkeypatch.setattr(openbao, "OPENBAO_TOKEN", far.token)
    monkeypatch.setenv("GATEWAY_URL", f"{gate.url}/v1")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "greet.py").write_text("GREETING = 'hi'\n")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t.invalid",
                                                "commit", "-qm", "base"]):  # fmt: skip
        subprocess.run(["git", *args], cwd=repo, check=True)
    far.text = "greet.py\n```\nGREETING = 'hello'\n```\n"
    desk = api_tier.desk(("127.0.0.1", 0))
    env = {
        "PATH": f"{os.path.dirname(sys.executable)}:/usr/bin:/bin", "HOME": str(tmp_path),
        "AGENT_ENGINE": "aider", "AIDER_MODEL": "openai/swarm-api",
        "OPENAI_API_BASE": f"http://127.0.0.1:{desk.server_address[1]}/v1",
        "OPENAI_API_KEY": "none", "PYTHONPATH": ROOT,
        "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1",
    }  # fmt: skip
    try:
        command = json.loads(subprocess.run(
            [sys.executable, "-c", "import json; from agent import sandbox; print(json.dumps("
             "sandbox.engine_cmd('Change the greeting in greet.py to hello.', [])))"],
            env=env, capture_output=True, text=True, check=True).stdout)  # fmt: skip
        out = subprocess.run(command, cwd=repo, env=env, capture_output=True, text=True,
                             timeout=300)  # fmt: skip
    finally:
        desk.shutdown()
        desk.server_close()
    assert (repo / "greet.py").read_text() == "GREETING = 'hello'\n", out.stdout + out.stderr
    assert set(asked(far)) == {"anthropic"} and {s for _, s in gate.states()} == {"settled"}
    assert "sk-agents" not in out.stdout + out.stderr + json.dumps(env)
