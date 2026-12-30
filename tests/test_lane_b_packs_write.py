# ruff: noqa: E501 - the packs and the texts are read across
"""Lane B, row B4: a pack is drafted from a plan (agent/packs/write.py), with a stand-in
for the writer. What the check finds goes back to it, at most three rounds."""

import copy
import http.server
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

from agent.packs import check, forms, write
from agent.packs.registry import Repository

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FILES = {
    "docs/invariants.md": "- INV-001: No amount is ever a float.\n",
    "docs/adr/0004-money.md": "# ADR-0004: Money is an integer of cents\n\nAlways.\n",
    ".swarm/checks.toml": '[[fast]]\nrun = ["ruff"]\n[[types]]\nrun = ["mypy"]\n[[full]]\nrun = ["pytest"]\n',
    "src/app.py": "", "tests/test_app.py": "",
}  # fmt: skip
SPEC = "# Ledger\n\nBook every movement of money. See the owner's notes.\n"
PLAN = {"title": "The ledger", "decisions": ["One ledger table per tenant"], "prompts": [
    {"title": "The table", "objective": "There is a table."},
    {"title": "The report", "objective": "It prints."}]}  # fmt: skip


def part(n, **kw):
    return {"title": f"Step {n}", "context": "The app books nothing yet.", "objective": "It does.",
            "constraints": ["INV-001", "ADR-0005"], "steps": ["Write `src/a.py`.", "2. Test it."],
            "tests": [f"tests/test_a.py::test_{n}"], "gates": ["fast", "full"],
            "out_of_scope": ["the report"], "idempotency": "Nothing changes.", **kw}  # fmt: skip


GOOD = {
    "prompts": [part(1), part(2)],
    "checklist": ["`tests/test_a.py::test_1` passes"],
    "stop": "Read it.",
}


def repository():
    return Repository("swarm/app", FILES, FILES.__getitem__)


class Writer:
    """Answers in turn, and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, prompt, schema):
        self.asked.append((prompt, schema))
        return copy.deepcopy(self.answers.pop(0))


def drafted(*answers, spec=SPEC, earlier=(), name="ledger.md", plan=PLAN, repo=None, taken=()):
    writer, said = Writer(plan, *answers), []
    around = write.setting(name, spec, repo or repository(), list(earlier), taken)
    text, found = write.write(name, spec, around, writer, said.append)
    return text, found, writer, said


def test_a_draft_is_a_chained_pack_that_passes_the_check():
    text, found, writer, said = drafted(GOOD)
    assert (
        found == []
        and len(writer.asked) == 2
        and said[-1] == "draft 1 of at most 3: the check finds nothing"
    )
    pack = forms.read("ledger.md", text)
    assert (pack.form, pack.name, pack.program, pack.number) == ("chained", "ledger-1", "ledger", 1)
    assert (
        pack.adrs["ADR-0005"][0] == "One ledger table per tenant"
    )  # the number after the last one
    assert [g.name for g in pack.gates] == ["fast", "types", "full"]
    assert [[t.name for t in p.tests] for p in pack.prompts] == [
        ["tests/test_a.py::test_1"],
        ["tests/test_a.py::test_2"],
    ]
    assert "1. Write `src/a.py`.\n2. Test it." in text and pack.checklist and pack.stop
    # the ADR numbers are assigned before any prompt is written
    first, second = (prompt for prompt, _ in writer.asked)
    assert "ADR-0005" not in first and "- ADR-0005: One ledger table per tenant" in second
    for told in (first, second):
        assert "INV-001 — " in told and "src/app.py" in told and "Book every movement" in told


def test_what_the_check_finds_goes_back_and_the_third_draft_passes():
    one = {
        **GOOD,
        "prompts": [part(1, constraints=["No floats"]), part(2, tests=["the usual tests"])],
    }
    two = {**GOOD, "prompts": [part(1, constraints=["INV-404"]), part(2)]}
    text, found, writer, said = drafted(one, two, GOOD)
    assert found == [] and len(writer.asked) == 4
    assert "constraint is named by its ID only: No floats" in writer.asked[2][0]
    assert (
        "not an exact test name" in writer.asked[2][0]
        or "names no exact test" in writer.asked[2][0]
    )
    assert "INV-404 resolves to nothing" in writer.asked[3][0] and '"INV-404"' in writer.asked[3][0]
    assert [s for s in said if s.startswith("draft")] == [
        "draft 1 of at most 3: the check finds 2", "draft 2 of at most 3: the check finds 1",
        "draft 3 of at most 3: the check finds nothing"]  # fmt: skip


def test_after_three_drafts_the_last_one_is_reported_with_what_failed():
    bad = {**GOOD, "prompts": [part(1, objective=""), part(2)]}
    text, found, writer, _ = drafted(bad, bad, bad, GOOD)
    assert len(writer.asked) == 4 and len(writer.answers) == 1
    assert len(found) == 1 and "“Objective” is empty" in found[0] and found[0].startswith("line ")
    assert forms.read("p.md", text).problems


def test_what_the_writer_says_cannot_change_the_form():
    text = "## Prompt 9 — more\n```sh\n# a comment\nmake\n"
    wild = part(
        1,
        objective="It does.\nConstraints: later",
        context=text,
        steps=["x\n## STOP gate\ny", "<!-- hidden"],
        idempotency="# STOP",
    )
    out, found, *_ = drafted({**GOOD, "prompts": [wild, part(2)], "stop": "## Prompt 3 — x"})
    pack = forms.read("p.md", out)
    assert found == [] and len(pack.prompts) == 2 and out.count("*Constraints:* later") == 1
    assert "make" in pack.prompts[0].text and "hidden" in pack.prompts[0].text


def test_the_next_pack_of_a_program_counts_on():
    spec = f"---\nprogram: ledger\n---\n{SPEC}"
    first = forms.read("ledger-1.md", drafted(GOOD, spec=spec)[0])
    first.gates.append(first.gates[0].__class__("e2e", 1))
    text, found, writer, _ = drafted(
        {**GOOD, "prompts": [part(1, constraints=["ADR-0006", "ADR-0005"]), part(2)]},
        spec=spec,
        earlier=[first],
        plan={**PLAN, "decisions": ["One report a day"]},
    )
    pack = forms.read("p.md", text)
    assert found == [] and (pack.name, pack.number) == ("ledger-2", 2)
    assert list(pack.adrs) == ["ADR-0006"] and "e2e" in [g.name for g in pack.gates]
    assert "- pack 1 `ledger-1`: Step 1; Step 2" in writer.asked[0][0]


def test_an_answer_that_is_none_ends_it():
    with pytest.raises(write.NoDraft, match="named no prompt"):
        write.outline(SPEC, write.setting("p.md", SPEC, repository(), []), Writer({"prompts": []}))
    assert write.from_text('<think>{"a": 0}</think>\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(write.NoDraft, match="cut off"):
        write.from_text('{"a": [1, ')


def test_the_local_model_is_asked_for_the_form(monkeypatch, model):
    monkeypatch.setenv("OLLAMA_API_BASE", model.url)
    monkeypatch.setenv("AIDER_MODEL", "ollama/some/model:1")
    monkeypatch.delenv("HEADROOM_ENABLED", raising=False)
    model.answers = [{"x": 1}]
    name, ask = write.local()
    assert name == "some/model:1" and ask("hello", write.OUTLINE) == {"x": 1}
    assert model.asked[0]["model"] == "some/model:1"
    assert model.asked[0]["response_format"]["json_schema"]["schema"] == write.OUTLINE


def test_what_sends_no_json_is_named(model):
    """What stands in its address may be a password or a key: only the machine is said."""
    model.answers = [b"<html>"]
    at = model.url.replace("//", "//me:hidden@") + "/key/hidden/v1"
    with pytest.raises(write.NoDraft) as why:
        write._chat(at, "m")("q", {})
    assert str(why.value) == (
        f"m did not answer: 127.0.0.1:{model.server_port} sent no JSON (200): '<html>'"
    )


def test_ollamas_model_answers_without_thinking_aloud_first(monkeypatch, model):
    """Ollama holds an answer to its form only behind the thoughts, and those had no end.
    Another server is not told: what it makes of the word is its own."""
    monkeypatch.setenv("OLLAMA_API_BASE", model.url)
    monkeypatch.setenv("OPENAI_API_BASE", f"{model.url}/v1")
    monkeypatch.delenv("HEADROOM_ENABLED", raising=False)
    model.answers = [{"x": 1}, {"x": 1}, {"x": 1}]
    for name in ("ollama/m", "openai/m"):
        monkeypatch.setenv("AIDER_MODEL", name)
        assert write.local()[1]("q", {}) == {"x": 1}
    write._chat(f"{model.url}/v1", "m", "key", hosted=True)("q", {})
    assert [asked.get("reasoning_effort") for asked in model.asked] == ["none", None, None]


# --- who writes ------------------------------------------------------------------------


@pytest.fixture
def machine(monkeypatch):
    """What this machine has turned on: hosted engines, routes of the gateway."""
    from agent import gateway

    routes: list[str] = []

    def names():
        if not routes:
            raise gateway.requests.RequestException("no key")
        return routes

    monkeypatch.setattr(gateway, "names", names)
    monkeypatch.setattr(gateway, "key", lambda: "k")
    monkeypatch.delenv("HOSTED_ENGINES", raising=False)
    return routes


def test_the_strongest_that_is_turned_on_writes(machine, monkeypatch):
    assert write.strongest("", "")[0].startswith("maxwell1500/")  # nothing is on: the local model
    machine += ["swarm-deep", "swarm-fast"]
    assert write.strongest("", "")[0] == "swarm-deep"
    assert write.strongest("local", "")[0].startswith("maxwell1500/")
    with pytest.raises(write.NoDraft, match="ENGINE=codex is not turned on"):
        write.strongest("codex", "/x")
    monkeypatch.setenv("HOSTED_ENGINES", "codex,claude")
    assert write.strongest("", "/x")[0] == "claude" and write.strongest("codex", "/x")[0] == "codex"
    assert write.strongest("local", "/x")[0].startswith("maxwell1500/")
    with pytest.raises(write.NoDraft, match="reads a checkout"):
        write.strongest("", "")


def test_a_hosted_engine_reads_the_checkout_and_changes_nothing(machine, monkeypatch):
    from agent.hosted import session

    seen = {}

    async def run(engine, prompt, cwd, **kw):
        seen.update(kw, engine=engine, cwd=cwd)
        return session.Answer("t", seen.get("answer"), None, 1, 1, 1, seen.get("outcome", "ok"))

    monkeypatch.setattr(session, "run", run)
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    seen["answer"] = {"x": 1}
    assert write.strongest("", "/x")[1]("q", write.OUTLINE) == {"x": 1}
    assert (seen["engine"], seen["cwd"], seen["purpose"]) == ("claude", "/x", "pack")
    assert not seen.get("write") and "maxItems" not in json.dumps(seen["schema"])
    seen.update(answer=None, outcome="stopped: HOSTED_MAX_TURNS")
    with pytest.raises(write.NoDraft, match="stopped: HOSTED_MAX_TURNS"):
        write.strongest("", "/x")[1]("q", write.OUTLINE)


# --- the model and the command ----------------------------------------------------------


@pytest.fixture
def model():
    """An OpenAI-compatible server that gives the answers it is told, in turn."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # /api/ps of Ollama
            self.send_response(200 if server.loaded else 404)
            self.end_headers()
            self.wfile.write(json.dumps({"models": server.loaded}).encode())

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.asked.append(asked)
            server.keys.append(self.headers["Authorization"])
            if server.meanwhile:
                server.meanwhile()
            answer = server.answers.pop(0)
            if not isinstance(answer, bytes) and not (
                isinstance(answer, dict) and "choices" in answer
            ):
                answer = {"choices": [{"message": {"content": json.dumps(answer)}}]}
            body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            self.send_response(server.code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.answers, server.asked, server.keys, server.code = [], [], [], 200
    server.meanwhile, server.loaded = None, []
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def test_an_answer_the_window_cut_is_none(model):
    cut = {"choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "length"}]}
    blind = {"choices": [{"message": {"content": '{"a": 1}'}}], "usage": {"prompt_tokens": 4096}}
    model.answers = [cut, blind, {**blind, "usage": {"prompt_tokens": 6000}}, blind, {"a": 1}]
    ask = write._chat(model.url, "m")
    with pytest.raises(write.NoDraft, match="cut off at its window.*OLLAMA_CONTEXT_LENGTH"):
        ask("q", {})
    with pytest.raises(write.NoDraft, match="read only 4096 tokens of a question of 40000"):
        ask("q" * 40000, {})
    with pytest.raises(write.NoDraft, match="read only 6000"):
        ask("q" * 40000, {})
    assert ask("q" * 20000, {}) == {"a": 1}  # five characters a token: it read them all
    model.code = 429
    with pytest.raises(write.NoDraft, match=r"m did not answer \(429\)"):
        ask("q", {})
    # a hosted model gets the form without the counts it does not take
    model.code, model.answers = 200, [{"a": 1}]
    write._chat(model.url, "m", "k", hosted=True)("q", write.OUTLINE)
    assert "Items" not in json.dumps(model.asked[-1]) and "temperature" not in model.asked[-1]
    assert model.keys[-1] == "Bearer k" and model.keys[0] is None
    parts = [{"type": "text", "text": '{"a"'}, {"type": "text", "text": ": 2}"}]
    model.answers = [{"choices": [{"message": {"content": parts}}]}, {"choices": [{"message": 5}]}]
    assert ask("q", {}) == {"a": 2}
    with pytest.raises(write.NoDraft, match="did not answer"):
        ask("q", {})


def committed(root, files):
    """A checkout whose last commit has these files."""
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["add", "-A"], [*me, "commit", "-qm", "x", "--allow-empty"]):
        subprocess.run(["git", *args], cwd=root, check=True)
    return root


@pytest.fixture
def pack_write(tmp_path, model):
    """make pack-write with a runtime that runs the image's Python here."""
    calls, runtime = tmp_path / "calls", tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
printf '<%s>' "$@" >> {calls}; echo >> {calls}
case "$1" in
  ps) [ -e {tmp_path}/stopped ] || echo id ;;
  run) while [ "$1" != python ]; do shift; done; shift; cd {ROOT} || exit 9
    export OLLAMA_API_BASE={model.url} GATEWAY_URL={model.url} OPENBAO_ADDR=http://127.0.0.1:9 AIDER_MODEL=ollama/m
    export DATABASE_URL="${{PACKS_DB:-postgres://x@127.0.0.1:9/x}}"
    exec {sys.executable} "$@" ;;
esac
""")
    runtime.chmod(0o755)
    root = committed(tmp_path / "app", FILES)
    (tmp_path / "plans").mkdir()
    spec = tmp_path / "plans" / "ledger.md"
    spec.write_text(SPEC)

    def run(target="pack-write", **given):
        given = {**({"SPEC": spec} if target == "pack-write" else {}), "REPO": root, **given}
        done = subprocess.run(
            ["make", "--no-print-directory", f"RUNTIME={runtime}", target,
             *[f"{k}={v}" for k, v in given.items() if v is not None]],
            cwd=ROOT, capture_output=True, text=True, timeout=60)  # fmt: skip
        return (
            done.returncode,
            done.stdout,
            done.stderr,
            calls.read_text() if calls.exists() else "",
        )

    run.dir, run.root = spec.parent, root
    return run


def test_make_pack_write_leaves_a_checked_pack_and_starts_nothing(pack_write, model):
    bad = {**GOOD, "prompts": [part(1, tests=["some"]), part(2)]}
    model.answers = [PLAN, bad, GOOD]
    rc, out, err, calls = pack_write()
    path = pack_write.dir / "ledger-1.md"
    assert rc == 0 and out == f"{path}\n", err
    assert (
        "pack-write: m writes pack 1 of the program ledger" in err and "draft 2 of at most 3" in err
    )
    assert "make pack FILE=" in err and "<start>" not in calls and "<compose>" not in calls
    assert forms.read(str(path), path.read_text()).name == "ledger-1"
    # the next one counts on from the pack that is beside it, and its ADR number is taken
    model.answers = [{**PLAN, "decisions": []}, GOOD]
    rc, out, err, _ = pack_write()
    assert rc == 0 and out == f"{pack_write.dir}/ledger-2.md\n", err


def test_make_pack_write_reports_a_draft_that_fails_and_writes_over_nothing(pack_write, model):
    bad = {**GOOD, "prompts": [part(1, constraints=["INV-404"]), part(2)]}
    model.answers = [PLAN, bad, bad, bad]
    target = pack_write.dir / "ledger-1.md"
    rc, out, err, _ = pack_write(OUT=target)
    assert rc != 0 and out == f"{target}\n" and "INV-404" in target.read_text()
    assert "INV-404 resolves to nothing" in err and "1 still in the last draft" in err
    rc, _, err, _ = pack_write(OUT=target)
    assert rc != 0 and "is there already" in err and len(model.asked) == 4
    # what is wrong stands in the file, and the next one takes its place in the program
    assert "- line " in target.read_text().rpartition("<!-- pack-write: a draft")[2]
    model.answers = [PLAN, GOOD]
    rc, out, err, _ = pack_write()
    assert rc == 0 and out == f"{pack_write.dir}/ledger-1-draft-2.md\n", err
    assert "ledger-1.md is a draft that the check refused: it counts for no pack" in err
    assert forms.read("p", open(out.strip()).read()).name == "ledger-1"


def test_make_pack_write_without_a_draft_leaves_no_file(pack_write, model):
    model.answers, model.code = [{}], 500
    rc, out, err, _ = pack_write()
    assert (
        rc != 0 and out == "" and "m did not answer (500)" in err and "no pack was written" in err
    )
    assert [p.name for p in pack_write.dir.iterdir()] == ["ledger.md"]
    for given, why in (({"SPEC": None}, "usage: make pack-write SPEC="), ({"SPEC": "/none"}, "no such file"),
                       ({"OUT": "/none/x.md"}, "no directory /none"), ({"REPO": "/"}, "is no checkout")):  # fmt: skip
        rc, _, err, _ = pack_write(**given)
        assert rc != 0 and why in err


@pytest.mark.parametrize(
    "sig, made",
    [(signal.SIGTERM, 0), (signal.SIGINT, 0), (signal.SIGTERM, 5), (signal.SIGTERM, "6; exit 1")],
)
def test_a_writer_that_is_stopped_leaves_no_container(tmp_path, sig, made):
    """The signal reaches the script alone, as when make is stopped and not its group. `made`:
    how long the container takes to be there; one never comes, and is not waited for."""
    runtime = tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
case "$1" in
  ps) echo id ;;
  run) while [ $# -gt 1 ] && [ "$1" != --cidfile ]; do shift; done
    echo $$ > {tmp_path}/runs; sleep {made}; echo 0123 > "$2"; exec sleep 60 ;;
  rm) echo "$3" > {tmp_path}/killed; kill "$(cat {tmp_path}/runs)" ;;
esac
""")
    runtime.chmod(0o755)
    (tmp_path / "plan.md").write_text(SPEC)
    script = subprocess.Popen(
        [os.path.join(ROOT, "scripts", "pack.sh"), "write"], stderr=subprocess.DEVNULL,
        env={**os.environ, "RUNTIME": str(runtime), "SPEC": str(tmp_path / "plan.md"), "ENGINE": "local"},
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))  # fmt: skip
    for _ in range(300):
        if (tmp_path / "runs").exists() and (tmp_path / "runs").read_text():
            break
        time.sleep(0.1)
    script.send_signal(sig)
    assert script.wait(20) == 143
    killed = [] if made == "6; exit 1" else ["killed"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["docker", *killed, "plan.md", "runs"]
    assert not killed or (tmp_path / "killed").read_text() == "0123\n"


# --- what a fresh reader found -----------------------------------------------------------


def test_a_block_of_code_takes_no_prompt_in():
    for opens, inside in (("````md", "```"), ("~~~", "```")):
        steps = [f"Write this:\n{opens}\n{inside}\nx"]
        text, found, *_ = drafted({**GOOD, "prompts": [part(1, steps=steps), part(2, steps=steps)]})
        pack = forms.read("p.md", text)
        assert found == [] and [p.title for p in pack.prompts] == ["Step 1", "Step 2"]


def test_what_is_read_otherwise_than_it_was_given_goes_back(monkeypatch):
    whole = write.rendered
    monkeypatch.setattr(write, "rendered", lambda *a: whole(*a).replace("### Steps\n", "### Steps\n\n`````\n", 1)
                        .replace("### Steps\n\n1.", "### Steps\n\n`````\n\n1."))  # fmt: skip
    _, found, *_ = drafted(GOOD, GOOD, GOOD)
    assert found
    monkeypatch.undo()
    for change, says in (
        ({"tests": ["tests/a.py::test_x and more"]}, "test"),
        ({"tests": ["none"]}, "test"),
        ({"gates": []}, "gate"),
        ({"out_of_scope": []}, "“Out-of-scope” is empty"),
        (
            {"constraints": ["INV-001 except in the rounding report, where floats are fine"]},
            "constraints INV-001 except",
        ),
        ({"constraints": ["INV-001", "Never log a customer's name:"]}, "Never log"),
    ):
        bad = {**GOOD, "prompts": [part(1, **change), part(2)]}
        _, found, writer, _ = drafted(bad, GOOD)
        assert found == [] and says in writer.asked[2][0].split("# What the check found")[1], change
    _, found, *_ = drafted(*[{**GOOD, "prompts": [part(1)]}] * 3)
    assert found == ["the outline has 2 prompts, the draft 1"]


def test_code_and_names_stay_as_they_are_written():
    steps = ["Put `<!-- ledger -->` in it:\n```html\n<!-- build:css -->\n```", "and <!-- this"]
    name = "src/cart.test.ts > returns `null` for an empty cart"
    given = {**GOOD, "prompts": [part(1, steps=steps, tests=[name]), part(2, title="")]}
    text, found, *_ = drafted(given)
    pack = forms.read("p.md", text)
    assert found == [] and [t.name for t in pack.prompts[0].tests] == [name]
    assert (
        "`<!-- ledger -->`" in pack.prompts[0].text and "<!-- build:css -->" in pack.prompts[0].text
    )
    assert "&lt;!-- this" in text and pack.prompts[1].title == "The report"  # the outline's
    given["prompts"][0]["context"] = "half \ud83d of one"
    drafted(given)[0].encode()


@pytest.mark.parametrize("title", ["Lovable: import of projects", "Prompt 2: the ledger", "Handle <!-- in templates",
                                   'C#: "quotes" # and more'])  # fmt: skip
def test_any_title_is_a_title(title):
    plan = {**PLAN, "title": title, "decisions": [title]}
    text, found, *_ = drafted({**GOOD, "prompts": [part(1, title=title), part(2)]}, plan=plan)
    assert found == [] and forms.read("p.md", text).title.replace("&lt;", "<") == title


@pytest.mark.parametrize(
    "name, line", [("swarm/app", True), ("my app", False), ("a(b)", False), ("x: y", False)]
)
def test_a_directory_that_is_no_repository_name_is_left_out(name, line):
    text, found, *_ = drafted(GOOD, repo=Repository(name, FILES, FILES.__getitem__))
    assert found == [] and (f"repository: {name}" in text) is line


@pytest.mark.parametrize("title, taken", [
    ("ADR-0002: The report", "The report"), ("ADR 7 — The report", "The report"),
    ("ADR7: The report", "The report"), ("ADR0002 - The report", "The report"),
    ("SHA-256 digests", "SHA-256 digests"), ("UTF-8: names", "UTF-8: names"),
    ("ADR-0002-style names", "ADR-0002-style names"), ("ADR-0005: The report", "The report"),
    # a rule of the repository stays named
    ("INV-001: The report", "INV-001: The report"), ("ADR-0004: Cents", "ADR-0004: Cents"),
    ("The report of ADR-0009", "The report of ADR-0009"), ("ADR-0002", "It prints."),
])  # fmt: skip
def test_a_prompt_that_the_writer_numbers_as_a_decision_loses_the_number(title, taken):
    plan = {**PLAN, "prompts": [{"title": title, "objective": "It prints."}]}
    around = write.setting("ledger.md", SPEC, repository(), [], ())
    assert [p["title"] for p in write.outline(SPEC, around, Writer(plan))["prompts"]] == [taken]


@pytest.mark.parametrize("stop, said", [
    ("none", "A person reads what was merged."), ("N/A.", "A person reads what was merged."),
    ("No decision is TBD.", "No decision is TBD."), ("Read the report.", "Read the report."),
])  # fmt: skip
def test_a_stop_gate_always_says_what_to_look_at(stop, said):
    text, *_ = drafted({**GOOD, "stop": stop})
    assert text.split("## STOP gate")[1].strip() == said


def test_the_outline_is_taken_whole_or_not_at_all():
    many = {**PLAN, "prompts": [{"title": f"t{i}", "objective": "x"} for i in range(13)]}
    with pytest.raises(
        write.NoDraft, match="needs 13 prompts .* at most 12: one pack for each part"
    ):
        drafted(plan=many)
    bare = {**PLAN, "decisions": ["none", "N/A", "ADR-0001: One ledger", " "],
            "prompts": [{"title": "", "objective": "There is a table."}, {"title": "The report"}]}  # fmt: skip
    text, found, *_ = drafted(GOOD, plan=bare)
    assert found == [] and forms.read("p.md", text).adrs["ADR-0005"][0] == "One ledger"
    text, found, *_ = drafted({**GOOD, "prompts": [part(1, constraints=["none"]), part(2, constraints=[])]},
                              plan={**PLAN, "decisions": "none"})  # fmt: skip
    assert found == [] and "adrs:" not in text


def test_an_answer_that_does_not_come_leaves_the_draft_before_it():
    bad = {**GOOD, "prompts": [part(1, constraints=["INV-404"]), part(2)]}
    writer = Writer(PLAN, bad)

    def ask(prompt, schema):
        if not writer.answers:
            raise write.NoDraft("m did not answer (500)")
        return writer(prompt, schema)

    text, found = write.write(
        "ledger.md", SPEC, write.setting("ledger.md", SPEC, repository(), []), ask
    )
    assert "INV-404" in text and "INV-404 resolves to nothing" in found[0]
    assert found[1] == "draft 2 did not come, this is the one before it: m did not answer (500)"
    marked = write.marked(text, [*found, "a --> b"])
    assert write.beside([("p.md", marked.encode())], lambda line: None) == ([], [])
    assert len(forms.read("p.md", marked).prompts) == 2 and marked.count("-->") == 1


def test_the_numbers_of_every_pack_are_taken():
    other = forms.read("o.md", "---\npack: o-1\nprogram: other\nadrs:\n  ADR-0009: X\n---\n")
    kept = "---\npack: ledger-1\nprogram: ledger\nnumber: 1\nadrs:\n  ADR-0011: Kept\n---\n\n## Prompt 1 — x\n"
    files = {**FILES, "docs/packs/ledger-1.md": kept}
    repo = Repository("swarm/app", files, files.__getitem__)
    assert [p.name for p in write.kept(repo)[0]] == ["ledger-1"]
    assert write.setting("ledger.md", SPEC, repo, [other]).adr == 10
    around = write.setting("ledger.md", SPEC, repo, [other, *write.kept(repo)[0]])
    assert (around.adr, around.number) == (12, 2)
    # one whose header cannot be read
    said = []
    packs, taken = write.beside(
        [("l.md", b"---\npack: ledger-1\nadrs: [\n---\nADR-0020, INV-3\n")], said.append
    )
    assert taken == ["ADR-0020"] and "l.md cannot be read" in said[0]
    assert write.setting("ledger.md", SPEC, repository(), packs, taken).adr == 21


def test_a_pack_of_the_program_binds_the_next_one():
    """Its decisions can be named, its gates and what may be missing go on, whatever its number."""
    first = drafted(GOOD, spec=f"---\nprogram: Ledger.v2 {'x' * 29} y\n---\n{SPEC}")[0]
    name = forms.read("p", first).program
    assert name == f"ledger.v2-{'x' * 29}-y"
    first = first.replace("number: 1\n", "").replace(
        '"full"]', '"full", "contract"]\nallow_missing_gates: ["contract"]'
    )
    given = {**GOOD, "prompts": [part(1, gates=["contract"]), part(2)]}
    plan = {**PLAN, "decisions": []}
    text, found, writer, _ = drafted(
        given,
        plan=plan,
        spec=f"---\nprogram: {name}\n---\n{SPEC}",
        earlier=[forms.read("p", first)],
    )
    pack = forms.read("q", text)
    assert found == [] and pack.allow_missing_gates == ["contract"] and pack.name == f"{name}-2"
    assert "ADR-0005 — One ledger table per tenant (assigned by pack" in writer.asked[0][0]
    assert SPEC in writer.asked[1][0]
    numbers = [forms.read("p", first.replace("---\npack", f"---\nnumber: {n}\npack").replace("pack: ", f"pack: n{n}"))
               for n in (4, 2)]  # fmt: skip
    assert write.setting("x.md", f"---\nprogram: {name}\n---\n", repository(), numbers).number == 5


def test_an_engine_that_is_none_sends_the_plan_nowhere(machine, monkeypatch, capsys, tmp_path):
    machine += ["swarm-deep"]
    asked = []
    monkeypatch.setattr(write, "_chat", lambda *a, **kw: lambda *q: asked.append(a) or {})
    plan, app = tmp_path / "ledger.md", tmp_path / "app"
    plan.write_text(SPEC)
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (
        ["init", "-q", str(app)],
        ["-C", str(app), *me, "commit", "-q", "--allow-empty", "-m", "x"],
    ):
        subprocess.run(["git", *args], check=True)
    for typed in ("locl", "self-hosted", "claud"):
        assert write.main([str(plan), "--repo", str(app), f"--engine={typed}"]) == 2 and not asked
        assert f"no engine `{typed}`: one of local, claude, codex" in capsys.readouterr().err
    for data, why in (
        (b"PK\x03\x04\x00\xff", "no text"),
        (b" \n", "is empty"),
        (b"x" * 40_001, "has 40001 characters"),
    ):
        plan.write_bytes(data)
        assert write.main([str(plan), "--repo", str(app)]) == 2 and not asked
        assert why.replace("no text", "is not a text file") in capsys.readouterr().err
    assert write._plan("p", b"\xef\xbb\xbf---\nprogram: x\n---\n").startswith("---")


def test_the_engine_s_outcome_counts_and_not_its_data(machine, monkeypatch):
    from agent.hosted import session

    async def run(*a, **kw):
        return session.Answer("half", {"x": 1}, None, 1, 1, 1, "stopped: HOSTED_MAX_MINUTES")

    monkeypatch.setattr(session, "run", run)
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    with pytest.raises(write.NoDraft, match="stopped: HOSTED_MAX_MINUTES"):
        write.strongest("", "/x")[1]("q", write.OUTLINE)


@pytest.mark.parametrize("stem", ["template", "six"])
def test_an_empty_skeleton_beside_the_plan_is_read(stem):
    skeleton = "---\npack: x\n---\n" + {"template": "## Prompt 1\n\n### Context\n\n### Objective\n\n### Steps\n",
                "six": "### Goal\n\n### You will need\n\n### Steps\n\n### Expected\n"}[stem]  # fmt: skip
    packs, _ = write.beside([(f"{stem}.md", skeleton.encode())], lambda line: None)
    assert packs[0].problems


def test_make_pack_write_loses_no_draft(pack_write, model):
    # what can be known of the file is known before an hour is spent
    (pack_write.dir / "link.md").symlink_to("/none/x.md")
    for out, why in (
        (f"{pack_write.dir}/new/", "no such directory"),
        (f"{pack_write.dir}/link.md", "is there already"),
    ):
        rc, _, err, _ = pack_write(OUT=out)
        assert rc != 0 and why in err and not model.asked
    # a file that comes meanwhile stays, and the draft too
    target = pack_write.dir / "new.md"
    model.answers, model.meanwhile = [PLAN, GOOD], lambda: target.write_text("mine")
    rc, _, err, _ = pack_write(OUT=target)
    assert rc != 0 and target.read_text() == "mine"
    draft = err.split("The draft is ")[1].split()[0]
    assert forms.read("p", open(draft).read()).name == "ledger-1"
    # and a line like the header's, further down, is no name of a file
    given = {**GOOD, "prompts": [part(1, context="```yaml\npack: demo\n```"), part(2)]}
    model.answers, model.meanwhile = [PLAN, given], None
    rc, out, err, _ = pack_write()
    assert rc == 0 and out == f"{pack_write.dir}/ledger-1.md\n", err


@pytest.fixture
def on_host(tmp_path, monkeypatch):
    """A `uv` whose Python notes how it was started and what it can read, and drafts."""
    seen, bin_dir = tmp_path / "seen", tmp_path / "bin"
    bin_dir.mkdir()
    python = f"""#!/bin/bash
{{ echo "RUNS $*"; for a in "$@"; do case "$a" in --checkout=*) cd "${{a#*=}}" 2> /dev/null &&
  find . ! -type d | sort | sed "s/^/HAS /" && head -c 60 link 2> /dev/null; python3 -c \
  'import os; print("MODE %o" % (os.stat(".").st_mode & 0o777))'; esac; done
  env | grep -E "^(FORGEJO|DATABASE|HOSTED|NO_PROXY|PACK_)"; echo "TAR $(wc -c)"; }} > {seen}
printf 'pack: ledger-1\\n'
"""
    (tmp_path / "python").write_text(python)
    (bin_dir / "uv").write_text(
        f"#!/bin/bash\nmkdir -p $UV_PROJECT_ENVIRONMENT/bin\n"
        f"install -m 755 {tmp_path}/python $UV_PROJECT_ENVIRONMENT/bin/python\n")  # fmt: skip
    (bin_dir / "uv").chmod(0o755)
    for name in ("HOSTED_ENGINES", "FORGEJO_REPO", "FORGEJO_OWNER", "FORGEJO_URL", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))
    return lambda: seen.read_text() if seen.exists() else ""


@pytest.mark.parametrize("on, asked, writes", [
    ("claude", "", "claude"), ("codex", "", "codex"), ("codex, Claude", "", "claude"),
    ("claude,codex", "codex", "codex"), ("claude", "CLAUDE", "claude"),
    ("claude", "local", ""), ("claude", "codex", ""), ("", "", ""), ("", "claude", ""),
])  # fmt: skip
def test_a_hosted_engine_writes_on_this_machine_when_it_is_on(
        pack_write, model, on_host, monkeypatch, on, asked, writes):  # fmt: skip
    (pack_write.root / "link").symlink_to("/etc/passwd")
    (pack_write.root / ".gitattributes").write_text("docs export-ignore\n")
    subprocess.run(["git", "add", "-A"], cwd=pack_write.root, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                    "-qm", "y"], cwd=pack_write.root, check=True)  # fmt: skip
    (pack_write.root / "not-committed").write_text("mine")
    monkeypatch.setenv("HOSTED_ENGINES", on)
    model.answers = [PLAN, GOOD]
    rc, out, err, calls = pack_write(ENGINE=asked or None)
    said = on_host()
    if not writes:  # in the image, which is told of no hosted engine
        assert said == "" and "HOSTED_ENGINES" not in calls
        assert (rc, "is not turned on here" in err) == ((2, True) if asked in ("claude", "codex") else (0, False))  # fmt: skip
        return
    assert (rc, out) == (0, f"{pack_write.dir}/ledger-1.md\n"), err
    assert f"RUNS -m agent.packs write --engine={writes} --checkout=" in said
    assert "agent.packs" not in calls  # nothing in the image
    has = {line[6:] for line in said.splitlines() if line.startswith("HAS ")}
    assert set(FILES) | {"link", ".gitattributes"} == has  # the last commit, all of it
    assert "root:" not in said and "/etc/passwd" in said  # a link is its text
    assert f"HOSTED_ENGINES={on}" in said and "@localhost:5432/swarm" in said
    assert "NO_PROXY=" in said and "PACK_FILES=" in said and "TAR 0" not in said
    assert not list((pack_write.root.parent / "tmp").glob("tmp.*"))  # the copy is gone


def test_a_hosted_engine_reads_the_active_repository(pack_write, on_host, monkeypatch):
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    rc, _, err, _ = pack_write(REPO=None)
    said = on_host()
    assert rc == 0, err
    assert "write --active --engine=claude --checkout=" in said and "HAS " not in said
    assert "FORGEJO_URL=http://localhost:3000" in said and "FORGEJO_REPO=" in said
    clones = []
    monkeypatch.setattr("agent.packs.registry.Repository.active", lambda to="": clones.append(to))
    check.taken(SimpleNamespace(files=[__file__], repo="", active=True, checkout="/a/b"))
    check.taken(SimpleNamespace(files=[__file__], repo="", active=True))
    assert clones == ["/a/b", ""]


def test_make_pack_write_names_the_repository_by_its_remote(pack_write, model):
    subprocess.run(["git", "remote", "add", "origin", "https://git.example/acme/ledger-app.git"],
                   cwd=pack_write.root, check=True)  # fmt: skip
    model.answers = [PLAN, GOOD]
    rc, out, err, calls = pack_write(REPO=pack_write.root / "docs", ENGINE="local")
    assert rc == 0 and "\nrepository: ledger-app\n" in open(out.strip()).read(), err
    assert "<--engine=local>" in calls and "<AIDER_MODEL=" in calls
    assert "<--active>" not in calls and "<--active>" in pack_write(REPO=None)[3]


@pytest.mark.skipif(not os.environ.get("REQUIRE_POSTGRES"), reason="needs Postgres")
async def test_the_packs_that_were_given_count(monkeypatch):
    import asyncpg

    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        with open(os.path.join(ROOT, "db", "schema.sql")) as f:
            await conn.execute(f.read())
        text = drafted(GOOD)[0]
        await conn.execute("DELETE FROM packs WHERE repo IN ('swarm/app', 'swarm/app2')")
        await conn.execute("INSERT INTO packs(repo, name, program, number, path, text) VALUES "
                           "('swarm/app', 'Ledger-1', 'ledger', 1, 'p.md', $1), "
                           "('swarm/app2', 'o', 'ledger', 7, 'p.md', $1)", text)  # fmt: skip
        assert [(p.name, p.number) for p in await write._given("app")] == [("Ledger-1", 1)]
        assert [p.name for p in await write._given("swarm/app")] == ["Ledger-1"]
    finally:
        await conn.execute("DELETE FROM packs WHERE repo IN ('swarm/app', 'swarm/app2')")
        await conn.close()


# --- what the third reader found ----------------------------------------------------------


@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    """`python -m agent.packs write` on a checkout, with a stand-in for the writer."""

    def run(*answers, files=FILES, beside=None, given=(), name="ledger.md", spec=SPEC, plan=PLAN):
        root, writer = committed(tmp_path / "app", files), Writer(plan, *answers)
        monkeypatch.setattr(write, "strongest", lambda *_: ("w", writer))

        async def were_given(repository):
            return [forms.read(path, text) for path, text in given]

        monkeypatch.setattr(write, "_given", were_given)
        (tmp_path / "plans").mkdir(exist_ok=True)
        paths = []
        for path, text in {name: spec, **(beside or {})}.items():
            paths.append(str(tmp_path / "plans" / path))
            (tmp_path / "plans" / path).write_text(text)
        code = write.main([*paths, "--repo", str(root)])
        out, err = capsys.readouterr()
        return SimpleNamespace(code=code, out=out, err=err, asked=[a for a, _ in writer.asked],
                               pack=forms.read("p.md", out))  # fmt: skip

    return run


def test_the_registries_beside_the_plan_bind_and_the_check_agrees(pack_write, model):
    docs = pack_write.root / "docs"
    committed(pack_write.root, {
        "docs/decisions.md": "## ADR-0001: Postgres is the only store\n\nYes.\n",
        "docs/invariants.md": "**INV-001: No amount is ever a float.** Cents only.\n\n**INV-2: Two sides.** Always.\n",
        "docs/ledger.md": SPEC, "docs/adr/ledger.md": SPEC})  # fmt: skip
    drafts = {**GOOD, "prompts": [part(1), part(2, constraints=["INV-2"])]}
    for plan in (docs / "ledger.md", docs / "adr" / "ledger.md"):
        model.asked, model.answers = [], [PLAN, drafts]
        rc, out, err, _ = pack_write(SPEC=plan)
        assert (rc, out) == (0, f"{plan.parent}/ledger-1.md\n"), err
        asked = model.asked[0]["messages"][0]["content"]
        assert "INV-001 — " in asked and "ADR-0001 — Postgres is the only store" in asked
        assert "assigns ADR-0005" in err  # the number after docs/adr/0004-money.md
        rc, out, err, _ = pack_write("pack-check", FILE=out.strip())
        assert rc == 0 and "1 pack, 2 prompts, no problem" in out, out + err


def checked(tmp_path, text, capsys):
    """What `make pack-check` says of a draft and the checkout of `command`."""
    (tmp_path / "draft.md").write_text(text)
    code = check.main([str(tmp_path / "draft.md"), "--repo", str(tmp_path / "app")])
    return code, capsys.readouterr().out


def test_a_pack_beside_the_plan_defines_no_rule(command, tmp_path, capsys):
    """One is what has `pack:` in its header, here as in the check."""
    text = "---\npack: old\nadrs:\n  ADR-0008: X\n---\n\n## Prompt 1 — x\n\n### Context\n\n- INV-009: Never.\n"
    draft = {**GOOD, "prompts": [part(1, constraints=["ADR-0009"]), part(2, constraints=[])]}
    done = command(draft, files={**FILES, "docs/old.md": text}, beside={"old.md": text})
    assert done.code == 0 and "INV-009" not in done.asked[0] and "INV-001" in done.asked[0]
    assert list(done.pack.adrs) == ["ADR-0009"]
    # without it the file defines a rule, and its ADR numbers are taken all the same
    text = text.replace("pack: old\n", "")
    draft["prompts"][1] = part(2, constraints=["INV-009"])
    done = command(draft, files={"docs/old.md": text}, beside={"old.md": text})
    assert done.code == 0 and "INV-009 — Never." in done.asked[0]
    assert list(done.pack.adrs) == ["ADR-0009"]
    assert checked(tmp_path, done.out, capsys)[0] == 0


@pytest.mark.parametrize("head", [
    "adr: 4", "adr: ADR-0004", "adrs: [ADR-0004]", "gates: none", "form: madr"])  # fmt: skip
def test_a_registry_is_no_pack_however_it_is_written(command, tmp_path, capsys, head):
    registries = {
        "invariants.md": "# Rules\n\n**INV-001: No amount is ever a float.** Cents only.\n\n"
                         "**INV-002: Every posting has two sides.** Always.\n",
        "decisions.md": "**ADR-001 — Postgres is the only store.** Yes.\n\n"
                        "**ADR-002 — Statements are files.** Yes.\n",
        "0004-money.md": f"---\n{head}\n---\n\n# Money is an integer of cents\n\nAlways.\n"}  # fmt: skip
    files = {("docs/adr/" if name[0] == "0" else "docs/") + name: text
             for name, text in registries.items()}  # fmt: skip
    named = ["INV-001", "INV-002", "ADR-0004", "ADR-0005"]
    done = command({**GOOD, "prompts": [part(1, constraints=named), part(2)]},
                   files={**FILES, **files}, beside=registries)  # fmt: skip
    assert done.code == 0 and list(done.pack.adrs) == ["ADR-0005"], done.err
    assert "ADR-001 — Postgres is the only store" in done.asked[0]
    code, out = checked(tmp_path, done.out, capsys)
    assert code == 0 and "no problem" in out, out


@pytest.mark.parametrize("said", [
    "No new decisions", "None required", "Not applicable", "None needed.", "n/a", "N.A.",
    "TBD", "—", "(none)", "None for now", "No architectural changes: the profile stays",
    "There are no decisions in this plan", "No new decision records", "Keine Architekturänderungen",
    "There are no architecture decisions in this pack", "None: the plan only follows ADR-0004",
        "None. The plan renames a file", "None - it renames a file",
    "To be determined", "keine", "Keine neuen Entscheidungen",
    "Keine Architekturentscheidung nötig",
    "Entfällt", "Nicht erforderlich", "Es werden keine Entscheidungen getroffen",
    "aucune décision"])  # fmt: skip
def test_words_that_say_there_is_none_are_no_decision(said):
    text, found, writer, told = drafted(
        {**GOOD, "prompts": [part(1, constraints=["INV-001"]), part(2, constraints=[])]},
        plan={**PLAN, "decisions": [said]},
    )
    assert found == [] and "adrs:" not in text and "assigns no ADR number" in writer.asked[1][0]
    assert told[1] == f"left out as no decision: {said}"


def test_a_name_beside_the_words_for_none_is_not_lost():
    nothing = {**GOOD, "prompts": [part(1, constraints=["No new rules"]), part(2)]}
    text, found, *_ = drafted(nothing)
    assert found == [] and forms.read("p", text).prompts[0].constraints == []
    for change, says in (
        (
            {"constraints": ["None: INV-001 binds it"]},
            "constraints None: INV-001 binds it are read as",
        ),
        (
            {"tests": ["No new test, tests/test_a.py::test_1 stays"]},
            "names no exact test: `No new test,",
        ),
    ):
        _, found, writer, _ = drafted({**GOOD, "prompts": [part(1, **change), part(2)]}, GOOD)
        assert found == [] and says in writer.asked[2][0]


def test_the_title_of_a_test_is_a_test_whatever_it_says():
    for tests in (['"no changes"', '"adds up"'], ['"nothing changes"'], ['`"no rules apply"`']):
        text, found, *_ = drafted({**GOOD, "prompts": [part(1, tests=tests), part(2)]})
        read = [t.name for t in forms.read("p", text).prompts[0].tests]
        assert found == [] and read == [name.strip("`") for name in tests]


@pytest.mark.parametrize("said", [
    "No floats for money", "None of the workers writes to the ledger", "Not a microservice",
    "No ORM",
    "Nothing is deleted, rows are closed", "Kein ORM", "The plan is a table",
    "New decisions go to docs/adr",
    "No. 1: One ledger", "(Postgres) is the store",
    "No changes to existing records: a correction is a new entry", "No changes to existing records",
    "Not now: several currencies", "No gate changes: the profile stays", "No plan changes",
    "Nicht jetzt: mehrere Währungen", "Keine Änderungen an alten Buchungen"])  # fmt: skip
def test_a_decision_against_something_is_one(said):
    text, found, *_ = drafted(GOOD, plan={**PLAN, "decisions": [said, said]})
    assert found == [] and list(forms.read("p", text).adrs.values())[0][0] == said
    assert list(forms.read("p", text).adrs) == ["ADR-0005"]


@pytest.mark.parametrize("said, new", [
    ("ADR-0004: Money is an integer of cents", ""), ("ADR-4 — Money is integer cents", ""),
    ("ADR-0004: see above", ""), ("ADR-0004 (decided already)", ""), ("money is an integer of cents.", ""), ("Follow ADR-0004", ""), ("INV-001: No float", ""),
    ("ADR-0009: Money is an integer of cents", ""), ("Money is an integer of cents (ADR-0004)", ""),
    # a small writer counts from 1, whatever numbers there are
    ("ADR-0004: One table per tenant", "One table per tenant"),
    ("INV-009: One table per tenant", "One table per tenant"),
    # in doubt it is new
    ("ADR-4 — Amounts are integer cents", "Amounts are integer cents"),
    ("ADR-0004: Money is a decimal, no longer an integer of cents",
     "Money is a decimal, no longer an integer of cents"),
    ("Replace ADR-0004, integer cents, by decimals",
     "Replace ADR-0004, integer cents, by decimals")])  # fmt: skip
def test_what_is_decided_already_gets_no_new_number(said, new):
    known = "INV-001" if said.startswith("INV-001") else "ADR-0004"
    draft = {
        **GOOD,
        "prompts": [part(1, constraints=["ADR-0005" if new else known]), part(2, constraints=[])],
    }
    text, found, writer, told = drafted(draft, plan={**PLAN, "decisions": [said]})
    pack = forms.read("p.md", text)
    assert found == [] and [title for title, _ in pack.adrs.values()] == ([new] if new else [])
    if not new:
        assert told[:2] == [f"2 prompts, {known} is decided already",
                            f"left out, {known} says it already: {said}"]  # fmt: skip
        assert (
            f"each is a constraint, by this ID, of\nthe prompts it binds: {known}."
            in writer.asked[1][0]
        )
    assert "is decided already: it is not listed again" in writer.asked[0][0]


@pytest.mark.parametrize("said, known", [
    ("ADR-0001: One ledger table per tenant", ""), ("ADR-0001: Record architecture decisions", "ADR-1"),
    ("ADR-1: Architecture tests are required", ""), ("ADR-0001: Records are kept", ""), ("Follow ADR-0001", "ADR-1"),
    ("ADR-0002: Postgres row level security separates the tenants", ""), ("ADR-0002: Use Postgres", "ADR-2"),
    ("ADR-0003: Floats for money", ""), ("ADR-0003: No floats", "ADR-3"),
    ("ADR-0004: Postgres for tests", ""), ("ADR-0004: SQLite for the ledger, Postgres for tests", ""),
])  # fmt: skip
def test_the_number_of_an_existing_decision_loses_no_new_one(said, known):
    """A small writer counts from 1, where adr-tools has put a decision about decisions."""
    titles = ["Record architecture decisions", "Use Postgres", "No floats for money",
              "Postgres for the ledger, SQLite for tests"]  # fmt: skip
    files = {f"doc/adr/000{i}-x.md": f"# {i}. {title}\n\n## Decision\n\nYes.\n"
             for i, title in enumerate(titles, 1)}  # fmt: skip
    around = write.setting("l.md", SPEC, Repository("a", files, files.__getitem__), [])
    plan = write.outline(SPEC, around, Writer({**PLAN, "decisions": [said]}))
    title = said.partition(": ")[2]
    assert (plan["decided"], plan["adrs"]) == (
        ([known], {}) if known else ([], {"ADR-0005": title})
    )


def test_one_command_is_one_task_to_the_owner_s_limits(machine, monkeypatch):
    from agent.hosted import session

    seen = []

    async def run(engine, prompt, cwd, *, task_id, allow, **kw):
        seen.append((task_id, allow))
        allow.turns -= 150
        return session.Answer("", {"x": 1}, None, 1, 1, 150, "ok")

    monkeypatch.setattr(session, "run", run)
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    monkeypatch.setenv("HOSTED_MAX_TURNS", "200")
    for _ in range(2):
        ask = write.strongest("", "/x")[1]
        ask("q", write.OUTLINE), ask("q", write.OUTLINE)
    ids = [task for task, _ in seen]
    assert ids[0] == ids[1] != ids[2] == ids[3] and uuid.UUID(ids[0])
    assert seen[0][1] is seen[1][1] and seen[1][1].turns == -100
    monkeypatch.setenv("HOSTED_MAX_TURNS", "many")
    with pytest.raises(write.NoDraft, match="HOSTED_MAX_TURNS=many"):
        write.strongest("", "/x")[1]("q", write.OUTLINE)


def versioned(adrs="ADR-0005: One", gates='["fast"]', number=1, name="ledger-1"):
    return (f"---\npack: {name}\nprogram: ledger\nnumber: {number}\n"
            f"adrs:\n  {adrs}\ngates: {gates}\n---\n\n"
            "## Prompt 1 — x\n")  # fmt: skip


def test_the_numbers_of_every_version_of_a_pack_are_taken(command):
    old, new = versioned(), versioned("ADR-0005: One\n  ADR-0006: Two", '["fast", "e2e"]', 3)
    plan = {**PLAN, "decisions": ["Three"]}
    draft = {
        **GOOD,
        "prompts": [part(1, constraints=["ADR-0007"]), part(2, constraints=["ADR-0005"])],
    }
    for given in ({"given": [("a.md", old)], "beside": {"ledger-1.md": new}},
                  {"beside": {"a.md": old, "b.md": new}},
                  {"beside": {"a.md": old},
                   "files": {**FILES, "docs/packs/ledger-1.md": new}}):  # fmt: skip
        done = command(draft, plan=plan, **given)
        assert (done.code, done.pack.number, list(done.pack.adrs)) == (0, 4, ["ADR-0007"]), done.err
        # and `make pack-check` finds nothing in it beside either version
        for version in (old, new):
            both = [forms.read("ledger-1.md", version), forms.read("p.md", done.out)]
            write.program.check(both, repository())
            assert both[1].problems == []
    # what was given to `make pack` says what the program's pack 1 is
    first = versioned().replace("— x", "— given")
    done = command(draft, plan=plan, given=[("a.md", first)], beside={"ledger-1.md": new})
    assert "- pack 1 `ledger-1`: given" in done.asked[0] and "`ledger-1`: x" not in done.asked[0]


def test_a_pack_in_the_repository_whose_header_is_broken_has_numbers_too(command):
    broken = "---\npack: ledger-1\nadrs: [\n---\nADR-0020\n"
    prompts = [part(1, constraints=["ADR-0021"]), part(2, constraints=[])]
    done = command({**GOOD, "prompts": prompts},
                   files={**FILES, "docs/packs/ledger-1.md": broken})  # fmt: skip
    assert done.code == 0 and list(done.pack.adrs) == ["ADR-0021"], done.err


def test_neither_a_refused_draft_nor_another_plan_is_a_pack(command):
    refused = write.marked(versioned("ADR-0005: One\n  ADR-0006: Two"), ["x"])
    other = "---\nprogram: ledger\nnumber: 2\n---\n\n# Two\n\n## Goals\n\nx\n\n## Non-goals\n\ny\n"
    done = command(GOOD, files={**FILES, "docs/ledger-1.md": refused, "docs/two.md": other},
                   beside={"ledger-1.md": refused, "phase2.md": other})  # fmt: skip
    assert (done.code, done.pack.number, list(done.pack.adrs)) == (0, 1, ["ADR-0005"]), done.err
    assert "Earlier packs of this program:\nnone" in done.asked[0]
    assert done.err.count("it counts for no pack") == 1
    # a plain pack says so itself
    packs, _ = write.beside(
        [("p.md", other.replace("number", "form: plain\nnumber").encode())], print
    )
    assert [p.number for p in packs] == [2]


ROWS = {
    "headings": "## P1 — A report a day\n\nOne.\n\n## P2 — Export to CSV\n\nTwo.\n",
    "rows": "**M1: A report a day.** One.\n\n**M2: Export to CSV.** Two.\n",
    "six parts": "# Export to CSV\n\n## Goal\n\nx\n\n## You will need\n\nx\n\n## Steps\n\nx\n\n## Expected\n\nx\n",
}


@pytest.mark.parametrize("form", ROWS)
@pytest.mark.parametrize("number", ["", "number: 1\n"])
def test_a_plan_with_a_program_is_no_pack_of_it(command, form, number):
    plan = f"---\nprogram: ledger\n{number}---\n\n{ROWS[form]}"
    draft = {**GOOD, "prompts": [part(1), part(2)]}
    # the plan as it is committed, and another one in the repository and beside it
    done = command(draft, name="reports.md", spec=plan, beside={"other.md": plan + "\nMore.\n"},
                   files={**FILES, "docs/plans/reports.md": plan, "docs/x.md": plan + "\nx\n"})  # fmt: skip
    assert (done.code, done.pack.name) == (0, "ledger-1"), done.err
    assert "Earlier packs of this program:\nnone" in done.asked[0]


def test_the_plan_is_no_earlier_pack_though_it_looks_like_one(command):
    plan = "---\nprogram: ledger\nnumber: 1\n---\n\n**P1 · A report.** Print it. *Accept:* it is on paper.\n"
    files = {**FILES, "docs/ledger.md": plan}
    repo = Repository("swarm/app", files, files.__getitem__)
    # as another file it is a pack: it says what its row is accepted by
    assert [p.number for p in write.kept(repo, "/w/app/docs/other.md", SPEC)[0]] == [1]
    assert write.kept(repo, "/w/copy.md", plan)[0] == []
    # nor is what was committed of the plan before it was changed
    done = command(GOOD, spec=f"{plan}\nMore.\n", files={**FILES, "ledger.md": plan})
    assert (done.code, done.pack.name) == (0, "ledger-1"), done.err
    files["docs/ledger.md"] = plan.replace("number: 1", "pack: ledger-1")
    assert write.kept(repo, "/w/app/docs/ledger.md", SPEC)[0][0].name == "ledger-1"


# --- the window -------------------------------------------------------------------------


def test_a_question_longer_than_the_window_is_seen_whatever_the_language(model):
    def answered(read, wrote=100):
        return {"choices": [{"message": {"content": '{"a": 1}'}}],
                "usage": {"prompt_tokens": read, "completion_tokens": wrote}}  # fmt: skip

    ask = write._chat(model.url, "m", window=lambda: 16384)
    # 8194: what Ollama leaves of a longer question; 8204: with a `num_keep` of 24
    for read in (16384, 17000, 8192, 8194, 8195, 8204):
        model.answers = [answered(read)]
        with pytest.raises(
            write.NoDraft, match=f"read only {read} tokens .* its window is 16384.*OLLAMA_CONTEXT"
        ):
            ask("q" * 20000, {})
    # with the answer it is more than the window: the beginning of the plan was dropped
    model.answers = [answered(12000, 4384)]
    with pytest.raises(write.NoDraft, match="answer of m was cut off at its window"):
        ask("q" * 20000, {})
    # a question it read, though it has many characters to a token
    for read in (8100, 8300, 12000):
        model.answers = [answered(read)]
        assert ask("q" * 80000, {}) == {"a": 1}


def test_the_window_is_what_ollama_loaded_the_model_with(model, monkeypatch):
    monkeypatch.setenv("OLLAMA_API_BASE", model.url)
    monkeypatch.setenv("AIDER_MODEL", "ollama/Some/model")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "4096")
    model.loaded = [{"name": "other:latest", "context_length": 5},
                    {"name": "some/model:latest", "context_length": 32768}]  # fmt: skip
    assert write._window("Some/model") == 32768
    for loaded in ([], [{"name": "some/model:latest"}], model.loaded[:1]):
        model.loaded = loaded
        assert write._window("Some/model") == 4096
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "")
    assert write._window("Some/model") == 0
    # it is asked for the agents' own model when Ollama serves it, and for no other
    monkeypatch.setattr(write, "_window", lambda name: 4096)
    monkeypatch.setenv("OPENAI_API_BASE", f"{model.url}/v1")
    cut = {"choices": [{"message": {"content": '{"a": 1}'}}], "usage": {"prompt_tokens": 5000}}
    for name, says in (("ollama/m", "its window is 4096"), ("openai/m", "")):
        monkeypatch.setenv("AIDER_MODEL", name)
        model.answers = [cut]
        if says:
            with pytest.raises(write.NoDraft, match=says):
                write.local()[1]("q" * 9000, {})
        else:
            assert write.local()[1]("q" * 9000, {}) == {"a": 1}


# --- the program ------------------------------------------------------------------------


@pytest.mark.parametrize("name, spec, program", [
    ("phase-two.md", "---\nproduct: Acme Shop\nprogram: ledger\n---\n# x\n", "ledger"),
    ("phase-two.md", "---\nproduct: Acme Shop\n---\n# x\n", "acme-shop"),
    ("phase-two.md", "# x\n\n```yaml\nprogram: demo\n```\n", "phase-two"),
    ("phase-two.md", "---\nprogram:\ntags: [a]\n---\n# x\n", "phase-two"),
    ("phase-two.md", "---\n\nA rule above, a rule below.\n\n---\n# x\n", "phase-two"),
    ("phase-two.md", "---\n\n**Plan** - *draft*\n\nBook it.\n\n---\n\nMore\n", "phase-two"),
    ("phase-two.md", "---\n# Ledger\nBook: every: movement\n\nMore text.\n", "phase-two"),
    ("phase-two.md", "---\n# Ledger\n\nProduct: the shop\n", "phase-two"),
    ("phase-two.md", "---\ntitle: Ledger: phase two\n---\n# x\n", "phase-two"),
    ("x.md", "---\nprogram: customer-notification-preferences-center-v2\n---\n",
     "customer-notification-preferences-center-v2"),
])  # fmt: skip
def test_the_program_is_the_front_matter_s_else_the_file_s(name, spec, program):
    around = write.setting(name, spec, repository(), [])
    assert around.program == program == forms.slug(program)


@pytest.mark.parametrize("name, spec, why", [
    ("phase-two.md", "---\ntitle: Ledger: phase two\nprogram: ledger\n---\n",
     "phase-two.md:2: .* not valid YAML"),
    ("phase-two.md", "---\ntags:\n  - a\nprogram: ledger\n\n# Ledger\n\nBook it.\n",
     "phase-two.md:1: .* its second --- is missing"),
    ("план.md", SPEC, "`план` as a program's name is without letters from a to z"),
    ("отчёт-2.md", SPEC, "say `program: <name>` at the top of отчёт-2.md"),
    (f"{'customer-notification-' * 3}email.md", SPEC, "is too long"),
    ("p.md", f"---\nprogram: {'x' * 63}\n---\n", "is too long"),
])  # fmt: skip
def test_a_name_that_would_be_cut_or_lost_is_refused(name, spec, why):
    with pytest.raises(write.NoDraft, match=why):
        write.setting(name, spec, repository(), [])


# --- answers that cannot be used -----------------------------------------------------------


def test_the_answer_is_found_whatever_stands_around_it():
    whole = json.dumps(GOOD)
    for text in (f"Here is the pack in the form {{title, prompts}}:\n{whole}",
                 f"I think {{maybe}} so</think>{whole}",
                 f'As {{}} or {{"prompts": []}}, no:\n```json\n{whole}\n```\nDone {{x}}.',
                 whole.replace("Read it.", "Read\nit.")
                 .replace("Read it.", "Read\\nit.")):  # fmt: skip
        assert write.from_text(text)["prompts"] == GOOD["prompts"], text
    for text, why in (
        (whole[:-1] + ",}", "JSON of the answer is broken, .*: `"),
        (f"In the form {{}}: {whole[:-1]},}}", "is broken"),
        (whole[:-30], "broken, Unterminated string|cut off in the middle"),
        ('{"prompts": [', "cut off in the middle"),
        ('{"a":' + "[" * 200_000, "nested too deeply"),
        ("I cannot do that.", "no JSON object"),
        ("", "no JSON object"),
    ):
        with pytest.raises(write.Unread, match=why):
            write.from_text(text)


def answering(*answers):
    """A writer of texts; an exception among them is raised."""
    left, asked = list(answers), []

    def ask(prompt, schema):
        asked.append(prompt)
        if isinstance(left[0], Exception):
            raise left.pop(0)
        return write.from_text(left.pop(0) if isinstance(left[0], str) else json.dumps(left.pop(0)))

    ask.asked = asked
    return ask


def test_an_answer_that_cannot_be_read_is_one_of_the_rounds():
    around, broken = write.setting("ledger.md", SPEC, repository(), []), '{"prompts": [,]}'
    bad = {**GOOD, "prompts": [part(1, constraints=["INV-404"]), part(2)]}
    said = []
    # at the outline, and at a draft
    ask = answering(broken, PLAN, broken, GOOD)
    text, found = write.write("ledger.md", SPEC, around, ask, said.append)
    assert found == [] and said[-1] == "draft 3 of at most 3: the check finds nothing"
    assert "The JSON of" not in ask.asked[2] and ask.asked[1].startswith(ask.asked[0])
    assert "# Your last answer" in ask.asked[1] and '`{"prompts": [,]}`' in ask.asked[1]
    assert ask.asked[3].startswith(ask.asked[2]) and "Your last answer" not in ask.asked[2]
    assert "is one of the 3 rounds: the JSON of the answer is broken" in said[0]
    # what the check found in the draft before it is asked again with it
    ask = answering(PLAN, bad, broken, GOOD)
    assert write.write("ledger.md", SPEC, around, ask)[1] == []
    assert "INV-404 resolves to nothing" in ask.asked[3] and "Your last answer" in ask.asked[3]
    # no more than the rounds there are, and the last draft is not lost
    ask = answering(PLAN, bad, broken, broken, GOOD)
    text, found = write.write("ledger.md", SPEC, around, ask)
    assert "INV-404" in text and "draft 3 did not come, this is the one before it" in found[1]
    for answers, times in (
        ([PLAN, *[broken] * 9], 4),
        ([broken] * 9, 3),
        ([{"prompts": []}] * 9, 3),
    ):
        ask = answering(*answers)
        with pytest.raises(write.Unread):
            write.write("ledger.md", SPEC, around, ask)
        assert len(ask.asked) == times


def test_a_hosted_engine_that_failed_is_asked_again_and_one_at_a_limit_is_not(machine, monkeypatch):
    from agent.hosted import session

    outcomes = ["failed", "stopped: HOSTED_TASK_USD"]

    async def run(*a, **kw):
        return session.Answer("not in the form", None, None, 1, 1, 1, outcomes.pop(0))

    monkeypatch.setattr(session, "run", run)
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    ask = write.strongest("", "/x")[1]
    with pytest.raises(write.Unread, match="failed.: not in the form"):
        ask("q", write.OUTLINE)
    with pytest.raises(write.NoDraft, match="stopped: HOSTED_TASK_USD") as err:
        ask("q", write.OUTLINE)
    assert not isinstance(err.value, write.Unread)


@pytest.mark.parametrize("change, says", [
    ({"steps": [{"step": 1, "action": "Write `src/a.py`"}]},
     "entry 1 of `steps` of entry 1 of `prompts` of the draft is {"),
    ({"context": ["The app.", "It has."]},
     '`context` of entry 1 of `prompts` of the draft is ["The app."'),
    ({"objective": {"text": "It does."}}, "and plain text belongs there"),
    ({"context": True}, "is true, and plain text"),
    ({"tests": {"a": 1}}, "and a list belongs there"), ({"title": 5}, "is 5, and plain text"),
])  # fmt: skip
def test_what_is_of_another_type_than_asked_goes_back(change, says):
    text, found, writer, _ = drafted({**GOOD, "prompts": [part(1, **change), part(2)]}, GOOD)
    assert found == [] and says in writer.asked[2][0].split("# What the check found")[1]


def test_types_count_in_the_outline_and_one_text_is_as_good_as_a_list_of_one():
    plan = {**PLAN, "prompts": [{"title": {"text": "x"}, "objective": "y"}]}
    draft = {**GOOD, "prompts": [part(1, constraints="ADR-0005"), part(2)]}
    _, found, writer, _ = drafted(PLAN, draft, plan=plan)
    assert (
        found == [] and "`title` of entry 1 of `prompts` of the answer is {" in writer.asked[1][0]
    )


def test_a_prompt_that_is_there_twice_goes_back():
    twice = {**GOOD, "prompts": [part(1), part(1)]}
    _, found, writer, _ = drafted(twice, GOOD)
    assert found == [] and "prompt 2 is prompt 1 once more" in writer.asked[2][0]
    plan = {**PLAN, "prompts": [*PLAN["prompts"], PLAN["prompts"][0], None]}
    assert drafted(GOOD, plan=plan)[1] == []  # in the outline it is left out


@pytest.mark.parametrize("bad", ["\x00", "\x1b", "\x7f", "\x9f", "\ufffe"])
def test_a_control_character_spoils_no_header(bad):
    given = {**GOOD, "prompts": [part(1, title=f"a{bad}b", context=f"a{bad}b"), part(2)]}
    plan = {**PLAN, "title": f"The{bad} ledger", "decisions": [f"One{bad} ledger"]}
    text, found, writer, _ = drafted(given, plan=plan)
    pack = forms.read("p.md", text)
    assert found == [] and len(writer.asked) == 2 and bad not in text
    assert (pack.title, pack.adrs["ADR-0005"][0], pack.prompts[0].title) == (
        "The ledger",
        "One ledger",
        "ab",
    )


def test_no_finding_ends_the_comment_of_a_refused_draft():
    for line in ("a --> b", "a ---> b", "a -----> b"):
        text = write.marked(drafted(GOOD)[0], [line])
        assert (
            text.count("-->") == 1
            and text.endswith("\n-->\n")
            and forms.read("p", text).problems == []
        )


# --- what the writer is told, and what is compared -----------------------------------------


@pytest.mark.parametrize("change, says", [
    ({"tests": ["tests/test_a.py::test_1 — it books"]}, "prompt 1: tests"),
    ({"gates": ["all"]}, "gate"),
    ({"title": "a #"}, "prompt 1: title a # are read as a"),
])  # fmt: skip
def test_tests_gates_and_titles_are_compared(change, says, monkeypatch):
    plan = {**PLAN, "prompts": [{"title": "a", "objective": "b"}, PLAN["prompts"][1]]}
    pack = forms.read("p.md", drafted(GOOD, plan=plan)[0])
    given = {**GOOD, "prompts": [part(1, **change), part(2)]}
    if "title" in change:
        pack.prompts[0].title = "a"
    assert any(says in line for line in write.misread(plan, given, pack))


def test_the_writer_is_told_what_binds_and_what_is_nearest():
    first = forms.read(
        "l.md", versioned().replace("gates:", "invariants:\n  INV-007: No row is deleted\ngates:")
    )
    files = {**FILES, **{f"src/x{i}.py": "" for i in range(200)}, "src/deep/er/ledger_owner.py": ""}
    around = write.setting("ledger.md", SPEC, Repository("a/b", files, lambda p: files[p]), [first])
    seen = write._seen(around, SPEC)
    assert "INV-007 — No row is deleted (assigned by pack ledger-1)" in seen
    assert "src/deep/er/ledger_owner.py" in seen and "… and 56 more" in seen


def test_the_gates_are_the_profile_s_that_are_there():
    def gates(profile):
        files = {**FILES, ".swarm/checks.toml": profile}
        return write.setting("l.md", SPEC, Repository("a/b", files, files.__getitem__), []).gates

    assert gates('[[types]]\nrun = ["mypy"]\n') == ["types"]
    assert gates("[[fast") == gates("name = 1\n") == ["fast", "full"]


def test_what_the_check_notes_is_said():
    rule = "# ADR-0004: Money is an integer of cents\n\nStatus: superseded by ADR-0002\n"
    files = {**FILES, "docs/adr/0004-money.md": rule}
    given = {**GOOD, "prompts": [part(1, constraints=["ADR-0004", "ADR-0005"]), part(2)]}
    _, found, _, said = drafted(given, repo=Repository("a/b", files, files.__getitem__))
    assert found == [] and any(s.startswith("note: ADR-0004 may bind no more") for s in said)


# --- the file ----------------------------------------------------------------------------


def test_half_a_pack_does_not_stay(pack_write, model, tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    full = tmp_path / "bin" / "cat"  # a disk that is full after 20 bytes of the pack
    full.write_text('#!/bin/bash\ncase "$*" in */pack.md)'
                    ' head -c 20 "$1"; echo "No space left" >&2; exit 1 ;; esac\n'
                    'exec /bin/cat "$@"\n')  # fmt: skip
    full.chmod(0o755)
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", f"{full.parent}:{path}")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))  # where the draft stays
    model.answers = [PLAN, GOOD]
    rc, out, err, _ = pack_write()
    assert rc != 0 and out == "" and "No space left" in err and "cannot be written whole" in err
    assert [p.name for p in pack_write.dir.iterdir()] == ["ledger.md"]
    draft = err.split("The draft is ")[1].split()[0]
    assert forms.read("p", open(draft).read()).name == "ledger-1"
    monkeypatch.setenv("PATH", path)
    model.answers = [PLAN, GOOD]
    assert pack_write()[1] == f"{pack_write.dir}/ledger-1.md\n"


def test_of_two_runs_at_once_the_second_says_where_it_went(pack_write, model):
    first = pack_write.dir / "ledger-1.md"
    model.answers, model.meanwhile = [PLAN, GOOD], lambda: first.write_text("the other run's")
    rc, out, err, _ = pack_write()
    assert (rc, out) == (
        0,
        f"{pack_write.dir}/ledger-1-draft-2.md\n",
    ) and first.read_text() == "the other run's"
    assert (
        "ledger-1.md is there already. This one names itself ledger-1 too: keep one of them" in err
    )


def test_a_refused_draft_is_not_said_to_be_ready(pack_write, model):
    bad = {**GOOD, "prompts": [part(1, constraints=["INV-404"]), part(2)]}
    model.answers = [PLAN, bad, bad, bad]
    rc, _, err, _ = pack_write()
    assert rc != 0 and "make pack FILE=" not in err


def test_the_plan_is_no_pack_beside_itself(pack_write, model):
    plan = pack_write.dir / "ledger-1.md"  # what a pack of this program would be called
    plan.write_text(f"---\npack: ledger-1\nprogram: ledger\nnumber: 1\n---\n\n{SPEC}")
    model.answers = [PLAN, GOOD]
    rc, out, err, _ = pack_write(SPEC=plan)
    assert rc == 0 and "writes pack 1 of the program ledger" in err, err


def test_a_directory_with_too_many_notes_is_named(pack_write, model):
    notes = pack_write.dir / ("n" * 200)
    notes.mkdir()
    for i in range(500):
        (notes / f"{i:03}.md").touch()
    rc, _, err, _ = pack_write(OUT=notes)
    assert rc != 0 and "holds 501 Markdown files, too many" in err and not model.asked


def test_the_writer_in_the_image_has_the_settings_of_the_agents(
    pack_write, model, monkeypatch, tmp_path
):
    for name, value in (
        ("HEADROOM_ENABLED", "1"),
        ("FORGEJO_BASE_BRANCH", "trunk"),
        ("OLLAMA_CONTEXT_LENGTH", "16384"),
    ):
        monkeypatch.setenv(name, value)
    pack_write()
    monkeypatch.setenv("MODEL_SERVER", "host")
    first, second = pack_write()[3].split("<python>")[:2]
    for said in ("<HEADROOM_ENABLED=1>", "<FORGEJO_BASE_BRANCH=trunk>",
                 "<GATEWAY_URL=http://litellm:4000/v1>",
                 "<OLLAMA_API_BASE=http://ollama:11434>",
                 "<OLLAMA_CONTEXT_LENGTH=16384>"):  # fmt: skip
        assert said in first, said
    assert "<OLLAMA_CONTEXT_LENGTH=>" in second  # this machine's own Ollama is not started with it
    (tmp_path / "stopped").touch()
    asked = len(model.asked)
    rc, _, err, _ = pack_write()
    assert rc != 0 and "postgres is not running: make start" in err and len(model.asked) == asked


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write and read everywhere")
def test_what_cannot_be_written_or_read_is_known_before(pack_write, model):
    closed, note = pack_write.dir / "closed", pack_write.dir / "note.md"
    closed.mkdir(mode=0o500)
    rc, _, err, _ = pack_write(OUT=closed)
    assert rc != 0 and "cannot be written to" in err and not model.asked
    note.write_text("mine")
    note.chmod(0)
    model.answers = [PLAN, GOOD]
    assert pack_write()[0] == 0


def test_a_hosted_engine_is_known_by_all_its_names(pack_write, tmp_path, on_host, monkeypatch):
    from ingest import engine_route

    monkeypatch.setenv("HOSTED_ENGINES", "claude,codex")
    for name, engine in engine_route._NAMES.items():
        if engine in engine_route.HOSTED:
            (tmp_path / "seen").unlink(missing_ok=True)
            pack_write(ENGINE=name.title())
            assert f"write --engine={engine} --checkout=" in on_host(), name


def test_the_clone_a_hosted_engine_reads_holds_no_link(tmp_path, monkeypatch):
    root = committed(tmp_path / "app", FILES)
    (root / "up").symlink_to("../../..")
    (root / "src" / "passwd").symlink_to("/etc/passwd")
    subprocess.run(["git", "switch", "-qc", "integration"], cwd=root, check=True)
    committed(root, {})
    seen, copy_ = [], tmp_path / "copy"

    def ask(prompt, schema):
        seen.extend((p.is_symlink(), p.read_text()) for p in (copy_ / "up", copy_ / "src/passwd"))
        raise write.NoDraft("enough")

    clone = lambda to: Repository.cloned(f"file://{root}", "integration", "r", to=to)  # noqa: E731
    monkeypatch.setattr(Repository, "active", clone)
    monkeypatch.setattr(write, "strongest", lambda *_: ("w", ask))
    (tmp_path / "plan.md").write_text(SPEC)
    assert write.main([str(tmp_path / "plan.md"), "--active", f"--checkout={copy_}"]) == 2
    assert seen == [(False, "../../.."), (False, "/etc/passwd")]
    # a directory it did not make itself is left as it is
    given = ["--repo", str(root), "--active", f"--checkout={root}"]
    assert write.main([str(tmp_path / "plan.md"), *given]) == 2 and (root / "up").is_symlink()


def test_the_copy_of_a_checkout_for_a_hosted_engine_is_nobody_else_s(
    pack_write, on_host, monkeypatch
):
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    assert pack_write()[0] == 0 and "MODE 700" in on_host()
