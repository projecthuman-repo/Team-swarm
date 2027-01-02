"""Code-quality round Q13 — one command for the baseline, one per comparison.

With the scripted engine (Q0) on Q10's three-task pack: `baseline` and one
`compare` run end to end, each side in its own process, and produce their
files; `compare-all --dry-run` lists the eleven comparisons with their
settings and runs nothing.
"""

import hashlib
import json
import os
import subprocess
import sys

import pytest

from agent import sandbox
from tests.swarm_fixtures import FAKE_ENGINE, GIT_IDENTITY, git
from tests.test_q10_pack_eval import BASE, SCRIPT, TASKS

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import evaluate  # noqa: E402


@pytest.fixture
def pack(tmp_path, monkeypatch):
    repo = tmp_path / "mirror"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for path, content in BASE.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    packs = tmp_path / "packs"
    for size, (tid, (title, test, content)) in enumerate(TASKS.items()):
        inst = packs / "fx" / tid
        (inst / "held_out" / "tests").mkdir(parents=True)
        (inst / "held_out" / test).write_text(content)
        (inst / "task.json").write_text(json.dumps({
            "id": tid, "repository": str(repo), "base": base, "fix": base, "title": title,
            "body": "", "labels": [], "role": "backend", "fail_to_pass": [test],
            "pass_to_pass": [], "tests_run": ["pytest", "-q"],
            "reference": {"files": 1, "hunks": 1, "lines": 2 + size}}))  # fmt: skip
    script = tmp_path / "script.json"
    script.write_text(json.dumps(SCRIPT))
    # every side is its own process: the scripted engine reaches it through the environment
    for key, value in {
        "AGENT_ENGINE_CMD": f"{sys.executable} {FAKE_ENGINE} {{message}}",
        "FAKE_ENGINE_SCRIPT": str(script),
        "SANDBOX_WORKDIR": str(tmp_path / "work"),
        "MAX_REPAIR_CYCLES": "0",
        "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"],
        "OLLAMA_API_BASE": "http://127.0.0.1:9",  # nothing serves: recorded as an error
        "OPENAI_API_BASE": "http://127.0.0.1:9/v1",
        "SWARM_ENGINE_HOME": str(tmp_path / "engines"),
        **GIT_IDENTITY,
    }.items():
        monkeypatch.setenv(key, value)
    for name in ("EVAL_REVIEW_MODEL", "EVAL_MAKER_MODEL", "AIDER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    dirs = ["--packs-dir", str(packs), "--runs-dir", str(tmp_path / "runs"),
            "--reports-dir", str(tmp_path / "reports")]  # fmt: skip
    return dirs, tmp_path, str(script) + ".log"


def runs_logged(log):
    try:
        with open(log) as f:
            return sum(1 for _ in f)
    except FileNotFoundError:
        return 0


def test_baseline_and_one_compare_run_end_to_end_and_produce_the_files(pack, capsys):
    dirs, tmp, log = pack
    assert evaluate.main(["baseline", "--pack", "fx", "--runs", "1", *dirs]) == 0
    reports = tmp / "reports" / "fx"
    env = json.loads((reports / "environment.json").read_text())
    assert {"recorded", "host", "capacity", "models", "vllm", "engines", "settings"} <= set(env)
    assert "can_serve" in env["capacity"]
    assert "error" in env["models"]["ollama/maxwell1500/ornith-9b:Q4_K_M"]  # nothing served here
    assert "--model" in str(env["vllm"]["command"])  # the compose service's own arguments
    assert env["engines"]["aider"]["locked"] == "0.86.2"
    assert env["engines"]["mini-swe-agent"]["locked"] == "2.4.6"
    assert env["engines"]["openhands"]["evaluable"] is False
    assert "resolved rate (deciding)" in (reports / "baseline.md").read_text()
    assert runs_logged(log) == 3  # three tasks, one run each

    args = ["compare", "--pack", "fx", "--runs", "1", "--b", "ALLOW_EMPTY_CHANGE=1",
            "--name", "empty-change", *dirs]  # fmt: skip
    assert evaluate.main(args) == 0
    assert runs_logged(log) == 6  # only side B ran: A is the baseline's run file
    report = (reports / "empty-change.md").read_text()
    assert "A: (defaults)" in report and "B: ALLOW_EMPTY_CHANGE=1" in report
    assert "## Paired comparison" in report
    rows = (tmp / "reports" / "DECISIONS.md").read_text()
    assert rows.startswith("# Evaluation decisions") and "only on ADOPT" in rows
    (row,) = [line for line in rows.splitlines() if "| fx |" in line]
    assert "| - empty-change | (defaults) | ALLOW_EMPTY_CHANGE=1 | 3 |" in row
    # the change-less task is now gated instead of refused: resolved is the same
    assert row.endswith("| NO DIFFERENCE DETECTED |")

    assert evaluate.main(args) == 0  # resumable: both sides are complete, nothing runs
    assert runs_logged(log) == 6


def test_compare_all_dry_run_lists_the_eleven_comparisons(pack, capsys):
    dirs, _, log = pack
    assert evaluate.main(["compare-all", "--pack", "fx", "--dry-run", *dirs]) == 0
    out = capsys.readouterr().out
    numbers = [line.split()[0] for line in out.splitlines() if line[:4].strip()
               and line[:4].strip()[0].isdigit()]  # fmt: skip
    assert {n.rstrip("abcdm") for n in numbers} == {str(i) for i in range(1, 12)}
    for expected in ("SWARM_MODEL_SETTINGS=0", "SWARM_GUIDANCE_FILES=", "PROTECT_TESTS=0",
                     "AIDER_EDITOR_EDIT_FORMAT=editor-diff", "SWARM_ARCHITECT=0",
                     "CONTEXT_PACK=1", "AGENT_ENGINE=codex", "AGENT_ENGINE=mini-swe-agent",
                     "SPECULATIVE_CANDIDATES=3  (swarm-hard tasks only)",
                     "LESSONS_FROM_OUTCOMES=1", "RUBRIC_ENABLED=1"):  # fmt: skip
        assert expected in out, expected
    assert "engine-openhands" in out and "not evaluable" in out
    assert "estimate unknown" in out  # no baseline yet
    assert runs_logged(log) == 0  # nothing ran


def test_compare_all_estimates_from_the_baseline_and_needs_one(pack, capsys):
    dirs, _, _ = pack
    assert evaluate.main(["compare-all", "--pack", "fx", *dirs]) == 2  # no baseline yet
    assert evaluate.main(["baseline", "--pack", "fx", "--runs", "1", *dirs]) == 0
    capsys.readouterr()
    assert evaluate.main(["compare-all", "--pack", "fx", "--runs", "1", "--dry-run", *dirs]) == 0
    assert "estimate ~" in capsys.readouterr().out.splitlines()[0]


def test_the_rows_follow_the_host_and_the_owners_models():
    caps = {"can_serve": ["9b-q4", "35b-q4", "api"]}
    env = {"EVAL_REVIEW_MODEL": "ollama/qwen3:8b", "EVAL_MAKER_MODEL": "ollama/maker:Q4"}
    rows = {r["name"]: r for r in evaluate.comparisons(env, caps)}
    assert rows["model-35b-q4"]["b"] == {"AIDER_MODEL": "ollama/maxwell1500/ornith-35b:Q4_K_M"}
    assert rows["model-maker-gguf"]["b"] == {"AIDER_MODEL": "ollama/maker:Q4"}
    assert rows["reviewer-catch"]["b"] == {"VERIFIER_MODEL": "ollama/qwen3:8b"}
    assert rows["review-other"]["a"] == {"RUBRIC_ENABLED": "1"}
    assert not any(r.get("skip") for n, r in rows.items() if n != "engine-openhands")
    bare = {r["name"]: r for r in evaluate.comparisons({}, {"can_serve": ["cpu-only", "api"]})}
    assert bare["model-tiers"]["skip"] and bare["reviewer-catch"]["skip"]


def test_settings_labels_and_the_sealed_side():
    assert evaluate.parse_settings("A_B=1, C=") == {"A_B": "1", "C": ""}
    with pytest.raises(ValueError):
        evaluate.parse_settings("lower=1")
    assert evaluate.label_for({}) == "default"
    assert evaluate.label_for({"SWARM_GUIDANCE_FILES": ""}) == "SWARM_GUIDANCE_FILES=empty"
    assert evaluate.label_for({"X": "1"}, hard_only=True) == "X=1@swarm-hard"
    args = type("A", (), {"mirror": "/src/repo", "packs_dir": "p", "runs_dir": "r"})()
    cmd, _ = evaluate.side_command("fx", {"AGENT_ENGINE": "mini-swe-agent"}, 3, args)
    assert cmd[1:5] == ["run", "--rm", "--network", "deploy_swarm-internal"]
    assert "swarm-engine-mini:dev" in cmd and "AGENT_ENGINE=mini-swe-agent" in cmd
    assert "CODEX_OSS_BASE_URL=http://ollama:11434/v1" in cmd  # Codex reads no other
    assert cmd[-6:] == ["--label", "AGENT_ENGINE=mini-swe-agent", "--runs", "3",
                        "--bases", "/bases"]  # fmt: skip
    host, env = evaluate.side_command("fx", {"CONTEXT_PACK": "1"}, 3, args)
    assert host[0] == sys.executable and env["CONTEXT_PACK"] == "1"


def test_architect_mode_has_a_switch(monkeypatch):
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    monkeypatch.delenv("SWARM_ARCHITECT", raising=False)
    assert "--architect" in sandbox.engine_cmd("x", [])  # today's default
    monkeypatch.setenv("SWARM_ARCHITECT", "0")
    assert "--architect" not in sandbox.engine_cmd("x", [])


def test_the_make_targets_and_the_verify_step():
    def make(*args):
        return subprocess.run(["make", "-n", *args], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout  # fmt: skip

    assert "evaluate.py baseline --pack fx --runs 3" in make("baseline", "PACK=fx")
    assert '--a "" --b "X=1" --runs 3' in make("compare", "PACK=fx", "B=X=1")
    assert "compare-all --pack fx --runs 3 --dry-run" in make("compare-all", "PACK=fx", "DRY_RUN=1")
    with open(os.path.join(ROOT, "Makefile")) as f:
        assert "baseline PACK=smoke RUNS=1" in f.read()
    with open(os.path.join(ROOT, "conventions", "evaluation.md")) as f:
        assert "only on `ADOPT`" in f.read()


def test_the_smoke_pack_baseline_is_the_smoke_runner(pack, monkeypatch):
    dirs, tmp, _ = pack
    seen = []

    def fake_run(cmd, **kwargs):  # the smoke runner is recorded; every probe finds nothing
        if "shadow_eval.py" in " ".join(cmd):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(evaluate.subprocess, "run", fake_run)
    assert evaluate.main(["baseline", "--pack", "smoke", "--runs", "1", *dirs]) == 0
    assert seen == [[sys.executable, os.path.join(ROOT, "scripts", "shadow_eval.py"),
                     "--single", "baseline"]]  # fmt: skip
    assert (tmp / "reports" / "smoke" / "environment.json").exists()


def test_a_reviewer_comparison_is_by_catch_rate(pack, monkeypatch):
    dirs, tmp, _ = pack

    def records(caught):
        return [{"case": f"c{i}", "run": 0, "language": "python", "class": "off-by-one",
                 "expected": "BLOCK", "blocked": i < caught, "correct": i < caught, "errors": 0}
                for i in range(4)]  # fmt: skip

    sides = {(): records(1), (("VERIFIER_MODEL", "other"),): records(4)}
    monkeypatch.setattr(evaluate, "run_side", lambda pack, settings, *a: sides[
        tuple(sorted(settings.items()))])  # fmt: skip
    row = {"n": "11a", "name": "reviewer-catch", "title": "t", "kind": "review", "a": {},
           "b": {"VERIFIER_MODEL": "other"}}  # fmt: skip
    args = evaluate.main.__globals__["argparse"].Namespace(
        pack="fx", runs=1, reports_dir=dirs[5], runs_dir=dirs[3], packs_dir=dirs[1], mirror=None
    )
    assert evaluate.compare(args, row) == 0
    report = (tmp / "reports" / "fx" / "reviewer-catch.md").read_text()
    assert "# Reviewer catch rate" in report and "| catch rate (seeded) | 25% | 100% |" in report
    rows = (tmp / "reports" / "DECISIONS.md").read_text()
    assert "| 11a reviewer-catch | (defaults) | VERIFIER_MODEL=other | 4 | +0.750 |" in rows


@pytest.mark.parametrize("have, wanted", [(["docker"], "docker"), (["podman", "docker"], "podman")])
def test_a_side_in_an_image_uses_the_runtime_this_machine_has(monkeypatch, tmp_path, have, wanted):
    for name in have:
        (tmp_path / name).write_text("#!/bin/sh\n")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("RUNTIME", raising=False)
    monkeypatch.setenv("EVAL_Q16", "0")  # the command alone: no pack, no database
    args = type("A", (), {"mirror": None, "packs_dir": "p", "runs_dir": "r"})()
    cmd, _ = evaluate.side_command("fx", {"AGENT_ENGINE": "mini-swe-agent"}, 3, args)
    assert os.path.basename(cmd[0]) == wanted


def test_compare_all_goes_on_past_a_side_that_fails(pack, monkeypatch, capsys):
    """D-102; a missing image or model must not cost the comparisons behind it."""
    dirs, tmp, _ = pack
    asked = []

    def compare(args, row):
        asked.append(row["name"])
        if row["name"] == "guidance":
            raise SystemExit("the side failed (exit 1)")

    monkeypatch.setattr(evaluate, "compare", compare)
    monkeypatch.setattr(evaluate, "check_named_models", lambda: None)
    monkeypatch.setattr(evaluate.pack_eval, "load_results", lambda path: [{"task": "t"}])
    monkeypatch.setattr(evaluate, "estimate_s", lambda *a: None)
    monkeypatch.setattr(evaluate, "pack_instances", lambda args: [{"labels": []}])
    assert evaluate.main(["compare-all", "--pack", "fx", *dirs]) == 1
    assert asked[:3] == ["sampling", "guidance", "protection"]
    err = capsys.readouterr().err
    assert "NO RESULT: the side failed" in err and "no result for 2" in err
    assert "candidates" not in asked  # for swarm-hard tasks only: this pack has none


def test_a_side_without_a_run_is_no_result(monkeypatch):
    monkeypatch.setattr(evaluate, "run_side", lambda *a: [])
    args = type("A", (), {"pack": "fx", "runs": 1, "name": "n", "a": "", "b": "X=1"})()
    with pytest.raises(evaluate.NoResult, match="nothing was compared"):
        evaluate.compare(args)


def test_a_comparison_that_would_measure_nothing_is_skipped():
    caps = {"can_serve": ["9b-q4"], "signatures": 0, "target_images": ["codex"]}
    rows = {r["name"]: r for r in evaluate.comparisons({}, caps)}
    assert "make index-repo" in rows["context-pack"]["skip"]
    assert "make eval-images" in rows["engine-mini-swe-agent"]["skip"]
    assert "skip" not in rows["engine-codex"] and "skip" not in rows["lessons"]
    caps |= {"signatures": 5, "target_images": ["codex", "mini-swe-agent"]}
    rows = {r["name"]: r for r in evaluate.comparisons({}, caps)}
    assert not any("skip" in rows[n] for n in ("context-pack", "engine-mini-swe-agent"))


def test_the_plan_leaves_out_what_this_machine_is_not_ready_for(pack, monkeypatch, capsys):
    """A tier nobody pulled, an engine's image on another repository's target image."""
    dirs, *_ = pack
    caps = {"can_serve": ["9b-q4", "9b-bf16", "35b-q4"]}
    monkeypatch.setattr(evaluate, "capacity", lambda: caps)
    monkeypatch.setattr(evaluate, "ollama_show",
                        lambda m: {"error": "HTTP 404"} if "35b" in m else {})  # fmt: skip
    monkeypatch.setattr(evaluate, "lacks_the_environment", lambda engine, *a: engine == "codex")
    assert evaluate.main(["compare-all", "--pack", "fx", "--dry-run", *dirs]) == 0
    out = capsys.readouterr().out
    assert "ornith-35b:Q4_K_M is not pulled" in out and "bf16 is not pulled" not in out
    assert "swarm-codex:dev stands on another repository's" in out
    assert "swarm-engine-mini:dev stands" not in out
    assert evaluate.main(["compare-all", "--pack", "no-such", "--dry-run", *dirs]) == 0


@pytest.mark.parametrize("layers,said", [
    ({"t:dev": ["a", "b"], "e:dev": ["a", "b", "c"]}, True),
    ({"t:dev": ["a", "b"], "e:dev": ["a", "x", "c"]}, False),
    ({"t:dev": ["a", "b"]}, False),
])  # fmt: skip
def test_an_image_on_the_target_image(monkeypatch, layers, said):
    def run(cmd, **kw):
        have = layers.get(cmd[-1])
        return subprocess.CompletedProcess(cmd, have is None, json.dumps(have))

    monkeypatch.setattr(evaluate.subprocess, "run", run)
    monkeypatch.setenv("AGENT_IMAGE", "t:dev")
    assert evaluate.on_the_target_image("e:dev") is said
    monkeypatch.setenv("AGENT_IMAGE", "swarm-agent:dev")
    assert evaluate.on_the_target_image("e:dev") is False


@pytest.mark.parametrize("runtime,uid,flags", [
    ("docker", 1000, ["--user", "1000:1000"]), ("docker", 0, ["--user", "0:0"]),
    ("/usr/bin/podman", 1000, ["--userns=keep-id", "--user", "1000:1000"]),
])  # fmt: skip
def test_a_side_in_an_image_writes_as_its_caller(monkeypatch, runtime, uid, flags):
    monkeypatch.setenv("RUNTIME", runtime)
    monkeypatch.setattr(evaluate.os, "getuid", lambda: uid)
    monkeypatch.setattr(evaluate.os, "getgid", lambda: uid)
    assert evaluate.as_the_caller() == [*flags, "-e", "HOME=/home/swarm"]


def test_a_side_in_an_image_has_this_hosts_environment_for_every_task(monkeypatch, tmp_path):
    """A target image picks the environment of a task's own lockfile, and holds only today's."""
    monkeypatch.setattr(evaluate, "pack_repository", lambda pack, args: str(tmp_path / "here"))
    args = type("A", (), {"mirror": None})()
    assert evaluate.as_this_host("fx", args) == []  # no uv.lock: the image finds its own way
    (tmp_path / "uv.lock").write_bytes(b"today")
    args.mirror = str(tmp_path)  # MIRROR=: the pack's repository is not here
    venv = f"/opt/swarm-deps/{hashlib.sha256(b'today').hexdigest()}/venv"
    flags = evaluate.as_this_host("fx", args)
    assert flags[:2] == ["-e", "SWARM_DEPS_ROOT="]
    assert flags[3].startswith(f"PATH={venv}/bin:/opt/venv/bin:")
    asked = []

    def run(cmd, **kw):
        asked.append(cmd[-3:])
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(evaluate.subprocess, "run", run)
    assert evaluate.lacks_the_environment("codex", "fx", args) is True
    assert asked == [["test", "-d", venv]]
