"""Finish loop F5: defects `make verify-integration` found on a real runtime."""

import asyncio
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def script(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tar(files: dict[str, bytes], mode="w") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def runtime(tmp_path, store: str, saved: bytes = b"") -> str:
    """A runtime whose `inspect` says 1112 and whose `save` gives these layers."""
    (tmp_path / "saved").write_bytes(saved)
    exe = tmp_path / "rt"
    exe.write_text(
        f"#!/bin/sh\ncase $1 in info) echo '{store}' ;; image) echo 1112 ;; "
        f"save) cat '{tmp_path}/saved' ;; esac\n"
    )
    exe.chmod(0o755)
    return str(exe)


def test_image_size_is_the_layers_files_whatever_the_store(tmp_path):
    """Docker's containerd store adds the compressed layers to .Size."""
    size = script("image_bytes").size
    assert size(runtime(tmp_path, "[[Backing Filesystem extfs]]"), "x") == 1112
    saved = tar({
        "manifest.json": b"[]",
        "blobs/sha256/a": tar({"usr/bin/x": b"x" * 700}, "w:gz"),
        "blobs/sha256/b": tar({"app/y": b"y" * 50, "app/z": b"z" * 5}),
    })  # fmt: skip
    containerd = "[[driver-type io.containerd.snapshotter.v1]]"
    assert size(runtime(tmp_path, containerd, saved), "x") == 755


def test_a_layer_it_cannot_read_is_an_error_not_a_small_image(tmp_path):
    size = script("image_bytes").size
    containerd = "[[driver-type io.containerd.snapshotter.v1]]"
    saved = tar({"blobs/sha256/a": b"\x28\xb5\x2f\xfd...", "blobs/sha256/b": tar({"y": b"y"})})
    with pytest.raises(SystemExit):
        size(runtime(tmp_path, containerd, saved), "x")
    for bad in (b"garbage", tar({"y": b"y" * 5000})[:700]):
        with pytest.raises(SystemExit):
            size(runtime(tmp_path, containerd, tar({"a": bad, "b": tar({"y": b"y"})})), "x")
    with pytest.raises(SystemExit):
        size(runtime(tmp_path, containerd, tar({"manifest.json": b"[]"})), "x")


def test_the_size_step_measures_with_it():
    text = open(os.path.join(ROOT, "scripts", "image_sizes.sh")).read()
    assert "scripts/image_bytes.py" in text and "'{{.Size}}'" not in text
    assert (
        subprocess.run(["bash", "-n", os.path.join(ROOT, "scripts", "image_sizes.sh")]).returncode
        == 0
    )


def test_the_gateways_local_route_names_a_model_ollama_has():
    """Ollama answers 404 for vLLM's served name, so no request got through."""
    with open(os.path.join(ROOT, "deploy", "litellm", "config.yaml")) as f:
        routes = {m["model_name"]: m["litellm_params"] for m in yaml.safe_load(f)["model_list"]}
    local = routes["swarm-local"]
    assert "OLLAMA" in local["api_base"]
    tag = local["model"].removeprefix("openai/")
    assert f"ollama pull {tag}\n" in open(os.path.join(ROOT, "Makefile")).read()


def test_the_gateway_gets_a_key_and_strix_sends_it(tmp_path):
    """LiteLLM no longer starts without a master key."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "deploy").mkdir()
    for name in ("gateway_key.sh", "dotenv_value.sh"):
        shutil.copy2(os.path.join(ROOT, "scripts", name), tmp_path / "scripts" / name)
    clean = {k: v for k, v in os.environ.items() if k != "LITELLM_MASTER_KEY"}

    def key(**env):
        script = str(tmp_path / "scripts" / "gateway_key.sh")
        r = subprocess.run([script], env=clean | env, capture_output=True, text=True, check=True)
        return r.stdout.strip()

    first = key()
    assert re.fullmatch(r"sk-[0-9a-f]{64}", first) and key() == first
    kept = tmp_path / "deploy" / ".secrets" / "litellm-master.key"
    assert kept.stat().st_mode & 0o077 == 0
    assert key(LITELLM_MASTER_KEY="mine") == "mine"
    (tmp_path / "deploy" / ".env").write_text("LITELLM_MASTER_KEY=filed\n")
    assert key() == "filed"

    exe = tmp_path / "bin" / "strix"
    exe.parent.mkdir()
    exe.write_text('#!/bin/sh\necho "key=$LLM_API_KEY"\n')
    exe.chmod(0o755)
    (exe.parent / "uv").symlink_to("/bin/true")
    shutil.copy2(os.path.join(ROOT, "scripts", "strix_quick_scan.sh"), tmp_path / "scripts")
    names = ("LLM_API_KEY", "OPENAI_API_KEY", "LLM_API_BASE")
    clean = {k: v for k, v in clean.items() if k not in names}
    clean |= {"PATH": f"{exe.parent}:{os.environ['PATH']}", "STRIX_ENV": str(tmp_path)}
    for env, sent in (({}, "filed"), ({"LLM_API_KEY": "own"}, "own"),
                      ({"LLM_API_BASE": "http://127.0.0.1:4000/v1/"}, "filed"),
                      ({"LLM_API_BASE": "http://other:1/v1"}, "")):  # fmt: skip
        r = subprocess.run([str(tmp_path / "scripts" / "strix_quick_scan.sh")], env=clean | env,
                           capture_output=True, text=True)  # fmt: skip
        assert r.returncode == 0 and f"key={sent}\n" in r.stdout, r.stdout + r.stderr


def test_every_deployment_hands_the_gateway_its_key():
    def text(*parts):
        return open(os.path.join(ROOT, *parts)).read()

    recipe = subprocess.run(["make", "-n", "--no-print-directory", "litellm"], cwd=ROOT,
                            capture_output=True, text=True, check=True).stdout  # fmt: skip
    assert 'LITELLM_MASTER_KEY="$(./scripts/gateway_key.sh)" && export' in recipe
    env = yaml.safe_load(text("deploy", "compose.yaml"))["services"]["litellm"]["environment"]
    assert env["LITELLM_MASTER_KEY"] == "${LITELLM_MASTER_KEY:-}"
    pod = next(yaml.safe_load_all(text("deploy", "k8s", "litellm.yaml")))["spec"]["template"]
    [key] = [e for e in pod["spec"]["containers"][0]["env"] if e["name"] == "LITELLM_MASTER_KEY"]
    ref = key["valueFrom"]["secretKeyRef"]
    assert f"create secret generic {ref['name']} -n swarm --from-file={ref['key']}=" in text(
        "deploy", "k8s", "install.sh"
    )


@pytest.mark.parametrize("key, sent", [("sk-x", "Bearer sk-x"), ("none", None), ("", None)])
def test_reviewers_and_planner_send_the_key_there_is(monkeypatch, key, sent):
    import requests

    from agent import planner, verifier

    seen = []

    def post(url, **kwargs):
        seen.append(kwargs.get("headers", {}).get("Authorization"))
        raise requests.ConnectionError("x")

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setenv("OPENAI_API_KEY", key)
    assert verifier.review_with_lens("qa", "x")["verdict"] == "ERROR"
    planner.plan_subtasks("x")
    assert seen == [sent, sent]


def test_the_step_runner_records_only_the_steps_it_is_asked_for(tmp_path):
    env = {**os.environ, "STEPS": "^Q8 ", "GIT_CONFIG_GLOBAL": "/dev/null"}
    for name in ("finish_step.sh", "finish_record.sh", "finish_lib.sh"):
        (tmp_path / "scripts").mkdir(exist_ok=True)
        shutil.copy2(os.path.join(ROOT, "scripts", name), tmp_path / "scripts" / name)
    (tmp_path / "docs/loop").mkdir(parents=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *cmd], cwd=tmp_path, env=env, check=True)
    dry = subprocess.run(["scripts/finish_step.sh", "Q8 dry", "true"], cwd=tmp_path,
                         env=env | {"MAKEFLAGS": "n"})  # fmt: skip
    assert dry.returncode == 0 and not (tmp_path / "docs/loop/verify-integration.tsv").exists()
    for args in (["--reset"], ["Q8 a target (it's 1 >= 0)", "true"], ["Q9 other", "touch", "ran"],
                 ["Q8 b", "false"]):  # fmt: skip
        r = subprocess.run(["scripts/finish_step.sh", *args], cwd=tmp_path, env=env)
        assert r.returncode == 0
    rows = (tmp_path / "docs/loop/verify-integration.tsv").read_text().splitlines()[1:]
    assert [x.split("\t")[:2] for x in rows] == [
        ["Q8 a target (it's 1 >= 0)", "PASS"],
        ["Q8 b", "FAIL"],
    ]
    assert not (tmp_path / "ran").exists()


@pytest.mark.parametrize("stop", [False, True])
def test_the_lock_step_leaves_no_worktree(tmp_path, stop):
    tree, tmp = tmp_path / "t", tmp_path / "tmp"
    (tree / "scripts").mkdir(parents=True)
    tmp.mkdir()
    for name in ("finish_step.sh", "finish_record.sh", "finish_lib.sh"):
        shutil.copy2(os.path.join(ROOT, "scripts", name), tree / "scripts" / name)
    (tree / "docs/loop").mkdir(parents=True)
    (tree / "docs/loop/x").write_text("x")
    env = {**os.environ, "STEPS": "^L1.1 ", "GIT_CONFIG_GLOBAL": "/dev/null", "TMPDIR": str(tmp)}
    env.pop("MAKEFLAGS", None)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *cmd], cwd=tree, env=env, check=True)
    cmd = ["sleep", "30"] if stop else ["sh", "-c", "echo changed > scripts/new"]
    proc = subprocess.Popen(["scripts/finish_step.sh", "L1.1 x", *cmd], cwd=tree, env=env,
                            start_new_session=True)  # fmt: skip
    if stop:
        for _ in range(100):
            if any(tmp.glob("tmp.*/scripts")):
                break
            time.sleep(0.05)
        os.killpg(proc.pid, signal.SIGTERM)
    proc.wait(20)
    listing = ["git", "worktree", "list"]
    for _ in range(60):  # git removes the files first, its entry last
        listed = subprocess.run(listing, cwd=tree, capture_output=True, text=True)
        if len(listed.stdout.splitlines()) == 1:
            break
        time.sleep(0.1)
    assert len(listed.stdout.splitlines()) == 1, listed.stdout
    assert not list(tmp.glob("tmp.*/scripts"))
    assert not (tree / "scripts/new").exists()
    if not stop:
        row = (tree / "docs/loop/verify-integration.tsv").read_text().splitlines()[1].split("\t")
        assert row[1] == "PASS" and not row[2].endswith("-dirty")


def test_the_agents_home_is_usable_as_a_tmpfs():
    """Docker mounts it with the image directory's mode, owned by root (D-095)."""
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        services = yaml.safe_load(f)["services"]
    for name, service in services.items():
        if not any(t.startswith("/home/swarm") for t in service.get("tmpfs", [])):
            continue
        path = os.path.join(ROOT, "deploy", service["build"]["dockerfile"].removeprefix("deploy/"))
        text = open(path).read()
        if "FROM ${AGENT_IMAGE}" in text:  # built on the agent image
            text = open(os.path.join(ROOT, "deploy", "Containerfile.agent")).read()
        assert "chmod 1777 /home/swarm" in text, name


def test_the_relay_never_gives_up_on_nats():
    """The client's default stops after 20 s; the process lived on, publishing nothing."""
    for name in ("relay.ts", "relay_cdc.ts"):
        text = open(os.path.join(ROOT, "relay", name)).read()
        assert "connect({ servers: NATS_URL, maxReconnectAttempts: -1 })" in text, name
    # the CDC relay: whatever could not be published is swept until nothing is left
    assert "let behind = (await sweepBacklog(nc)) > 0;" in text
    assert "if ((await sweepBacklog(nc)) > 0) behind = true;" in text
    handler = text.split('service.on("data"')[1].split("});")[0]
    assert re.search(r"catch \(err\) \{\s+behind = true;", handler)


def test_the_agents_run_under_an_init():
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        services = yaml.safe_load(f)["services"]
    for name in ("agent-backend", "agent-frontend", "agent-review", "agent-triage", "mini-engine",
                 "codex-engine"):  # fmt: skip
        assert services[name]["init"] is True, name


def test_sigterm_cancels_the_worker_so_that_it_gives_its_task_back():
    code = (
        "import asyncio, sys\n"
        "from agent.agent_worker import stop_on_sigterm\n"
        "async def main():\n"
        "    stop_on_sigterm()\n"
        "    print('ready', flush=True)\n"
        "    try:\n"
        "        await asyncio.sleep(30)\n"
        "    except asyncio.CancelledError:\n"
        "        print('given back', flush=True)\n"
        "asyncio.run(main())\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True
    )
    assert proc.stdout.readline() == "ready\n"
    proc.terminate()
    assert proc.communicate(timeout=10)[0] == "given back\n"
    assert proc.returncode == 0
    text = open(os.path.join(ROOT, "agent", "agent_worker.py")).read()
    assert "async def main() -> None:\n    stop_on_sigterm()\n" in text


@pytest.mark.parametrize("mode, text, why", [
    (0o644, "#!/bin/sh\nexit 0\n", "noexec mount"), (0o755, "exit 0\n", "no #! line"),
])  # fmt: skip
async def test_a_check_that_cannot_be_executed_is_red_with_the_reason(
    tmp_path, monkeypatch, mode, text, why
):
    """Docker's /tmp is noexec. It was an unexpected error: the task was retried,
    a whole engine run each time, up to MAX_TASK_ATTEMPTS."""
    from agent import checks_profile, sandbox

    (tmp_path / "check.sh").write_text(text)
    (tmp_path / "check.sh").chmod(mode)
    check = checks_profile.Check(run=["./check.sh"])
    green, out = await sandbox._stage([check], str(tmp_path), dict(os.environ), 10)
    assert green is False and "cannot be executed here" in out[0] and why in out[0]
    monkeypatch.setattr(sandbox, "QUALITY_FAST_CHECK", "")
    monkeypatch.setattr(sandbox, "QUALITY_CHECKS", "true")
    green, text_out = await sandbox.check_workspace(str(tmp_path), dict(os.environ), "./check.sh")
    assert green is False and why in text_out  # the task's own verify command as well
    with pytest.raises(FileNotFoundError):  # what every other caller already handles
        await sandbox._run(["./check.sh"], str(tmp_path), dict(os.environ), 10, check=False)
    assert "is not installed" in sandbox._not_run("nope", FileNotFoundError())


async def test_a_shutdown_that_lands_in_the_heartbeats_stop_is_not_lost():
    from agent import delivery

    beat = delivery.Heartbeat(None, None, "t", "w")

    async def slow_to_stop():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(0.2)
            raise

    async def worker():
        beat._task = asyncio.create_task(slow_to_stop())
        await asyncio.sleep(0)
        await beat.stop()

    running = asyncio.create_task(worker())
    await asyncio.sleep(0.05)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    beat._task = asyncio.create_task(slow_to_stop())
    await asyncio.sleep(0)
    await beat.stop()  # the beat's own cancellation stays inside


async def test_a_shutdown_between_the_claim_and_the_work_gives_the_task_back(monkeypatch):
    from types import SimpleNamespace

    from agent import agent_worker as w

    given_back = []

    class Beat:
        async def start(self):
            return self

        async def stop(self):
            pass

    async def claim(*args):
        return SimpleNamespace(won=True, took_over=False)

    async def hanging_trace(*args, **kwargs):
        await asyncio.sleep(30)

    async def release(pool, task_id):
        given_back.append(task_id)

    monkeypatch.setattr(w, "claim_task", claim)
    monkeypatch.setattr(w.delivery, "info", lambda m: (1, 1))
    monkeypatch.setattr(w.delivery, "Heartbeat", lambda *args: Beat())
    monkeypatch.setattr(w, "trace", hanging_trace)
    monkeypatch.setattr(w, "release", release)
    message = SimpleNamespace(data=w.task_pb2.Task(task_id="t1", title="x").SerializeToString())
    running = asyncio.create_task(w.process(None, message))
    await asyncio.sleep(0.05)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert given_back == ["t1"]


def test_the_other_smokes_ask_for_something_too():
    """D-101: their bare titles kept the model busy for an hour and three quarters."""
    for name in ("r13_triage_smoke.py", "observability_smoke.sh"):
        text = open(os.path.join(ROOT, "scripts", name)).read()
        assert re.search(r"Add \w+\.py with a function \w+\(n: int\) -> int, and tests/test_", text)
    assert (
        '"backend", title, 1, verify_cmd="false")'
        in open(os.path.join(ROOT, "scripts", "r13_triage_smoke.py")).read()
    )


def test_the_lite_smoke_asks_for_something():
    """A bare "lite smoke" asks for nothing, and a run without a change is red (Q3)."""
    text = open(os.path.join(ROOT, "scripts", "lite_smoke.sh")).read()
    assert '--title "$TASK"' in text and "a function is_even(n: int) -> bool" in text
    # what the step asserts is unchanged
    assert "reached done" in text and "no pull request for feature/" in text


@pytest.mark.parametrize("branch, armed, why", [
    ({"protected": True, "enable_status_check": True, "status_check_contexts": ["gates"]}, True,
     ""),
    ({"protected": True, "enable_status_check": False, "status_check_contexts": []}, False,
     "requires no status check"),
    ({"protected": False}, False, "has no branch protection, so"),
])  # fmt: skip
def test_the_bot_reads_the_required_checks_without_being_an_admin(monkeypatch, branch, armed, why):
    """A real Forgejo answers 403 to the bot for /branch_protections (its write
    access is no admin access), so no pull request was ever armed."""
    from types import SimpleNamespace

    from agent import pull_requests

    def call(method, path, token, *args, **kwargs):
        if path == "/branch_protections/integration":
            return SimpleNamespace(status_code=403, json=dict)
        assert path == "/branches/integration"
        return SimpleNamespace(status_code=200, json=lambda: branch)

    monkeypatch.setattr(pull_requests, "_call", call)
    result = pull_requests.merge_eligibility("token", "integration")
    assert result[0] is armed and why in result[1]


async def test_a_shutdown_while_the_outcome_is_written_gives_the_task_back(monkeypatch):
    from types import SimpleNamespace

    from agent import agent_worker as w

    order = []

    class Beat:
        lost = False
        on_lost = None

        async def stop(self):
            order.append("stop")

    async def fail(*args, **kwargs):
        raise w.PoisonError("x")

    async def slow_settle(*args):
        order.append("settle")
        await asyncio.sleep(30)

    async def release(pool, task_id):
        order.append("release")

    monkeypatch.setattr(w, "task_created_at", fail)
    monkeypatch.setattr(w, "settle", slow_settle)
    monkeypatch.setattr(w, "release", release)
    monkeypatch.setattr(w, "ValkeyBudget", lambda *a, **k: None)
    pool = SimpleNamespace(fetchval=fail, fetchrow=fail, execute=fail, fetch=fail)
    task = w.task_pb2.Task(task_id="t1", title="x", budget_tokens=1)
    running = asyncio.create_task(w.run_claimed(pool, None, task, 1, Beat()))
    await asyncio.sleep(0.1)
    assert order == ["settle"], order
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert "release" in order


@pytest.mark.parametrize("networks, env, expected", [
    ('"deploy_swarm-internal", "swarm-host"', {}, True),
    ('"deploy_swarm-internal"', {}, False),
    ('"deploy_swarm-internal"', {"HOSTPORTS": "1"}, True),
    ('"deploy_swarm-internal", "swarm-host"', {"HOSTPORTS": "0"}, False),
    ('"deploy_swarm-internal", "mine"', {"SWARM_HOST_NET": "mine"}, True),
])  # fmt: skip
def test_the_observability_smoke_keeps_the_spines_network_mode(tmp_path, networks, env, expected):
    """It recreated the spine without its host ports, then could not reach it."""
    log = tmp_path / "log"
    exe = tmp_path / "docker"
    exe.write_text(
        f"#!/bin/sh\necho \"$*\" >> {log}\ncase $1 in ps) echo c1 ;; inspect) echo '{networks}' ;; "
        "compose) exit 9 ;; esac\n"  # stops the smoke at its first compose call
    )
    exe.chmod(0o755)
    (tmp_path / "podman").symlink_to(exe)  # preferred where there is one
    clean = {k: v for k, v in os.environ.items() if k not in ("HOSTPORTS", "SWARM_HOST_NET")}
    clean |= {"PATH": f"{tmp_path}:/usr/bin:/bin"} | env
    r = subprocess.run([os.path.join(ROOT, "scripts", "observability_smoke.sh")], env=clean,
                       capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 1
    [call] = [x for x in log.read_text().splitlines() if x.startswith("compose")]
    assert ("compose.hostports.yaml" in call) is expected


# --- Codex with Ollama and Ornith -----------------------------------------------------------


def codex_settings(flags):
    """What `-c key=value …` says, as the configuration file would hold it."""
    import shlex
    import tomllib

    words = shlex.split(flags)
    keys = [words[i + 1] for i, word in enumerate(words) if word == "-c"]
    return tomllib.loads("\n".join(k.replace("=ollama", '="ollama"') for k in keys))


CODEX_NEEDS = {
    "model_provider": "ollama",
    "include_permissions_instructions": False,
    "include_collaboration_mode_instructions": False,
    "include_apps_instructions": False,
    "skills": {"include_instructions": False},
}


def test_codex_sends_the_models_template_one_system_message():
    from agent import sandbox

    assert codex_settings(sandbox.CODEX_EXEC_FLAGS) == CODEX_NEEDS
    audit = open(os.path.join(ROOT, "scripts", "codex_egress_audit.sh")).read()
    flags = audit.split("FLAGS=(")[1].split(")")[0]
    assert codex_settings(flags.replace("# CODEX_LOCAL_FLAGS there", "")) == CODEX_NEEDS
    example = open(os.path.join(ROOT, ".env.example")).read()
    [line] = [x for x in example.splitlines() if x.startswith("#CODEX_EXEC_FLAGS=--")]
    assert codex_settings(line) == CODEX_NEEDS


def test_the_codex_review_gets_the_same_settings_from_a_home_of_its_own(tmp_path, monkeypatch):
    import tomllib

    from agent import codex_review

    home = tmp_path / "codex"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setattr(codex_review, "CODEX_REVIEW_FLAGS", "--oss --local-provider ollama")
    env = codex_review.review_env(str(work))
    assert env == dict(os.environ) | {"CODEX_HOME": str(work / "home")}
    made = tomllib.loads((work / "home" / "config.toml").read_text())
    with open(os.path.join(ROOT, "deploy", "codex", "config.toml"), "rb") as f:
        offline = tomllib.load(f)
    tools = ("shell_tool", "unified_exec", "view_image", "multi_agent", "goals")
    # no tools: Ollama refuses a structured answer beside them
    offline["features"] |= dict.fromkeys(tools, False)
    offline |= {"web_search": "disabled"}
    offline |= {"tools": {"experimental_request_user_input": {"enabled": False}}}
    assert made == CODEX_NEEDS | offline
    assert list(home.iterdir()) == []

    # another provider, or a configuration that names one: as before
    monkeypatch.setattr(codex_review, "CODEX_REVIEW_FLAGS", "--profile mine")
    assert codex_review.review_env(str(work)) == dict(os.environ)
    monkeypatch.setattr(codex_review, "CODEX_REVIEW_FLAGS", "--oss --local-provider=ollama")
    for text, own in (('model_provider = "x"', True), ("not toml", True), ("[otel]", False)):
        (home / "config.toml").write_text(text)
        (work / text[:3].strip()).mkdir()
        got = codex_review.review_env(str(work / text[:3].strip()))
        assert (got == dict(os.environ)) is own, text


@pytest.mark.parametrize("before, server, after", [
    (None, "", "OLLAMA_CONTEXT_LENGTH=16384 # finish-up\n"),
    ("A=1", "container", "A=1\nOLLAMA_CONTEXT_LENGTH=16384 # finish-up\n"),
    ("OLLAMA_CONTEXT_LENGTH=9\n", "", "OLLAMA_CONTEXT_LENGTH=9\n"),
    ("A=1\n", "container-nvidia", "A=1\n"),
])  # fmt: skip
def test_finish_up_sets_the_context_window(tmp_path, before, server, after):
    text = open(os.path.join(ROOT, "scripts", "finish_up.sh")).read()
    part = "setting() {" + text.split("setting() {", 1)[1].split("esac", 1)[0] + "esac\n"
    (tmp_path / "deploy").mkdir()
    env = tmp_path / "deploy" / ".env"
    if before is not None:
        env.write_text(before)
    subprocess.run(["bash", "-c", part], cwd=tmp_path, check=True,
                   env=os.environ | {"MODEL_SERVER": server})  # fmt: skip
    assert env.read_text() == after


@pytest.mark.parametrize("not_ready, refused, code", [(1, False, 0), (0, True, 22)])
def test_schemas_wait_for_the_registry_and_a_refusal_fails_at_once(not_ready, refused, code):
    """Its database was being created again; the first POST failed the bring-up."""
    import http.server
    import threading

    seen = []

    class Registry(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            seen.append(self.command)
            starting = self.command == "GET" and seen.count("GET") <= not_ready
            self.send_response(500 if starting else 409 if refused and seen[-1] == "POST" else 200)
            self.send_header("content-length", "0")
            self.end_headers()

        do_GET = do_POST = answer

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = os.environ | {"APICURIO_URL": f"http://127.0.0.1:{server.server_port}", "NO_PROXY": "*"}
    r = subprocess.run([os.path.join(ROOT, "scripts", "register_schemas.sh")], env=env,
                       capture_output=True, text=True, timeout=60)  # fmt: skip
    server.shutdown()
    assert r.returncode == code, r.stderr
    assert seen == ["GET"] * (not_ready + 1) + ["POST"] * (1 if refused else 3)


@pytest.fixture
def smoke_runner(tmp_path, monkeypatch):
    """scripts/shadow_eval.py on a golden pack of two, its engine replaced."""
    import argparse

    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import shadow_eval

    from agent import openbao, sandbox

    golden = tmp_path / "eval" / "golden"
    golden.mkdir(parents=True)
    for n in (1, 2):
        (golden / f"{n}.json").write_text(json.dumps({"title": f"t{n}", "role": "backend"}))
    monkeypatch.setattr(shadow_eval, "GOLDEN_DIR", str(golden))
    monkeypatch.setattr(openbao, "lease_secret", lambda name: "tok")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    calls = []

    async def run(outcomes):
        async def engine(task, secret, budget):
            calls.append(task.title)
            outcome = outcomes[min(len(calls), len(outcomes)) - 1]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(sandbox, "run_sandboxed_aider", engine)
        args = argparse.Namespace(report=None, dry_run=False, single="x", candidate=[])
        code = await shadow_eval.main_async(args)
        return code, json.loads((tmp_path / "eval" / "x.json").read_text())

    run.calls, run.saved = calls, tmp_path / "eval" / "x.json"
    return run


def spent(tokens, error=None):
    from agent import sandbox

    result = sandbox.RunResult(branch="b", tokens_spent=tokens, first_pass_green=error is None)
    if error is None:
        return result
    err = sandbox.PoisonError(error)
    err.result = result
    return err


async def test_a_pack_nobody_worked_on_is_not_a_result(smoke_runner):
    """Every clone failed, the ten tasks took two seconds, and the step passed."""
    from agent import sandbox

    for nobody in (sandbox.PoisonError("git exited 128"), spent(1, "no change"), spent(3, "red")):
        smoke_runner.calls.clear()
        with pytest.raises(SystemExit, match="1.json: the engine spent no tokens, twice"):
            await smoke_runner([nobody])
        assert smoke_runner.calls == ["t1", "t1"] and not smoke_runner.saved.exists()


async def test_a_red_run_or_a_timeout_is_a_result(smoke_runner, monkeypatch):
    code, saved = await smoke_runner(
        [spent(1, "aider crashed"), spent(5000, "red"), TimeoutError()]
    )
    assert code == 0 and smoke_runner.calls == ["t1", "t1", "t2"]  # the crash was tried again
    assert [r["error"] for r in saved["results"]] == ["red", ""] and saved["green_rate"] == 0
    from agent.budget import BudgetExceeded

    smoke_runner.calls.clear()
    code, saved = await smoke_runner([BudgetExceeded("200001 > 200000")])
    assert code == 0 and smoke_runner.calls == ["t1", "t2"] and saved["green_rate"] == 0
    smoke_runner.calls.clear()
    smoke_runner.saved.unlink()
    with pytest.raises(SystemExit, match="all 2 run.s. ended at the engine's time limit"):
        await smoke_runner([TimeoutError("aider exceeded 1800s")])
    assert not smoke_runner.saved.exists()
    code, saved = await smoke_runner([spent(5000)])
    assert saved["green_rate"] == 1
    from agent import sandbox

    monkeypatch.setattr(sandbox, "ENGINE_CMD", "a scripted engine {message}")
    code, saved = await smoke_runner([spent(2)])  # taken at its word
    assert code == 0 and saved["green_rate"] == 1


def test_each_side_of_a_candidate_runs_in_its_own_process(tmp_path, monkeypatch):
    """`--candidate AIDER_MODEL=…` compared the default with itself: the sandbox
    had read its settings before the override was in the environment."""
    import argparse

    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import shadow_eval

    golden = tmp_path / "eval" / "golden"
    golden.mkdir(parents=True)
    (golden / "1.json").write_text('{"title": "t"}')
    monkeypatch.setattr(shadow_eval, "GOLDEN_DIR", str(golden))
    monkeypatch.setenv("AIDER_MODEL", "ollama/a")
    seen = []

    def side(cmd, env):
        seen.append((cmd[-2:], env["AIDER_MODEL"]))
        run = {"label": cmd[-1], "green_rate": 0.5, "avg_tokens": 1, "avg_latency_s": 1}
        (golden.parent / f"{cmd[-1]}.json").write_text(json.dumps(run))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(shadow_eval.subprocess, "run", side)
    args = argparse.Namespace(report=None, dry_run=False, single=None,
                              candidate=["AIDER_MODEL=ollama/b"])  # fmt: skip
    assert asyncio.run(shadow_eval.main_async(args)) == 0
    assert seen == [(["--single", "default"], "ollama/a"), (["--single", "candidate"], "ollama/b")]
    assert "candidate `AIDER_MODEL=ollama/b`" in (golden.parent / "last_report.md").read_text()


async def test_a_mined_pack_stops_where_nobody_works(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import mine_pack
    import pack_eval

    from agent import sandbox

    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(repo)]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    base = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    pack = [{"id": i, "repository": str(repo), "base": base} for i in ("a", "b")]
    monkeypatch.setattr(mine_pack, "load_pack", lambda path: pack)
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    ran = []

    async def one_run(inst, run, *args, **kwargs):
        ran.append(inst["id"])
        return {"task": inst["id"], "run": run, "tokens": 5000 if inst["id"] == "a" else 1}

    monkeypatch.setattr(pack_eval, "one_run", one_run)
    out = tmp_path / "a.jsonl"
    with pytest.raises(SystemExit, match="b: the engine spent no tokens, twice.*goes on from here"):
        await pack_eval.run_pack("p", "a", runs=1, out=str(out))
    assert ran == ["a", "b", "b"]
    assert [json.loads(line)["task"] for line in out.read_text().splitlines()] == ["a"]


async def test_an_engine_that_failed_is_charged_what_it_printed(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from agent import sandbox

    class Budget:
        async def spend(self, n):
            pass

    seed = tmp_path / "seed"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", "-b", "integration", str(seed)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], cwd=seed, check=True)
    exe = tmp_path / "engine"
    # the count, then a traceback longer than the tail an error quotes
    exe.write_text("#!/bin/sh\necho 'Tokens: 4.0k sent, 500 received.'\nseq 2000\nexit 1\n")
    exe.chmod(0o755)
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{seed}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "work"))
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"{exe} {{message}}")
    task = SimpleNamespace(task_id="0" * 8, title="x", branch="feature/x", spec_ref="",
                           verify_cmd="", role="backend", budget_tokens=0)  # fmt: skip
    with pytest.raises(sandbox.PoisonError, match="exited 1") as stopped:
        await sandbox.run_sandboxed_aider(task, "tok", budget=Budget())
    assert stopped.value.result.tokens_spent == 4500


def test_a_side_in_which_nobody_answered_makes_no_report(monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import evaluate

    silent = {"findings": {"qa": "ERROR", "security": "ERROR"}}
    with pytest.raises(SystemExit, match="no reviewer answered in any of 2 run.s..*Remove p"):
        evaluate.refuse_unanswered([silent, silent], "p", "review")
    evaluate.refuse_unanswered([silent, {"findings": {"qa": "BLOCK"}}], "p", "review")
    with pytest.raises(SystemExit, match="all 2 run.s. ended at the engine's time limit.*Remove p"):
        evaluate.refuse_unanswered([{"timed_out": True}] * 2, "p")
    evaluate.refuse_unanswered([{"timed_out": True}, {"tokens": 5000}], "p")
    evaluate.refuse_unanswered([], "p")
    monkeypatch.setenv("EVAL_Q16", "0")
    evaluate.refuse_unanswered([{"timed_out": True}], "p")


def test_a_named_model_the_server_does_not_have_stops_the_comparisons(monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import evaluate

    answer = {"error": "HTTPError: 404 Client Error: Not Found"}
    monkeypatch.setattr(evaluate, "ollama_show", lambda model: answer)
    for name in ("EVAL_REVIEW_MODEL", "EVAL_MAKER_MODEL", "AIDER_EDITOR_MODEL"):
        monkeypatch.delenv(name, raising=False)
    evaluate.check_named_models()
    monkeypatch.setenv("EVAL_REVIEW_MODEL", "never-pulled:1")
    with pytest.raises(SystemExit, match="EVAL_REVIEW_MODEL=never-pulled:1: the model server does"):
        evaluate.check_named_models()
    monkeypatch.setenv("VERIFIER_API_BASE", "http://elsewhere:8000/v1")  # not this server's
    evaluate.check_named_models()
    monkeypatch.delenv("VERIFIER_API_BASE")
    answer = {"family": "x"}
    evaluate.check_named_models()


def test_compare_all_goes_on_past_a_side_without_a_result(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import evaluate

    rows = [{"n": n, "name": f"c{n}", "title": "", "a": {}, "b": {"X": n}} for n in ("1", "2")]
    monkeypatch.setattr(evaluate, "comparisons", lambda: rows)
    monkeypatch.setattr(evaluate, "estimate_s", lambda *args: None)
    monkeypatch.setattr(evaluate, "check_named_models", lambda: None)
    monkeypatch.setattr(evaluate.pack_eval, "load_results", lambda path: [{"task": "a"}])
    seen = []

    def compare(args, row):
        seen.append(row["n"])
        if row["n"] == "1":
            evaluate.refuse_unanswered([{"timed_out": True}], "p")

    monkeypatch.setattr(evaluate, "compare", compare)
    args = SimpleNamespace(pack="p", runs=1, dry_run=False, reports_dir=str(tmp_path),
                           runs_dir=str(tmp_path))  # fmt: skip
    assert evaluate.compare_all(args) == 1 and seen == ["1", "2"]
    assert "1 c1: NO RESULT: all 1 run(s) ended" in capsys.readouterr().err
