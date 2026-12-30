# ruff: noqa: E501 - the packs and the texts are read across
"""Lane B, row B4: a pack is drafted from a plan (agent/packs/write.py), with a stand-in
for the writer. What the check finds goes back to it, at most three rounds."""

import copy
import http.server
import json
import os
import subprocess
import sys
import threading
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
        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.asked.append(asked)
            server.keys.append(self.headers["Authorization"])
            if server.meanwhile:
                server.meanwhile()
            answer = server.answers.pop(0)
            if not isinstance(answer, dict) or "choices" not in answer:
                answer = {"choices": [{"message": {"content": json.dumps(answer)}}]}
            body = json.dumps(answer).encode()
            self.send_response(server.code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.answers, server.asked, server.keys, server.code = [], [], [], 200
    server.meanwhile = None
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


@pytest.fixture
def pack_write(tmp_path, model):
    """make pack-write with a runtime that runs the image's Python here."""
    calls, runtime = tmp_path / "calls", tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
printf '<%s>' "$@" >> {calls}; echo >> {calls}
case "$1" in
  ps) echo id ;;
  run) while [ "$1" != python ]; do shift; done; shift; cd {ROOT} || exit 9
    export OLLAMA_API_BASE={model.url} GATEWAY_URL={model.url} OPENBAO_ADDR=http://127.0.0.1:9 AIDER_MODEL=ollama/m
    export DATABASE_URL="${{PACKS_DB:-postgres://x@127.0.0.1:9/x}}"
    exec {sys.executable} "$@" ;;
esac
""")
    runtime.chmod(0o755)
    root = tmp_path / "app"
    for path, text in FILES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["add", "-A"], [*me, "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=root, check=True)
    (tmp_path / "plans").mkdir()
    spec = tmp_path / "plans" / "ledger.md"
    spec.write_text(SPEC)

    def run(**given):
        given = {"SPEC": spec, "REPO": root, **given}
        done = subprocess.run(
            ["make", "--no-print-directory", f"RUNTIME={runtime}", "pack-write",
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
    assert [p.name for p in write.kept(repo)] == ["ledger-1"]
    assert write.setting("ledger.md", SPEC, repo, [other]).adr == 10
    around = write.setting("ledger.md", SPEC, repo, [other, *write.kept(repo)])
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
    assert len(name) <= 40 and name.startswith("ledger.v2-x") and not name.endswith("-")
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
    skeleton = {"template": "## Prompt 1\n\n### Context\n\n### Objective\n\n### Steps\n",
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
  find . ! -type d | sort | sed "s/^/HAS /" && head -c 60 link 2> /dev/null; esac; done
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
