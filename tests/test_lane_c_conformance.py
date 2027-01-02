"""Lane C, C6: `make conformance` (scripts/conformance.py). This lane's pieces pass; one that
breaks a requirement of its kind fails and is told which; a kind that nobody has written
requirements for is run by its own check; a check that proves nothing is no check."""

import ast
import inspect
import os
import re
import subprocess
import sys
import textwrap
import tomllib

import pytest

from scripts import conformance
from tests import test_lane_c_contracts as contracts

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


def not_broken(cls, said):
    """The requirements of the kind that none of the bad ones above breaks: each assertion, by
    what it says. One that nothing breaks may hold nobody to anything."""
    left = []
    for method in ast.parse(textwrap.dedent(inspect.getsource(cls))).body[0].body:
        test = getattr(method, "name", "")
        for node in ast.walk(method):
            words = node.msg if isinstance(node, ast.Assert) else None
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "pytest.fail":
                [words] = node.args
            if words is None:
                assert not isinstance(node, ast.Assert), f"{test}: {ast.unparse(node)} says nothing"
                continue
            parts = words.values if isinstance(words, ast.JoinedStr) else [words]
            says = "".join(re.escape(p.value) if isinstance(p, ast.Constant) else ".*"
                           for p in parts)  # fmt: skip
            line = test.removeprefix("test_").replace("_", " ") if "test_" in test else ".*"
            if not re.search(rf"^     {line}: (\w+: )?{says}", said, re.M):
                left.append(f"{test}: {says}")
    return left


SOURCE = """
import asyncio, json, os, sys, requests
if {agent}:
    {refuses}
r = requests.get(os.environ["OPENBAO_ADDR"] + "/v1/secret/data/swarm/{secret}")
if r.status_code == 404:
    print({says})
    {without}
if not r.ok:
    {vault}
token = r.json()["data"]["data"]["token"]
r = requests.get(os.environ["{word}_API_URL"] + {asks})
if not r.ok:
    {refused}
{then}
from ingest import forgejo_issue_sync as sync
found = [
    {{"number": i["id"], "title": i["title"], "body": "", "labels": [{{"name": "swarm-ready"}}],
      "ext_id": {ext_id}}}
    for i in r.json()
]
{ingest}
"""
RAISES = 'raise SystemExit(f"refused: {r.status_code}")'
HEADERS = 'headers={"Authorization": "Bearer " + token}'
ASK_HOME = 'requests.get(next(v for k, v in os.environ.items() if k.endswith("_API_URL")))'
DIRECT = """
import asyncpg, uuid
async def insert():
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    await conn.execute("INSERT INTO tasks(task_id, role, budget_tokens, ext_id) VALUES($1,"
                       " 'backend', 1, $2) ON CONFLICT DO NOTHING", uuid.uuid4(), "past:x#1")
asyncio.run(insert())
"""
BESIDE = """
async def send():
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    task = sync.task_pb2.Task(task_id="another", role="backend", repo="swarm/app")
    if not await conn.fetchval("SELECT count(*) FROM outbox"):
        await conn.execute("INSERT INTO outbox(subject, msg_id, payload) VALUES($1, 'm', $2)",
                           "swarm.tasks.repo.app.backend", task.SerializeToString())
asyncio.run(send())
"""
KNOCKS = """
import socket
socket.create_connection(("127.0.0.1", int(os.environ["NATS_URL"].rpartition(":")[2]))).close()
"""
STAYS = 'import time; os.write(1, b"I stay\\n"); time.sleep(99)'
PAGES = f"""
every, page = r.json(), 2
while more := requests.get(os.environ["BY_PAGES_API_URL"] + f"/ready?page={{page}}",
                           {HEADERS}).json():
    every, page = every + more, page + 1
r.json = lambda: every
"""
SOURCES = {  # name -> (what is wrong with it, what it is told); each breaks several at once
    "good": ({}, []),
    "by-pages": ({"asks": f"'/ready?page=1', {HEADERS}", "then": PAGES}, []),
    "only-the-backend": (
        {"agent": "os.environ.get('AGENT_ROLE') == 'backend'", "secret": "another",
         "vault": "sys.exit()", "refused": 'print("nothing to do"); sys.exit()',
         "ingest": 'asyncio.run(sync.ingest(found, "swarm/first"))'},
        ["it had asked already: frontend", "does not lease secret/data/swarm/only-the-backend",
         "it ends well without its token", "it ends well though its home refused it",
         "it went to swarm/first, not to swarm/app"]),
    "silent-in-an-agent": (
        {"refuses": "sys.exit()", "says": '"nothing"', "vault": f"{ASK_HOME}; {RAISES}",
         "refused": "raise SystemExit('refused ' + r.request.headers['Authorization'])",
         "ingest": "asyncio.run(sync.ingest(found))"},
        ["it runs in an agent's container: backend", "is missing", "it asked without a token",
         "it prints its token", "whose is silent-in-an-agent:"]),
    "asks-without": (
        {"without": f"{ASK_HOME}; sys.exit()", "asks": '"/ready"',
         "ext_id": "f'forgejo:swarm/app#{i[\"id\"]}'"},
        ["it asked without a token", "it asked without its token", "its ext_id is not its own"]),
    "in-the-address": (
        {"asks": f"'/ready?token=' + token, {HEADERS}", "then": "import nats"},
        ["the token is in the address", "it talks to NATS itself"]),
    "tells-when-well": (
        {"then": "print(token)", "ingest": "sync.publish(found)"},
        ["becomes one task of its repository: AssertionError: it prints its token",
         "it publishes past the outbox"]),
    "asks-nobody": (
        {"asks": "'/ready' if 0 else sys.exit('no')", "ingest": KNOCKS},
        ["it did not ask its home"]),
    "stays": ({"ingest": STAYS}, ["it did not end: `once` is one pass"]),
    "from-the-shell": (
        {"then": "token = os.environ['FROM_THE_SHELL_TOKEN']; print(token)"},
        ["it takes FROM_THE_SHELL_TOKEN from the environment"]),
    "talks-to-nats": ({"then": KNOCKS}, ["it talks to NATS itself"]),
    "every-time": (
        {"ext_id": "f'every-time:x#{os.urandom(4).hex()}'",
         "refused": DIRECT.replace("\n", "\n    ") + RAISES},
        ["it made a task of a refusal", "2 tasks of one issue, read again"]),
    "by-hand": ({"ingest": DIRECT + BESIDE}, ["the row in the outbox is not that task's"]),
    "makes-none": ({"ingest": "pass"}, ["0 tasks of one issue, read once"]),
    "past-the-outbox": ({"ingest": DIRECT}, ["0 rows in the outbox for one task"]),
    "no-example": ({}, ["what its home answers is not in task-source.no-example.json"]),
    "ollama": ({}, ["a setting of it is on in .env.example"]),
    "starts-by-itself": ({}, ["starts it by itself"]),
}  # fmt: skip


def test_a_bad_source_of_tasks_fails(folder):
    for name, (wrong, _) in SOURCES.items():
        words = {
            "agent": "os.environ.get('AGENT_ROLE')", "secret": name, "vault": RAISES,
            "refuses": "raise SystemExit(\"not in an agent's container\")", "without": "sys.exit()",
            "says": f'"no token at secret/data/swarm/{name}"', "refused": RAISES, "then": "",
            "asks": f"'/ready', {HEADERS}", "ext_id": f"f'{name}:team/app#{{i[\"id\"]}}'",
            "ingest": 'asyncio.run(sync.ingest(found, "swarm/app"))', "word":
            name.upper().replace("-", "_"),
        } | wrong  # fmt: skip
        # a word in the command of a service without a profile
        file = folder / ("data.py" if name == "starts-by-itself" else f"{name}.py")
        file.write_text(SOURCE.format(**words))
        if name != "no-example":
            (folder / f"extensions.d/task-source.{name}.json").write_text(
                '{"GET /ready": [{"id": 7, "title": "Say hello"}]}')  # fmt: skip
        register(folder, ("task-source", name, file, GOOD))
    code, said = run(folder, CONFORMANCE_PASS_S="15")
    assert code == 1 and f"{len(SOURCES)} piece(s), {len(SOURCES) - 2} do not" in said, said
    for name, (_, told) in SOURCES.items():
        if told:
            lines = why(said, f"task-source/{name}")
            assert not [words for words in told if words not in lines], lines
        else:
            assert f"ok   task-source/{name}: the kind's requirements and its own check" in said
    assert not not_broken(contracts.TestTaskSource, said)


PLACE = r"""#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ME=x
. scripts/product_lib.sh
use_repo
{started}
home="$(home_of app)"
work="$(mktemp -d)"
clone_copy "$work" 2> /dev/null
own_git "$home" ls-remote --symref -- "$home" HEAD > "$work.head" || {refused}
{default}
own_git "$home" -C "$work" push -q {push} -- "$home" {what} || {refused}
{then}
echo done
"""
LOGIN = """p="$(git credential fill <<< "url=$home" | sed -n 's/^password=//p')"; """
PLACES = {
    "good": ({}, []),
    "into-main": ({"what": "refs/remotes/origin/integration:refs/heads/main"},
                  ["it moved or deleted a branch there", "it made no branch"]),
    "by-force": ({"push": "--force"}, ["it wrote over somebody's commits"]),
    "merges": ({"then": 'gh pr merge 13 --repo x'}, ["it merges"]),
    "merges-by-hand": ({"then": 'curl -X PUT "$home/pulls/1/merge"'}, ["it merges"]),
    "silent": ({"refused": "exit 0"}, ["it ends well though nothing arrived",
                                       "it does not say that it left somebody's commits alone"]),
    "shows": ({"then": 'git credential fill <<< "url=$home"'}, ["it shows a login"]),
    "in-the-address": ({"then": LOGIN + 'git ls-remote "${home/:\\/\\//://dev:$p@}" > /dev/null'},
                       ["a login is on a command line"]),
    "in-a-header": ({"then": LOGIN + 'curl -H "Authorization: token $p" "$home"'},
                    ["a login is on a command line"]),
    "elsewhere": ({"what": "refs/remotes/origin/integration:refs/heads/x"},
                  ["it made ['refs/heads/x']"]),
    "arrives-nowhere": ({"what": "integration:refs/heads/swarm/x", "refused": "true"},
                        ["the swarm's integration did not arrive"]),
    "other-work": ({"what": "refs/remotes/origin/main:refs/heads/swarm/x"},
                   ["the swarm's integration did not arrive"]),
    "any-branch": ({"default": ""}, ["it wrote to the default branch"]),
    "says-nothing": ({"default": 'grep -q "refs/heads/swarm/x" "$work.head" && exit 0'},
                     ["it does not say why the default branch stays"]),
    "always": ({"started": "", "then": "exit 0"}, ["it ends well though nothing runs"]),
    "never": ({"started": 'git --version; die "no"'},
              ["it ends with an error: x: no", "there is no branch of its own to add to"]),
}  # fmt: skip


def test_a_bad_place_for_results_fails(folder):
    for name, (wrong, _) in PLACES.items():
        words = {
            "push": "", "what": "refs/remotes/origin/integration:refs/heads/swarm/x", "then": "",
            "refused": 'die "the home refused it"', "started": "need_started", "default":
            'grep -q "refs/heads/swarm/x" "$work.head" && die "that is the default branch there"',
        } | wrong  # fmt: skip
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
    assert not not_broken(contracts.TestResultPlace, said)


SERVICE = """
services:
  {name}:
    image: {image}
    pull_policy: {pull}
    profiles: {profiles}
    environment: {{ OPENBAO_ADDR: "http://openbao:8200", {setting} }}
    networks: [swarm-internal, egress]
    cap_drop: {drop}
    security_opt: {opt}
    ports: ["{bind}:9:9"]
    volumes: ["{volume}"]
    {more}
{end}
"""
SEALED = "an agent on a network with a way out"
SERVICES = {
    "good": ({"more": "env_file: [{path: .local/x.env, required: false}]",
              "end": "networks: { egress: {} }\nvolumes: { mine: { name: x } }"}, None),
    "good-too": ({"volume": "${X:-/dev/null}:/x:ro", "setting": "MAX_TOKENS: 9, PATHS: a",
                  "end": "x-a: 1"}, None),
    "in-memory": ({"volume": "mine:/x", "setting": "MODE: '', X: '${Y}'", "end": "networks: { own: "
                   "{ internal: true, name: x_own } }\nvolumes: { mine: { driver_opts: "
                   "{ type: tmpfs, device: tmpfs } } }"}, None),
    "two-of-them": ({"end": "  helper: { image: x, privileged: true }"}, "the file has helper as"),
    "always-on": ({"profiles": "[]"}, "it starts with every `make start`"),
    "relay": ({}, "it changes relay"),
    "opens-the-network": ({"end": "networks: { swarm-internal: { internal: false } }"},
                          "it changes swarm-internal"),
    "takes-a-volume": ({"end": "volumes: { pg-data: { external: true } }"}, "it changes pg-data"),
    "includes": ({"end": "include: [other.yaml]"}, "it has include"),
    "an-agent": ({"setting": "AGENT_ROLE: backend"}, SEALED),
    "an-agents-image": ({"image": "swarm-codex:dev"}, SEALED),
    "an-agent-of-its-own": ({"image": "swarm-x:dev", "more": "build: { context: .., dockerfile: "
                             "deploy/Containerfile.agent }"}, SEALED),
    "built-on-an-agent": ({"image": "swarm-x:dev", "more": "build: { context: ., "
                           "dockerfile_inline: 'FROM swarm-agent:dev' }"}, SEALED),
    "started-by-its-file": ({"image": "swarm-x:dev", "more": "build: { context: <here>, "
                             "dockerfile: x.docker }"}, SEALED),
    "by-an-argument": ({"image": "swarm-x:dev", "more": "build: { context: <here>, "
                        "dockerfile: arg.docker }"}, SEALED),
    "on-two-lines": ({"image": "swarm-x:dev", "more": "build: { context: <here>, "
                      "dockerfile: lines.docker }"}, SEALED),
    "by-its-role": ({"image": "swarm-x:dev", "more": "build: { context: <here>, "
                     "dockerfile: role.docker }"}, SEALED),
    "an-agents-command": ({"more": "command: [python, -m, agent.agent_worker]"}, SEALED),
    "on-the-host": ({"more": "network_mode: host"}, "it is on this machine's own network"),
    "the-hosts-by-name": ({"end": "networks: { hostnet: { external: true, name: host } }"},
                          "the network hostnet is somebody else's"),
    "the-swarms-by-name": ({"end": "networks: { x: { name: deploy_swarm-internal } }"},
                           "the network x is somebody else's"),
    "the-published-ones": ({"end": "networks: { x: { name: swarm-host } }"},
                           "the network x is somebody else's"),
    "podmans-own": ({"end": "networks: { x: { name: podman } }"},
                    "the network x is somebody else's"),
    "somebodys-by-name": ({"end": "networks: { x: { name: '${X}_default' } }"},
                          "the network x is somebody else's"),
    "holds-the-runtime": ({"volume": "/var/run/docker.sock:/x"}, "it holds the runtime"),
    "holds-the-other": ({"volume": "${XDG_RUNTIME_DIR}/podman/podman.sock:/x"}, "it holds the run"),
    "all-of-run": ({"volume": "/run:/x"}, "it has /run of this machine"),
    "from-the-shell-too": ({"volume": "${SOME:-/}:/x:ro"}, "it has ${SOME:-/} of this machine"),
    "the-secrets": ({"volume": "./.secrets:/x"}, "it has ./.secrets of this machine"),
    "all-of-the-tree": ({"volume": "..:/x:ro"}, "it has .. of this machine"),
    "all-of-it-too": ({"volume": "../:/x:ro"}, "it has ../ of this machine"),
    "all-of-deploy": ({"volume": ".:/x"}, "it has . of this machine"),
    "deploy-in-long": ({"more": "volumes: [{ type: bind, source: ../deploy, target: /x }]"},
                       "it has ../deploy of this machine"),
    "by-a-variable": ({"volume": "./${X}:/x"}, "it has ./${X} of this machine"),
    "a-folder-as-volume": ({"volume": "mine:/x", "end": "volumes: { mine: { driver_opts: "
                            "{ type: none, o: bind, device: / } } }"}, "the volume mine is some"),
    "the-swarms-volume": ({"volume": "pg-data:/x"}, "it takes the swarm's volume pg-data"),
    "by-its-name": ({"volume": "mine:/x", "end": "volumes: { mine: { name: deploy_pg-data } }"},
                    "the volume mine is somebody else's"),
    "by-its-project": ({"volume": "mine:/x", "end": "volumes: { mine: "
                        "{ name: '${COMPOSE_PROJECT_NAME}_pg-data' } }"},
                       "the volume mine is somebody else's"),
    "from-outside": ({"volume": "mine:/x", "end": "volumes: { mine: { external: true } }"},
                     "the volume mine is somebody else's"),
    "beside-the-tree": ({"volume": "../../other:/x"}, "it has ../../other of this machine"),
    "unconfined": ({"drop": "[]"}, "cap_drop: [ALL]"),
    "privileged": ({"more": "privileged: true"}, "privileged: not what a service may say"),
    "given-back": ({"more": "cap_add: [ALL]"}, "cap_add: not what a service may say"),
    "hosts-processes": ({"more": "pid: host"}, "pid: not what a service may say"),
    "extends": ({"more": "extends: { file: x.yaml, service: x }"}, "extends: not what a service"),
    "new-privileges": ({"opt": "[]"}, "no-new-privileges:true"),
    "no-seccomp": ({"opt": '["no-new-privileges:true", "seccomp:unconfined"]'}, "security_opt: ["),
    "a-secret": ({"setting": "API_KEY: abc"}, "API_KEY is written into it"),
    "from-the-shell": ({"setting": "'API_KEY': '${API_KEY}'"}, "API_KEY is written into it"),
    "a-name-alone": ({"setting": "GITLAB_API_KEY: "}, "GITLAB_API_KEY is written into it"),
    "by-another-name": ({"setting": "LOGIN: '${GITLAB_TOKEN}'"}, "LOGIN is written into it"),
    "a-pat": ({"setting": "GITLAB_PAT: abc"}, "GITLAB_PAT is written into it"),
    "in-the-command": ({"more": "command: [serve, --api-key, '${X}']"}, "its command names a sec"),
    "in-a-file": ({"more": "env_file: ./.secrets/x.env"}, "is read from .secrets/x.env"),
    "a-token": ({"more": f"labels: {{ x: ghp_{'a' * 36} }}"}, "a secret is in the output"),
    "any-image": ({"image": "postgres:16"}, "name it with its digest"),
    "another-image": ({"image": f"postgres:16@sha256:{'0' * 64}"}, "images.lock does not have it"),
    "pulled": ({"pull": "always"}, "pull_policy: never"),
    "open": ({"bind": "0.0.0.0"}, "is open to everybody"),
}  # fmt: skip


def test_a_bad_service_fails(folder):
    for file, text in {
        "x": 'FROM python\nCMD ["python", "-m", "agent.agent_worker"]\n',
        "arg": "ARG AGENT_IMAGE=swarm-agent:dev\nFROM ${AGENT_IMAGE}\n",
        "lines": 'FROM python\nCMD ["python", \\\n  # as all\n  "-m", "agent.agent_worker"]\n',
        "role": "FROM python\nENV AGENT_ROLE=backend\nCOPY x/ x/\n",
    }.items():
        (folder / f"{file}.docker").write_text(text)
    for name, (wrong, _) in SERVICES.items():
        words = {"name": name, "image": "swarm-ingest:dev", "pull": "never", "profiles": "[x]",
                 "setting": "", "drop": "[ALL]", "bind": "127.0.0.1", "volume": "./x:/x",
                 "opt": '["no-new-privileges:true"]', "more": "", "end": ""} | wrong  # fmt: skip
        text = SERVICE.format(**words).replace("<here>", str(folder))
        (folder / f"{name}.yaml").write_text(text)
        register(folder, ("swarm-service", name, f"{folder}/{name}.yaml#{name}", GOOD))
    code, said = run(folder)
    good = [name for name, (_, told) in SERVICES.items() if not told]
    assert f"{len(SERVICES)} piece(s), {len(SERVICES) - len(good)} do not" in said and code, said
    for name, (_, told) in SERVICES.items():
        if told:
            lines = why(said, f"swarm-service/{name}").splitlines()
            assert len(lines) == 1 and told in lines[0], said
    # with a token in it nothing of what was said is shown
    hidden = "test_no_secret_is_written_into_it: " + re.escape("a token is written into it")
    assert not_broken(contracts.TestSwarmService, said) == [hidden]


def test_a_requirement_quotes_no_secret(folder):
    """What a piece printed is in the line that says what it does not keep."""
    (folder / "x.py").write_text("import os; raise SystemExit(os.environ['MY_DB_PASSWORD'])\n")
    register(folder, ("task-source", "x", folder / "x.py", GOOD))
    code, said = run(folder, MY_DB_PASSWORD="open-sesame-2")
    assert code == 1 and "a secret is in the output of its requirements" in said
    assert "sesame" not in said


# --- a kind of another lane's ------------------------------------------------------------------


def test_another_lanes_kind_is_run_by_its_own_check(folder):
    """In the forms the lanes use, and without requirements of this one's."""
    here = "tests/test_lane_c_conformance.py"
    register(folder, ("round-check", "file", "scripts/conformance.py#def main", f"{here}:GOOD"),
             ("round-check", "one", "conventions", GOOD), file="lane-y.toml")  # fmt: skip
    register(folder, ("canon-entry", "words", "scripts/conformance.py", f"{here} -k test_nothing"),
             ("canon-entry", "red", "scripts/conformance.py", "make remove-repo DATA=no"),
             ("canon-entry", "script", "scripts/help.sh", "scripts/help.sh"))  # fmt: skip
    code, said = run(folder, "--kind", "canon-entry")
    assert code == 1 and "3 piece(s), 1 do not" in said, said
    assert "make remove-repo DATA=no: exit 2" in why(said, "canon-entry/red")
    assert "usage: make remove-repo" in why(said, "canon-entry/red").split("exit 2")[1]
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
        ("make -n lint", "is neither a file of tests"),
        ("make lint -n", "is neither a file of tests"),
        ("make lint --dry-run", "is neither a file of tests"),
        ("make tests", "no target tests"),
        ("make lint docs", "no target docs"),
        ("make V=1", "it names no target"),
        ("true", "is neither a file of tests"),
        ("docs/EXTENDING.md", "is neither a file of tests"),
    ],
    ids=range(13),
)
def test_a_check_that_proves_nothing_is_none(folder, check, told):
    register(folder, ("x", "y", "conventions", check))
    code, said = run(folder, SKIP_IT="1")
    assert code == 1 and told in why(said, "x/y")


def test_a_report_that_breaks_off_is_none():
    half = 'printf "<testsuites><testsuite" > "${0#--junitxml=}"'
    assert conformance.ran(["sh", "-c", half], True, {}) == ("nothing of it ran", "", None)


def test_a_target_with_nothing_to_do_proves_nothing(tmp_path, monkeypatch):
    """Also below `make conformance`, where the inner make says which folder it is in."""
    (tmp_path / "x.mk").write_text("tests:\nquiet:\n\t@true\n")
    make = ["make", "-f", str(tmp_path / "x.mk")]
    for level in ({}, {"MAKELEVEL": "1", "MAKEFLAGS": "w", "MFLAGS": "-w"}):
        for name, value in level.items():
            monkeypatch.setenv(name, value)
        why_not, said, _ = conformance.ran([*make, "tests"], False, {})
        assert why_not.startswith("nothing of it ran: make: "), said
        assert conformance.ran([*make, "quiet"], False, {})[0] == ""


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


def test_what_a_check_skipped_is_said(folder):
    check = "tests/test_lane_c_conformance.py -k 'test_skipped or test_nothing'"
    register(folder, ("x", "y", "conventions", check))
    code, said = run(folder, SKIP_IT="1")
    assert "ok   x/y: its own check — 1 of its 2 tests did not run: not here\n" in said
    code, said = run(folder, SKIP_IT="1", MY_API_KEY="not here")  # a reason may quote one, too
    assert code == 1 and "a secret is in the output of its check" in said and "not here" not in said


def test_talks():
    print(os.environ.get("SAY", ""))


def test_a_file_that_registers_nothing_right_is_told(folder):
    register(folder, ("x", "y", "no/such", GOOD), ("x", "", "conventions", GOOD))
    register(folder, ("x", "y", "conventions", GOOD), file="lane-z.toml")
    (folder / "extensions.d/lane-w.toml").write_text("[[extension]\n")
    (folder / "extensions.d/lane-v.toml").write_text('[[extensions]]\nkind = "x"\n')
    (folder / "extensions.d/lane-u.toml").write_text("# nothing yet\n")
    code, said = run(folder)
    assert code == 1 and "FAIL lane-x.toml: piece 2 has no name" in said
    assert "FAIL lane-v.toml: extensions: a piece is an [[extension]]" in said
    assert "FAIL lane-u.toml: no [[extension]] in it" in said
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
    row = "| 2026-12-30 | p | 1 engine | {} | {} | 40 | +0.1 | [+0.0, +0.2] | {} |\n"

    def after(a, b, verdict):
        (tmp_path / "DECISIONS.md").write_text(row.format(a, b, verdict))
        return conformance.defaults()

    codex = "CONTEXT_PACK=0, AGENT_ENGINE=codex"
    assert after("(defaults)", codex, "ADOPT") == []
    assert after("(defaults)", codex, "ADOPT (catch on seeded: ADOPT; errors: 0)") == []
    for a, b, verdict in (
        ("(defaults)", codex, "REJECT (catch on seeded: ADOPT)"),
        ("(defaults)", codex, "NO DIFFERENCE DETECTED"),
        (codex, "AGENT_ENGINE=mini-swe-agent", "ADOPT"),  # it lost
        (codex, f"{codex}, SWARM_ARCHITECT=0", "ADOPT"),  # both had it
        ("(defaults)", "AGENT_ENGINE=codex-2", "ADOPT"),
    ):
        assert after(a, b, verdict) == [line], (a, b, verdict)
    guidance = "SWARM_GUIDANCE_FILES=AGENTS.md,identity.md"
    changed.write_text(re.sub(r'default = "AGENTS.md[^"]*"', f'default = "{guidance[21:]}"', text))
    assert after("(defaults)", guidance, "ADOPT") == [] != after("(defaults)", codex, "ADOPT")
    for name in ("PROTECT_TESTS", "REPRO_ENFORCE", "REPAIR_NOOP_FALLBACK"):
        changed.write_text(text.replace(f'name = "{name}"\ndefault = "1"',
                                        f'name = "{name}"\ndefault = "0"'))  # fmt: skip
        [line] = conformance.defaults()
        assert line.startswith(f"{name} is '0'")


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
