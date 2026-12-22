"""Review R16 — the Codex engine runs sealed by default.

On the rendered compose configuration (`docker compose config`): by default
`codex-engine` joins only networks with no route out — the condition
`make codex-audit` tests; with deploy/compose.codex-egress.yaml it has
`egress`. `make -n codex-engine` resolves to each form.
"""

import json
import logging
import os
import shutil
import subprocess

import pytest
import yaml

from agent import agent_worker

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def rendered(*files):
    docker = shutil.which("docker") or shutil.which("podman")
    if docker is None:
        pytest.skip("no docker/podman CLI to render the compose configuration")
    cmd = [docker, "compose"]
    for f in files:
        cmd += ["-f", os.path.join(ROOT, "deploy", f)]
    out = subprocess.run(
        cmd + ["--profile", "codex", "config", "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        pytest.skip(f"compose CLI cannot render here: {out.stderr[-300:]}")
    return json.loads(out.stdout)


def test_by_default_codex_engine_has_no_network_with_a_route_out():
    config = rendered("compose.yaml")
    networks = config["services"]["codex-engine"]["networks"]
    assert list(networks) == ["swarm-internal"]
    assert all(config["networks"][n].get("internal") is True for n in networks)
    assert "CODEX_EGRESS" not in config["services"]["codex-engine"]["environment"]


def test_with_the_override_codex_engine_has_egress():
    config = rendered("compose.yaml", "compose.codex-egress.yaml")
    service = config["services"]["codex-engine"]
    assert sorted(service["networks"]) == ["egress", "swarm-internal"]
    assert not config["networks"]["egress"].get("internal")
    assert service["environment"]["CODEX_EGRESS"] == "1"
    # the override changes nothing else about the service's seal
    base = rendered("compose.yaml")["services"]["codex-engine"]
    for key in ("read_only", "cap_drop", "security_opt", "tmpfs", "image", "build"):
        assert service.get(key) == base.get(key), key


def test_the_source_files_say_the_same():
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        assert yaml.safe_load(f)["services"]["codex-engine"]["networks"] == ["swarm-internal"]
    with open(os.path.join(ROOT, "deploy", "compose.codex-egress.yaml")) as f:
        override = yaml.safe_load(f)
    assert list(override["services"]) == ["codex-engine"]


def _dry(*args):
    return subprocess.run(["make", "--no-print-directory", "-n", "codex-engine", *args],
                          cwd=ROOT, capture_output=True, text=True, check=True).stdout  # fmt: skip


def test_make_codex_engine_resolves_to_each_form():
    sealed = _dry()
    assert "-f deploy/compose.yaml" in sealed and "codex-egress" not in sealed
    assert "--profile codex up -d --build" in sealed
    lane = _dry("CODEX_EGRESS=1")
    assert (
        "-f deploy/compose.yaml -f deploy/compose.codex-egress.yaml --profile codex up -d" in lane
    )
    assert "codex-egress" not in _dry("CODEX_EGRESS=0")


def test_the_worker_warns_on_the_egress_lane(monkeypatch, caplog):
    monkeypatch.setattr(agent_worker, "ENGINE", "codex")
    monkeypatch.setenv("CODEX_EGRESS", "1")
    with caplog.at_level(logging.WARNING, logger="agent"):
        assert agent_worker.warn_codex_egress() is True
    assert "commands the model runs can reach the internet" in caplog.text
    monkeypatch.setenv("CODEX_EGRESS", "0")
    assert agent_worker.warn_codex_egress() is False
    monkeypatch.setenv("CODEX_EGRESS", "1")
    monkeypatch.setattr(agent_worker, "ENGINE", "aider")
    assert agent_worker.warn_codex_egress() is False


def test_the_docs_say_which_audit_outcome_leads_to_which_command():
    for parts in (("docs", "RUNBOOK.md"), ("README.md",), ("conventions", "security-scope.md")):
        with open(os.path.join(ROOT, *parts)) as f:
            text = f.read()
        assert "CODEX_EGRESS=1 make codex-engine" in text, parts
        assert "make codex-audit" in text, parts
