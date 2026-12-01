"""Code-quality round Q2 — aider gets the guidance and the model's documented
settings; Codex gets the same guidance the way it reads instructions."""

import asyncio
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent import sandbox
from tests.swarm_fixtures import GIT_ENV, git

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FIVE = ["AGENTS.md", "identity.md", "user.md", "guardrails.md", "karpathy-guidelines.md"]
NINE_B = "ollama/maxwell1500/ornith-9b:Q4_K_M"
# every Ornith name the repository documents (.aider.conf.yml, .env.example,
# Makefile, the Kubernetes settings)
ORNITH_NAMES = [
    NINE_B,
    "ollama/maxwell1500/ornith-35b:Q4_K_M",
    "ollama/maxwell1500/ornith-9b:bf16",
    "openai/Ornith-1.0-9B",
    "openai/Ornith-1.0-35B",
]


def clone(tmp_path, files=None):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    for path, content in (files or {"app.py": "x = 1\n"}).items():
        (repo / path).write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return repo, git(repo, "rev-parse", "HEAD").strip()


def setup(tmp_path, repo, base, model=NINE_B, editor=None, engine="aider"):
    workdir = tmp_path / "work"
    workdir.mkdir(parents=True, exist_ok=True)
    sandbox_state = (sandbox.MODEL, sandbox.EDITOR_MODEL, sandbox.ENGINE)
    sandbox.MODEL, sandbox.EDITOR_MODEL, sandbox.ENGINE = model, editor or model, engine
    try:
        return asyncio.run(sandbox.engine_setup(str(repo), str(workdir), GIT_ENV, base))
    finally:
        sandbox.MODEL, sandbox.EDITOR_MODEL, sandbox.ENGINE = sandbox_state


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    monkeypatch.delenv("SWARM_GUIDANCE_FILES", raising=False)
    monkeypatch.delenv("SWARM_MODEL_SETTINGS", raising=False)
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")


def reads(args):
    return [args[i + 1] for i, a in enumerate(args) if a == "--read"]


def test_aider_reads_the_five_files_by_absolute_path(tmp_path):
    repo, base = clone(tmp_path)
    args = setup(tmp_path, repo, base)
    assert reads(args) == [os.path.join(ROOT, name) for name in FIVE]
    assert all(os.path.isabs(p) and os.path.exists(p) for p in reads(args))
    cmd = sandbox.engine_cmd("do it", args)
    assert cmd[-2:] == ["--message", "do it"] and cmd[cmd.index("--read") - 1] == NINE_B


def test_the_targets_own_agents_md_is_read_when_the_base_has_one(tmp_path):
    repo, base = clone(tmp_path, {"AGENTS.md": "# target rules\n", "a.py": "x = 1\n"})
    assert reads(setup(tmp_path, repo, base))[-1] == str(repo / "AGENTS.md")
    other, other_base = clone(tmp_path / "o")
    (other / "AGENTS.md").write_text("written in the working tree, not at base\n")
    assert str(other / "AGENTS.md") not in reads(setup(tmp_path / "o", other, other_base))


def test_the_guidance_stays_within_32_kib(tmp_path, monkeypatch):
    big = tmp_path / "big.md"
    big.write_text("x" * (29 * 1024))
    small = tmp_path / "small.md"
    small.write_text("y" * 4096)
    monkeypatch.setenv("SWARM_GUIDANCE_FILES", f"{big},{small},AGENTS.md")
    repo, base = clone(tmp_path)
    got = reads(setup(tmp_path, repo, base))
    assert got == [str(big), os.path.join(ROOT, "AGENTS.md")]  # small would pass the bound
    assert sum(os.path.getsize(p) for p in got) <= 32 * 1024


def test_the_settings_file_carries_the_makers_sampling(tmp_path):
    repo, base = clone(tmp_path)
    args = setup(tmp_path, repo, base, editor="openai/Ornith-1.0-35B")
    path = args[args.index("--model-settings-file") + 1]
    (ollama, vllm) = json.load(open(path))
    assert ollama == {"name": NINE_B, "edit_format": "whole", "editor_edit_format": "editor-whole",
                      "use_temperature": 0.6, "reasoning_tag": "think",
                      "extra_params": {"top_p": 0.95, "top_k": 20}}  # fmt: skip
    assert vllm["name"] == "openai/Ornith-1.0-35B"
    assert vllm["extra_params"] == {"top_p": 0.95, "extra_body": {"top_k": 20}}


def test_other_models_keep_aiders_settings(tmp_path):
    repo, base = clone(tmp_path)
    args = setup(tmp_path, repo, base, model="ollama/gpt-oss:20b")
    assert "--model-settings-file" not in args
    assert not os.path.exists(tmp_path / "work" / "model-settings.yml")


def test_with_both_switches_off_the_argv_is_todays_byte_for_byte(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_GUIDANCE_FILES", "")
    monkeypatch.setenv("SWARM_MODEL_SETTINGS", "0")
    repo, base = clone(tmp_path, {"AGENTS.md": "# target\n"})
    args = setup(tmp_path, repo, base)
    assert args == []
    assert sandbox.engine_cmd("m", args) == [
        "aider", "--yes-always", "--no-analytics", "--architect", "--model", sandbox.MODEL,
        "--editor-model", sandbox.EDITOR_MODEL, "--message", "m",
    ]  # fmt: skip
    assert sandbox.engine_cmd("m", args) == sandbox.engine_cmd("m")


def test_a_custom_engine_command_gets_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "tool {message}")
    repo, base = clone(tmp_path)
    assert setup(tmp_path, repo, base) == []


# --- aider's own account of what it was given ------------------------------------


def aider_verbose(tmp_path, args, model):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    repo, _ = clone(tmp_path / "v")
    cmd = [sys.executable, "-m", "aider", "--yes-always", "--no-analytics", "--architect",
           "--model", model, "--editor-model", model, *args, "--verbose", "--exit",
           "--no-check-update", "--no-show-release-notes"]  # fmt: skip
    env = {**GIT_ENV, "HOME": str(home), "COLUMNS": "400", "OLLAMA_API_BASE": "http://127.0.0.1:9",
           "OPENAI_API_BASE": "http://127.0.0.1:9/v1", "OPENAI_API_KEY": "none"}  # fmt: skip
    out = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=180)
    return out.stdout + out.stderr


@pytest.mark.parametrize("model", ORNITH_NAMES)
def test_aider_verbose_shows_the_files_read_and_the_makers_settings(tmp_path, model):
    repo, base = clone(tmp_path)
    args = setup(tmp_path, repo, base, model=model)
    out = aider_verbose(tmp_path, args, model)
    read_line = next(line for line in out.splitlines() if line.strip().startswith("- read:"))
    for name in FIVE:
        assert os.path.join(ROOT, name) in read_line
    assert "use_temperature: 0.6" in out and 'reasoning_tag: "think"' in out
    assert '"top_p": 0.95' in out
    assert 'edit_format: "whole"' in out and 'editor_edit_format: "editor-whole"' in out


def test_aider_verbose_without_the_settings_shows_aiders_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_MODEL_SETTINGS", "0")
    repo, base = clone(tmp_path)
    out = aider_verbose(tmp_path, setup(tmp_path, repo, base), NINE_B)
    assert "use_temperature: true" in out and "reasoning_tag: null" in out


def test_the_edit_formats_and_other_fields_are_what_aider_chooses_today(tmp_path):
    """With the file, aider's model differs from its no-file model only in the
    three fields the maker documents."""
    repo, base = clone(tmp_path)
    args = setup(tmp_path, repo, base, model=ORNITH_NAMES[0])
    path = args[args.index("--model-settings-file") + 1]
    code = (
        "import json, sys\n"
        "from dataclasses import fields\n"
        "from aider import models\n"
        "def snap(name):\n"
        "    m = models.Model(name, editor_model=name)\n"
        "    return {f.name: getattr(m, f.name) for f in fields(models.ModelSettings)}\n"
        "names = json.loads(sys.argv[2])\n"
        "before = {n: snap(n) for n in names}\n"
        "models.register_models([sys.argv[1]])\n"
        "after = {n: snap(n) for n in names}\n"
        "print(json.dumps({'before': before, 'after': after}, default=str))\n"
    )
    names = ORNITH_NAMES
    settings = sandbox.model_settings(names)
    json.dump(settings, open(path, "w"))
    env = {**os.environ, "OLLAMA_API_BASE": "http://127.0.0.1:9", "OPENAI_API_KEY": "none"}
    out = subprocess.run([sys.executable, "-c", code, path, json.dumps(names)], env=env,
                         capture_output=True, text=True, timeout=180, check=True)  # fmt: skip
    data = json.loads(out.stdout.strip().splitlines()[-1])
    changed = {"use_temperature", "reasoning_tag", "extra_params"}
    for name in names:
        before, after = data["before"][name], data["after"][name]
        assert {k for k in before if before[k] != after[k]} == changed, name
        assert after["use_temperature"] == 0.6 and after["reasoning_tag"] == "think"


# --- at the HTTP boundary -----------------------------------------------------------


class Recorder:
    def __init__(self):
        self.bodies = []
        rec = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                rec.bodies.append((self.path, body))
                if self.path.startswith("/api/show"):
                    out = {"model_info": {}, "template": "", "parameters": ""}
                elif self.path.startswith("/api/"):
                    out = {"model": body.get("model"), "response": "ok", "done": True,
                           "message": {"role": "assistant", "content": "ok"},
                           "prompt_eval_count": 1, "eval_count": 1,
                           "created_at": "2026-01-01T00:00:00Z"}  # fmt: skip
                else:
                    out = {"id": "x", "object": "chat.completion", "created": 1,
                           "model": body.get("model"), "choices": [{"index": 0, "message": {
                               "role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 1, "completion_tokens": 1,
                                     "total_tokens": 2}}  # fmt: skip
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.mark.parametrize(
    "model, path",
    [(NINE_B, "/api/generate"), ("openai/Ornith-1.0-9B", "/v1/chat/completions")],
)
def test_the_request_body_carries_temperature_top_p_and_top_k(tmp_path, model, path):
    rec = Recorder()
    settings = tmp_path / "s.json"
    settings.write_text(json.dumps(sandbox.model_settings([model])))
    code = (
        "import sys\n"
        "from aider import models\n"
        "models.register_models([sys.argv[1]])\n"
        "m = models.Model(sys.argv[2])\n"
        "m.send_completion([{'role': 'user', 'content': 'hi'}], None, False)\n"
    )
    env = {**os.environ, "OLLAMA_API_BASE": rec.url, "OPENAI_API_BASE": rec.url + "/v1",
           "OPENAI_API_KEY": "none"}  # fmt: skip
    subprocess.run([sys.executable, "-c", code, str(settings), model], env=env,
                   capture_output=True, text=True, timeout=180, check=True)  # fmt: skip
    rec.server.shutdown()
    (body,) = [b for p, b in rec.bodies if p == path]
    sampling = body.get("options", body)  # Ollama: options; OpenAI-compatible: top level
    assert (sampling["temperature"], sampling["top_p"], sampling["top_k"]) == (0.6, 0.95, 20)


# --- Codex --------------------------------------------------------------------------


def test_codex_reads_the_same_guidance_from_an_untracked_override(tmp_path):
    repo, base = clone(tmp_path, {"AGENTS.md": "# the target's own rules\n"})
    assert setup(tmp_path, repo, base, engine="codex") == []
    text = (repo / "AGENTS.override.md").read_text()
    with open(os.path.join(ROOT, "guardrails.md")) as f:
        assert f.read().strip() in text
    assert text.rstrip().endswith("# the target's own rules")  # it shadows AGENTS.md
    assert len(text.encode()) <= 32 * 1024
    assert git(repo, "status", "--porcelain") == ""  # excluded: never committed


def test_codex_leaves_a_tracked_override_alone(tmp_path):
    repo, base = clone(tmp_path, {"AGENTS.override.md": "# theirs\n"})
    setup(tmp_path, repo, base, engine="codex")
    assert (repo / "AGENTS.override.md").read_text() == "# theirs\n"


def test_the_switches_are_agent_settings():
    import tomllib

    with open(os.path.join(ROOT, "deploy", "agent-settings.toml"), "rb") as f:
        names = {s["name"]: s for s in tomllib.load(f)["setting"]}
    assert names["SWARM_GUIDANCE_FILES"]["default"] == ",".join(FIVE)
    assert names["SWARM_GUIDANCE_FILES"]["keep_empty"] is True
    assert names["SWARM_MODEL_SETTINGS"]["default"] == "1"
