# ruff: noqa: E501
"""PHC-fit round, A5b: an agent's container cannot read what it does not need. Who holds which
token, read from compose's own answer; the rights are asked of a store that keeps account of
them. A real OpenBao says the same live (docs/loop/lane-a/)."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml

from tests.test_p1_commands import ROOT

FILES = (
    "compose.yaml",
    "compose.lite.yaml",
    "compose.packs.yaml",
    "compose.routes.yaml",
    "compose.github.yaml",
)

OTHERS = ("compose.api-tier.yaml", "compose.codex-egress.yaml", "compose.services.yaml")


def services():
    for name in FILES:
        text = open(f"{ROOT}/deploy/{name}").read()
        for service, what in yaml.safe_load(text)["services"].items():
            yield name, service, what


def env_files(what):  # of the store's; .local/github.env is another
    return [
        os.path.basename(x["path"]) for x in what.get("env_file") or [] if "openbao" in x["path"]
    ]


def test_no_file_and_no_container_names_the_root_token():
    for name in FILES + OTHERS:
        assert "dev-root" not in open(f"{ROOT}/deploy/{name}").read(), name
    holds = {}
    for name, service, what in services():
        env = what.get("environment") or {}
        assert "OPENBAO_TOKEN" not in env, (name, service)
        assert "root.env" not in env_files(what)
        for one in env_files(what):
            holds.setdefault(one, set()).add(service)
        if "OPENBAO_ADDR" in env:  # who asks the store has a token, and one alone
            assert (
                len({*env_files(what)} & {"agents.env", "chat.env", "gateway.env", "github.env"})
                == 1
            ), service
    assert holds["server.env"] == {"openbao"}  # the root token: the store's own container
    assert holds["gateway.env"] == {"litellm"} and holds["chat.env"] == {"chat-ingress"}
    assert holds["github.env"] == {"github-issues"}
    assert holds["agents.env"] == {"agent-backend", "agent-frontend", "agent-review", "agent-triage",
                                   "mini-engine", "codex-engine", "pack-runner"}  # fmt: skip


class Store(BaseHTTPRequestHandler):
    """As much of OpenBao as scripts/openbao_access.sh asks for."""

    def log_message(self, *_):
        pass

    def answer(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        store, path = self.server, self.path.removeprefix("/v1/")
        if self.headers["X-Vault-Token"] != store.root:
            return self.answer(403)
        if path == "auth/token/lookup":
            return self.answer(200 if body["token"] in store.tokens else 403)
        if path == "auth/token/create":
            store.tokens[body["id"]] = body
        elif path.startswith("sys/policies/acl/"):
            store.policies[path.rpartition("/")[2]] = body["policy"]
        else:
            store.tuned = body
        return self.answer(204)

    do_PUT = do_POST


@pytest.fixture
def store(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "deploy").mkdir()
    shutil.copy2(f"{ROOT}/scripts/openbao_access.sh", tmp_path / "scripts")
    server = HTTPServer(("127.0.0.1", 0), Store)
    server.root, server.tokens, server.policies = "", {}, {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {"PATH": os.environ["PATH"], "OPENBAO_ADDR": f"http://127.0.0.1:{server.server_port}"}

    def run(*args, ok=True, **more):
        r = subprocess.run([tmp_path / "scripts/openbao_access.sh", *args], env=env | more, text=True,
                           capture_output=True)  # fmt: skip
        assert (r.returncode == 0) is ok, r.stderr
        return r.stdout.strip() if ok else r.stderr

    server.run, server.keys = run, tmp_path / "deploy/.secrets/openbao"
    yield server
    server.shutdown()


def test_the_tokens_are_random_and_made_once(store):
    store.run("keys")
    first = {p.name: p.read_text() for p in store.keys.iterdir()}
    assert len(first) == 9 and all(
        p.stat().st_mode & 0o077 == 0 for p in [store.keys, *store.keys.iterdir()]
    )
    values = [x.split("=")[1].strip() for n, x in first.items() if n != "server.env"]
    assert len(set(values)) == 8 and all(re.fullmatch(r"swarm-[0-9a-f]{48}", v) for v in values)
    assert first["server.env"].split("=")[1] == first["root.env"].split("=")[1]
    store.run("keys")
    assert first == {p.name: p.read_text() for p in store.keys.iterdir()}


def test_each_reads_what_it_needs(store):
    assert store.run("token", "root") == "dev-root"  # a store somebody started by hand
    store.run("keys")
    assert "does not take" in store.run("apply", ok=False)  # another store: 4.4's, still running
    store.root = store.run("token", "root")
    assert store.root not in store.run("apply")
    store.run("apply")
    may = {name: set(re.findall(r'"secret/data/swarm/([^"]+)" { capabilities = \["read"\] }', text))
           for name, text in store.policies.items()}  # fmt: skip
    assert may == {
        "swarm-agents": {"forgejo", "gateway-agents"}, "swarm-chat": {"telegram", "slack", "discord", "forgejo"},
        "swarm-github": {"github", "forgejo"}, "swarm-gateway": {"hosted-*"},
        "swarm-engine": {"forgejo", "gateway-agents", "hosted-*"},
        "swarm-lane": {"forgejo", "claude"},
        "swarm-host": {"forgejo", "telegram", "slack", "discord", "gateway-agents"}}  # fmt: skip
    writes = {name for name, text in store.policies.items() if "create" in text}
    assert writes == {"swarm-gateway"} and not any('/*"' in t for t in store.policies.values())
    assert len(store.tokens) == 7
    for one in store.tokens.values():
        assert one["no_default_policy"] and one["policies"] == [f"swarm-{one['display_name']}"]


def test_who_leases_a_secret_may_read_it(store):
    """Every name that the code asks for, by who asks."""
    store.run("keys")
    store.root = store.run("token", "root")
    store.run("apply", ESCALATION_SECRET_NAME="my-claude")

    def may(who, name):
        rules = re.findall(
            r'"secret/data/swarm/([^"]+)" { capabilities', store.policies[f"swarm-{who}"]
        )
        return any(re.fullmatch(x.replace("*", ".*"), name) for x in rules)

    asked = subprocess.run(["git", "grep", "-hoE", r'lease_secret\("[a-z-]+"', "--", "agent", "ingest", "scripts"],
                           cwd=ROOT, text=True, capture_output=True, check=True).stdout  # fmt: skip
    names = set(re.findall(r'"([a-z-]+)"', asked))
    assert names == {"forgejo", "telegram", "slack", "discord"}, "a new one: who reads it?"
    for name in names:
        assert may("host", name)
    for who, name in (("agents", "gateway-agents"), ("lane", "claude"), ("lane", "my-claude"), ("lane", "forgejo"),
                      ("github", "github"), ("engine", "hosted-claude"), ("gateway", "hosted-openai")):  # fmt: skip
        assert may(who, name), (who, name)
    for name in ("claude", "github", "hosted-claude", "telegram"):
        assert not may("agents", name)
    assert "openbao_access.sh token lane" in open(f"{ROOT}/scripts/escalation_lane.sh").read()


def test_a_lost_root_token_is_made_anew_for_the_server_too(store):
    store.run("keys")
    (store.keys / "root.env").unlink()
    store.run("keys")
    assert (store.keys / "server.env").read_text().split("=")[1] == (
        store.keys / "root.env"
    ).read_text().split("=")[1]


def test_agents_openbao_takes_the_developers_token(tmp_path):
    (tmp_path / "agent").mkdir()
    for name in ("__init__.py", "openbao.py"):
        shutil.copy2(f"{ROOT}/agent/{name}", tmp_path / "agent")

    def token(**env):
        code = "from agent import openbao; print(openbao.OPENBAO_TOKEN)"
        return subprocess.run([sys.executable, "-c", code], cwd=tmp_path, text=True, check=True,
                              env={"PATH": os.environ["PATH"], "PYTHONPATH": str(tmp_path)} | env, capture_output=True).stdout.strip()  # fmt: skip

    assert token() == "dev-root"
    keys = tmp_path / "deploy/.secrets/openbao"
    keys.mkdir(parents=True)
    (keys / "host.env").write_text("OPENBAO_TOKEN=swarm-1\n")
    assert token() == "swarm-1" and token(OPENBAO_TOKEN="mine") == "mine"
    assert token(OPENBAO_TOKEN="") == "swarm-1"
    assert token(OPENBAO_TOKEN="dev-root") == "swarm-1"  # a shell with 4.4's settings


def test_nothing_falls_back_to_the_token_everybody_knows():
    """Only where no token was made: a store somebody started by hand, or a check's own."""
    allowed = {"scripts/openbao_access.sh", "scripts/lane_d_proofs.sh", "scripts/conformance.py",
               "scripts/lane_a_proofs.sh", "agent/openbao.py"}  # fmt: skip
    for name in subprocess.run(["git", "ls-files", "scripts", "Makefile", "mk", "agent", "ingest"], cwd=ROOT,
                               text=True, capture_output=True, check=True).stdout.split():  # fmt: skip
        if name in allowed or name.endswith((".gz", ".png")):
            continue
        for line in open(f"{ROOT}/{name}", errors="replace"):
            # what names 4.4's token to refuse it, or for 4.4's store that still runs
            fine = (
                "!= dev-root ] || unset",
                '[ -s "${token[1]}" ] || token=(-e OPENBAO_TOKEN=dev-root)',
            )
            if "dev-root" in line and not any(x in line for x in fine):
                assert re.search(
                    r"openbao/root\.env 2> /dev/null \| grep \. \|\| echo dev-root", line
                ), (name, line)
