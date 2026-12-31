# ruff: noqa: E501
"""PHC-fit round, A5c (D-114): aider writes only in its clone, and the model is told so. Its own
main program runs here, with a model that answers from a file."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agent import sandbox

pytest.importorskip("aider")


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.asked.append(json.dumps(asked["messages"]))
        text = self.server.answers.pop(0) if self.server.answers else "Done."
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "id": "x", "object": "chat.completion", "created": 1, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode())  # fmt: skip


def listing(path, text="def test_a():\n    pass\n"):
    return f"{path}\n```\n{text}```\n"


@pytest.fixture
def place(tmp_path):
    guide, clone = tmp_path / "app", tmp_path / "work/repo"
    guide.mkdir()
    clone.mkdir(parents=True)
    (guide / "AGENTS.md").write_text("Be careful.\n")
    (clone / "a.py").write_text("A = 1\n")
    git = ["git", "-c", "user.name=x", "-c", "user.email=x@x.invalid", "-C", str(clone)]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "a"]):
        subprocess.run([*git, *args], check=True)
    server = HTTPServer(("127.0.0.1", 0), Model)
    server.asked, server.answers = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def run(*answers, program=None, **more):
        server.asked, server.answers = [], list(answers)
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "OPENAI_API_KEY": "none",
               "OPENAI_API_BASE": f"http://127.0.0.1:{server.server_port}/v1", "NO_PROXY": "*",
               "LITELLM_LOCAL_MODEL_COST_MAP": "True"} | more  # fmt: skip
        start = [sys.executable, "-P", program] if program else [sys.executable, "-m", "aider"]
        done = subprocess.run([*start, "--yes-always", "--no-analytics", "--no-stream", "--no-show-model-warnings",
                               "--no-check-update", *more.get("FORMATS", "--edit-format whole").split(), "--model", "openai/m",
                               "--read", str(guide / "AGENTS.md"), "--message", "Add a test."],
                              cwd=clone, env=env, text=True, capture_output=True, timeout=120)  # fmt: skip
        return done.stdout + done.stderr, server.asked

    run.guide, run.clone = guide, clone
    yield run
    server.shutdown()


WRONG = "../../app/tests/test_a.py"


def test_the_fault_as_it_was(place):
    place(listing(WRONG))
    assert (place.guide / "tests/test_a.py").read_text() == ""  # made out there, the edit is lost


@pytest.mark.parametrize("program", [sandbox.AIDER_INSIDE, sandbox.AIDER_NOOP])
@pytest.mark.parametrize(
    "path",
    [
        WRONG,
        "../b.py",
        "/tmp/lane-a-outside.py",
        ".git/hooks/pre-push",
        ".GIT/hooks/pre-push",
        "sub/.git/config",
    ],
)
def test_a_path_outside_is_refused_and_the_model_told(place, program, path):
    said, asked = place(listing(path), listing("tests/test_a.py"), program=program)
    assert f"{path} is not a file of this repository" in asked[1], said
    assert (place.clone / "tests/test_a.py").read_text().startswith("def test_a")
    assert sorted(os.listdir(place.guide)) == ["AGENTS.md"]
    for other in (place.clone.parent / "b.py", place.clone / ".git/hooks/pre-push"):
        assert not other.exists()
    assert not os.path.exists("/tmp/lane-a-outside.py")


def test_one_wrong_name_keeps_the_others_from_being_half_done(place):
    """aider makes each new file as it comes to it, empty; then the refusal would end it."""
    good = listing("tests/test_a.py")
    said, asked = place(good + "\n" + listing(WRONG), program=sandbox.AIDER_INSIDE)
    assert "is not a file of this repository" in asked[1], said
    assert not (place.clone / "tests").exists()


@pytest.mark.parametrize("formats, reply", [
    (["--edit-format", "diff"], "{}\n```\n<<<<<<< SEARCH\n=======\nX = 1\n>>>>>>> REPLACE\n```\n"),
    (["--edit-format", "patch"], "*** Begin Patch\n*** Update File: a.py\n*** Move to: {}\n@@\n-A = 1\n+A = 2\n*** End Patch\n"),
])  # fmt: skip
def test_the_other_ways_to_write_an_edit(place, formats, reply):
    edit = reply.format(WRONG)  # aider asks again once it has added a.py
    said, asked = place(edit, edit, program=sandbox.AIDER_INSIDE, FORMATS=" ".join(formats))
    assert f"{WRONG} is not a file of this repository" in asked[-1], said
    assert (
        sorted(os.listdir(place.guide)) == ["AGENTS.md"]
        and (place.clone / "a.py").read_text() == "A = 1\n"
    )


def test_the_guidance_has_no_path_to_copy(place):
    edit = listing("a.py", "A = 2\n")  # aider asks again once it has added the file
    _, asked = place(edit, edit, program=sandbox.AIDER_INSIDE)
    assert "Be careful." in asked[0] and "../" not in asked[0]
    assert "AGENTS.md (guidance, not a file of this repository)" in asked[0]
    assert (place.clone / "a.py").read_text() == "A = 2\n"  # what is inside is edited as ever


def test_a_link_that_leads_out(place):
    (place.clone / "out").symlink_to(place.guide)
    said, asked = place(listing("out/x.py"), program=sandbox.AIDER_INSIDE)
    assert "out/x.py is not a file of this repository" in asked[1], said
    assert sorted(os.listdir(place.guide)) == ["AGENTS.md"]


def test_switched_off_every_run_is_aider_as_before(place, monkeypatch):
    place(listing(WRONG), program=sandbox.AIDER_NOOP, AIDER_PATHS_INSIDE="0")
    assert (place.guide / "tests/test_a.py").exists()
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    monkeypatch.setattr(sandbox, "_aider_python", lambda: "/x/python")
    monkeypatch.delenv("AIDER_PATHS_INSIDE", raising=False)
    assert sandbox.inside_cmd("m")[:3] == ["/x/python", "-P", sandbox.AIDER_INSIDE]
    assert sandbox.inside_cmd("m")[3:] == sandbox.engine_cmd("m")[1:]
    monkeypatch.setenv("AIDER_PATHS_INSIDE", "0")
    assert sandbox.inside_cmd("m") == sandbox.engine_cmd("m")
