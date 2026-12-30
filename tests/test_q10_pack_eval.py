"""Code-quality round Q10 — the runner measures resolution, repeats, and
reports uncertainty (Miller, arXiv 2411.00640)."""

import asyncio
import json
import os
import subprocess
import sys

import pytest

from agent import eval_stats, sandbox
from tests.swarm_fixtures import FAKE_ENGINE, GIT_IDENTITY, git

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import pack_eval  # noqa: E402

# --- the statistics, against hand-computed values ----------------------------------


def test_adopt_when_the_interval_is_above_zero():
    a = {"t1": 0.0, "t2": 0.0, "t3": 0.0, "t4": 0.0}
    b = {"t1": 1.0, "t2": 1.0, "t3": 1.0, "t4": 0.5}
    c = eval_stats.paired(a, b)
    # d = [1, 1, 1, .5]: mean .875; sd = sqrt(.1875 / 3) = .25; se = .25 / 2 = .125
    assert (c.tasks, c.mean, c.se) == (4, 0.875, 0.125)
    assert c.low == pytest.approx(0.875 - 1.959964 * 0.125, abs=1e-6)  # 0.630005
    assert c.high == pytest.approx(0.875 + 1.959964 * 0.125, abs=1e-6)  # 1.119996
    assert c.verdict == "ADOPT" and c.tasks_needed is None


def test_reject_when_the_interval_is_below_zero():
    a = {"t1": 1.0, "t2": 1.0, "t3": 1.0, "t4": 0.5}
    b = {"t1": 0.0, "t2": 0.0, "t3": 0.0, "t4": 0.0}
    c = eval_stats.paired(a, b)
    assert (c.mean, c.se) == (-0.875, 0.125) and c.high == pytest.approx(-0.630005, abs=1e-5)
    assert c.verdict == "REJECT"


def test_no_difference_detected_with_the_tasks_needed():
    a = {"t1": 0.5, "t2": 0.5, "t3": 0.5, "t4": 0.5}
    b = {"t1": 0.7, "t2": 0.4, "t3": 0.8, "t4": 0.5}
    c = eval_stats.paired(a, b)
    # d = [.2, -.1, .3, 0]: mean .1; sd = sqrt(.1 / 3) = .182574; se = .091287
    assert c.mean == pytest.approx(0.1) and c.se == pytest.approx(0.0912871, abs=1e-6)
    assert c.low == pytest.approx(-0.078918, abs=1e-5)
    assert c.high == pytest.approx(0.278918, abs=1e-5)
    assert c.verdict == "NO DIFFERENCE DETECTED"
    # n = ceil(((1.959964 + 0.841621) * .182574 / .1)^2) = ceil(26.16...) = 27
    assert c.tasks_needed == 27


def test_a_point_estimate_never_adopts():
    one = eval_stats.paired({"t1": 0.0}, {"t1": 1.0})  # one task: no interval
    assert one.verdict == "NO DIFFERENCE DETECTED"
    same = eval_stats.paired({"t1": 0.5, "t2": 0.5}, {"t1": 0.5, "t2": 0.5})
    assert same.verdict == "NO DIFFERENCE DETECTED" and same.tasks_needed is None


def test_only_the_tasks_both_ran_are_paired():
    c = eval_stats.paired({"t1": 0.0, "t2": 0.0, "t3": 1.0}, {"t1": 1.0, "t2": 1.0})
    assert c.tasks == 2


def test_per_task_means_and_terciles():
    runs = [{"task": "a", "resolved": True}, {"task": "a", "resolved": False},
            {"task": "a", "resolved": True}, {"task": "b", "resolved": False}]  # fmt: skip
    assert eval_stats.per_task(runs) == {"a": pytest.approx(2 / 3), "b": 0.0}
    sizes = {"x": 1, "y": 5, "z": 50, "w": 2, "v": 40, "u": 9}
    assert eval_stats.terciles(sizes) == {"x": "small", "w": "small", "y": "medium",
                                          "u": "medium", "v": "large", "z": "large"}  # fmt: skip


# --- a scripted engine on a three-task pack -------------------------------------------

BASE = {
    "calc.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a + b\n",
    "tests/test_add.py": "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
}
CALC_SUB = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
TASKS = {
    "t-sub": ("fix sub", "tests/test_sub.py",
              "from calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n"),
    "t-mul": ("add mul", "tests/test_mul.py",
              "from calc import mul\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n"),
    "t-div": ("add div", "tests/test_div.py",
              "from calc import div\n\n\ndef test_div():\n    assert div(6, 3) == 2\n"),
}  # fmt: skip
SCRIPT = {
    "fix sub": [{"write": {"calc.py": CALC_SUB}}],  # resolves
    "add mul": [{"append": {"calc.py": "\n\ndef mul(a, b):\n    return a + b\n"}}],  # green, wrong
    "add div": [{"print": "nothing to do"}],  # changes nothing
}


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
    monkeypatch.setenv("FAKE_ENGINE_SCRIPT", str(script))
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"{sys.executable} {FAKE_ENGINE} {{message}}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "work"))
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    for key, value in GIT_IDENTITY.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    return packs, repo, script, tmp_path / "runs" / "A.jsonl"


def run_pack(packs, out, runs=2):
    return asyncio.run(pack_eval.run_pack("fx", "A", runs, packs_dir=str(packs), out=str(out)))


def test_a_scripted_engine_that_resolves_a_known_subset_yields_exactly_those_rates(pack):
    packs, repo, _, out = pack
    results = run_pack(packs, out)
    assert len(results) == 6  # 3 tasks x 2 runs
    rates = pack_eval.summary(results)["all"]
    assert rates["resolved"] == pytest.approx(1 / 3)
    assert rates["green"] == pytest.approx(2 / 3)
    assert rates["green_but_unresolved"] == pytest.approx(1 / 3)  # the wrong mul
    assert rates["no_change"] == pytest.approx(1 / 3)
    assert rates["blocked"] == 0
    by_task = {r["task"]: r for r in results}
    assert (by_task["t-sub"]["resolved"], by_task["t-mul"]["resolved"]) == (True, False)
    assert eval_stats.per_task(results) == {"t-sub": 1.0, "t-mul": 0.0, "t-div": 0.0}
    # never pushed: the mirror has only its own branch
    assert git(repo, "branch", "--list", "--format=%(refname:short)").split() == ["main"]


def test_an_interrupted_run_resumes_from_its_saved_results(pack, monkeypatch):
    packs, _, script, out = pack
    real = pack_eval.one_run
    calls = {"n": 0}

    async def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 4:
            raise KeyboardInterrupt  # the host went down mid-pack
        return await real(*a, **k)

    monkeypatch.setattr(pack_eval, "one_run", flaky)
    with pytest.raises(KeyboardInterrupt):
        run_pack(packs, out)
    assert len(pack_eval.load_results(str(out))) == 3
    monkeypatch.setattr(pack_eval, "one_run", real)
    log = str(script) + ".log"
    before = sum(1 for _ in open(log))
    results = run_pack(packs, out)
    assert len(results) == 6 and len({(r["task"], r["run"]) for r in results}) == 6
    assert sum(1 for _ in open(log)) - before == 3  # only the missing runs ran


def test_the_report_and_a_paired_comparison(pack):
    packs, _, _, out = pack
    a = run_pack(packs, out)
    b = [dict(r, resolved=True) for r in a]  # a configuration that resolves everything
    text, comparison = pack_eval.report("A", a, "B", b)
    assert "| resolved rate (deciding) | 33% | 100% |" in text
    assert "| green but unresolved | 33% | 0% |" in text  # B resolves every green run
    assert comparison.tasks == 3 and comparison.mean == pytest.approx(2 / 3)
    assert "verdict:" in text and "## Paired comparison" in text
    assert "| small |" in text and "| backend |" in text


def test_the_cli_reports_a_saved_run(pack):
    packs, _, _, out = pack
    run_pack(packs, out)
    cli = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "shadow_eval.py"),
                          "--pack-report", str(out)], capture_output=True, text=True,
                         check=True)  # fmt: skip
    assert "resolved rate (deciding)" in cli.stdout


def test_the_smoke_pack_commands_are_unchanged():
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "shadow_eval.py"),
                          "--dry-run"], capture_output=True, text=True, check=True)  # fmt: skip
    assert out.stdout.startswith("golden pack: 10 task(s)")
