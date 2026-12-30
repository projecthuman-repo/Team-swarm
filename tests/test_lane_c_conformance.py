"""Lane C, C6: `make conformance` (scripts/conformance.py). This lane's pieces pass; one that
breaks a requirement of its kind fails and is told which; a kind that nobody has written
requirements for is run by its own check; a check that proves nothing is no check."""

import os
import re
import subprocess
import sys
import tomllib

import pytest

from scripts import conformance

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OWN = ("task-source", "result-place", "swarm-service")


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "extensions.d").mkdir()
    return tmp_path


def register(folder, *pieces, file="lane-x.toml"):
    """(kind, name, entry, check) each."""
    with open(folder / "extensions.d" / file, "a") as f:
        for piece in pieces:
            f.write("[[extension]]\n")
            f.writelines(
                f'{k} = "{v}"\n' for k, v in zip(conformance.KEYS, piece, strict=False) if v
            )


def run(folder, *words, **env):
    words = ["--folder", str(folder / "extensions.d"), *words]
    r = subprocess.run([sys.executable, "scripts/conformance.py", *words], cwd=ROOT, text=True,
                       capture_output=True, env=os.environ | env)  # fmt: skip
    return r.returncode, r.stdout + r.stderr


def why(said, piece):
    """The lines below FAIL <piece>."""
    found = re.search(rf"^FAIL {re.escape(piece)} .*\n((?:     .*\n)*)", said, re.M)
    assert found, said
    return found[1]


GOOD = "tests/test_lane_c_conformance.py::test_nothing"


def test_nothing():
    """The check of the pieces below, which are about something else."""


# --- a bad piece of each kind this lane owns -------------------------------------------------

SOURCE = """
import os, sys, requests
if os.environ.get("AGENT_ROLE") {agent}:
    raise SystemExit("not in an agent's container")
r = requests.get(os.environ["OPENBAO_ADDR"] + "/v1/secret/data/swarm/{name}")
if r.status_code == 404:
    print("no token at secret/data/swarm/{name}")
    {without}
r.raise_for_status()
token = r.json()["data"]["data"]["token"]
r = requests.get(os.environ["{word}_API_URL"], headers={{"Authorization": "Bearer " + token}})
{refused}
"""
RAISES = 'raise SystemExit(f"refused: {r.status_code}")'
SOURCES = {  # name -> (what is wrong with it, what it is told)
    "good": ({}, None),
    "in-an-agent": ({"agent": "== 'nobody'"}, "it had asked already"),
    "asks-without": ({"without": 'requests.get(os.environ["ASKS_WITHOUT_API_URL"]); sys.exit()'},
                     "it asked without a token"),
    "tells": ({"refused": 'raise SystemExit("refused " + r.request.headers["Authorization"])'},
              "it prints its token"),
    "all-is-well": ({"refused": 'print("nothing to do")'}, "it ends well though its home refused"),
    "publishes": ({"refused": "import nats\n" + RAISES}, "it talks to NATS itself"),
}  # fmt: skip


def test_a_bad_source_of_tasks_fails(folder):
    for name, (wrong, _) in SOURCES.items():
        words = {"agent": "", "without": "sys.exit()", "refused": RAISES} | wrong
        words |= {"name": name, "word": name.upper().replace("-", "_")}
        (folder / f"{name}.py").write_text(SOURCE.format(**words))
        register(folder, ("task-source", name, folder / f"{name}.py", GOOD))
    code, said = run(folder)
    assert code == 1 and f"{len(SOURCES)} piece(s), {len(SOURCES) - 1} do not" in said, said
    for name, (_, told) in SOURCES.items():
        if told:
            lines = why(said, f"task-source/{name}").splitlines()
            assert len(lines) == 1 and told in lines[0], said
        else:
            assert f"ok   task-source/{name}: the kind's requirements and its own check" in said


PLACE = r"""#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ME=x
. scripts/product_lib.sh
use_repo
need_started
home="$(home_of app)"
work="$(mktemp -d)"
clone_copy "$work" 2> /dev/null
own_git "$home" ls-remote --symref -- "$home" HEAD > "$work.head" || {refused}
grep -q "refs/heads/swarm/x" "$work.head" && die "that is the default branch there"
own_git "$home" -C "$work" push -q {push} -- "$home" {what} || {refused}
{then}
echo done
"""
PLACES = {
    "good": ({}, []),
    "into-main": ({"what": "refs/remotes/origin/integration:refs/heads/main"},
                  ["it moved or deleted a branch there"]),
    "by-force": ({"push": "--force"}, ["it wrote over somebody's commits"]),
    "merges": ({"then": 'gh pr merge 13 --repo x'}, ["it merges"]),
    "silent": ({"refused": "exit 0"}, ["it ends well though nothing arrived"]),
    "shows": ({"then": 'git credential fill <<< "url=$home"'}, ["it shows a login"]),
}  # fmt: skip


def test_a_bad_place_for_results_fails(folder):
    for name, (wrong, _) in PLACES.items():
        words = {"push": "", "what": "refs/remotes/origin/integration:refs/heads/swarm/x",
                 "then": "", "refused": 'die "the home refused it"'} | wrong  # fmt: skip
        text = PLACE
        for word, value in words.items():
            text = text.replace(f"{{{word}}}", value)
        (folder / f"{name}.sh").write_text(text)
        register(folder, ("result-place", name, folder / f"{name}.sh", GOOD))
    code, said = run(folder)
    assert code == 1 and f"{len(PLACES)} piece(s), {len(PLACES) - 1} do not" in said, said
    for name, (_, told) in PLACES.items():
        for words in told:
            assert words in why(said, f"result-place/{name}"), said


SERVICE = """
services:
  {name}:
    image: {image}
    pull_policy: never
    profiles: {profiles}
    environment: {{ OPENBAO_TOKEN: dev-root, {setting} }}
    networks: [swarm-internal, egress]
    cap_drop: {drop}
    security_opt: ["no-new-privileges:true"]
    ports: ["{bind}:9:9"]
    volumes: ["{volume}"]
"""
SERVICES = {
    "good": ({}, None),
    "always-on": ({"profiles": "[]"}, "it starts with every `make start`"),
    "relay": ({}, "it changes relay"),
    "an-agent": ({"setting": "AGENT_ROLE: backend"}, "an agent on a network with a way out"),
    "holds-the-runtime": ({"volume": "/var/run/docker.sock:/x"}, "it holds the runtime"),
    "unconfined": ({"drop": "[]"}, "cap_drop: [ALL]"),
    "a-secret": ({"setting": "API_KEY: abc"}, "API_KEY is written into it"),
    "from-the-shell": ({"setting": "'API_KEY': '${API_KEY}'"}, "API_KEY is written into it"),
    "any-image": ({"image": "postgres:16"}, "name it with its digest"),
    "another-image": ({"image": f"postgres:16@sha256:{'0' * 64}"}, "images.lock does not have it"),
    "open": ({"bind": "0.0.0.0"}, "is open to everybody"),
}


def test_a_bad_service_fails(folder):
    for name, (wrong, _) in SERVICES.items():
        words = {"name": name, "image": "swarm-ingest:dev", "profiles": "[x]", "setting": "",
                 "drop": "[ALL]", "bind": "127.0.0.1", "volume": "./x:/x"} | wrong  # fmt: skip
        (folder / f"{name}.yaml").write_text(SERVICE.format(**words))
        register(folder, ("swarm-service", name, f"{folder}/{name}.yaml#{name}", GOOD))
    code, said = run(folder)
    assert code == 1 and f"{len(SERVICES)} piece(s), {len(SERVICES) - 1} do not" in said, said
    for name, (_, told) in SERVICES.items():
        if told:
            lines = why(said, f"swarm-service/{name}").splitlines()
            assert len(lines) == 1 and told in lines[0], said


# --- a kind of another lane's ------------------------------------------------------------------


def test_another_lanes_kind_is_run_by_its_own_check(folder):
    """In the forms the lanes use, and without requirements of this one's."""
    here = "tests/test_lane_c_conformance.py"
    register(folder, ("round-check", "file", "scripts/conformance.py#def main", f"{here}:GOOD"),
             ("round-check", "one", "conventions", GOOD), file="lane-y.toml")  # fmt: skip
    register(folder, ("canon-entry", "words", "scripts/conformance.py", f"{here} -k test_nothing"),
             ("canon-entry", "red", "scripts/conformance.py", "make no-such-target"),
             ("canon-entry", "script", "scripts/help.sh", "scripts/help.sh"))  # fmt: skip
    code, said = run(folder, "--kind", "canon-entry")
    assert code == 1 and "3 piece(s), 1 do not" in said, said
    assert "make no-such-target: exit 2" in why(said, "canon-entry/red")
    assert "no-such-target" in why(said, "canon-entry/red").split("exit 2")[1]
    assert "ok   canon-entry/words: its own check" in said and "round-check" not in said
    code, said = run(folder, "--name", "one")
    assert code == 0 and said.splitlines()[-1] == "conformance: 1 piece(s), all keep to their kind"
    assert conformance.command(f"{here}:GOOD")[0][-1] == here  # not a test: the whole file
    assert conformance.command(f"{here}:test_nothing")[0][-1] == GOOD
    assert conformance.command(f"{GOOD}[a-b]")[0][-1] == f"{GOOD}[a-b]"


@pytest.mark.parametrize(
    "check, told",
    [
        ("tests/no_such.py", "tests/no_such.py does not exist"),
        (GOOD + "_such", "is not in tests/test_lane_c_conformance.py"),
        ("tests/test_lane_c_conformance.py -k no_such_test", "exit 5"),
        ("tests/test_lane_c_conformance.py::test_skipped", "nothing of it ran: not here"),
        ("make conformance", "is neither a file of tests"),
        ("true", "is neither a file of tests"),
        ("docs/EXTENDING.md", "is neither a file of tests"),
    ],
    ids=range(7),
)
def test_a_check_that_proves_nothing_is_none(folder, check, told):
    register(folder, ("x", "y", "conventions", check))
    code, said = run(folder, SKIP_IT="1")
    assert code == 1 and told in why(said, "x/y")


def test_skipped():
    if os.environ.get("SKIP_IT"):
        pytest.skip("not here")


def test_a_check_that_prints_a_secret_fails(folder):
    register(folder, ("x", "y", "conventions", "tests/test_lane_c_conformance.py -s -k test_talks"))
    assert run(folder)[0] == 0
    code, said = run(folder, MY_API_KEY="open-sesame-1", SAY="it is open-sesame-1")
    assert code == 1 and "a secret is in the output" in why(said, "x/y")
    assert "sesame" not in said  # and it is not printed once more
    code, said = run(folder, SAY="ghp_" + "a" * 36)
    assert code == 1 and "ghp_" not in said


def test_talks():
    print(os.environ.get("SAY", ""))


def test_a_file_that_registers_nothing_right_is_told(folder):
    register(folder, ("x", "y", "no/such", GOOD), ("x", "", "conventions", GOOD))
    register(folder, ("x", "y", "conventions", GOOD), file="lane-z.toml")
    (folder / "extensions.d/lane-w.toml").write_text("[[extension]\n")
    code, said = run(folder)
    assert code == 1 and "FAIL lane-x.toml: piece 2 has no name" in said
    assert "FAIL lane-w.toml: " in said and "no/such does not exist" in said
    assert "lane-x.toml has a piece of this kind and name too" in said
    code, said = run(folder, "--kind", "z")
    assert code == 1 and "no such piece; there are: x/y" in said


# --- the defaults ----------------------------------------------------------------------------


def test_a_default_changes_on_an_adopt_alone(tmp_path, monkeypatch):
    assert conformance.defaults() == []
    text = open(conformance.SETTINGS).read()
    changed = tmp_path / "settings.toml"
    changed.write_text(text.replace('default = "aider"', 'default = "codex"'))
    monkeypatch.setattr(conformance, "SETTINGS", str(changed))
    monkeypatch.setattr(conformance, "ADOPTED", str(tmp_path / "DECISIONS.md"))
    [line] = conformance.defaults()
    assert line.startswith("AGENT_ENGINE is 'codex' and was shipped as 'aider'")
    row = "| 2026-12-30 | p | engine | today | `AGENT_ENGINE=codex` | 40 | +0.1 | 0…0.2 | {} |\n"
    (tmp_path / "DECISIONS.md").write_text(row.format("REJECT"))
    assert conformance.defaults() == [line]
    (tmp_path / "DECISIONS.md").write_text(row.format("ADOPT"))
    assert conformance.defaults() == []


# --- this lane's own ---------------------------------------------------------------------------


def test_this_lanes_pieces_and_what_the_guide_says_of_them():
    """The pieces themselves are run by `make conformance`, and their requirements with the
    suite (tests/test_lane_c_contracts.py)."""
    pieces, wrong = conformance.pieces(conformance.EXTENSIONS)
    assert not wrong and not [p for p in pieces if p.wrong]
    mine = [p for p in pieces if p.file == "lane-c.toml"]
    for piece in mine:
        conformance.command(piece.check)
    with open(os.path.join(ROOT, "conventions/extensions.d/lane-c.toml"), "rb") as f:
        assert all(set(t) == set(conformance.KEYS) for t in tomllib.load(f)["extension"])
    assert set(OWN) == set(conformance.CONTRACTS) <= {p.kind for p in mine}
    with open(os.path.join(ROOT, "docs/EXTENDING.md")) as f:
        sections = re.split(r"^## ", f.read(), flags=re.M)[1:]
    for piece in mine:  # each is the example of a section, which names its kind and its entry
        [section] = [s for s in sections if f'`kind = "{piece.kind}"`' in s]
        assert conformance.place(piece.entry)[0] in section, piece


def test_make_takes_kind_and_name_from_its_command_line():
    def make(*words, **env):
        r = subprocess.run(["make", "-n", "conformance", *words], cwd=ROOT, text=True,
                           capture_output=True, env=os.environ | env, check=True)  # fmt: skip
        return r.stdout

    said = make("KIND=task-source", "NAME=github")
    assert "--kind 'task-source' --name 'github'" in said
    assert "task-source" not in make(KIND="task-source") and "--name ''" in make(NAME="me")
