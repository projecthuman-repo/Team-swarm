"""Code-quality round Q1 — every documented agent setting reaches the
containerised agents, from one list (deploy/agent-settings.toml)."""

import json
import os
import re
import subprocess
import sys
import tomllib

import pytest
import yaml

from tests.test_r19_agent_limits import compose_cli

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
AGENTS = ("agent-backend", "agent-frontend", "agent-review", "agent-triage")

with open(os.path.join(ROOT, "deploy", "agent-settings.toml"), "rb") as _f:
    LIST = tomllib.load(_f)
SETTINGS = {s["name"]: s for s in LIST["setting"]}


def render(env_extra):
    docker = compose_cli()
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    env.update(env_extra)
    cmd = [docker, "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml"),
           "--profile", "swarm", "--profile", "codex", "config", "--format", "json"]  # fmt: skip
    out = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-500:]
    return json.loads(out.stdout)["services"]


def test_the_generated_files_match_the_list():
    out = subprocess.run([sys.executable, "scripts/agent_settings.py", "--check"], cwd=ROOT,
                         capture_output=True, text=True)  # fmt: skip
    assert out.returncode == 0, out.stderr


def test_the_list_has_no_name_twice_and_no_overlap():
    fixed, host = set(LIST["fixed"]["names"]), set(LIST["host_only"]["names"])
    assert not (set(SETTINGS) & fixed) and not (set(SETTINGS) & host) and not (fixed & host)


_READ = re.compile(
    r"(?:os\.environ\.get|os\.getenv|os\.environ\.setdefault)\(\s*[\"']([A-Z][A-Z0-9_]+)[\"']"
    r"|os\.environ\[\s*[\"']([A-Z][A-Z0-9_]+)[\"']\s*\]"
    r"|_seconds\(\s*[\"']([A-Z][A-Z0-9_]+)[\"']"
)


def agent_reads() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for name in sorted(os.listdir(os.path.join(ROOT, "agent"))):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(ROOT, "agent", name)) as f:
            for match in _READ.finditer(f.read()):
                var = next(g for g in match.groups() if g)
                found.setdefault(var, set()).add(name)
    return found


def test_every_variable_the_agent_reads_is_listed():
    known = set(SETTINGS) | set(LIST["fixed"]["names"]) | set(LIST["host_only"]["names"])
    reads = agent_reads()
    assert len(reads) > 60  # the scan sees the code
    missing = {v: sorted(files) for v, files in reads.items() if v not in known}
    assert missing == {}, f"add these to deploy/agent-settings.toml: {missing}"


def test_the_scan_sees_a_new_read(tmp_path):
    found = _READ.search('x = os.environ.get(\n    "SOMETHING_NEW", "1")')
    assert found.group(1) == "SOMETHING_NEW"
    assert _READ.search('os.environ["OTHER"]').group(2) == "OTHER"


def test_nothing_set_every_agent_has_todays_values():
    services = render({})
    for name in (*AGENTS, "codex-engine"):
        env = services[name]["environment"]
        for setting, spec in SETTINGS.items():
            if name == "codex-engine" and setting == "AGENT_ENGINE":
                assert env[setting] == "codex"  # the lane's own, as before
                continue
            assert env[setting] == spec["default"], (name, setting)
        # the addresses stay fixed, as today
        assert env["OLLAMA_API_BASE"] == "http://ollama:11434"
        assert env["AIDER_MODEL"] == "ollama/maxwell1500/ornith-9b:Q4_K_M"


def test_each_setting_set_reaches_every_agent():
    values = {name: f"set-{i}" for i, name in enumerate(SETTINGS)}
    services = render(values)
    for name in AGENTS:
        env = services[name]["environment"]
        for setting, value in values.items():
            assert env[setting] == value, (name, setting)
    assert services["codex-engine"]["environment"]["FORGEJO_REPO"] == values["FORGEJO_REPO"]


def _constants(env: dict) -> dict:
    code = (
        "import json\n"
        "from agent import sandbox, verifier, delivery, review_gate, context_pack, budget\n"
        "print(json.dumps({'model': sandbox.MODEL, 'editor': sandbox.EDITOR_MODEL,\n"
        " 'codex_model': sandbox.codex_model(), 'codex_flags': sandbox.CODEX_EXEC_FLAGS,\n"
        " 'engine': sandbox.ENGINE, 'engine_cmd': sandbox.ENGINE_CMD,\n"
        " 'owner': sandbox.FORGEJO_OWNER, 'repo': sandbox.FORGEJO_REPO,\n"
        " 'checks': sandbox.QUALITY_CHECKS, 'fast': sandbox.QUALITY_FAST_CHECK,\n"
        " 'repairs': sandbox.MAX_REPAIR_CYCLES, 'timeout': sandbox.TASK_TIMEOUT_S,\n"
        " 'repro': sandbox.REPRO_TEST_POLICY, 'headroom': sandbox.HEADROOM_ENABLED,\n"
        " 'v_base': verifier.OPENAI_BASE, 'v_model': verifier.MODEL, 'rubric': verifier.RUBRIC,\n"
        " 'stale': delivery.TASK_CLAIM_STALE_S, 'beat': delivery.TASK_HEARTBEAT_S,\n"
        " 'ladder': delivery.TASK_RETRY_LADDER_S, 'rubric_on': review_gate.RUBRIC_ENABLED,\n"
        " 'codex_review': review_gate.CODEX_REVIEW, 'pack': context_pack.CONTEXT_PACK_TOKENS,\n"
        " 'wall': budget.MAX_TASK_WALL_S}))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True,
                         text=True, check=True)  # fmt: skip
    return json.loads(out.stdout)


def test_the_rendered_defaults_behave_as_unset():
    """The values compose passes when nothing is set give the agent exactly
    the constants it had with none of them in its environment."""
    rendered = render({})["agent-backend"]["environment"]
    base = {k: v for k, v in os.environ.items() if k not in SETTINGS and k not in rendered}
    fixed = {k: v for k, v in rendered.items() if k not in SETTINGS}
    with_list = _constants({**base, **rendered})
    without = _constants({**base, **fixed, "AIDER_MODEL": rendered["AIDER_MODEL"]})
    unset = _constants({**base, **fixed})
    assert with_list == without == unset


def test_kubernetes_agents_read_the_configmap():
    with open(os.path.join(ROOT, "deploy", "k8s", "agent-settings.yaml")) as f:
        cm = yaml.safe_load(f)
    assert cm["kind"] == "ConfigMap" and set(cm["data"]) == set(SETTINGS)
    assert cm["data"]["AIDER_MODEL"] == "openai/Ornith-1.0-35B"  # what the manifests set before
    for spec in SETTINGS.values():
        assert cm["data"][spec["name"]] == spec.get("k8s", spec["default"])
    deployments = []
    for name in ("agent-backend.yaml", "agent-roles.yaml"):
        with open(os.path.join(ROOT, "deploy", "k8s", name)) as f:
            deployments += [d for d in yaml.safe_load_all(f) if d and d["kind"] == "Deployment"]
    assert len(deployments) == 4
    for d in deployments:
        (container,) = d["spec"]["template"]["spec"]["containers"]
        refs = [e["configMapRef"]["name"] for e in container["envFrom"]]
        assert refs == ["swarm-agent-settings"]
        env = {e["name"]: e.get("value") for e in container["env"]}
        assert not set(env) & set(SETTINGS), "a fixed env entry would override the ConfigMap"
        # an openai/ model needs vLLM's OpenAI API base (aider and the verifier)
        assert env["OPENAI_API_BASE"] == "http://vllm:8000/v1"
    with open(os.path.join(ROOT, "deploy", "k8s", "install.sh")) as f:
        install = f.read()
    assert install.index("agent-settings.yaml") < install.index("agent-backend.yaml")


def test_env_example_lists_every_setting():
    with open(os.path.join(ROOT, ".env.example")) as f:
        text = f.read()
    for name, spec in SETTINGS.items():
        assert f"#{name}={spec['default']}    # " in text, name


def _verifier_call(env: dict) -> dict:
    code = (
        "import json, requests\n"
        "from agent import verifier\n"
        "seen = {}\n"
        "class R:\n"
        "    def raise_for_status(self): pass\n"
        "    def json(self): return {'choices': [{'message': {'content': 'VERDICT: PASS'}}]}\n"
        "def post(url, json=None, timeout=None):\n"
        "    seen.update(url=url, model=json['model'])\n"
        "    return R()\n"
        "requests.post = post\n"
        "verifier.review_with_lens('qa', 'bundle')\n"
        "import json as j; print(j.dumps(seen))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True,
                         text=True, check=True)  # fmt: skip
    return json.loads(out.stdout)


def test_a_verifier_call_from_the_compose_agent_goes_to_a_model_the_server_lists():
    rendered = render({})["agent-backend"]["environment"]
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS and k not in rendered}
    seen = _verifier_call({**env, **rendered})
    assert seen["url"] == "http://ollama:11434/v1/chat/completions"
    # the tag `make models` pulls into that Ollama, which is what it lists
    with open(os.path.join(ROOT, "Makefile")) as f:
        pulled = re.search(r"ollama pull (maxwell1500/ornith-9b:Q4_K_M)", f.read()).group(1)
    assert seen["model"] == pulled


@pytest.mark.parametrize(
    "extra, url, model",
    [
        ({"AIDER_MODEL": "openai/Ornith-1.0-9B", "OPENAI_API_BASE": "http://vllm:8000/v1"},
         "http://vllm:8000/v1/chat/completions", "Ornith-1.0-9B"),
        ({"HEADROOM_ENABLED": "1"}, "http://headroom:8787/v1/chat/completions",
         "maxwell1500/ornith-9b:Q4_K_M"),
        ({"VERIFIER_API_BASE": "http://other:1/v1", "VERIFIER_MODEL": "gpt-oss:20b"},
         "http://other:1/v1/chat/completions", "gpt-oss:20b"),
    ],
)  # fmt: skip
def test_the_verifier_follows_the_agents_endpoint_or_its_own_setting(extra, url, model):
    rendered = render({})["agent-backend"]["environment"]
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS and k not in rendered}
    seen = _verifier_call({**env, **rendered, **extra})
    assert (seen["url"], seen["model"]) == (url, model)
