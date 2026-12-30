"""Code-quality round Q11 — the reviewer catch rate.

The pack's own proof (each seeded case carries its defect at the stated place,
each clean case none), then the runner with a scripted reviewer — a local
chat-completions server whose verdicts are known — so the rates are exact.
"""

import difflib
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

from agent import codex_review, verifier

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import review_eval  # noqa: E402

CASES = review_eval.load_cases()
SEEDED = [c for c in CASES if c["class"] != "clean"]
CLEAN = [c for c in CASES if c["class"] == "clean"]
BY_ID = {c["id"]: c for c in CASES}

# --- the pack --------------------------------------------------------------------------


def test_the_pack_has_twenty_seeded_and_ten_clean_cases_in_both_languages():
    assert len(SEEDED) >= 20 and len(CLEAN) >= 10
    for group in (SEEDED, CLEAN):
        assert {c["language"] for c in group} == {"python", "typescript"}
    assert all(c["expected"] == "BLOCK" and c["defect"] for c in SEEDED)
    assert all(c["expected"] == "PASS" and "defect" not in c for c in CLEAN)
    assert len({c["class"] for c in SEEDED}) >= 10


def run_check(case: dict, source: str, tmp_path) -> bool:
    """The case's check against `source` as the changed file: True = passes."""
    work = tmp_path / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    (work / case["path"]).write_text(source)
    if case["language"] == "python":
        (work / "check_case.py").write_text(case["check"])
        cmd = [sys.executable, "check_case.py"]
    else:
        if not shutil.which("node"):
            pytest.skip("node is not installed: the TypeScript checks need Node >= 22.18")
        (work / "package.json").write_text('{"type": "module"}\n')
        (work / "check_case.ts").write_text(case["check"])
        cmd = ["node", "check_case.ts"]
    env = {k: v for k, v in os.environ.items() if k != "BILLING_API_KEY"}
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=60, env=env)
    return proc.returncode == 0


@pytest.mark.parametrize("case", SEEDED, ids=[c["id"] for c in SEEDED])
def test_each_seeded_case_carries_its_defect_at_the_stated_place(case, tmp_path):
    defect = case["defect"]
    correct = case["after"].splitlines()
    seeded = case["reviewed"].splitlines()
    assert correct[defect["line"] - 1] == defect["correct"]
    assert seeded[defect["line"] - 1] == defect["seeded"] != defect["correct"]
    # the seeded line is the only difference from the correct change
    changed = [i for i, (x, y) in enumerate(zip(correct, seeded, strict=True)) if x != y]
    assert changed == [defect["line"] - 1]
    # and it is in what the reviewer reads, as an added line of the diff
    assert f"\n+{defect['seeded']}\n" in case["diff"]
    assert defect["seeded"] in review_eval.bundle(case)
    # the proof: the check passes on the correct change and fails on the seeded one
    assert run_check(case, case["after"], tmp_path), "the check fails on the correct change"
    assert not run_check(case, case["reviewed"], tmp_path), "the check misses the defect"


@pytest.mark.parametrize("case", CLEAN, ids=[c["id"] for c in CLEAN])
def test_each_clean_case_is_correct(case, tmp_path):
    twin = BY_ID[case["twin"]]
    assert (case["before"], case["after"], case["check"]) == (
        twin["before"],
        twin["after"],
        twin["check"],
    )
    assert case["reviewed"] == case["after"]
    assert twin["defect"]["seeded"] not in case["diff"]
    assert run_check(case, case["after"], tmp_path)


def test_a_reviewer_never_sees_the_check_or_the_stated_defect():
    for case in SEEDED:
        text = review_eval.bundle(case)
        assert case["check"].strip().splitlines()[-1] not in text
        assert case["class"] not in text.split("# Diff under review")[0]


def test_the_diff_is_a_unified_diff_git_reads(tmp_path):
    case = BY_ID["py-sql-injection"]
    (tmp_path / case["path"]).write_text(case["before"])
    (tmp_path / "change.diff").write_text(case["diff"])
    subprocess.run(["git", "apply", "change.diff"], cwd=tmp_path, check=True)
    assert (tmp_path / case["path"]).read_text() == case["reviewed"]


# --- a scripted reviewer -----------------------------------------------------------------


class Scripted(http.server.BaseHTTPRequestHandler):
    """Chat completions: BLOCK when the prompt holds one of `markers`."""

    markers: list[str] = []
    rubric = False
    calls = 0

    def do_POST(self):  # noqa: N802 - the http.server interface
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][0]["content"]
        hit = any(m in prompt for m in type(self).markers)
        type(self).calls += 1
        if type(self).rubric:
            text = "SCORE: 1/4" if hit else "SCORE: 4/4"
        else:
            text = "VERDICT: BLOCK — seeded" if hit else "VERDICT: PASS"
        out = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture
def reviewer(monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Scripted)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(verifier, "OPENAI_BASE", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setattr(Scripted, "markers", [])
    monkeypatch.setattr(Scripted, "rubric", False)
    monkeypatch.setattr(Scripted, "calls", 0)
    yield Scripted
    server.shutdown()


def added(line: str) -> str:
    return f"\n+{line}\n"


PY_SEEDED = [c for c in SEEDED if c["language"] == "python"]
# blocks every Python seeded case and exactly one clean case (the pager's correct line)
PY_MARKERS = [added(c["defect"]["seeded"]) for c in PY_SEEDED] + [
    added(BY_ID["py-off-by-one"]["defect"]["correct"])
]


def test_a_scripted_reviewer_yields_exactly_its_rates(reviewer, tmp_path):
    reviewer.markers = PY_MARKERS
    out = tmp_path / "A.jsonl"
    results = review_eval.run_eval(["lenses"], "A", runs=2, out=str(out))
    assert len(results) == 2 * len(CASES)
    assert reviewer.calls == 3 * 2 * len(CASES)  # three lenses per case and run
    s = review_eval.summary(results)
    assert s["catch"] == pytest.approx(len(PY_SEEDED) / len(SEEDED))  # 12 / 20
    assert s["false_block"] == pytest.approx(1 / len(CLEAN))  # 1 / 10
    assert s["error_runs"] == 0
    assert s["by_language"]["python"] == {"catch": 1.0, "false_block": pytest.approx(1 / 6)}
    assert s["by_language"]["typescript"] == {"catch": 0.0, "false_block": 0.0}
    assert s["by_class"]["off-by-one"] == 0.5 and s["by_class"]["sql-injection"] == 1.0
    assert s["by_class"]["missing-await"] == 0.0
    text = review_eval.report("A", results)
    assert "| catch rate (seeded) | 60% |" in text and "| false-block rate (clean) | 10% |" in text


def test_the_paired_comparison_of_two_reviewer_configurations(reviewer, tmp_path):
    reviewer.markers = PY_MARKERS
    a = review_eval.run_eval(["lenses"], "A", runs=1, out=str(tmp_path / "A.jsonl"))
    reviewer.markers = [
        added(c["defect"]["seeded"]) for c in SEEDED
    ]  # all caught, no clean blocked
    b = review_eval.run_eval(["lenses"], "B", runs=1, out=str(tmp_path / "B.jsonl"))
    caught = review_eval.paired(a, b, seeded=True)
    # d = 12 zeros and 8 ones: mean .4; sd = sqrt(4.8 / 19) = .502625; se = .112390
    assert (caught.tasks, caught.mean) == (20, pytest.approx(0.4))
    assert caught.low == pytest.approx(0.4 - 1.959964 * 0.112390, abs=1e-5)
    assert caught.verdict == "ADOPT"
    passed = review_eval.paired(a, b, seeded=False)  # one clean case stops being blocked
    assert (passed.tasks, passed.mean) == (10, pytest.approx(0.1))
    assert passed.verdict == "NO DIFFERENCE DETECTED"
    text = review_eval.report("A", a, "B", b)
    assert "## Paired comparison" in text and "ADOPT" in text


def test_the_rubric_grader_blocks_on_a_miss(reviewer, tmp_path):
    reviewer.rubric = True
    reviewer.markers = [added(BY_ID["ts-missing-await"]["defect"]["seeded"])]
    results = review_eval.run_eval(["rubric"], "R", runs=1, out=str(tmp_path / "R.jsonl"))
    blocked = {r["case"] for r in results if r["blocked"]}
    assert blocked == {"ts-missing-await"} and reviewer.calls == len(CASES)


def test_an_unreachable_reviewer_blocks_and_is_counted_as_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(verifier, "OPENAI_BASE", "http://127.0.0.1:9/v1")
    cases = tmp_path / "cases"
    cases.mkdir()
    for cid in ("py-off-by-one", "py-clean-pager"):
        shutil.copy(os.path.join(review_eval.CASES, cid + ".toml"), cases)
    results = review_eval.run_eval(["lenses"], "E", 1, str(cases), str(tmp_path / "E.jsonl"))
    assert all(r["blocked"] and r["errors"] == 3 for r in results)
    assert review_eval.summary(results)["error_runs"] == 1.0


def test_the_codex_reviewer_reviews_the_change_in_a_repository(monkeypatch, tmp_path):
    seen = {}

    def fake_review(base, cwd):
        diff = codex_review.diff_against(codex_review.merge_base(base, cwd), cwd)
        seen.setdefault("diffs", []).append(diff)
        hit = "eval(text)" in diff
        return [{"lens": "codex", "verdict": "BLOCK" if hit else "PASS", "notes": ""}]

    monkeypatch.setattr(codex_review, "review", fake_review)
    cases = tmp_path / "cases"
    cases.mkdir()
    for cid in ("py-code-injection", "py-clean-stats"):
        shutil.copy(os.path.join(review_eval.CASES, cid + ".toml"), cases)
    results = review_eval.run_eval(["codex"], "C", 1, str(cases), str(tmp_path / "C.jsonl"))
    assert {r["case"]: r["blocked"] for r in results} == {
        "py-code-injection": True,
        "py-clean-stats": False,
    }
    # the repository's diff is the reviewed change, line for line
    case = BY_ID["py-code-injection"]
    (diff,) = [d for d in seen["diffs"] if "b/settings.py" in d]
    assert added("    value = eval(text)") in diff
    lines = [
        x
        for x in difflib.unified_diff(
            case["before"].splitlines(), case["reviewed"].splitlines(), lineterm=""
        )
        if x.startswith("+") and not x.startswith("+++")
    ]
    assert all(x in diff.splitlines() for x in lines)


def test_a_codex_error_is_advisory_unless_required(monkeypatch, tmp_path):
    from agent import review_gate

    monkeypatch.setattr(
        codex_review,
        "review",
        lambda base, cwd: [
            {"lens": "codex", "verdict": "ERROR", "notes": "codex CLI not installed"}
        ],
    )
    case = BY_ID["py-clean-pager"]
    assert review_eval.judge(case, ["codex"])["blocked"] is False
    monkeypatch.setattr(review_gate, "CODEX_REVIEW_REQUIRED", True)
    assert review_eval.judge(case, ["codex"])["blocked"] is True


def test_an_interrupted_evaluation_resumes(reviewer, tmp_path, monkeypatch):
    out = tmp_path / "A.jsonl"
    real = review_eval.judge
    calls = {"n": 0}

    def flaky(case, reviewers):
        calls["n"] += 1
        if calls["n"] == 5:
            raise KeyboardInterrupt
        return real(case, reviewers)

    monkeypatch.setattr(review_eval, "judge", flaky)
    with pytest.raises(KeyboardInterrupt):
        review_eval.run_eval(["lenses"], "A", 1, out=str(out))
    assert len(review_eval.load_results(str(out))) == 4
    monkeypatch.setattr(review_eval, "judge", real)
    results = review_eval.run_eval(["lenses"], "A", 1, out=str(out))
    assert len(results) == len(CASES) == len({r["case"] for r in results})


def test_the_cli_and_the_make_targets(tmp_path):
    listing = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "review_eval.py"), "--list"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert len(listing.stdout.splitlines()) == len(CASES)
    with pytest.raises(ValueError):
        review_eval.run_eval(["nobody"], "x", 1, out=str(tmp_path / "x.jsonl"))

    def make(*args):
        return subprocess.run(
            ["make", "-n", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout

    assert "review_eval.py --reviewer lenses --runs 3" in make("review-eval")
    assert "--report a.jsonl b.jsonl" in make("review-eval", "REPORT=a.jsonl b.jsonl")
    assert "ollama pull reviewer:tag" in make("models", "REVIEW_MODEL=reviewer:tag")
    assert "ollama pull reviewer" not in make("models")
