"""Lane B, second round, row B11: what an older prompt asks for, in the many ways it is written.

The cases stand in tests/fixtures/packs/asked.txt and asked-again.txt (what a reader with fresh
eyes wrote to refute the first), all of them made up: a name, the text, and what has to be read from
it. `(task)`: the text stands below a task, `(prompt)`: it is all a prompt
says, `(whole)`: it is the whole file."""

import json
import os
import re

import pytest

from agent.packs import check, known, program, release, verify
from agent.packs.registry import Repository

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = {"pytest", "ruff", "mypy", "python", "python3", "bash", "sh", "git", "jq"}
BEFORE = "# Tern — prompt pack\n\n## Prompt 1 — The quay\n\n"
TASK = "**Your task.** Write the quay in `quay/berth.py`.\n\n"
NEXT = "\n\n## Prompt 2 — The mast\n\n**Your task.** Step the OTHERMAST mast.\n"
ONE = re.compile(r"^=== (?P<name>\S+) \((?P<how>task|prompt|"
                 r"whole)\)\n(?P<text>.*?)\n--- (?P<want>\{[^\n]*\})$",
                 re.S | re.M)  # fmt: skip


def cases():
    found = []
    for name in ("asked.txt", "asked-again.txt"):
        with open(os.path.join(HERE, "fixtures", "packs", name), encoding="utf-8") as f:
            text = f.read()
        found += ONE.finditer(text)
        assert len(found) == text.count("\n=== ") + 1 + (len(found) - len(ONE.findall(text)))
    return [pytest.param(m["how"], m["text"], json.loads(m["want"]), id=m["name"]) for m in found]


@pytest.fixture(autouse=True)
def the_agent_image(monkeypatch):
    """The tools of the agent image, whatever this machine has."""
    monkeypatch.setattr(verify.shutil, "which", lambda name: name if name in IMAGE else None)
    monkeypatch.setattr(verify, "_module", lambda name: name in IMAGE)


def seen(text):
    """Everything a case can ask about the first prompt."""
    files = {"README.md": "# Tern\n"}
    repository = Repository("swarm/tern", files, files.__getitem__)
    packs = check.read_all([("tern.md", text.encode())], strict=False)
    program.check(packs, repository, every=True)
    pack = packs[0]
    prompt = pack.prompts[0]
    judged = verify.of(prompt, repository)
    bodies = [release.body(pack, p, release.rules(p, repository, [pack], pack), [],
                           known.told(pack, p, [pack], repository), repository)
              for p in pack.prompts]  # fmt: skip
    found = {key: [n.name for n in getattr(prompt, key)]
             for key in ("files", "stops", "tests", "gates", "commands")}  # fmt: skip
    return pack, bodies, found | {
        "runs": [one.runs for one in judged if one.runs],
        "why": [f"{one.command.name}: {one.why}" for one in judged if one.why],
        "by": [f"{one.command.name} => {one.by}" for one in judged if one.by],
        "done": bool(prompt.done),
        "repository": prompt.repository,
        "prompts": [p.number for p in pack.prompts],
        "notes": [str(n) for n in pack.notes],
        "report": "\n".join(check.report(pack, repository)),
        "body": bodies[0],
    }  # fmt: skip


@pytest.mark.parametrize(("how", "text", "want"), cases())
def test_what_a_prompt_asks_for(how, text, want):
    if how != "whole":
        text = f"{BEFORE}{TASK if how == 'task' else ''}{text}{NEXT}"
    pack, bodies, came = seen(text)
    assert not pack.problems, [str(p) for p in pack.problems]
    for key, value in want.items():
        name = key.strip("!~")
        if not key.endswith("~"):
            assert came[name] == value, name
            continue
        shown = came[name] if isinstance(came[name], str) else "\n".join(came[name])
        for word in [value] if isinstance(value, str) else value:
            assert (word in shown) != key.startswith("!"), f"{key} {word!r} in {shown}"
    # the text goes into the task as it stands, and nobody else's with it
    lines = text.splitlines()
    for prompt, body in zip(pack.prompts, bodies, strict=True):
        below = iter(body.splitlines())
        for line in lines[prompt.span.start : prompt.span.stop]:
            assert not line.strip() or "<!--" in line or line in below, line
        assert "OTHERMAST" in prompt.text or "OTHERMAST" not in body
