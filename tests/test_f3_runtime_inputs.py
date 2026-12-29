"""Finish loop F3: MODEL_SERVER and the optional proxy / certificate for builds.

Nothing set: every command and the rendered compose configuration are what they
were. Set: the inputs reach the builds and the model pull, and no service.
"""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NAMES = ("MODEL_SERVER", "MODEL_SERVER_HOST", "MODEL_SERVER_PORT", "FETCH_PROXY", "FETCH_CA",
         "FETCH_NETWORK", "OLLAMA_CONTEXT_LENGTH")  # fmt: skip
MODES = ("container", "container-nvidia", "host")
PROFILES = ("swarm", "chat", "headroom", "engines", "codex")
SCRIPT = os.path.join(ROOT, "scripts", "runtime_inputs.sh")


def environment(**settings):
    return (
        {k: v for k, v in os.environ.items() if k not in NAMES}
        | dict.fromkeys(NAMES, "")
        | settings
    )


def inputs(kind, **settings):
    r = subprocess.run([SCRIPT, kind], env=environment(**settings), capture_output=True, text=True)
    return r.returncode, r.stdout.splitlines()


@pytest.fixture
def fetch(tmp_path):
    ca = tmp_path / "ca.pem"
    ca.write_text("a certificate\n")
    return {"FETCH_PROXY": "http://127.0.0.1:3128", "FETCH_CA": str(ca), "FETCH_NETWORK": "host"}


def config(*files, **settings):
    docker = shutil.which("docker") or shutil.which("podman")
    if (
        docker is None
        or subprocess.run([docker, "compose", "version"], capture_output=True).returncode
    ):
        pytest.skip("no docker/podman compose to render the configuration")
    cmd = [docker, "compose", "-f", "deploy/compose.yaml", *files]
    for p in PROFILES:
        cmd += ["--profile", p]
    r = subprocess.run(
        [*cmd, "config", "--format", "json"],
        cwd=ROOT,
        env=environment(**settings),
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr[-500:]
    return json.loads(r.stdout)


def rendered(**settings):
    code, files = inputs("compose", **settings)
    assert code == 0
    return config(*files, **settings)


# --- nothing set --------------------------------------------------------------------------


def test_nothing_set_adds_nothing():
    assert inputs("compose") == inputs("build") == (0, [])
    assert inputs("compose", MODEL_SERVER="container") == (0, [])
    assert rendered() == rendered(MODEL_SERVER="container") == config()


def test_the_containerfiles_change_nothing_without_the_inputs():
    """Each added step is a no-op without its secret, in a stage that is thrown
    away; the runtime stages mention neither the proxy nor the certificate."""
    for name in ("agent", "ingest", "relay", "headroom", "codex", "engine", "target"):
        text = open(os.path.join(ROOT, "deploy", f"Containerfile.{name}")).read()
        joined = re.sub(r"\\\n\s*", "", text)
        steps = [x for x in joined.splitlines() if x.startswith("RUN --mount")]
        assert steps, name
        for step in steps:
            assert step.startswith(
                "RUN --mount=type=secret,id=fetch_ca if [ -s /run/secrets/fetch_ca ]; then "
            )
            assert step.endswith("fi") and "else" not in step
        runtime = re.split(r"^FROM ", joined, flags=re.M)[-1]
        code = [x for x in runtime.splitlines() if not x.startswith("#")]
        assert not re.search(
            r"fetch_ca|FETCH_|proxy", "\n".join(code[1:]).replace("headroom", ""), re.I
        ) or (name == "headroom" and "fetch_ca" not in runtime.lower()), name


# --- MODEL_SERVER ----------------------------------------------------------------------------


def test_the_three_modes_render():
    ollama = {m: rendered(MODEL_SERVER=m)["services"]["ollama"] for m in MODES}
    plain, nvidia, host = (ollama[m] for m in MODES)
    assert "deploy" not in plain and plain["image"].startswith("ollama/ollama:")

    [device] = nvidia.pop("deploy")["resources"]["reservations"]["devices"]
    assert device == {"driver": "nvidia", "count": -1, "capabilities": ["gpu"]}
    assert nvidia == plain  # nothing else changes

    assert not host.get("ports")  # the machine's own Ollama has the port
    assert host["networks"].keys() == {"swarm-internal", "egress"}
    assert host["environment"] == {
        "MODEL_SERVER_HOST": "host.docker.internal",
        "MODEL_SERVER_PORT": "11434",
    }
    [volume] = host["volumes"]
    assert volume["target"] == "/model_forward.py" and volume["read_only"] is True
    assert (
        host["read_only"] is True and host["cap_drop"] == ["ALL"] and host["user"] == "65534:65534"
    )


def test_the_context_window_changes_the_model_server_and_nothing_else():
    code, files = inputs("compose", OLLAMA_CONTEXT_LENGTH="16384")
    assert (code, files) == (0, ["-f", "deploy/compose.ollama-context.yaml"])
    code, files = inputs("compose", OLLAMA_CONTEXT_LENGTH="16384", MODEL_SERVER="host")
    assert (code, files) == (0, ["-f", "deploy/compose.ollama-host.yaml"])  # not its Ollama
    for wrong in ("16k", "-1", "1 2"):
        assert inputs("compose", OLLAMA_CONTEXT_LENGTH=wrong) == (1, [])
    for mode in MODES[:2]:
        plain, longer = (
            rendered(MODEL_SERVER=mode),
            rendered(MODEL_SERVER=mode, OLLAMA_CONTEXT_LENGTH="16384"),
        )
        assert longer["services"]["ollama"].pop("environment") == {
            "OLLAMA_CONTEXT_LENGTH": "16384",
            "OLLAMA_NO_CLOUD": "1",
        }
        plain["services"]["ollama"].pop("environment", None)
        assert longer == plain


@pytest.mark.parametrize("mode", MODES)
def test_agents_have_no_egress_in_any_mode(mode, fetch):
    services = rendered(MODEL_SERVER=mode, **fetch)["services"]
    for name in (
        "agent-backend",
        "agent-frontend",
        "agent-review",
        "agent-triage",
        "relay",
        "mini-engine",
    ):
        assert list(services[name]["networks"]) == ["swarm-internal"], name


def test_an_unknown_mode_or_a_missing_certificate_is_refused():
    assert inputs("compose", MODEL_SERVER="gpu") == (1, [])
    assert inputs("build", FETCH_CA="/nowhere.pem") == (1, [])
    r = subprocess.run(
        ["make", "-n", "ollama", "MODEL_SERVER=gpu"],
        cwd=ROOT,
        env=environment(),
        capture_output=True,
        text=True,
    )
    assert "expected container, container-nvidia or host" in r.stderr
    assert "refused-by-runtime_inputs.sh" in r.stdout  # a file argument compose stops at


# --- the proxy and the certificate --------------------------------------------------------------


def test_the_inputs_reach_the_builds_and_no_service(fetch):
    code, flags = inputs("build", **fetch)
    assert code == 0 and "--network=host" in flags
    assert f"--secret=id=fetch_ca,src={fetch['FETCH_CA']}" in flags
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        assert f"--build-arg={name}={fetch['FETCH_PROXY']}" in flags

    plain, services = rendered()["services"], rendered(**fetch)["services"]
    assert services.keys() == plain.keys()
    built = [n for n in services if "build" in services[n]]
    assert len(built) == 9
    for name, service in services.items():
        build, before = service.pop("build", None), plain[name].pop("build", None)
        assert service == plain[name], name  # only the build changed
        if build:
            assert build["network"] == "host" and build["secrets"] and before.keys() <= build.keys()
            assert build["args"]["https_proxy"] == fetch["FETCH_PROXY"]
            assert (
                before.get("args", {}).items() <= build["args"].items()
            )  # mini-engine keeps its own


@pytest.mark.parametrize("name", ["FETCH_CA", "FETCH_NETWORK"])
def test_without_a_proxy_no_empty_one_is_passed(fetch, name):
    """An empty argument would switch off the proxy of the runtime's own configuration."""
    services = rendered(**{name: fetch[name]})["services"]
    assert not any("proxy" in a.lower() for s in services.values()
                   for a in s.get("build", {}).get("args", {}))  # fmt: skip


def test_values_that_mean_two_things_are_refused(tmp_path):
    (tmp_path / "ca.pem").write_text("x")
    relative = os.path.relpath(tmp_path / "ca.pem", ROOT)  # compose resolves it from deploy/
    assert inputs("build", FETCH_CA=relative) == (1, [])
    assert inputs("build", FETCH_PROXY="http://p:1 --privileged") == (1, [])


def test_deploy_env_sets_them_as_compose_reads_it(tmp_path, fetch):
    tree = tmp_path / "t"
    tree.mkdir()
    shutil.copy(os.path.join(ROOT, "Makefile"), tree)
    skip = shutil.ignore_patterns(".env", ".secrets", "__pycache__")
    for name in ("scripts", "deploy"):
        shutil.copytree(os.path.join(ROOT, name), tree / name, ignore=skip)
    (tree / "deploy/.env").write_text(
        f"FETCH_NETWORK=host # the proxy is on the loopback\nFETCH_PROXY='{fetch['FETCH_PROXY']}'\n"
        f'FETCH_CA="{fetch["FETCH_CA"]}"   # quoted\nMODEL_SERVER=container-nvidia\n'
    )
    env = {k: v for k, v in os.environ.items() if k not in NAMES}

    def make(*args):
        return subprocess.run(["make", "-n", *args], cwd=tree, env=env, capture_output=True,
                              text=True, check=True).stdout  # fmt: skip

    out = make("engine-image")
    assert "#" not in out and out.count("--network=host") == 2
    assert out.count(f"--secret=id=fetch_ca,src={fetch['FETCH_CA']}") == 2
    out = make("ollama")
    for name in ("compose.fetch.yaml", "compose.fetch-proxy.yaml", "compose.ollama-nvidia.yaml"):
        assert name in out
    assert "nvidia" not in make("ollama", "MODEL_SERVER=container")  # the command line wins
    # and they stay out of what make runs on this host (agents hand their environment on)
    (tree / "Makefile").write_text((tree / "Makefile").read_text() + "\nshow:\n\t@env\n")
    shown = subprocess.run(["make", "show"], cwd=tree, env=env, capture_output=True, text=True)
    assert "PATH=" in shown.stdout
    assert not [x for x in shown.stdout.splitlines() if x.split("=")[0] in NAMES]


@pytest.mark.parametrize(
    "name, files", [("lite_smoke.sh", "FULL"), ("observability_smoke.sh", "FILES")]
)
def test_the_smokes_compose_with_the_inputs(name, files):
    text = open(os.path.join(ROOT, "scripts", name)).read()
    assert 'runtime_inputs.sh compose)" || exit 1' in text  # a refused setting stops it
    assert f'{files}+=(${{INPUTS[@]+"${{INPUTS[@]}}"}})' in text
    calls = re.findall(r'^"\$RUNTIME" compose .*$', text, re.M)
    assert calls and all(re.search(rf"\$\{{({files}|INPUTS)\[@\]", c) for c in calls), calls


def test_no_product_script_needs_a_newer_bash_than_a_mac_has():
    for name in ("runtime_inputs.sh", "model_server.sh", "dotenv_value.sh", "lite_smoke.sh",
                 "observability_smoke.sh", "image_sizes.sh", "headroom_image_smoke.sh",
                 "target_image_smoke.sh", "escalation_lane.sh"):  # fmt: skip
        text = open(os.path.join(ROOT, "scripts", name)).read()
        assert not re.search(r"\b(mapfile|readarray|declare -A)\b", text), name


def test_a_target_image_is_still_never_rebuilt(fetch):
    out = subprocess.run(
        ["make", "-n", "swarm", "AGENT_IMAGE=x:1"],
        cwd=ROOT,
        env=environment(**fetch),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.index("compose.fetch.yaml") < out.index("compose.agent-image.yaml")


def test_every_build_in_the_scripts_takes_the_inputs():
    for name in (
        "image_sizes.sh",
        "headroom_image_smoke.sh",
        "target_image_smoke.sh",
        "escalation_lane.sh",
    ):
        text = open(os.path.join(ROOT, "scripts", name)).read()
        builds = re.findall(r'^.*" build -f .*$', text, re.M)
        assert builds and all(re.search(r"\. \$\{(FETCH|fetch)\[@\]", b) for b in builds), name
    assert "*fetch_flags()" in open(os.path.join(ROOT, "scripts", "target_image.py")).read()
    recipes = re.findall(
        r"\$\(RUNTIME\) build .*?[^\\]\n", open(os.path.join(ROOT, "Makefile")).read(), re.S
    )
    assert len(recipes) == 3 and all("$(BUILD_INPUTS)" in r for r in recipes)


# --- the model pull -----------------------------------------------------------------------------


@pytest.fixture
def pull(tmp_path):
    """scripts/model_server.sh with a fake runtime and a fake curl that log their calls."""
    stub = tmp_path / "stub"
    stub.mkdir()
    log = tmp_path / "log"
    (stub / "docker").write_text(
        f'#!/bin/bash\necho "docker $*" >> {log}\n'
        'case "$1" in ps) echo c0ffee ;; inspect) echo sha256:1 ;; esac\n'
    )
    (stub / "curl").write_text(
        f'#!/bin/bash\necho "curl $* $(cat)" >> {log}\necho "{{}}"\necho "$ANSWER"\n'
    )
    for name in ("docker", "curl"):
        (stub / name).chmod(0o755)

    def run(*args, answer='{"status":"success"}', **settings):
        log.write_text("")
        env = environment(**settings) | {
            "RUNTIME": str(stub / "docker"),
            "ANSWER": answer,
            "PATH": f"{stub}:{os.environ['PATH']}",
        }
        env.pop("OLLAMA_API_BASE", None)
        r = subprocess.run(
            [os.path.join(ROOT, "scripts", "model_server.sh"), *args],
            env=env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        return r.returncode, log.read_text()

    return run


def test_the_pull_without_a_terminal(pull):
    code, calls = pull("ollama", "pull", "m:1")
    assert code == 0 and calls.splitlines()[-1] == "docker exec -i c0ffee ollama pull m:1"
    assert pull("ollama", "rm", "m:1")[0] == 2


def test_behind_a_proxy_a_second_server_pulls_into_the_same_volume(pull, fetch):
    code, calls = pull("ollama", "pull", "m:1", **fetch)
    assert code == 0 and "docker exec" not in calls  # the running service gets neither
    run = next(x for x in calls.splitlines() if x.startswith("docker run"))
    for part in (
        "--rm",
        "--volumes-from c0ffee",
        "--network host",
        "HTTPS_PROXY=http://127.0.0.1:3128",
        ":/etc/ssl/certs/fetch_ca.pem:ro",
        "--init",
    ):
        assert part in run, part
    assert calls.rstrip().endswith("sh m:1")


def test_the_machines_own_ollama_is_asked_through_its_api(pull):
    code, calls = pull("ollama", "pull", "m:1", MODEL_SERVER="host")
    assert code == 0 and "docker" not in calls
    assert "http://localhost:11434/api/pull" in calls and json.loads(calls[calls.index("{") :]) == {
        "model": "m:1"
    }
    assert (
        pull("ollama", "pull", "m:1", MODEL_SERVER="host", answer='{"error":"no such model"}')[0]
        == 1
    )


# --- the forwarder ----------------------------------------------------------------------------


async def test_the_forwarder_carries_one_port_to_one_place():
    seen = []

    async def upstream(reader, writer):  # answers when the whole request is there
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head)
        body = await reader.readexactly(200_000)
        writer.write(b"HTTP/1.1 200 OK\r\n\r\nmodel says " + body)
        writer.close()

    server = await asyncio.start_server(upstream, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    free = await asyncio.start_server(upstream, "127.0.0.1", 0)
    listen = free.sockets[0].getsockname()[1]
    free.close()
    await free.wait_closed()
    env = {
        "MODEL_SERVER_HOST": "127.0.0.1",
        "MODEL_SERVER_PORT": str(port),
        "LISTEN_PORT": str(listen),
    }
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", os.path.join(ROOT, "deploy", "model_forward.py"), env=env
    )
    request = (
        b"POST /api/chat HTTP/1.1\r\nHost: ollama:11434\r\nConnection: keep-alive\r\nX: 1\r\n\r\n"
    )
    try:
        for _ in range(100):
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", listen)
                break
            except OSError:
                await asyncio.sleep(0.05)
        writer.write(request + b"x" * 200_000)
        answer = await asyncio.wait_for(reader.read(), 10)
        assert answer == b"HTTP/1.1 200 OK\r\n\r\nmodel says " + b"x" * 200_000
        # Ollama on its loopback refuses a foreign Host (403); a second request on
        # the connection would carry one, so there is none
        assert seen == [
            b"POST /api/chat HTTP/1.1\r\nX: 1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        ]
        for _ in range(3):  # clients that go away, mid-request and before it
            _, writer = await asyncio.open_connection("127.0.0.1", listen)
            writer.write(request[:20])
            writer.close()
        server.close()  # the model server is gone: the connection ends, the forwarder stays
        reader, writer = await asyncio.open_connection("127.0.0.1", listen)
        writer.write(request)
        assert await asyncio.wait_for(reader.read(), 10) == b""
        assert proc.returncode is None
    finally:
        proc.kill()
        await proc.wait()


# --- found on the way: the schema registry -------------------------------------------------------


def test_apicurio_has_its_own_database_and_bootstrap_makes_it():
    """In `swarm` its table `outbox` collides with the swarm's; 3.3.0 never
    activates its PostgreSQL datasource (Apicurio #8205)."""
    apicurio = config()["services"]["apicurio"]
    assert apicurio["environment"]["APICURIO_DATASOURCE_URL"].endswith("/apicurio")
    assert not apicurio["image"].endswith(":3.3.0") and apicurio["restart"] == "unless-stopped"
    bootstrap = open(os.path.join(ROOT, "scripts", "bootstrap.sh")).read()
    assert "for db in apicurio langfuse; do" in bootstrap and "CREATE DATABASE $db" in bootstrap
