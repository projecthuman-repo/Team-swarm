"""Lane G, F-10 (A-18) — one context window for every request of an engine: aider
named another for each, and Ollama loaded the model anew each time."""

import os
import re
import shutil
import subprocess

import pytest

from agent import engines, sandbox
from agent.engines import openhands_run
from tests.swarm_fixtures import FAKE_ENGINE, scripted  # noqa: F401
from tests.test_f3_runtime_inputs import MODES, config, inputs, rendered
from tests.test_p3_engine import RED, SLUG, run

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ORNITH = "ollama/maxwell1500/ornith-9b:Q4_K_M"
AS_BEFORE = {"top_p": 0.95, "top_k": 20}
AGENTS = ("agent-backend", "agent-frontend", "agent-review", "agent-triage", "mini-engine")
SIZE, ONE = {"OLLAMA_CONTEXT_LENGTH": "16384"}, {"MODEL_ONE_WINDOW": "1"}


# --- the switch, and what it gives the agents -----------------------------------------------


@pytest.mark.parametrize("mode", MODES)
def test_the_switch_gives_the_agents_the_window_and_changes_nothing_else(mode):
    before = rendered(MODEL_SERVER=mode, **SIZE)
    after = rendered(MODEL_SERVER=mode, **SIZE, **ONE)
    for name in AGENTS:
        assert after["services"][name]["environment"].pop("OLLAMA_CONTEXT_LENGTH") == "16384"
    assert after == before


@pytest.mark.parametrize("settings", [{}, ONE, SIZE, {**SIZE, "MODEL_ONE_WINDOW": "0"}])
def test_without_both_no_file_is_added(settings):
    code, files = inputs("compose", **settings)
    assert code == 0 and "deploy/compose.one-window.yaml" not in files
    services = config(*files, **settings)["services"]
    assert not any("OLLAMA_CONTEXT_LENGTH" in services[n]["environment"] for n in AGENTS)


@pytest.mark.parametrize("how", ["the command line", "the environment"])
@pytest.mark.parametrize("switch,window", [("1", "16384"), ("0", ""), ("", "")])
def test_make_hears_the_switch_for_containers_and_for_an_agent_on_the_host(how, switch, window):
    words = [f"{k}={v}" for k, v in {**SIZE, "MODEL_ONE_WINDOW": switch}.items()]
    env = {k: v for k, v in os.environ.items() if k not in (*SIZE, *ONE)}
    env.update(w.split("=") for w in words if how == "the environment")
    cmd = ["make", "-n", "swarm", "agent", "graph", *(words if how == "the command line" else [])]
    out = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    assert ("-f deploy/compose.one-window.yaml" in out) is bool(window)
    assert out.count(f"OLLAMA_CONTEXT_LENGTH='{window}' AGENT_ROLE=backend python -m agent.") == 2


def test_a_window_that_is_no_number_is_refused_before_any_task():
    assert inputs("compose", OLLAMA_CONTEXT_LENGTH="16k", **ONE) == (1, [])


# --- what the engines send -------------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "0"])
def test_without_a_window_everything_is_as_before(monkeypatch, value):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", value)
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    [entry] = sandbox.model_settings([ORNITH])
    assert entry["extra_params"] == AS_BEFORE
    env = {"A": "1"}
    assert sandbox.engine_env(env) is env


def test_every_request_to_ollama_names_the_one_window(monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "16384")
    names = [ORNITH, "ollama_chat/ornith-9b", "openai/deepreinforce-ai/Ornith-1.0-9B"]
    chat, other, server = (e["extra_params"] for e in sandbox.model_settings(names))
    assert chat == other == {**AS_BEFORE, "num_ctx": 16384}
    assert "num_ctx" not in str(server)  # vLLM has one window, set where it starts
    mini = engines.mini_config("", 1, 60, ORNITH)
    assert mini["model"]["model_kwargs"]["num_ctx"] == 16384


def test_the_openhands_runner_still_takes_its_arguments(monkeypatch, tmp_path):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "16384")
    args = engines.setup(engines.OPENHANDS, str(tmp_path), "", 9000, 60, ORNITH)
    assert openhands_run.parse([*args, "--task", "do it"]).top_k == 20


def test_aider_sends_it_for_long_and_short_prompts(monkeypatch):
    """aider's own arithmetic runs only where the settings name no window."""
    models = pytest.importorskip("aider.models")
    sent = []
    monkeypatch.setattr(models.litellm, "completion", lambda **kw: sent.append(kw["num_ctx"]))
    model = models.Model.__new__(models.Model)
    model.name, model.use_temperature, model.verbose = ORNITH, 0.6, False
    model.token_count = lambda messages: len(messages[0]["content"])
    for window in ("", "16384"):
        monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", window)
        model.extra_params = sandbox.model_settings([ORNITH])[0]["extra_params"]
        for size in (10, 4000):
            model.send_completion([{"role": "user", "content": "x" * size}], None, False)
    assert len(set(sent[:2])) == 2 and sent[2:] == [16384, 16384]


SEEN = """import os


def test_seed():
    with open({log!r}, "a") as f:
        f.write("gate " + os.environ.get("PYTHONHASHSEED", "-") + "\\n")
"""


@pytest.mark.parametrize("window,seed", [("16384", "0"), ("", "-")])
async def test_only_aider_gets_the_fixed_order_of_its_files(
    scripted, monkeypatch, tmp_path, window, seed  # noqa: F811
):  # fmt: skip
    """Each run and repair of aider has the seed; the checks after it do not."""
    log, aider = tmp_path / "seeds", tmp_path / "bin" / "aider"
    aider.parent.mkdir()
    aider.write_text(f'#!/bin/sh\necho "aider ${{PYTHONHASHSEED:--}}" >> {log}\n'
                     f'exec python {FAKE_ENGINE} "$@"\n')  # fmt: skip
    aider.chmod(0o755)
    monkeypatch.setenv("PATH", f"{aider.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", window)
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    test = {"tests/test_seed.py": SEEN.format(log=str(log))}
    scripted.play([{"write": RED, "commit": "red"}, {"write": {**SLUG, **test}}])
    _, result = await run()
    lines = log.read_text().splitlines()
    assert result.repair_cycles == 1
    assert [x for x in lines if x.startswith("aider")] == [f"aider {seed}"] * 2
    assert {x for x in lines if x.startswith("gate")} == {"gate -"}


# --- make start ---------------------------------------------------------------------------


def start(tmp_path, before: str, **shell) -> str:
    """deploy/.env after the part of scripts/start.sh that writes the settings."""
    with open(os.path.join(ROOT, "scripts", "start.sh")) as f:
        text = f.read()
    [loop] = re.findall(r"^for name in FETCH_PROXY .*?^done$", text, re.M | re.S)
    lines = [x for x in text.splitlines() if "add_setting OLLAMA_CONTEXT" in x
             or "add_setting MODEL_ONE_WINDOW" in x]  # fmt: skip
    assert len(lines) == 2
    shutil.copytree(os.path.join(ROOT, "scripts"), tmp_path / "scripts", dirs_exist_ok=True)
    (tmp_path / "deploy").mkdir(exist_ok=True)
    (tmp_path / "deploy/.env").write_text(before)
    code = "\n".join(["set -uo pipefail; mode=container; ME=test; . scripts/product_lib.sh",
                      loop, *lines])  # fmt: skip
    mine = (*SIZE, *ONE, "SWARM_DOTENV_IGNORE", "MODEL_SERVER", "FETCH_PROXY", "FETCH_CA")
    env = {k: v for k, v in os.environ.items() if k not in mine}
    r = subprocess.run(["bash", "-c", code], env={**env, **shell}, cwd=tmp_path,
                       capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 0, r.stderr
    return (tmp_path / "deploy/.env").read_text()


FIRST = "OLLAMA_CONTEXT_LENGTH=16384 # make start\nMODEL_ONE_WINDOW=1 # make start\n"


def test_start_switches_it_on_once(tmp_path):
    assert start(tmp_path, "") == FIRST == start(tmp_path, FIRST)


@pytest.mark.parametrize("own", [
    FIRST.replace("WINDOW=1", "WINDOW=0"),  # edited in place, start's mark left there
    FIRST.replace("16384", "32768"), "OLLAMA_CONTEXT_LENGTH=8192\nexport MODEL_ONE_WINDOW = 0\n",
])  # fmt: skip
def test_what_the_user_wrote_stays(tmp_path, own):
    assert start(tmp_path, own) == own


def test_what_the_shell_says_is_remembered(tmp_path):
    off = start(tmp_path, FIRST, MODEL_ONE_WINDOW="0")
    assert "MODEL_ONE_WINDOW=0 # make start\n" in off and start(tmp_path, off) == off
