"""Lane G: what the first real run of the escalation lane needed (G2)."""

import asyncio
import logging
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from agent import escalation_claude as esc

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def sdk(monkeypatch):
    """The SDK's messages as 0.2.180 gives them: the init, the answer with its cost."""
    seen = {}

    async def query(prompt, options):
        seen["options"] = options
        yield SimpleNamespace(
            subtype="init", data={"model": "m-1", "apiKeySource": "ANTHROPIC_API_KEY"}
        )
        yield SimpleNamespace(is_error=False, result="diff --git a/x b/x", total_cost_usd=0.0125)

    fake = SimpleNamespace(ClaudeAgentOptions=lambda **kw: SimpleNamespace(**kw), query=query)
    monkeypatch.setattr(esc, "ROUTE_API_FALLBACK", True)
    monkeypatch.setattr(esc, "_load_sdk", lambda: fake)
    return seen


def lease(monkeypatch, key):
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name, field="token": key)


def test_the_log_says_what_the_run_cost_and_which_key_paid(sdk, monkeypatch, caplog):
    lease(monkeypatch, "sk-leased\n")
    with caplog.at_level(logging.INFO, logger="escalation-claude"):
        assert asyncio.run(esc.escalate("spec", "diff", "checks")) == "diff --git a/x b/x"
    assert "claude: model m-1, key from ANTHROPIC_API_KEY" in caplog.text
    assert "claude: cost 0.0125 USD" in caplog.text and "sk-leased" not in caplog.text
    assert sdk["options"].env == {"ANTHROPIC_API_KEY": "sk-leased"}
    assert sdk["options"].setting_sources == []  # not this user's settings, not AGENTS.md


@pytest.mark.parametrize("key", ["", "\n", "  "])
def test_a_blank_key_never_falls_back_to_the_machines_login(sdk, monkeypatch, key):
    lease(monkeypatch, key)
    with pytest.raises(esc.EscalationUnavailable, match="blank"):
        asyncio.run(esc.escalate("spec", "diff", "checks"))
    assert not sdk  # nobody was asked


@pytest.mark.parametrize("shell,args,repo", [
    ({}, [], "numbers"), ({"FORGEJO_REPO": "other"}, [], "other"),
    # its made-up task is for the sample repository, which is the default
    ({"ROUTE_API_FALLBACK": "1"}, ["--smoke"], "unset"),
])  # fmt: skip
def test_the_lane_works_on_the_active_repository(tmp_path, shell, args, repo):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "deploy").mkdir()
    for name in ("escalation_lane", "dotenv_value"):
        shutil.copy2(f"{ROOT}/scripts/{name}.sh", tmp_path / "scripts")
    (tmp_path / "deploy/.env").write_text("FORGEJO_REPO=numbers # make start\nFORGEJO_OWNER=\n")
    python = tmp_path / "env/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(
        '#!/bin/sh\n[ "$1" = -c ] || echo "${FORGEJO_REPO-unset} ${FORGEJO_OWNER-unset}"\n'
    )
    python.chmod(0o755)
    uv = tmp_path / "bin/uv"
    uv.parent.mkdir()
    uv.write_text("#!/bin/sh\n")
    uv.chmod(0o755)
    env = {"PATH": f"{uv.parent}:/usr/bin:/bin", "HOME": str(tmp_path),
           "ESCALATION_ENV": str(tmp_path / "env"), "ESCALATION_GATE": "host"} | shell  # fmt: skip
    r = subprocess.run(["scripts/escalation_lane.sh", *args], cwd=tmp_path, env=env, text=True,
                       capture_output=True)  # fmt: skip
    assert r.stdout == f"{repo} unset\n", r.stderr


@pytest.mark.parametrize("name", ["agent", "codex", "ingest"])
def test_an_images_user_can_read_what_a_private_checkout_gave_it(name):
    text = open(f"{ROOT}/deploy/Containerfile.{name}").read()
    assert text.rindex("COPY ") < text.index("RUN chmod -R a+rX /app") < text.rindex("USER swarm")


def test_the_sample_is_committed_without_the_users_signature_or_hooks(tmp_path):
    text = open(f"{ROOT}/scripts/forgejo_provision.sh").read()
    part = text[text.index('  git -C "$work" init') : text.index("  GIT_CONFIG_COUNT=1")]
    (tmp_path / "work").mkdir()
    (tmp_path / "work/a").write_text("a\n")
    (tmp_path / "hooks").mkdir()
    hook = tmp_path / "hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    config = tmp_path / "gitconfig"
    config.write_text(f"[commit]\ngpgsign = true\n[core]\nhooksPath = {tmp_path}/hooks\n")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": str(config)}  # fmt: skip
    code = f'set -e; work="{tmp_path}/work" ADMIN=swarm-admin\n{part}'
    r = subprocess.run(["bash", "-c", code], env=env, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
