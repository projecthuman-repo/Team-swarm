"""Review R19 — the compose agents have no limit unless one is set.

On the rendered compose configuration (`docker compose config`): nothing
set → no memory or pids limit on any agent service; either variable set →
that limit on every agent service, through the override file the Makefile
adds. The sealed gate keeps its own defaults (512 pids, 2g) and follows the
variables when they are set.
"""

import json
import os
import shutil
import subprocess

import pytest

from agent import sealed_gate

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
AGENTS = ("agent-backend", "agent-frontend", "agent-review", "agent-triage")


def rendered(env_extra, *overrides):
    docker = shutil.which("docker") or shutil.which("podman")
    if docker is None:
        pytest.skip("no docker/podman CLI to render the compose configuration")
    cmd = [docker, "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml")]
    for f in overrides:
        cmd += ["-f", os.path.join(ROOT, "deploy", f)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
    env.update(env_extra)
    out = subprocess.run(cmd + ["--profile", "swarm", "config", "--format", "json"],
                         cwd=ROOT, env=env, capture_output=True, text=True)  # fmt: skip
    if out.returncode != 0:
        pytest.skip(f"compose CLI cannot render here: {out.stderr[-300:]}")
    return json.loads(out.stdout)["services"]


def test_nothing_set_no_limit_on_any_agent():
    services = rendered({})
    for name in AGENTS:
        assert "mem_limit" not in services[name] and "pids_limit" not in services[name], name


def test_a_memory_limit_applies_to_every_agent():
    services = rendered({"AGENT_MEM_LIMIT": "6g"}, "compose.agent-mem-limit.yaml")
    for name in AGENTS:
        assert services[name]["mem_limit"] == str(6 * 1024**3), name
        assert "pids_limit" not in services[name]
        assert services[name]["read_only"] is True and list(services[name]["networks"]) == [
            "swarm-internal"
        ]  # the override changes nothing else


def test_a_pids_limit_applies_to_every_agent():
    services = rendered({"AGENT_PIDS_LIMIT": "300"}, "compose.agent-pids-limit.yaml")
    for name in AGENTS:
        assert services[name]["pids_limit"] == 300 and "mem_limit" not in services[name], name


def test_both_set():
    both = {"AGENT_PIDS_LIMIT": "300", "AGENT_MEM_LIMIT": "6g"}
    services = rendered(both, "compose.agent-pids-limit.yaml", "compose.agent-mem-limit.yaml")
    for name in AGENTS:
        assert (services[name]["pids_limit"], services[name]["mem_limit"]) == (
            300,
            str(6 * 1024**3),
        )


def test_the_overrides_do_not_start_agents_outside_their_profile():
    docker = shutil.which("docker") or shutil.which("podman")
    if docker is None:
        pytest.skip("no docker/podman CLI")
    files = ["-f", "deploy/compose.yaml", "-f", "deploy/compose.agent-mem-limit.yaml"]
    cmd = [docker, "compose", *files, "config", "--services"]
    out = subprocess.run(cmd, cwd=ROOT, env={**os.environ, "AGENT_MEM_LIMIT": "6g"},
                         capture_output=True, text=True, check=True).stdout.split()  # fmt: skip
    assert not set(AGENTS) & set(out)  # still only with --profile swarm


def test_the_gate_keeps_its_defaults_and_follows_the_variables(monkeypatch):
    monkeypatch.delenv("AGENT_PIDS_LIMIT", raising=False)
    monkeypatch.delenv("AGENT_MEM_LIMIT", raising=False)
    cmd = sealed_gate.command("/usr/bin/docker", "n", "/w", "b", "", {})
    assert cmd[cmd.index("--pids-limit") + 1] == "512" and cmd[cmd.index("--memory") + 1] == "2g"
    monkeypatch.setenv("AGENT_PIDS_LIMIT", "300")
    monkeypatch.setenv("AGENT_MEM_LIMIT", "6g")
    cmd = sealed_gate.command("/usr/bin/docker", "n", "/w", "b", "", {})
    assert cmd[cmd.index("--pids-limit") + 1] == "300" and cmd[cmd.index("--memory") + 1] == "6g"


def _make_up(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
    return subprocess.run(["make", "--no-print-directory", "-n", "up", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=True).stdout  # fmt: skip


def test_make_up_resolves_to_each_form():
    plain = _make_up()
    assert "compose.agent-" not in plain and "-f deploy/compose.yaml" in plain
    assert "-f deploy/compose.agent-mem-limit.yaml" in _make_up("AGENT_MEM_LIMIT=6g")
    assert "compose.agent-pids" not in _make_up("AGENT_MEM_LIMIT=6g")
    assert "-f deploy/compose.agent-pids-limit.yaml" in _make_up("AGENT_PIDS_LIMIT=300")
    both = _make_up("AGENT_PIDS_LIMIT=300", "AGENT_MEM_LIMIT=6g")
    assert "compose.agent-pids-limit.yaml -f deploy/compose.agent-mem-limit.yaml" in both


def test_the_docs_say_tmpfs_pages_count_against_the_limit():
    for parts in ((".env.example",), ("docs", "RUNBOOK.md")):
        with open(os.path.join(ROOT, *parts)) as f:
            text = f.read()
        assert "tmpfs pages count against" in text and "SANDBOX_TMPFS_SIZE" in text, parts
