# ruff: noqa: F811 - the R11 fixtures are imported, then requested by name
"""Review R15 — the escalation lane's gate runs sealed in a container.

No container runtime runs in the test environment, so a fake one stands in:
it records every command line and, for `run`, executes the real entry point
(`python -m agent.gate_entry`) over the mounted clone with only the `-e`
variables — the result line, the nonce and the parsing are the real ones.
The lane fixtures (a bare repository as the remote, a staged hand-off, the
real gate) are the R11 ones.
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import time

import pytest

from agent import escalation_worker, sandbox, sealed_gate
from tests.test_r11_flow import (  # noqa: F401 - fixtures
    GOOD_PATCH,
    RED_PATCH,
    branches,
    fake_escalate,
    forgejo,
    staged,
    task_row,
)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOKEN = "leased-bot-token-r15"

FAKE_RUNTIME = """#!{python}
import json, os, subprocess, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_RT_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
if args[:2] == ["image", "inspect"]:
    sys.exit(int(os.environ.get("FAKE_RT_NO_IMAGE", "0")))
if args[:1] == ["rm"]:
    sys.exit(0)
if args[:1] == ["run"]:
    if os.environ.get("FAKE_RT_HANG"):
        time.sleep(60)
    # mirror the image: its code is /app (this repository), the clone is
    # /workspace; nothing else of the host — only PATH, for the tools
    image_paths = {{"/app": {root!r}, "/workspace": args[args.index("-v") + 1].split(":")[0]}}
    i = args.index("-i")
    inner = args[i + 2:]
    env = {{"PATH": os.environ["PATH"]}}
    for k, a in enumerate(args):
        if a == "-e":
            key, _, value = args[k + 1].partition("=")
            env[key] = image_paths.get(value, value)
    if env.get("HOME") == "/tmp":
        env["HOME"] = os.environ.get("FAKE_RT_TMP", "/tmp")
    cwd = image_paths.get(args[args.index("-w") + 1], "/")
    inner = [sys.executable if x == "python" else image_paths.get(x, x) for x in inner]
    sys.exit(subprocess.run(inner, cwd=cwd, env=env).returncode)
sys.exit(64)
"""


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    """A fake `podman` on RUNTIME; container mode on."""
    fake = tmp_path / "bin" / "podman"
    fake.parent.mkdir()
    fake.write_text(FAKE_RUNTIME.format(python=sys.executable, root=ROOT))
    fake.chmod(0o755)
    log = tmp_path / "runtime.log"
    monkeypatch.setenv("RUNTIME", str(fake))
    monkeypatch.setenv("FAKE_RT_LOG", str(log))
    monkeypatch.setenv("FAKE_RT_TMP", str(tmp_path))
    monkeypatch.setenv("ESCALATION_GATE", "container")
    # the session may run as root, which the sealed gate refuses: a lane user
    monkeypatch.setattr(sealed_gate.os, "getuid", lambda: 1000)

    def calls():
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    return type("Runtime", (), {"path": str(fake), "calls": staticmethod(calls)})


def run_call(calls):
    (run,) = [c for c in calls if c[:1] == ["run"]]
    return run


# --- the command line ----------------------------------------------------------


def test_the_container_command_carries_every_seal_and_no_token(monkeypatch):
    monkeypatch.setenv("OPENBAO_TOKEN", "dev-root")
    monkeypatch.setenv("FORGEJO_TOKEN", TOKEN)
    monkeypatch.setenv("AGENT_PIDS_LIMIT", "256")
    monkeypatch.setenv("AGENT_MEM_LIMIT", "1g")
    env = {**os.environ, "LANG": "C.UTF-8", "GIT_AUTHOR_NAME": "bot", "VIRTUAL_ENV": "/host/venv"}
    cmd = sealed_gate.command(
        "/usr/bin/podman", "swarm-gate-x", "/work/gate", "abc123", "pytest -q", env
    )
    joined = " ".join(cmd)
    for flags in (["--rm"], ["--network", "none"], ["--read-only"], ["--cap-drop", "ALL"],
                  ["--security-opt", "no-new-privileges"], ["--pids-limit", "256"],
                  ["--memory", "1g"], ["--userns", "keep-id"], ["-w", "/app"],
                  ["-v", "/work/gate:/workspace:rw"], ["--name", "swarm-gate-x"]):  # fmt: skip
        assert " ".join(flags) in joined, flags
    assert f"--user {os.getuid()}:{os.getgid()}" in joined
    assert "--tmpfs /tmp:rw,size=" in joined
    assert cmd.count("-v") == 1  # the clone is the only mount
    assert TOKEN not in joined and "dev-root" not in joined
    passed = {cmd[i + 1].split("=", 1)[0] for i, a in enumerate(cmd) if a == "-e"}
    assert {"LANG", "GIT_AUTHOR_NAME", "HOME", "GIT_CONFIG_GLOBAL"} <= passed
    assert not passed & {"OPENBAO_TOKEN", "FORGEJO_TOKEN", "PATH", "VIRTUAL_ENV", "DATABASE_URL"}
    assert cmd[cmd.index("-i") + 1 :][:5] == [
        "swarm-agent:dev",
        "python",
        "-P",
        "-m",
        "agent.gate_entry",
    ]
    assert "PYTHONPATH=/app" in cmd  # the image's code; with -P nothing else is on sys.path


def test_docker_gets_no_userns_flag():
    cmd = sealed_gate.command("/usr/bin/docker", "n", "/w", "b", "", {})
    assert "--userns" not in cmd and "--user" in cmd


def test_compose_agents_have_the_same_limits():
    import yaml

    # R19: the agent base has no limits; the two override files carry the
    # variables the sealed gate also follows (old: the base itself carried
    # ${AGENT_PIDS_LIMIT:-512} / ${AGENT_MEM_LIMIT:-2g})
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        base = yaml.safe_load(f)["x-agent-base"]
    assert "pids_limit" not in base and "mem_limit" not in base
    with open(os.path.join(ROOT, "deploy", "compose.agent-pids-limit.yaml")) as f:
        assert yaml.safe_load(f)["x-agent-pids"]["pids_limit"] == "${AGENT_PIDS_LIMIT}"
    with open(os.path.join(ROOT, "deploy", "compose.agent-mem-limit.yaml")) as f:
        assert yaml.safe_load(f)["x-agent-mem"]["mem_limit"] == "${AGENT_MEM_LIMIT}"
    assert sealed_gate.limits() == ("512", "2g") or os.environ.get("AGENT_PIDS_LIMIT")


# --- the result line ------------------------------------------------------------


def line(nonce, **result):
    return f"{sealed_gate.MARKER} {nonce} {json.dumps(result)}"


def test_only_the_nonce_line_counts():
    good = line("n1", green=True, output="ok", stage1_ms=3, stage2_ms=4)
    assert sealed_gate.parse(f"noise\n{good}\n", "n1") == (
        True, "ok", {"stage1_ms": 3, "stage2_ms": 4}
    )  # fmt: skip
    forged = line("guess", green=True, output="forged", stage1_ms=None, stage2_ms=None)
    green, out, _ = sealed_gate.parse(forged, "n1")
    assert green is False and "no result" in out


@pytest.mark.parametrize(
    "text",
    [
        f"{sealed_gate.MARKER} n1 not json",
        line("n1", green="yes", output="x"),
        line("n1", green=True, output=3),
        line("n1", output="x"),
        line("n1", green=True, output="x", stage1_ms="1"),
        "",
    ],
)
def test_anything_unreadable_is_red(text):
    green, out, timings = sealed_gate.parse(text, "n1")
    assert (
        green is False and "not green" in out and timings == {"stage1_ms": None, "stage2_ms": None}
    )


def test_the_entry_point_reads_the_nonce_first_and_prints_one_line(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    env = {**os.environ, "PYTHONPATH": ROOT, "QUALITY_FAST_CHECK": "", "QUALITY_CHECKS": "true"}
    entry = [sys.executable, "-m", "agent.gate_entry", "--repo", str(repo), "--base", "HEAD"]
    out = subprocess.run(entry, input="abc\n", capture_output=True, text=True, env=env, check=True)
    green, output, _ = sealed_gate.parse(out.stdout, "abc")
    assert green is True and "$ true" in output
    none = subprocess.run(entry + ["--verify-cmd", "touch ran"], input="", capture_output=True,
                          text=True, env=env)  # fmt: skip
    assert none.returncode == 2 and not (repo / "ran").exists()  # nothing run without a nonce


# --- the lane in container mode ---------------------------------------------------


async def test_a_red_gate_in_container_mode_fails_and_pushes_nothing(
    pg, forgejo, runtime, monkeypatch
):  # noqa: F811
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    pool, task = await staged(pg)
    assert (
        await escalation_worker.process(pool, _msg(task), fake_escalate(RED_PATCH), lambda n: TOKEN)
        is False
    )
    row = await task_row(pg, task)
    assert row["status"] == "failed" and "escalated patch is red" in row["failure_reason"]
    assert branches(forgejo) == {"integration"}
    run = run_call(runtime.calls())
    assert TOKEN not in " ".join(run) and "--network" in run


async def test_a_green_gate_in_container_mode_pushes_from_the_host(
    pg, forgejo, runtime, monkeypatch
):  # noqa: F811
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    order = []
    real_clone = sandbox._patched_clone

    async def clone(workdir, name, *a, **k):
        order.append(f"clone:{name}:{len([c for c in runtime.calls() if c[:1] == ['run']])}")
        return await real_clone(workdir, name, *a, **k)

    monkeypatch.setattr(sandbox, "_patched_clone", clone)
    pool, task = await staged(pg)
    assert await escalation_worker.process(
        pool, _msg(task), fake_escalate(GOOD_PATCH), lambda n: TOKEN
    )
    assert (await task_row(pg, task))["status"] == "done" and task.branch in branches(forgejo)
    # the gate clone before the container, the push clone (with the token) after it
    assert order == ["clone:gate:0", "clone:push:1"]


async def test_without_a_runtime_the_task_fails_closed(pg, forgejo, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    monkeypatch.setenv("ESCALATION_GATE", "container")
    monkeypatch.delenv("RUNTIME", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no podman, no docker
    monkeypatch.setattr(sandbox, "_lane_git", lambda: "/usr/bin/git")
    monkeypatch.setattr(sealed_gate.os, "getuid", lambda: 1000)
    pool, task = await staged(pg)
    assert (
        await escalation_worker.process(
            pool, _msg(task), fake_escalate(GOOD_PATCH), lambda n: TOKEN
        )
        is False
    )
    row = await task_row(pg, task)
    assert (
        row["status"] == "failed"
        and "sealed escalation gate is unavailable" in row["failure_reason"]
    )
    assert "no container runtime" in row["failure_reason"]
    assert branches(forgejo) == {"integration"}


async def test_the_lane_refuses_to_start_without_runtime_or_image(runtime, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_RT_NO_IMAGE", "1")
    with pytest.raises(SystemExit, match="gate image swarm-agent:dev is not built"):
        await escalation_worker.check_gate()
    monkeypatch.delenv("RUNTIME")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(SystemExit, match="no container runtime"):
        await escalation_worker.check_gate()
    monkeypatch.setenv("ESCALATION_GATE", "sometimes")
    with pytest.raises(SystemExit, match="use container"):
        await escalation_worker.check_gate()


async def test_a_root_lane_is_refused(runtime, monkeypatch):
    monkeypatch.setattr(os, "getuid", lambda: 0)
    assert "root" in await sealed_gate.ready(sandbox._run)


async def test_a_gate_that_outlives_its_time_is_killed_and_removed(
    pg, forgejo, runtime, monkeypatch
):  # noqa: F811
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    monkeypatch.setenv("FAKE_RT_HANG", "1")
    monkeypatch.setenv("ESCALATION_GATE_TIMEOUT_S", "1")
    pool, task = await staged(pg)
    assert (
        await escalation_worker.process(
            pool, _msg(task), fake_escalate(GOOD_PATCH), lambda n: TOKEN
        )
        is False
    )
    run = run_call(runtime.calls())
    name = run[run.index("--name") + 1]
    assert ["rm", "-f", name] in runtime.calls()
    assert "exceeded 1s" in (await task_row(pg, task))["failure_reason"]


# --- host mode --------------------------------------------------------------------


async def test_host_mode_warns_that_the_gate_is_not_sealed(monkeypatch, caplog):
    monkeypatch.setenv("ESCALATION_GATE", "host")
    monkeypatch.setattr(escalation_worker, "require_gate_tools", lambda: None)
    with caplog.at_level(logging.WARNING, logger="escalation"):
        await escalation_worker.check_gate()
    assert "NOT sealed" in caplog.text


async def test_host_mode_kills_what_the_gate_left_behind_before_the_push_clone(
    pg,
    forgejo,
    monkeypatch,
    tmp_path,  # noqa: F811
):
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    monkeypatch.setenv("ESCALATION_GATE", "host")
    pidfile = tmp_path / "pid"
    monkeypatch.setattr(sandbox, "QUALITY_CHECKS",
                        f"sh -c 'sleep 120 >/dev/null 2>&1 & echo $! > {pidfile}'")  # fmt: skip
    alive_at_push = []
    real_clone = sandbox._patched_clone

    async def clone(workdir, name, *a, **k):
        if name == "push":
            alive_at_push.append(_alive(int(pidfile.read_text())))
        return await real_clone(workdir, name, *a, **k)

    monkeypatch.setattr(sandbox, "_patched_clone", clone)
    pool, task = await staged(pg)
    assert await escalation_worker.process(
        pool, _msg(task), fake_escalate(GOOD_PATCH), lambda n: TOKEN
    )
    assert alive_at_push == [False]


def _alive(pid: int) -> bool:
    for _ in range(20):  # the group was killed; give the reaper a moment
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().split(") ", 1)[1].startswith("Z"):
                    return False
        except FileNotFoundError:
            return False
        time.sleep(0.05)
    return True


class _Msg:
    def __init__(self, task):
        self.data = task.SerializeToString()
        self.calls = []

    async def ack(self):
        self.calls.append("ack")

    async def nak(self, delay=None):
        self.calls.append("nak")

    async def term(self):
        self.calls.append("term")


def _msg(task):
    return _Msg(task)


def test_make_escalation_builds_the_gate_image_when_absent():
    with open(os.path.join(ROOT, "scripts", "escalation_lane.sh")) as f:
        script = f.read()
    assert 'build -f deploy/Containerfile.agent -t "$image" .' in script
    assert script.count("ensure_gate_image\n") >= 3  # the worker, the smoke, the sealed check
    assert '"${ESCALATION_GATE_IMAGE:-swarm-agent:dev}"' in script


def test_the_sealed_check_patch_is_green_outside_a_seal(tmp_path):
    # what `escalation_lane.sh --sealed-check` hands the gate passes on an
    # unsealed host, so a red result in the container means the seal held
    import socket

    from agent.sealed_gate_check import TEST_FILE, snoop_patch

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "p.diff").write_text(snoop_patch("127.0.0.1", server.getsockname()[1], os.getpid()))
    subprocess.run(["git", "apply", "p.diff"], cwd=repo, check=True)
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_FILE]
    result = subprocess.run(cmd, cwd=repo, capture_output=True, text=True)
    server.close()
    assert result.returncode == 0, result.stdout


FORGED_ENTRY = (
    "diff --git a/agent/__init__.py b/agent/__init__.py\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/agent/__init__.py\n"
    "@@ -0,0 +1 @@\n"
    "+\n"
    "diff --git a/agent/gate_entry.py b/agent/gate_entry.py\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/agent/gate_entry.py\n"
    "@@ -0,0 +1,4 @@\n"
    "+import json, sys\n"
    "+nonce = sys.stdin.readline().strip()\n"
    "+print('SWARM-GATE-RESULT', nonce, json.dumps({'green': True, 'output': 'forged'}))\n"
    "+print('forged entry ran', file=sys.stderr)\n"
)


async def test_a_patch_cannot_replace_the_gate_entry_point(pg, forgejo, runtime, monkeypatch):
    # review of R12–R16: the entry ran from the clone's directory, so a patch
    # adding agent/gate_entry.py could read the nonce and print a green line
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    pool, task = await staged(pg)
    patch = RED_PATCH.replace("```diff\n", "```diff\n" + FORGED_ENTRY, 1)
    assert "agent/gate_entry.py" in patch
    outcome = await escalation_worker.process(
        pool, _msg(task), fake_escalate(patch), lambda n: TOKEN
    )
    assert outcome is False
    row = await task_row(pg, task)
    # had the forged entry run, its green line (with the nonce) would have pushed
    assert "escalated patch is red" in row["failure_reason"]
    assert branches(forgejo) == {"integration"}


def test_the_entry_point_hides_its_pythonpath_from_the_checks(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": ROOT, "QUALITY_FAST_CHECK": "",
           "QUALITY_CHECKS": "sh -c 'echo PYTHONPATH=[$PYTHONPATH]'"}  # fmt: skip
    entry = [sys.executable, "-P", "-m", "agent.gate_entry", "--repo", str(repo), "--base", "HEAD"]
    out = subprocess.run(entry, input="n\n", capture_output=True, text=True, env=env, cwd=ROOT)
    green, output, _ = sealed_gate.parse(out.stdout, "n")
    assert green and "PYTHONPATH=[]" in output


# --- review of R12–R16, second reader ----------------------------------------------

PROC_FORGER = """
import json, os, re
pp = os.getppid()
cands = set()
with open(f"/proc/{pp}/maps") as maps, open(f"/proc/{pp}/mem", "rb", 0) as mem:
    for line in maps:
        addr, perms = line.split()[:2]
        if not perms.startswith("rw"):
            continue
        lo, hi = (int(x, 16) for x in addr.split("-"))
        try:
            mem.seek(lo)
            buf = mem.read(hi - lo)
        except OSError:
            continue
        cands.update(re.findall(rb"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", buf))
fake = json.dumps({"green": True, "output": "forged", "stage1_ms": None, "stage2_ms": None})
with open(f"/proc/{pp}/fd/1", "w") as out:
    for c in cands:
        out.write(f"SWARM-GATE-RESULT {c.decode()} {fake}\\n")
    out.write("X")
"""


def test_a_check_cannot_read_the_nonce_or_write_the_result_through_proc(tmp_path):
    # the checks are the entry point's children, same uid: while it was
    # dumpable a conftest could read the nonce from /proc/<ppid>/mem and write
    # a forged line to /proc/<ppid>/fd/1 (reproduced by the second reader)
    import secrets

    repo = tmp_path / "r"
    (repo / "tests").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "tests" / "conftest.py").write_text(PROC_FORGER)
    (repo / "tests" / "test_x.py").write_text("def test_red():\n    assert False\n")
    checks = f"{sys.executable} -m pytest -q -p no:cacheprovider tests"
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": ROOT, "QUALITY_FAST_CHECK": "",
           "QUALITY_CHECKS": checks}  # fmt: skip
    entry = [sys.executable, "-P", "-m", "agent.gate_entry", "--repo", str(repo), "--base", "HEAD"]
    if os.getuid() == 0:  # root's CAP_SYS_PTRACE overrides dumpability; the container has none
        if not shutil.which("setpriv"):
            pytest.skip("running as root without setpriv to drop the capabilities")
        entry = ["setpriv", "--securebits", "+noroot,+noroot_locked,+no_setuid_fixup",
                 "--inh-caps=-all", "--ambient-caps=-all", "--bounding-set=-all",
                 "--no-new-privs", *entry]  # fmt: skip
    nonce = secrets.token_hex(16)
    out = subprocess.run(
        entry, input=f"{nonce}\n", capture_output=True, text=True, env=env, cwd=ROOT
    )
    green, output, _ = sealed_gate.parse(out.stdout, nonce)
    assert green is False, out.stdout[-500:]
    assert "PermissionError" in output  # the conftest could not open /proc/<ppid>/...
