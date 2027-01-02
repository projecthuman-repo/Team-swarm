# ruff: noqa: F811 - fixtures are imported, then requested by name
"""PHC-fit round, lane D, D4 — the stack canon is data: conventions/canon.toml is given
to the model and enforced by a stage of the gate, and a repository answers in `[canon]`
of its profile."""

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tomllib

import pytest
import yaml

from agent import canon, checks_profile, ci_sandbox, manifests, sandbox, sealed_gate
from tests.swarm_fixtures import ROOT, git, make_remote, scripted  # noqa: F401
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_q5_checks_profile import gate, repo_at_base

# the owner's to edit, so no test asks what it says; .swarm/checks.toml keeps the swarm off it
LIVE = os.path.join(ROOT, "conventions", "canon.toml")
READ = canon.PATH
SHIPPED = os.path.join(ROOT, "tests", "fixtures", "canon", "shipped.toml")  # as 4.5 came
GREEN = '[[full]]\nrun = ["true"]\n'
ALLOW = GREEN + "\n[canon]\nallow = {}\n"
PACKAGE = json.dumps({"dependencies": {"@nestjs/core": "11"}})


@pytest.fixture(autouse=True)
def shipped(monkeypatch):
    monkeypatch.setattr(canon, "PATH", SHIPPED)


def with_npm(*names):
    return json.dumps({"dependencies": {"@nestjs/core": "11", **{n: "1" for n in names}}})


def repo(tmp_path, profile=GREEN, **files):
    base = {".swarm/checks.toml": profile, "package.json": PACKAGE, "src/a.ts": "let a = 1;\n"}
    return repo_at_base(tmp_path, {**base, **files})


def write(where, path, text):
    (where / path).parent.mkdir(parents=True, exist_ok=True)
    (where / path).write_text(text)


# --- both directions, with and without an override ----------------------------------------------

ADDED = [  # what the change writes -> the thing the canon avoids
    ("package.json", with_npm("express"), "Express"),
    ("package.json", json.dumps({"devDependencies": {"c": "npm:ioredis@5"}}), "Redis"),
    ("requirements.txt", "neo4j>=5\n", "Neo4j"),
    ("api/pyproject.toml", '[project]\nname = "x"\ndependencies = ["Redis[hiredis]>=5"]\n',
     "Redis"),
    ("pyproject.toml", "[tool.poetry.group.dev.dependencies]\nminio = '7'\n", "MinIO"),
    ("go.mod", "module x\n\nrequire github.com/elastic/go-elasticsearch/v8 v8.1.0\n",
     "Elasticsearch"),
    ("Cargo.toml", '[dependencies]\ng = { package = "neo4rs", version = "0.8" }\n', "Neo4j"),
    ("deno.jsonc", '{ // x\n "imports": {"e": "npm:express@4",} }', "Express"),
    ("compose.yaml", "services:\n  c:\n    image: docker.io/library/redis:7@sha256:aa\n", "Redis"),
    ("compose.yaml", "services:\n  c:\n    image: ${S3:-quay.io/minio/minio:latest}\n", "MinIO"),
    ("k8s/secrets.yaml", "spec:\n  containers:\n    - image: hashicorp/vault:1.20\n", "Vault"),
    ("deploy/Dockerfile", "FROM --platform=linux/amd64 grafana/grafana-oss:12\n", "Grafana"),
    ("Containerfile", "FROM scratch\nCOPY --from=grafana/loki:3 /a /b\n", "Loki"),
    (".forgejo/workflows/ci.yaml", "jobs:\n  a:\n    services:\n      t:\n        image: "
     "grafana/tempo:2\n", "Tempo"),
    (".github/workflows/ci.yaml", "on: push\n", "GitHub Actions"),
    (".woodpecker.yml", "steps: []\n", "Woodpecker"),
    ("docs/openapi.yaml", "openapi: 3.1.0\n", "OpenAPI"),
    (".forgejo/workflows/ci.yaml", "jobs:\n  a:\n    steps:\n      - uses: "
     "hashicorp/vault-action@v3\n", "Vault"),
    (".forgejo/workflows/ci.yaml", "jobs:\n  a:\n    steps:\n      - uses: "
     "https://github.com/hashicorp/vault-action@v3\n", "Vault"),
    ("chart/Chart.yaml", "apiVersion: v2\nname: x\ndependencies:\n  - name: redis\n    "
     "version: 1.0.0\n    repository: oci://registry-1.docker.io/bitnamicharts\n", "Redis"),
]  # fmt: skip


@pytest.mark.parametrize("path,text,thing", ADDED, ids=[f"{p}-{t}" for p, _, t in ADDED])
def test_red_when_a_change_adds_it_and_green_when_the_repository_allows_it(
    tmp_path, path, text, thing
):
    where, base = repo(tmp_path / "strict")
    write(where, path, text)
    green, out, timings = gate(where, base)
    assert green is False and f"{path} " in out and f"{thing} is not in this stack" in out, out
    answer = out.partition("`allow` that is there:\n")[2].splitlines()[:2]  # how the owner answers
    assert tomllib.loads("\n".join(answer)) == {"canon": {"allow": [thing]}}
    assert timings["stage2_ms"] is None  # nothing else ran
    assert ci_sandbox.stage_of(green, timings) == "canon"

    where, base = repo(tmp_path / "allowed", ALLOW.format(json.dumps([thing.lower()])))
    write(where, path, text)
    green, out, _ = gate(where, base)
    assert green is True and "nothing added that the stack canon avoids" in out, out


def test_the_answer_keeps_what_the_repository_allows_already(tmp_path):
    where, base = repo(tmp_path, ALLOW.format('["Tailwind", "Express"]'))
    write(where, "requirements.txt", "redis\n")
    out = gate(where, base)[1]
    assert '\n[canon]\nallow = ["Express", "Redis", "Tailwind"]\n' in out


def test_a_change_that_touches_no_manifest_is_judged_as_before(tmp_path):
    where, base = repo(tmp_path)
    write(where, "src/a.ts", "import express from 'express';\n")
    green, out, timings = gate(where, base)
    assert (green, out) == (True, "$ true\n") and "canon_ms" not in timings


def test_what_was_there_or_only_moved_is_not_added(tmp_path):
    where, base = repo(tmp_path, **{"package.json": with_npm("express"),
                                    "old/compose.yaml": "services: {a: {image: redis:7}}\n",
                                    "docs/openapi.yaml": "openapi: 3.1.0\n",
                                    ".github/workflows/ci.yaml": "on: push\n"})  # fmt: skip
    write(where, "package.json", with_npm("express", "zod"))
    write(where, ".github/workflows/ci.yaml", "on: [push, pull_request]\n")
    for old, new in (
        ("old/compose.yaml", "new/compose.yaml"),
        ("docs/openapi.yaml", "openapi.yaml"),
    ):
        (where / new).parent.mkdir(exist_ok=True)
        shutil.move(where / old, where / new)
    shutil.move(where / ".github/workflows/ci.yaml", where / ".github/workflows/build.yaml")
    green, out, _ = gate(where, base)
    assert green is True, out
    write(where, "openapi.json", "{}")  # one went, two came
    assert "openapi.yaml is a new file: OpenAPI" in gate(where, base)[1]
    (where / "openapi.json").unlink()
    # a second place is one more, also when the change touches the first
    write(where, "other/package.json", with_npm("express"))
    green, out, _ = gate(where, base)
    assert green is False and "other/package.json names express" in out and "\npackage" not in out
    write(where, "package.json", PACKAGE)  # and none when the first has lost it
    assert gate(where, base)[0] is True


def test_a_move_in_a_commit_is_two_paths(tmp_path):
    """With renames in the listing a third field would shift what stands after it."""
    where, base = repo(tmp_path, **{"a/notes.md": "x\n" * 50})
    shutil.move(where / "a", where / "b")
    write(where, "package.json", with_npm("express"))
    git(where, "add", "-A")
    git(where, "commit", "-qm", "both")
    assert "package.json names express" in gate(where, base)[1]


def test_a_lockfile_is_not_looked_at(tmp_path):
    where, base = repo(tmp_path)
    write(where, "package-lock.json", '{"packages": {"node_modules/express": {}}}')
    assert gate(where, base)[:2] == (True, "$ true\n")


def test_a_manifest_that_does_not_parse_is_red_unless_it_never_did(tmp_path):
    broken = '{"dependencies": {"express": "4"'
    where, base = repo(tmp_path, **{"old/package.json": broken, "was/package.json": broken,
                                    "legacy/package.json": with_npm("express")})  # fmt: skip
    write(where, "old/package.json", broken + ",")
    write(where, "was/package.json", with_npm("express"))  # repaired: its text had it
    green, out, _ = gate(where, base)
    assert green is True and "not judged: old/package.json: it does not parse" in out, out
    write(where, "old/compose.yaml", "#" * (9 << 20))
    git(where, "add", "-A")
    git(where, "commit", "-qm", "long")
    long = git(where, "rev-parse", "HEAD").strip()
    write(where, "old/compose.yaml", "#" * (10 << 20))
    green, out, _ = gate(where, long)
    assert green is True and "not judged: old/compose.yaml: it is longer than 8 MB" in out, out
    (where / "old/compose.yaml").unlink()
    write(where, "was/package.json", with_npm("express", "redis"))
    assert "was/package.json names redis" in gate(where, base)[1]
    write(where, "was/package.json", PACKAGE)
    write(where, "legacy/package.json", broken)  # and what it had did not go elsewhere
    write(where, "new/package.json", with_npm("express"))
    green, out, _ = gate(where, base)
    assert green is False and "legacy/package.json cannot be judged: it does not parse" in out
    assert "new/package.json names express" in out


def linked(where):
    write(where, "deps/real.json", with_npm("express"))
    (where / "package.json").unlink()
    (where / "package.json").symlink_to("deps/real.json")


def outside(target):
    def put(where):
        write(where.parent, "outside.json", with_npm("express"))
        (where / "package.json").unlink()
        (where / "package.json").symlink_to(where.parent / target)

    return put


def bytes_of(path, data):
    def put(where):
        (where / path).parent.mkdir(parents=True, exist_ok=True)
        (where / path).write_bytes(data)

    return put


@pytest.mark.parametrize("put, said", [
    (linked, "package.json names express"),
    (outside("outside.json"), "package.json cannot be judged: it is a link out of the repository"),
    (outside("none.json"), "package.json cannot be judged: it is a link out of the repository"),
    (bytes_of("Dockerfile", ("#" + "ä" * (5 << 20) + "\nFROM redis:7\n").encode()),
     "Dockerfile cannot be judged: it is longer than 8 MB"),
    (bytes_of("compose.yaml", b"#" * (9 << 20) + b"\nservices: {a: {image: redis:7}}\n"),
     "compose.yaml cannot be judged: it is longer than 8 MB"),
    (bytes_of("Cargo.toml", b"#" * (1 << 20) + b"\n[dependencies]\n"),
     "Cargo.toml cannot be judged: it is longer than 1 MB"),
    (bytes_of("k8s/a.yaml", b"a: " + b"[" * 600 + b"]" * 600), "k8s/a.yaml cannot be judged"),
    (bytes_of("package.json", b'{"dependencies": {"express": "4"}, "a": ' + b"[" * 200_000
              + b"]" * 200_000 + b"}"), "package.json cannot be judged: it is nested too deep"),
    (bytes_of("pyproject.toml", b"a = " + b"[" * 100_000 + b"]" * 100_000),
     "pyproject.toml cannot be judged"),
    (bytes_of("package.json", b"\xef\xbb\xbf" + with_npm("express").encode()), "names express"),
    (bytes_of("requirements.txt", "redis==5\n".encode("utf-16")), "names redis"),
    (bytes_of(b"caf\xe9/package.json".decode("utf-8", "surrogateescape"),
              with_npm("express").encode()), "cannot be judged: its name is not UTF-8"),
    # what other files read or lead to, see below
    (bytes_of("deps/more.pip", b"redis\n"), "deps/more.pip names redis"),
    (bytes_of("api/one.txt", b"redis\n"), "api/one.txt names redis"),
    (bytes_of("api/two.txt", b"redis\n"), "api/two.txt names redis"),
    (bytes_of("deps/web.json", with_npm("express").encode()), "web/package.json names express"),
    (bytes_of("deps/more.pip", b"zod\n" * (3 << 20)), "deps/more.pip cannot be judged"),
])  # fmt: skip
def test_what_hides_a_name_does_not_pass(tmp_path, put, said):
    files = {"requirements/base.txt": "-r ../deps/all.txt\n", "deps/all.txt": "-r more.pip\nzod\n",
             "deps/more.pip": "zod\n", "deps/web.json": PACKAGE,
             "api/pyproject.toml": "[tool.setuptools.dynamic]\ndependencies = {file = 'one.txt'}\n"
             "optional-dependencies.x = {file = ['two.txt']}\n"}  # fmt: skip
    where, _ = repo(tmp_path, **files)
    (where / "web").mkdir()
    (where / "web/package.json").symlink_to("../deps/web.json")
    git(where, "add", "-A")
    git(where, "commit", "-qm", "base")
    base = git(where, "rev-parse", "HEAD").strip()
    put(where)
    green, out, timings = gate(where, base)
    assert green is False and said in out, out
    assert ci_sandbox.stage_of(green, timings) == "canon"


def test_a_manifest_nobody_could_read_before_is_named_not_refused(tmp_path):
    deep = '{"a": ' + "[" * 200_000 + "]" * 200_000 + "}"
    where, base = repo(tmp_path, **{"package.json": deep})
    write(where, "package.json", deep + "\n")
    green, out, _ = gate(where, base)
    assert green is True and "not judged: package.json: it is nested too deep" in out


def test_a_file_that_is_no_requirements_file_any_more(tmp_path):
    """Read as long as one includes it, also in a circle; one that is gone is no matter."""
    where, base = repo(tmp_path, **{"requirements.txt": "-r a.pip\n-r gone.pip\n",
                                    "a.pip": "-r requirements.txt\nzod\n"})  # fmt: skip
    write(where, "a.pip", "zod\nredis\n")
    assert "a.pip names redis" in gate(where, base)[1]
    write(where, "requirements.txt", "zod\n")
    assert gate(where, base)[0] is True


def test_what_a_file_that_is_only_read_by_lines_had_is_not_lost(tmp_path):
    job = "jobs: {a: {runs-on: x, container: 'redis:7', steps: []}}\n"
    where, base = repo(tmp_path, **{".forgejo/workflows/a.yml": job})
    write(where, "compose.yaml", "services: {a: {image: redis:7}}\n")
    write(where, ".forgejo/workflows/a.yml", job + "}\n")
    assert "compose.yaml names redis" in gate(where, base)[1]
    write(where, ".forgejo/workflows/a.yml", job.replace("redis:7", "a"))  # it moved
    assert gate(where, base)[0] is True


def test_an_image_nobody_can_tell_is_red_when_it_is_new(tmp_path):
    old = "ARG A=node:22x\nFROM ${A%x}\n"
    where, base = repo(tmp_path, Dockerfile=old, **{"b/Dockerfile": old})
    write(where, "Dockerfile", old + "RUN true\n")
    assert gate(where, base)[0] is True
    shutil.move(where / "b", where / "c")
    assert gate(where, base)[0] is True
    write(where, "Dockerfile", old + "ARG B\nFROM ${B#x}\n")
    green, out, timings = gate(where, base)
    assert green is False and timings["canon_red"] is True
    said = "Dockerfile cannot be judged: nobody can tell which image that is: FROM ${B#x}"
    assert said in out and "allow" not in out and "nothing added" not in out, out


def test_a_link_that_is_gone_had_what_its_file_has(tmp_path):
    where, _ = repo(tmp_path, **{"deps/real.json": with_npm("express"), "x/a": "",
                                 "z.md": "a\n", ".gitattributes": "* text=auto\n"})  # fmt: skip
    (where / "x/package.json").symlink_to("../deps/real.json")
    git(where, "add", "-A")
    git(where, "commit", "-qm", "base")
    base = git(where, "rev-parse", "HEAD").strip()
    (where / "x/package.json").unlink()
    (where / "z.md").write_bytes(b"b\r\n")  # a warning of git stands before the listing
    write(where, "y/package.json", with_npm("express"))
    assert gate(where, base)[0] is True
    write(where, "y/package.json", with_npm("express", "redis"))
    green, out, _ = gate(where, base)
    assert green is False and "names redis" in out and "names express" not in out


def test_a_link_replaced_by_its_file_adds_nothing(tmp_path):
    where, _ = repo(tmp_path, **{"deps/real.json": with_npm("express"), "x/a": ""})
    (where / "x/package.json").symlink_to("../deps/real.json")
    git(where, "add", "-A")
    git(where, "commit", "-qm", "base")
    base = git(where, "rev-parse", "HEAD").strip()
    (where / "x/package.json").unlink()
    write(where, "x/package.json", with_npm("express"))
    assert gate(where, base)[0] is True
    write(where, "x/package.json", with_npm("express", "redis"))
    green, out, _ = gate(where, base)
    assert green is False and "names redis" in out and "names express" not in out


def test_data_is_no_manifest(tmp_path):
    where, base = repo(tmp_path)
    write(where, "notes.txt", "redis\n")
    write(where, "data/corpus.txt", "word word\n" * 950_000)
    (where / "data/words.txt").symlink_to("/etc/passwd")
    bytes_of(b"r\xe9sum\xe9.pdf".decode("utf-8", "surrogateescape"), b"x")(where)
    assert gate(where, base)[:2] == (True, "$ true\n")
    # of a kind that may be one: said, and no more
    write(where, "data/big.yaml", "- word\n" * 1_300_000)
    (where / "data/a.json").symlink_to("/etc/passwd")
    green, out, _ = gate(where, base)
    assert green is True and "not judged: data/big.yaml: it is longer than 8 MB" in out
    assert "not judged: data/a.json: it is a link out of the repository" in out


def test_what_is_read_by_its_lines_is_said(tmp_path, monkeypatch):
    where, base = repo(tmp_path)
    write(where, "chart/templates/a.yaml", "{{ if .x }}\n{{ end }}\n")
    assert "\nread line by line, not as YAML: chart/templates/a.yaml\n" in gate(where, base)[1]
    write(where, "chart/templates/a.yaml", "{{ if .x }}\nimage: '{{ .r }}/valkey:8'\n{{ end }}\n")
    write(where, "k8s/b.yaml", "image: valkey/valkey:8\n")
    green, out, _ = gate(where, base)
    assert green is True
    assert "\nread line by line, not as YAML: chart/templates/a.yaml\n" in out
    # a parser in Python alone would take minutes for a long one
    monkeypatch.delattr(yaml, "CSafeLoader")
    write(where, "k8s/b.yaml", "#" * (1 << 18) + "\nuses: hashicorp/vault-action@v3\n")
    green, out, _ = gate(where, base)
    assert green is False and "k8s/b.yaml names hashicorp/vault-action" in out
    both = "\nread line by line, not as YAML: chart/templates/a.yaml, k8s/b.yaml\n"
    assert both in out
    monkeypatch.setitem(sys.modules, "yaml", None)  # no parser at all
    write(where, "k8s/b.yaml", "image: redis\n")
    green, out, _ = gate(where, base)
    assert green is False and "k8s/b.yaml names redis" in out and both in out


def test_a_warning_of_git_hides_no_path(tmp_path):
    where, base = repo(tmp_path, **{".gitattributes": "* text=auto\n"})
    (where / "openapi.yaml").write_bytes(b"openapi: 3.1.0\r\ninfo: {}\r\n")
    (where / "package.json").write_bytes(with_npm("express").replace(",", ",\r\n").encode())
    git(where, "add", "-N", "openapi.yaml")  # in the listing with the warnings
    green, out, _ = gate(where, base)
    assert green is False and "package.json names express" in out
    assert "openapi.yaml is a new file" in out


def test_only_manifests_are_read(tmp_path):
    files = {f"data/{i}.bin": "x" * 100 for i in range(300)}
    where, base = repo(tmp_path, **files, **{"a b/größe.yaml": "a: 1\n"})
    for i in range(300):
        write(where, f"data/{i}.bin", "y")
    write(where, "a b/größe.yaml", "services: {a: {image: redis}}\n")
    ran = []

    async def run(cmd, *args, **more):
        ran.append(cmd)
        return await sandbox._run(cmd, *args, **more)

    ok, [out] = asyncio.run(canon.stage(checks_profile.parse(GREEN), str(where), dict(os.environ),
                                        base, run, {}))  # fmt: skip
    assert ok is False and "a b/größe.yaml names redis" in out
    assert len(ran) == 4  # three listings and the one manifest


def test_a_green_canon_is_not_the_red_stage(tmp_path):
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("zod"))
    timings: dict = {}
    asyncio.run(canon.stage(checks_profile.parse(GREEN), str(where), dict(os.environ), base,
                            sandbox._run, timings))  # fmt: skip
    assert timings["canon_ms"] >= 0 and ci_sandbox.stage_of(False, timings) == "setup"


def test_the_gates_own_git_is_used(tmp_path):
    """The gate's git calls have an environment of their own: the checks' one may be of the
    change's making."""
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("express"))
    own = dict(os.environ)
    ok, out = asyncio.run(sandbox.check_workspace(
        str(where), {**own, "GIT_DIR": "/nonexistent"}, "", {}, base, git_env=own))  # fmt: skip
    assert ok is False and "package.json" in out and "is not in this stack" in out


def test_the_red_check_has_a_name(tmp_path):
    """What the worker records of a red gate: the names of the checks that failed."""
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("express"))
    mark = sandbox._FAILED_CHECKS.set([])
    try:
        gate(where, base)
        assert sandbox._FAILED_CHECKS.get() == ["canon"]
    finally:
        sandbox._FAILED_CHECKS.reset(mark)


def test_an_answer_that_answers_nothing_is_said(tmp_path):
    where, base = repo(tmp_path, ALLOW.format('["Exprss"]'))
    write(where, "package.json", with_npm("zod"))
    assert "[canon] allow names exprss, which nothing here avoids" in gate(where, base)[1]


def test_the_stage_says_what_it_does_not_check(tmp_path):
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("zod"))
    green, out, _ = gate(where, base)
    checked, guidance = out.split("checked here: ")[1].split("\nguidance only, not checked: ")
    assert green is True and "web-framework: Express" in checked and "events" not in checked
    assert guidance.startswith("events: publishing to the broker")


def test_the_change_cannot_allow_itself(tmp_path):
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("express"))
    write(where, ".swarm/checks.toml", ALLOW.format('["Express"]'))
    git(where, "add", "-A")
    git(where, "commit", "-qm", "both")
    assert gate(where, base)[0] is False


# --- changing the stack is editing the file ------------------------------------------------------


def test_an_entry_added_to_the_file_is_enforced_without_a_code_change(tmp_path, monkeypatch):
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("mongoose"))
    assert gate(where, base)[0] is True
    edited = tmp_path / "canon.toml"
    with open(canon.PATH) as f:
        edited.write_text(f.read() + '\n[[entry]]\nname = "documents"\nuse = "Postgres"\n'
                          '[entry.avoid.MongoDB]\nnpm = ["mongoose", "mongodb"]\n')  # fmt: skip
    monkeypatch.setattr(canon, "PATH", str(edited))
    green, out, _ = gate(where, base)
    assert green is False and "MongoDB is not in this stack. Use Postgres" in out


def test_a_repository_replaces_an_entry_or_adds_one(tmp_path):
    own = GREEN + ('[[canon.entry]]\nname = "cache"\nuse = "Redis"\n'
                   '[canon.entry.avoid.Memcached]\nimages = ["memcached"]\n')  # fmt: skip
    where, base = repo(tmp_path, own)
    write(where, "compose.yaml", "services:\n  a:\n    image: redis:7\n")
    assert gate(where, base)[0] is True
    write(where, "compose.yaml", "services:\n  a:\n    image: memcached:1\n")
    green, out, _ = gate(where, base)
    assert green is False and "Memcached is not in this stack. Use Redis" in out


def test_the_switch_restores_the_gate_before(tmp_path, monkeypatch):
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("express"))
    monkeypatch.setenv("SWARM_CANON", "0")
    assert gate(where, base)[:2] == (True, "$ true\n")


def test_a_repository_without_a_profile_is_judged_as_before(tmp_path):
    where, base = repo_at_base(
        tmp_path, {"package.json": PACKAGE, "test_a.py": "def test_a():\n    assert True\n"}
    )
    write(where, "package.json", with_npm("express"))
    green, out, _ = gate(where, base)
    assert green is True and "canon" not in out, out


@pytest.mark.parametrize("bad", [
    "[canon]\nallow = 'Express'\n", "[canon]\nexpress = true\n", "[[canon.entry]]\nuse = 'x'\n",
    "[[canon.entry]]\nname = 'x'\nuse = 'y'\n[canon.entry.avoid.Z]\nmaven = ['z']\n",
])  # fmt: skip
def test_a_canon_in_another_form_is_red(tmp_path, bad):
    with pytest.raises(checks_profile.ProfileError):
        checks_profile.parse(GREEN + bad)
    where, base = repo(tmp_path, GREEN + bad)
    green, out, _ = gate(where, base)
    assert green is False and "is invalid" in out


def test_a_canon_file_that_cannot_be_read_is_red(tmp_path, monkeypatch):
    where, base = repo(tmp_path)
    monkeypatch.setattr(canon, "PATH", str(tmp_path / "none.toml"))
    green, out, _ = gate(where, base)
    assert green is False and "the stack canon cannot be read" in out


# --- the file itself, and where it goes ------------------------------------------------------


def test_the_canon_holds_the_organizations_decisions():
    found, _ = canon.load()
    said = {(thing, entry.use) for entry in found for thing in entry.avoid}
    for avoided, used in (
        ("Express", "NestJS"), ("Neo4j", "Postgres with Apache AGE"), ("Redis", "Valkey"),
        ("Vault", "OpenBao"), ("MinIO", "SeaweedFS"), ("Elasticsearch", "OpenSearch"),
        ("Grafana", "Perses"), ("Loki", "OpenSearch"), ("Tempo", "Jaeger"),
        ("Woodpecker", "Forgejo Actions"), ("GitHub Actions", "Forgejo Actions"),
        ("OpenAPI", "buf"),
    ):  # fmt: skip
        assert any(thing == avoided and used in use for thing, use in said), avoided
    checked, guidance = canon.split(found, set())
    assert len(checked) == 9 and len(guidance) == 1 and "outbox" in canon.text(found, set())


def test_the_live_file_is_one_the_gate_can_read(tmp_path, monkeypatch):
    """Whatever its owner makes of it: each entry has its form, each thing it avoids is
    checked or said to be guidance, and the head explains the keys."""
    assert os.path.realpath(READ) == os.path.realpath(LIVE)  # what the gate and the model read
    with open(os.path.join(ROOT, ".swarm", "checks.toml"), "rb") as f:
        assert "conventions/canon.toml" in tomllib.load(f)["protected"]["paths"]
    found, allowed = canon.load(path=LIVE)
    checked, guidance = canon.split(found, allowed)
    said = "\n".join([*checked, *guidance])
    assert found and all(e.use and e.name in said for e in found)
    text = canon.text(found, allowed)
    assert all(f"- {e.name}: {e.use}" in text for e in found)
    # another stack altogether, by editing the file alone
    other = tmp_path / "canon.toml"
    other.write_text('[[entry]]\nname = "web"\nuse = "Express"\n[entry.avoid.NestJS]\n'
                     'npm = ["@nestjs/*"]\n')  # fmt: skip
    monkeypatch.setattr(canon, "PATH", str(other))
    where, base = repo(tmp_path, **{"package.json": "{}"})
    write(where, "package.json", with_npm("express"))
    green, out, _ = gate(where, base)
    assert green is False and "NestJS is not in this stack. Use Express" in out
    assert "Express is not" not in out


def test_no_code_knows_a_name_of_the_canon():
    with open(SHIPPED, "rb") as f:
        things = {t.lower() for e in tomllib.load(f)["entry"] for t in e.get("avoid", {})}
    with open(canon.__file__) as f:
        code = f.read().split('"""', 2)[2]  # the module's own examples aside
    code = "\n".join(line.split("#")[0] for line in code.splitlines())
    code = code.replace("docker.io/library/redis:7@sha256:… -> redis", "")
    assert not [t for t in things if t in code.lower()]


async def test_the_engine_is_given_the_canon_with_the_repositorys_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    where, base = repo(tmp_path, ALLOW.format('["Express"]'))
    work = tmp_path / "work"
    work.mkdir()
    args = await sandbox.engine_setup(str(where), str(work), dict(os.environ), base)
    path = next(a for a in args if a.endswith("STACK.md"))
    with open(path) as f:
        text = f.read()
    assert "Express is allowed in this repository" in text and "not Neo4j (checked)" in text
    assert git(where, "status", "--porcelain") == ""  # never part of the change
    monkeypatch.setenv("SWARM_CANON", "0")
    args = await sandbox.engine_setup(str(where), str(work), dict(os.environ), base)
    assert not any(a.endswith("STACK.md") for a in args)


def test_the_canon_reaches_every_gate(monkeypatch):
    # the escalation lane's, sealed or not: what the worker is told, the gate is told
    monkeypatch.setenv("SWARM_CANON", "0")
    env = sandbox.lane_gate_env(sandbox.build_env())
    assert env["SWARM_CANON"] == "0"
    assert "SWARM_CANON=0" in sealed_gate.command("docker", "n", "/r", "b" * 40, "", env)
    with open(os.path.join(ROOT, "scripts", "escalation_lane.sh")) as f:
        assert "dotenv_value.sh SWARM_CANON" in f.read()  # from deploy/.env too
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        services = yaml.safe_load(f)["services"]
    for name, service in services.items():
        if name == "gate-sandbox" or "AGENT_ROLE" in (service.get("environment") or {}):
            assert "SWARM_CANON" in service["environment"], name
    with open(os.path.join(ROOT, "deploy", "Containerfile.agent")) as f:
        assert "COPY conventions/ conventions/" in f.read()


@pytest.mark.parametrize("ref,name", [
    ("redis", "redis"), ("redis:7", "redis"), ("docker.io/library/redis:7@sha256:a", "redis"),
    ("public.ecr.aws/docker/library/redis:7", "redis"), ("localhost:5000/a/b:1", "a/b"),
    ("quay.io/minio/minio", "minio/minio"), ("'${X:-vault:1}'", "vault"),
    ("redis:${TAG:-7}",
     "redis"), ("${REGISTRY}/redis:7", "redis"), ("${A:-${B:-redis}}:7", "redis"),
    ("${REGISTRY:-docker.io}/redis:7", "redis"), ("{{ .Values.registry }}/redis:7", "redis"),
    ("mirror.example/docker.io/library/redis", "redis"), ("docker://redis:7", "redis"),
    ("registry:5000/x/y", "x/y"), ("${X:?set it}", ""), ("$IMAGE", ""),
])  # fmt: skip
def test_the_name_of_an_image(ref, name):
    assert manifests.image_name(ref) == name


def test_the_stage_alone_costs_no_more_than_git(tmp_path):
    where, base = repo(tmp_path)
    write(where, "package.json", with_npm("express"))
    timings: dict = {}
    profile = checks_profile.parse(GREEN)
    ok, _ = asyncio.run(canon.stage(profile, str(where), dict(os.environ), base, sandbox._run,
                                    timings))  # fmt: skip
    assert ok is False and timings["canon_ms"] < 5000


def names(path, text):
    return {n for _, n in manifests.names_in(path, text)}


@pytest.mark.parametrize("path, text, there", [
    ("package.json", '{"dependencies": {"w": "NPM:express@4"}}', "express"),
    ("package.json", '{"dependencies": {"w": "github:expressjs/express"}}', "express"),
    ("package.json", '{"dependencies": {"w": "expressjs/express#v4"}}', "express"),
    ("package.json",
     '{"dependencies": {"w": "git+ssh://git@github.com/x/express.git#a"}}', "express"),
    ("package.json", '{"dependencies": {"w": "git@github.com:x/express.git"}}', "express"),
    ("package.json", '{"devDependencies": {"w": "https://r.example/@a/b/-/b-1.tgz"}}', "@a/b"),
    ("package.json", '{"overrides": {"a": {"b": "npm:express@4"}}}', "express"),
    ("package.json", '{"pnpm": {"overrides": {"a": "npm:express@4"}}}', "express"),
    ("package.json", '{"x": ' + "1" * 5000 + ', "dependencies": {"express": "4"}}', "express"),
    ("package.json", '{ /* c */ "optionalDependencies": {"express": "4",}, }', "express"),
    ("deno.json", '{"scopes": {"x": {"y": "npm:@redis/client@1/z"}}}', "@redis/client"),
    ("pyproject.toml",
     "[dependency-groups]\nx = 5\n[tool.poetry.dependencies]\nredis = '5'", "redis"),
    ("pyproject.toml", "[tool.uv]\ndev-dependencies = 5\n[project.optional-dependencies]\n"
     "a = ['redis[hiredis] ; python_version > \"3\"']", "redis"),
    ("pyproject.toml", "[dependency-groups]\na = [{include-group = 'b'}, 'redis']", "redis"),
    ("pyproject.toml", "[tool.pdm.dev-dependencies]\na = ['redis~=5']", "redis"),
    ("pyproject.toml", "[tool.hatch.envs.a]\nextra-dependencies = ['redis']", "redis"),
    ("Pipfile", "[dev-packages]\nRedis = '*'", "redis"),
    ("requirements/base.txt", "redis==5 --hash=sha256:a\n", "redis"),
    ("requirements.txt", "-e git+https://x.example/y.git#egg=redis[a]\n", "redis"),
    ("requirements.txt", "redis @ https://x.example/y.whl\n", "redis"),
    ("requirements.txt", "https://x.example/redis-5.0.0-py3-none-any.whl\n", "redis"),
    ("requirements.txt", "https://x.example/neo4j-driver-5.0.tar.gz\n", "neo4j-driver"),
    ("go.mod", "replace a => github.com/redis/go-redis/v9 v9.0.0", "github.com/redis/go-redis/v9"),
    ("go.mod",
     'require (\n\t"github.com/redis/go-redis/v9" v9.0.0\n)', "github.com/redis/go-redis/v9"),
    ("Cargo.toml", "[target.'cfg(unix)'.dependencies]\nredis = '1'", "redis"),
    ("Cargo.toml", "[workspace.dependencies]\nredis = { version = '1' }", "redis"),
    ("Dockerfile", "FROM redis:${V:-7}", "redis"),
    ("Dockerfile", "ARG BASE=redis:7\nFROM ${BASE}", "redis"),
    ("Dockerfile", "ARG R\nFROM $R/library/redis:7", "redis"),
    ("Dockerfile", "FROM \\\n# c\n  redis:7", "redis"),
    ("Dockerfile", "# syntax=x\n# escape=`\nFROM `\nredis:7", "redis"),
    ("Dockerfile", "FROM re\\\ndis:7", "redis"),
    ("Dockerfile", 'FROM re"dis":7', "redis"),
    ("Dockerfile", "FROM r\\edis:7", "redis"),
    ("Dockerfile", "ARG A=re'dis':7\nFROM $A", "redis"),
    ("Dockerfile", "ARG A=redis:7\nFROM ${B:-$A}", "redis"),
    ("Dockerfile", "ARG A=1\nFROM ${A:+redis:7}", "redis"),
    ("Dockerfile", "ARG A=redis:7x\nFROM ${A%x}", "FROM ${A%x}"),
    ("Dockerfile", "ARG A=redis:7x\nARG B=${A%x}\nFROM $B", "FROM $B"),
    ("Dockerfile", "FROM " + "$A" * 2000 + "redis:7", "FROM " + "$A" * 250),
    ("Dockerfile", "FROM redis:${A%x}", "redis"),
    ("Dockerfile", "FROM a%%V%%", "a%%V%%"),
    ("Dockerfile", 'FROM a\nCOPY --fr"om"=redis:7 /a /b', "redis"),
    ("Dockerfile", 'FROM a\nRUN --mount=type=cache,"target=/a b" --mount=from=redis:7 x', "redis"),
    ("Dockerfile", "FROM a\nRUN x \\\\\nFROM redis:7", "redis"),
    ("Dockerfile", "# a comment\n# escape=`\nFROM \\\n  redis:7", "redis"),
    ("Dockerfile", "ARG B=redis:7\nFROM a\nARG B=b\nFROM $B", "redis"),
    ("Dockerfile", "FROM a\nRUN echo $((1<<n))\nFROM redis:7", "redis"),
    ("Dockerfile", 'FROM a\nRUN cat <<<"hello"\nFROM redis:7', "redis"),
    ("Dockerfile", "FROM a\nRUN echo ' <<A '\nFROM redis:7", "redis"),
    ("Dockerfile", "FROM a\nRUN <<END-OF-FILE\ntrue\nEND-OF-FILE\nFROM redis:7", "redis"),
    ("Dockerfile", "FROM a\nCOPY <<A <<-'B' /x/\nx\nA\n\tB\nFROM redis:7", "redis"),
    ("Dockerfile", "FROM a\nCMD <<A\nFROM redis:7", "redis"),
    ("Dockerfile.dev",
     "FROM a\nRUN --mount=type=cache,target=/x --mount=type=bind,from=redis:7 ls", "redis"),
    ("a.Containerfile", "from redis as redis", "redis"),
    ("Dockerfile", "FROM a\nONBUILD COPY --chown=1 --from=redis:7 /a /b", "redis"),
    ("compose.yaml", 'services:\n  a:\n    image: "redis:${T:-7}"', "redis"),
    ("compose.yaml", "services:\n  a:\n    image: >-\n      redis:7", "redis"),
    ("compose.yaml", "services:\n  a:\n    image:\n      !!str redis:7", "redis"),
    ("compose.yaml", "x: &r redis:7\nservices:\n  a:\n    image: *r", "redis"),
    ("compose.yaml", "services:\n  a:\n    ports: !reset []\n    image: redis", "redis"),
    ("compose.yaml",
     "services:\n  a:\n    build:\n      dockerfile_inline: |\n        FROM redis", "redis"),
    ("compose.json", '{"services": {"a": {"image": "redis"}}}', "redis"),
    (".devcontainer/devcontainer.json", '{"image": "redis:7"} // x', "redis"),
    ("k8s/kustomization.yaml", "images:\n  - name: a\n    newName: redis", "redis"),
    ("k8s/a.json", '{"apiVersion": "v1", "spec": {"containers": [{"image": "redis:7"}]}}', "redis"),
    ("k8s/a.yaml", "a: 1\n---\nb:\n  - image: redis:7\n", "redis"),
    ("k8s/a.yaml", "a: 1\n---\nspec: {containers: [{image: redis}]}\nkind: Pod\napiVersion: v1\n",
     "redis"),
    ("deploy/part.yaml", "x:\n  image: redis\n  ports: ['6379']\n", "redis"),
    ("deploy/part.yaml", "x:\n  image: docker.io/redis\n", "redis"),
    ("chart/requirements.yaml", "dependencies:\n- name: redis\n  version: 1.x\n", "redis"),
    ("compose.json", '{"x": "\\\\ud83d \\ud83d\\ude00 \\ud83d", "services": {"a": {"build": '
     '{"dockerfile_inline": "FROM redis"}}}}', "redis"),
    (".github/workflows/a.yml", "jobs: {a: {uses: acme/a/deploy@v1}}", "acme/a/deploy"),
    (".github/workflows/a.yml", "jobs: {a: {uses: acme/a/deploy@v1}}", "acme/a"),
    (".github/workflows/a.yml", "jobs: {a: {uses: 'https://x.a/acme/a.git/b/c@v1'}}", "acme/a/b/c"),
    ("k8s/kustomization.yaml", "helmCharts:\n  - name: redis\n    repo: https://x.a\n", "redis"),
    ("helmfile.yaml", "releases:\n  - name: a\n    chart: bitnami/redis\n", "redis"),
    (".gitlab-ci.yml", "image: redis\n", "redis"),
    ("chart/values.yaml", "a:\n  image:\n    repository: bitnami/redis\n", "bitnami/redis"),
    ("chart/values.yaml", "repository: redis\ntag: '7'\n", "redis"),
    ("chart/templates/a.yaml",
     "{{ if .x }}\n    image: '{{ .r }}/redis:{{ .t }}'\n{{ end }}", "redis"),
    ("argo/app.yaml", "apiVersion: a/v1\nspec:\n  source:\n    chart: redis\n", "redis"),
    ("chart/templates/a.yaml", "{{ if .x }}\n- uses: https://x.a/redis/a.git@v1\n", "redis/a"),
    ("compose.yaml", "#" + "a" * (1 << 21) + "\nservices: {a: {build: {dockerfile_inline: "
     "'FROM redis'}}}", "redis"),
    (".forgejo/workflows/a.yml",
     "jobs: {a: {runs-on: x, container: 'redis:7', steps: []}}", "redis"),
    (".forgejo/workflows/a.yml", "jobs: {a: {steps: [{uses: 'docker://redis:7'}]}}", "redis"),
])  # fmt: skip
def test_the_ways_to_name_a_thing(path, text, there):
    assert manifests.speaks(path) and there in names(path, text)


@pytest.mark.parametrize("path, text", [
    ("package.json", '{"overrides": {"express": "4.21"}, "name": "express"}'),
    ("package.json",
     '{"dependencies": {"x": "../express", "y": "file:../redis", "z": "^1 || ^2"}}'),
    ("go.mod", "module github.com/redis/x\nrequire github.com/redis/a v1.0.0 // indirect"),
    ("go.mod", "exclude (\n\tgithub.com/redis/a v1.0.0\n)\nreplace x => ../redis"),
    ("Dockerfile", "FROM golang AS redis\nFROM a\nCOPY --from=redis /a /b\nCOPY --from=0 /a /b"),
    ("Dockerfile", "FROM a\n# COPY --from=redis:7\nRUN ./migrate --from=redis"),
    ("Dockerfile", "FROM a\nRUN psql <<EOF\nSELECT 1\nFROM redis\nEOF"),
    ("requirements.txt",
     "Redis or another cache\nredis is fast\n# redis\n--index-url https://redis/x"),
    ("k8s/a.yaml", "metadata:\n  annotations:\n    kubectl.kubernetes.io/default-container: redis"),
    ("a.yaml", "text: |\n  container: redis\n  image: redis\n"),
    (".forgejo/workflows/a.yml",
     "jobs: {a: {steps: [{uses: ./redis, with: {repository: x/redis}}]}}"),
    ("package-lock.json", '{"packages": {"node_modules/redis": {"image": "redis"}}}'),
    ("Pipfile", "[scripts]\nredis = 'x'"),
    ("Dockerfile", "ARG B=a\nFROM $B\nARG B=redis:7\nFROM $B"),
    ("Dockerfile", "FROM golang AS redis\nARG A\nFROM \"redis\"\nFROM ${A:+redis}"),
    ("Dockerfile", "FROM a\nRUN cat <<-A <<'B' > /x\nFROM redis\n\tA\nFROM redis\nB"),
    ("docs/cards.yaml", "cards:\n  - title: Cache\n    image: redis\n"),
    ("docs/cards.yaml", "cards:\n  - title: Cache\n    image: redis/logo.png\n"),
    ("docs/panels.yaml", "panels:\n  - chart: redis\n    title: x\n"),
    ("docs/cards.yaml", "image: redis\n---\nservices: {}\n"),
])  # fmt: skip
def test_what_is_no_choice_of_the_change(path, text):
    assert not {n for n in names(path, text) if "redis" in n or "express" in n} - {"golang", "a"}


@pytest.mark.parametrize("path", [
    "dockerfile_cache.py", "docs/dockerfile.md", "tests/test_dockerfile.py",
    "Dockerfile.dockerignore", "composer.lock",
    "docs/a.txt", "src/a.ts", "uv.lock", "Makefile",
])  # fmt: skip
def test_what_is_no_manifest(path):
    assert not manifests.speaks(path)


@pytest.fixture
def seconds():
    """Ends a test that hangs; the readers' loops and patterns let a signal in."""

    def end(*_):
        raise AssertionError("it took more than 10 s")

    before = signal.signal(signal.SIGALRM, end)
    signal.alarm(10)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, before)


@pytest.mark.parametrize("path, piece", [
    ("a.yaml", "image:${"), ("a.yaml", "{{ image: ${a"), ("a.yaml", "["), ("a.yaml", "a: &a [*a,"),
    ("a.yaml",
     "image: '"), ("a.yaml", "\n- image: redis"), ("package.json", '/*'), ("package.json", '"\\'),
    ("package.json",
     ",  "), ("package.json", "//"), ("compose.json", "{"), ("Dockerfile", "FROM ${"),
    ("Dockerfile", "RUN a \\\n"), ("Dockerfile", "#\n"), ("Dockerfile", "RUN <<A\n"),
    ("Dockerfile",
     "ARG a=${a}${a}\n"), ("Dockerfile", "RUN --mount=from=,"), ("requirements.txt", "a-"),
    ("requirements.txt", "/a-1"), ("requirements.txt", "[ "), ("go.mod", "require ( "),
    ("Cargo.toml", "a."), ("Cargo.toml", "[a.b]\n"), ("a.yaml", "- "), ("a.yaml", "a: {"),
    ("a.yaml",
     "? "), ("compose.json", '{"a":'), ("a.json", '["apiVersion",'), ("pyproject.toml", "["),
])  # fmt: skip
def test_no_text_makes_it_hang_or_raise(path, piece, seconds):
    text = piece * ((1 << 20) // len(piece))
    try:
        names(path, text)
    except manifests.NotRead:
        pass


def test_no_text_makes_it_grow_without_a_bound():
    """Names that multiply, and tables that do; in a process of its own with 1 GB."""
    code = (
        """
import resource, sys
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
from agent import manifests
args = ["ARG A=" + "x" * 3900, *(f"ARG b{i}=$A$A" for i in range(300_000)), "FROM $A"]
print(len(max(n for _, n in manifests.names_in("Dockerfile", "\\n".join(args)))))
print(len(manifests.expand("${B}", {"B": "${B}" * 125})))
print(len(manifests.expand("$A" * 99, {"A": args[0]})))
try:
    keys = "".join(f"k{i} = 1\\n" for i in range(50_000))
    manifests.names_in("Cargo.toml", 'x = """
        "a"
        """\\n["a"' + ".a" * 3100 + "]\\n" + keys)
except manifests.NotRead as err:
    print(err)
"""
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                          timeout=30)  # fmt: skip
    assert done.stdout == "500\n4000\n4000\nit has a name of more than 30 parts\n", done.stderr[
        -500:
    ]


@pytest.mark.parametrize("quotes", ['"""', "'''"])
def test_a_long_name_does_not_hide_behind_a_text(quotes):
    """A text in three quotes may end in one more."""
    with pytest.raises(manifests.NotRead, match="more than 30 parts"):
        names("Cargo.toml", f"x = {{a = {quotes}b{quotes}{quotes[0]}, c{'.c' * 40} = 1}}\n")


def test_a_long_text_in_a_toml_file_is_no_long_name():
    dots = "A word. " * 2000 + "." * 5000
    texts = [f'"{dots}"', f"'{dots}'", f'"""a""\n{dots}\\""""""', f"'''\n{dots}'''''",
             f"1 # {dots}", "[" + "1.5, " * 99 + "]"]  # fmt: skip
    for text in texts:
        text = f'[project]\nx = {text}\ndependencies = ["redis"]\n'
        assert "redis" in names("pyproject.toml", text)
