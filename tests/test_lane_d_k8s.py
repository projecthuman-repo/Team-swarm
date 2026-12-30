"""The Kubernetes path (PHC-fit round, lane D, D6), as far as no cluster is needed: what
deploy/k8s/install.sh and its helpers do, run against programs that write down how they were
called; and whether the manifests agree with each other. The path itself, on a cluster:
scripts/k8s_task.sh."""

import base64
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
K8S = os.path.join(ROOT, "deploy", "k8s")
LOCK = dict(
    line.rstrip("\n").split("\t")
    for line in open(os.path.join(ROOT, "deploy", "images.lock"))
    if "\t" in line and not line.startswith("#")
)
AGENTS = ("agent-backend", "agent-frontend", "agent-review", "agent-triage")

STUB = r'''#!{python} -IS
"""kubectl, helm, curl, docker, bao: writes the call down and answers as a cluster would. A
list of answers is given out one by one, the last of them from then on."""
import base64, json, os, sys, time
me, args = os.path.basename(sys.argv[0]), sys.argv[1:]
said, base = " ".join(args), os.environ["STUBS"]
takes = "-i" in args or "/dev/stdin" in said or "@-" in args or " - " in said + " "
stdin = sys.stdin.read() if takes else ""
with open(base + "/calls", "a") as f:
    call = {{"argv": [me, *args], "stdin": stdin, "token": os.environ.get("BAO_TOKEN")}}
    f.write(json.dumps(call) + "\n")
answers = json.load(open(base + "/answers"))
for number, (part, answer) in enumerate(answers.items()):
    if part in f"{{me}} {{said}}":
        if isinstance(answer, list):
            with open(f"{{base}}/seen-{{number}}", "a+") as f:
                f.write(".")
                answer = answer[min(f.tell(), len(answer)) - 1]
        if answer is None:
            sys.exit(1)
        print(answer, end="")
        sys.exit(0)
if me == "helm" and args[:1] == ["version"]:
    print("v4.3.3", end="")
if me == "kubectl" and args[:2] == ["get", "secret"]:
    try:
        held = open(f"{{base}}/secret-{{args[2]}}").read()
    except OSError:
        sys.exit(1)
    print(base64.b64encode(held.encode()).decode(), end="")
if me == "kubectl" and args[:3] == ["create", "secret", "generic"]:
    open(f"{{base}}/secret-{{args[3]}}", "w").write(stdin)
if me == "kubectl" and args[:1] == ["port-forward"]:
    print("Forwarding from 127.0.0.1:9 -> 3000", flush=True)
    time.sleep(20)
'''
CLUSTER = {
    "get nodes -o name": "node/a",
    "get configmap coredns ": "import /etc/coredns/custom/*.server\n",
    "get configmap coredns-custom -n kube-system --ignore-not-found -o name": "",
    "get configmap coredns-custom ": ["", ".:5353 {}"],  # before and after it is there
    "get service swarm-dns": "10.43.0.53",
    "-l kubernetes.io/service-name=kubernetes -o jsonpath={range": "10.1.2.3 ",
    "endpointslices": "6443",
    "caBundle": "Zm9v",
    "config view": "https://a.test:6443",
    "kubectl kustomize": "kustomized",
}


class Tree:
    """A copy of what the scripts read, and the calls they make."""

    def __init__(self, tmp_path):
        self.root, self.stubs = tmp_path / "t", tmp_path / "stubs"
        ignore = shutil.ignore_patterns(".local", ".secrets", ".env", "headroom-assets", "work")
        for name in ("deploy", "scripts", "db"):
            shutil.copytree(os.path.join(ROOT, name), self.root / name, ignore=ignore)
        (self.stubs / "bin").mkdir(parents=True)
        (self.stubs / "calls").touch()
        for name in ("kubectl", "helm", "curl", "docker"):
            stub = self.stubs / "bin" / name
            stub.write_text(STUB.format(python=sys.executable))
            stub.chmod(0o755)
        self.answers(CLUSTER)

    def answers(self, given):
        (self.stubs / "answers").write_text(json.dumps(given))

    def script(self, path, text):
        (self.root / path).write_text("#!/usr/bin/env bash\n" + text)

    def run(self, script, *args, stdin="", **env):
        keep = {k: v for k, v in os.environ.items() if k in ("HOME", "LANG", "TMPDIR")}
        path = f"{self.stubs / 'bin'}:{os.environ['PATH']}"
        env = keep | {"PATH": path, "STUBS": str(self.stubs), "KUBECONFIG": "/a/file"} | env
        return subprocess.run([str(self.root / script), *args], env=env, input=stdin,
                              capture_output=True, text=True, timeout=120)  # fmt: skip

    def calls(self, *program):
        with open(self.stubs / "calls") as f:
            every = [json.loads(line) for line in f]
        return [c for c in every if tuple(c["argv"][: len(program)]) == program]


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def installed(tree, **env):
    tree.script("deploy/k8s/single-node/seed.sh", "echo seeded\n")
    done = tree.run("deploy/k8s/install.sh", **env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


def documents(*parts):
    with open(os.path.join(K8S, *parts)) as f:
        return [d for d in yaml.safe_load_all(f) if d]


def every_manifest():
    for where, _, names in os.walk(K8S):
        for name in names:
            path = os.path.relpath(os.path.join(where, name), K8S)
            if not name.endswith(".yaml") or name in ("kustomization.yaml", "k3s.yaml"):
                continue
            if "values" not in path:
                for doc in documents(path):
                    yield path, doc


def pod_of(doc):
    spec = doc["spec"]
    return spec if doc["kind"] == "Pod" else spec["template"]["spec"]


def value(argv, flag):
    """What `flag` sets last: flag value, or flag=value of a --set."""
    return next((argv[i + 1] for i, a in reversed(list(enumerate(argv))) if a == flag), None)


def settings(argv):
    return dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "--set")


# --- the installer ---------------------------------------------------------------------------


@pytest.mark.parametrize("single", ["0", "1"])
def test_every_chart_has_one_version_and_every_image_is_the_recorded_one(tree, single):
    installed(tree, SINGLE_NODE=single)
    charts = [c["argv"] for c in tree.calls("helm") if c["argv"][1:2] != ["version"]]
    releases = [c[3] for c in charts]
    wanted = [
        "istio-base",
        "istiod",
        "istio-cni",
        "ztunnel",
        "nats",
        "postgres",
        "valkey",
        "openbao",
    ]
    assert releases == wanted + (["opensearch"] if single == "0" else [])
    images = {}
    for argv in charts:
        assert argv[1:3] == ["upgrade", "--install"], "a second run of `install` fails"
        assert re.fullmatch(r"\d+\.\d+\.\d+", value(argv, "--version") or ""), argv
        home = value(argv, "--repo") or argv[4]
        assert home.startswith(("oci://ghcr.io/istio/", "oci://registry-1.docker.io/bitnamicharts/",
                                "https://nats-io.github.io/", "https://openbao.github.io/",
                                "https://opensearch-project.github.io/")), home  # fmt: skip
        given = settings(argv)
        for key, tag in given.items():
            if key.endswith(("image", "fullImageName")):
                images[argv[3], key] = tag
            elif key.lower().endswith("image.tag") and "@" not in tag:
                name = given["image.repository"]
                images[argv[3], key] = f"{name}:{tag}@{given['image.digest']}"
            elif key.lower().endswith("image.tag"):
                name = {"server.image.tag": "openbao/openbao",
                        "image.tag": "opensearchproject/opensearch",
                        "injector.agentImage.tag": "openbao/openbao",
                        "injector.image.tag": "hashicorp/vault-k8s"}[key]  # fmt: skip
                images[argv[3], key] = f"{name}:{tag}"
        if argv[3] in ("istiod", "istio-cni", "ztunnel"):
            assert given["image"].split(":")[1].startswith(value(argv, "--version"))
    assert {release for release, _ in images} == set(releases) - {"istio-base"}
    # a chart starts what it is not told in a version of its own
    assert {key for release, key in images if release == "nats"} == {
        "container.image.fullImageName", "reloader.image.fullImageName",
        "natsBox.container.image.fullImageName"}  # fmt: skip
    assert {key for release, key in images if release == "openbao"} == {
        "server.image.tag", "injector.image.tag", "injector.agentImage.tag"}  # fmt: skip
    for ref in images.values():
        name, _, digest = ref.partition("@")
        assert LOCK[name] == digest, ref


def test_the_order_the_parts_need(tree):
    installed(tree)
    said = [" ".join(c["argv"]) for c in tree.calls()]

    def at(part):
        return next(i for i, s in enumerate(said) if part in s)

    order = ["--install istio-base", "--install istiod", "--install istio-cni",
             "-f swarm-dns.yaml", "patch configmap coredns-custom",
             "rollout restart deployment/coredns", "--install ztunnel",
             "apply -f namespace.yaml", "dataplane-mode=ambient",
             "apply -f networkpolicy-default-deny.yaml",
             "--install nats", "--install openbao", "deployment/openbao-agent-injector", "caBundle",
             "job/jetstream-bootstrap", "apply -f agent-settings.yaml",
             "apply -f agent-backend.yaml"]  # fmt: skip
    assert [at(p) for p in order] == sorted(at(p) for p in order)


def test_the_api_server_is_opened_to_openbao_alone_at_its_own_address(tree):
    addresses = "-l kubernetes.io/service-name=kubernetes -o jsonpath={range"
    assert addresses in CLUSTER
    tree.answers({**CLUSTER, addresses: "10.1.2.3 10.1.2.4 "})
    installed(tree)
    applied = [yaml.safe_load(c["stdin"]) for c in tree.calls("kubectl", "apply", "-f", "-")
               if "NetworkPolicy" in c["stdin"]]  # fmt: skip
    (policy,) = applied
    (rule,) = policy["spec"]["egress"]
    assert [t["ipBlock"]["cidr"] for t in rule["to"]] == ["10.1.2.3/32", "10.1.2.4/32"]
    assert rule["ports"] == [{"protocol": "TCP", "port": 6443}]
    (who,) = policy["spec"]["podSelector"]["matchExpressions"]
    assert who["values"] == ["openbao", "openbao-agent-injector"]


@pytest.mark.parametrize("single", ["0", "1"])
def test_a_secret_is_on_no_command_line_and_made_once(tree, single):
    done = installed(tree, SINGLE_NODE=single)
    names = ["openbao-dev", "forgejo-keys"] if single == "1" else ["litellm-master-key"]
    held = {n: (tree.stubs / f"secret-{n}").read_text() for n in names}
    for name, secret in held.items():
        assert len(secret) >= 32, name
        for call in tree.calls():
            assert secret not in " ".join(call["argv"]), call["argv"]
            assert base64.b64encode(secret.encode()).decode() not in " ".join(call["argv"])
        for form in (secret, base64.b64encode(secret.encode()).decode()):
            assert form not in done.stdout + done.stderr, name
    if single == "1":
        (bao,) = [c for c in tree.calls("helm") if "openbao" in c["argv"][3:4]]
        root = yaml.safe_load(bao["stdin"])["server"]["dev"]["devRootToken"]
        assert root == held["openbao-dev"]
    installed(tree, SINGLE_NODE=single)
    assert {n: (tree.stubs / f"secret-{n}").read_text() for n in names} == held
    made = [c["argv"][4] for c in tree.calls("kubectl", "create", "secret", "generic")]
    assert sorted(made) == sorted(names)


def test_without_the_switch_the_files_of_one_machine_do_not_exist(tree):
    installed(tree)
    said = [c["argv"] for c in tree.calls()]
    assert not [a for a in said if "single-node" in " ".join(a)]
    applied = [a[3] for a in said if a[:3] == ["kubectl", "apply", "-f"]]
    for name in ("streams", "runtimeclass-gvisor", "relay", "vllm", "embeddings", "agent-settings",
                 "agent-backend", "agent-roles", "litellm", "headroom"):  # fmt: skip
        assert f"{name}.yaml" in applied
    shutil.rmtree(tree.root / "deploy/k8s/single-node")
    (tree.stubs / "calls").write_text("")
    for seen in tree.stubs.glob("seen-*"):  # a cluster as new as the first
        seen.unlink()
    done = tree.run("deploy/k8s/install.sh")
    assert done.returncode == 0, done.stderr
    assert [c["argv"] for c in tree.calls()][: len(said)] == [
        a for a in said if a[:3] != ["kubectl", "create", "secret"]
    ]


def test_the_switch_leaves_out_what_one_machine_has_no_room_for(tree):
    installed(tree, SINGLE_NODE="1")
    said = [" ".join(c["argv"]) for c in tree.calls()]
    assert any("kustomize" in s and s.endswith(" single-node") for s in said)
    for part in ("vllm", "opensearch", "embeddings", "headroom", "litellm", "gvisor"):
        assert not [s for s in said if part in s], part
    for release in ("nats", "postgres", "valkey", "openbao", "istiod", "istio-cni", "ztunnel"):
        (argv,) = [c["argv"] for c in tree.calls("helm", "upgrade", "--install", release)]
        given = [argv[i + 1] for i, a in enumerate(argv) if a == "-f"]
        assert f"single-node/values/{release}.yaml" in given
        # its own values come after those of every cluster, which they change
        common = f"values/{release}.yaml"
        assert common not in given or given.index(common) == 0


def test_the_installer_waits_for_what_comes_a_moment_later(tree):
    """A new k3s answers before its node is registered, and `kubectl wait` gives up at once
    where there is none; a pod made before the injector's webhook works has no token."""
    tree.answers({**CLUSTER, "get nodes -o name": ["", "", "node/a"], "caBundle": ["", "Zm9v"]})
    installed(tree)
    said = [" ".join(c["argv"]) for c in tree.calls()]
    asked = [i for i, s in enumerate(said) if "get nodes -o name" in s]
    assert len(asked) == 3 and said[asked[-1] + 1].startswith("kubectl wait ") and (
        " node --all " in said[asked[-1] + 1])  # fmt: skip
    asked = [i for i, s in enumerate(said) if "caBundle" in s]
    assert len(asked) == 2 and asked[-1] < said.index("kubectl apply -f agent-backend.yaml")


@pytest.mark.parametrize("single", ["0", "1"])
def test_a_chart_that_opens_a_way_out_stops_the_installer_before_the_agents(tree, single):
    tree.answers({**CLUSTER, "get networkpolicy": "postgres valkey "})
    done = tree.run("deploy/k8s/install.sh", SINGLE_NODE=single)
    assert done.returncode == 1 and "with a way out: postgres valkey (" in done.stderr
    (asked,) = [c["argv"] for c in tree.calls("kubectl", "get", "networkpolicy")]
    assert "app.kubernetes.io/managed-by=Helm" in asked and "-n" in asked
    said = [" ".join(c["argv"]) for c in tree.calls()]
    assert not [s for s in said if "kustomize" in s or "agent-" in s and "apply" in s]
    last = max(i for i, s in enumerate(said) if s.startswith("helm upgrade"))
    assert last < next(i for i, s in enumerate(said) if "get networkpolicy" in s)


@pytest.mark.parametrize("switch", ["yes", "2", "true"])
def test_a_switch_that_is_neither_is_refused(tree, switch):
    done = tree.run("deploy/k8s/install.sh", SINGLE_NODE=switch)
    assert done.returncode == 2 and "SINGLE_NODE" in done.stderr
    assert not tree.calls()


def test_a_cluster_that_is_given_gets_no_k3s_and_a_silent_one_stops_it(tree):
    installed(tree)
    assert not tree.calls("curl")
    tree.answers({"kubectl version": None})
    done = tree.run("deploy/k8s/install.sh")
    assert done.returncode == 1 and "no cluster answers through /a/file" in done.stderr


def test_k3s_comes_at_one_version_and_only_from_the_recorded_installer(tree):
    text = (tree.root / "deploy/k8s/install.sh").read_text()
    assert "get.k3s.io" not in text
    assert re.search(r"^K3S_VERSION=v\d+\.\d+\.\d+\+k3s\d+$", text, re.M)
    version = re.search(r"^K3S_VERSION=(\S+)$", text, re.M)[1]
    node = (tree.root / "scripts/k8s_node.sh").read_text()
    assert f"rancher/k3s:{version.replace('+', '-')}@sha256:" in node, "two versions of k3s"
    # k3s opens the whole range of node ports to every pod, whatever a policy says (seen). Its
    # settings name the range: a flag would win over what the owner of the machine writes there
    assert documents("node", "k3s.yaml") == [{"service-node-port-range": "32766-32767"}]
    assert "node-port-range=" not in text + node
    assert "/deploy/k8s/node/k3s.yaml:/etc/rancher/k3s/config.yaml.d/00-swarm.yaml:ro" in node
    # what the address gives is not what was recorded: it is not run
    text = text.replace("K3S_CONFIG=/etc/rancher/k3s/k3s.yaml", f"K3S_CONFIG={tree.root}/none")
    text = text.replace("[ -d /run/systemd/system ]", "true")
    (tree.root / "deploy/k8s/install.sh").write_text(text)
    tree.answers({"curl": f"touch {tree.root}/ran\n"})
    done = tree.run("deploy/k8s/install.sh", KUBECONFIG="")
    assert done.returncode == 1 and "another than the one recorded" in done.stderr
    assert not (tree.root / "ran").exists()


@pytest.mark.parametrize(
    ("where", "text", "ours"),
    [
        ("", "", True),
        ("config.yaml", "disable: servicelb\n# service-node-port-range: 1-2\n", True),
        ("config.yaml", '"service-node-port-range": 30000-32767\n', False),
        ("config.yaml.d/00-mine.yaml", "service-node-port-range: 30000-32767\n", False),
        ("config.yaml.d/mine.yml", "service-node-port-range: 30000-32767\n", False),
        ("config.yaml.d/00-swarm.yaml", "service-node-port-range: 32000-32767\n", False),
        # k3s does not read these
        ("config.yaml.d/mine.yaml.bak", "service-node-port-range: 30000-32767\n", True),
        ("config.yaml.d/old/mine.yaml", "service-node-port-range: 30000-32767\n", True),
    ],
)
def test_the_range_of_node_ports_is_the_owners_where_the_owner_names_one(tree, where, text, ours):
    script = tree.root / "deploy/k8s/install.sh"
    settings = tree.root / "rancher"
    code = script.read_text().replace("/etc/rancher/k3s", str(settings))
    code = code.replace("[ -d /run/systemd/system ]", "true")
    file = settings / "config.yaml.d/00-swarm.yaml"
    k3s = f'echo "$INSTALL_K3S_EXEC" > {tree.root}/ran\necho x > {settings}/k3s.yaml\n'
    k3s += f"cat {file} >> {tree.root}/ran || true\n"  # k3s keeps the rules it started with
    recorded = hashlib.sha256(k3s.encode()).hexdigest()
    script.write_text(re.sub(r"(?m)^(K3S_INSTALLER_SHA)=\S+", rf"\1={recorded}", code))
    settings.mkdir()
    if where:
        (settings / where).parent.mkdir(parents=True, exist_ok=True)
        (settings / where).write_text(text)
    tree.answers({**CLUSTER, "curl": k3s})
    for name, does in (("id", "echo 1000"), ("sudo", f'echo "$1" >> {tree.root}/sudo; "$@"')):
        stub = tree.stubs / "bin" / name
        stub.write_text(f"#!/bin/sh\n{does}\n")
        stub.chmod(0o755)
    done = tree.run("deploy/k8s/install.sh", KUBECONFIG="")
    assert done.returncode == 0, done.stderr
    flags, _, read = (tree.root / "ran").read_text().partition("\n")
    assert flags == "--disable=traefik"
    assert (yaml.safe_load(read or "{}") == {"service-node-port-range": "32766-32767"}) is ours
    if where:  # as it was, whoever's it is
        assert (settings / where).read_text() == text
    # what is there can be root's alone, to read as to write
    asked = (tree.root / "sudo").read_text().split()
    assert asked == (["grep", "mkdir", "cp"] if ours else ["grep"])


def test_a_machine_without_systemd_is_told_what_to_do(tree):
    text = (tree.root / "deploy/k8s/install.sh").read_text()
    text = text.replace("K3S_CONFIG=/etc/rancher/k3s/k3s.yaml", f"K3S_CONFIG={tree.root}/none")
    text = text.replace("/run/systemd/system", f"{tree.root}/none").replace(
        "openrc-run", "none-such"
    )
    (tree.root / "deploy/k8s/install.sh").write_text(text)
    done = tree.run("deploy/k8s/install.sh", KUBECONFIG="")
    assert done.returncode == 1 and "scripts/k8s_node.sh up" in done.stderr
    assert not tree.calls("curl")


# --- the manifests agree ---------------------------------------------------------------------


def test_the_injector_reads_every_annotation_and_the_token_has_the_form_the_agent_reads():
    seen = 0
    for path, doc in every_manifest():
        meta = doc["metadata"] if doc["kind"] == "Pod" else doc.get("spec", {}).get("template", {})
        notes = (meta if doc["kind"] == "Pod" else meta.get("metadata", {})).get("annotations", {})
        assert not [n for n in notes if n.startswith("openbao.org/")], f"{path}: read by nobody"
        if notes.get("vault.hashicorp.com/agent-inject") != "true":
            continue
        seen += 1
        assert notes["vault.hashicorp.com/role"] == "swarm-agent"
        assert (
            notes["vault.hashicorp.com/agent-inject-secret-forgejo"] == "secret/data/swarm/forgejo"
        )
        template = notes["vault.hashicorp.com/agent-inject-template-forgejo"]
        assert 'export FORGEJO_TOKEN="{{ .Data.data.token }}"' in template.splitlines()
        pod = pod_of(doc)
        assert pod["serviceAccountName"] == "swarm-agent"
        env = {e["name"]: e.get("value") for e in pod["containers"][0]["env"]}
        assert env["OPENBAO_INJECTED_DIR"] == "/vault/secrets"  # where the injector writes
    assert seen == len(AGENTS) + 1  # and the front door


BAO = [  # all that openbao.sh changes, word for word: the agents' rights are nothing else
    "write auth/kubernetes/config kubernetes_host=https://kubernetes.default.svc",
    "policy write swarm-agent -",
    "write auth/kubernetes/role/swarm-agent bound_service_account_names=swarm-agent "
    "bound_service_account_namespaces=swarm policies=swarm-agent ttl=15m",
]


@pytest.mark.parametrize("there", [False, True])
def test_the_agents_may_read_one_secret_for_a_quarter_of_an_hour_and_nothing_else(tree, there):
    (tree.stubs / "bin" / "bao").write_bytes((tree.stubs / "bin" / "kubectl").read_bytes())
    pod = '[ "$*" != "${*#exec -i -n swarm openbao-0 -c openbao -- sh -c }" ] || exit 9\nshift 8\n'
    (tree.stubs / "bin" / "kubectl").write_text(f'#!/bin/sh\n{pod}exec "$@"\n')
    (tree.stubs / "bin" / "bao").chmod(0o755)
    tree.answers({"secrets list": '{"secret/": 1}' if there else '{"sys/": 1}',
                  "auth list": '{"kubernetes/": 1}' if there else '{"token/": 1}'})  # fmt: skip
    done = tree.run("deploy/k8s/openbao.sh", stdin="the-root-token\n")
    assert done.returncode == 0, done.stderr
    assert "root-token" not in done.stdout + done.stderr
    calls = tree.calls("bao")
    assert {c["token"] for c in calls} == {"the-root-token"}
    said = [" ".join(c["argv"][1:]) for c in calls]
    assert not [s for s in said if "root-token" in s]
    new = [] if there else ["secrets enable -path=secret kv-v2", "auth enable kubernetes"]
    asked = ("token lookup", "secrets list -format=json", "auth list -format=json")
    assert sorted(s for s in said if s not in asked) == sorted(BAO + new)
    (policy,) = [c["stdin"].strip() for c in calls if c["argv"][1] == "policy"]
    assert policy == 'path "secret/data/swarm/forgejo" { capabilities = ["read"] }'


def test_a_token_openbao_does_not_know_changes_nothing(tree):
    (tree.stubs / "bin" / "bao").write_bytes((tree.stubs / "bin" / "kubectl").read_bytes())
    (tree.stubs / "bin" / "bao").chmod(0o755)
    (tree.stubs / "bin" / "kubectl").write_text('#!/bin/sh\nshift 8\nexec "$@"\n')
    tree.answers({"token lookup": None})
    done = tree.run("deploy/k8s/openbao.sh", stdin="wrong\n")
    assert done.returncode == 1 and "that token is refused" in done.stderr
    assert [c["argv"][1:] for c in tree.calls("bao")] == [["token", "lookup"]]


def test_a_missing_optional_secret_does_not_hold_the_gateway_back():
    (gateway,) = [d for d in documents("litellm.yaml") if d["kind"] == "Deployment"]
    notes = gateway["spec"]["template"]["metadata"]["annotations"]
    assert notes["vault.hashicorp.com/agent-inject"] == "false"


def test_the_agents_find_every_service_under_its_name_and_port():
    services = {}
    for _, doc in every_manifest():
        if doc["kind"] == "Service":
            ports = {p["port"] for p in doc["spec"]["ports"]}
            assert services.setdefault(doc["metadata"]["name"], ports) == ports
    # the charts' own, by the names their releases and values give them (seen on the cluster)
    services |= {"nats": {4222}, "postgres": {5432}, "valkey-primary": {6379}}
    with open(os.path.join(K8S, "values", "postgres.yaml")) as f:
        assert yaml.safe_load(f)["fullnameOverride"] == "postgres"
    wanted = ("NATS_URL", "DATABASE_URL", "VALKEY_URL", "OPENAI_API_BASE", "FORGEJO_URL")
    pods = [
        d
        for _, d in every_manifest()
        if d["metadata"]["name"] in AGENTS and d["kind"] == "Deployment"
    ]
    assert len(pods) == len(AGENTS)
    for doc in pods:
        env = {e["name"]: e.get("value") for e in pod_of(doc)["containers"][0]["env"]}
        for name in wanted:
            host, port = re.search(r"//(?:[^@/]*@)?([^:/]+):(\d+)", env[name]).groups()
            assert int(port) in services[host], f"{name}={env[name]}"
        # litellm, in aider, sends nothing at all without a key; and it is no secret
        assert env["OPENAI_API_KEY"] == "none"
        assert pod_of(doc)["shareProcessNamespace"] is True  # compose's `init: true`


def test_the_model_of_the_proof_stands_where_the_agents_look_for_vllm():
    def service(*path):
        (found,) = [d for d in documents(*path) if d["kind"] == "Service"]
        return found["metadata"]["name"], found["spec"]["ports"][0]["port"]

    assert service("single-node", "scripted-model.yaml") == service("vllm.yaml")
    with open(os.path.join(K8S, "single-node", "kustomization.yaml")) as f:
        assert "scripted" not in f.read()
    with open(os.path.join(K8S, "install.sh")) as f:
        assert "scripted" not in f.read(), "an installation has no scripted model"


def test_no_pod_of_the_namespace_has_a_way_out_but_the_ones_named_here():
    """Policies add up: whatever one of them opens is open. So each is held to its words."""
    policies = {d["metadata"]["name"]: d["spec"] for _, d in every_manifest()
                if d["kind"] == "NetworkPolicy"}  # fmt: skip
    system = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}}}
    names = system | {"podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}
    ports = [{"protocol": p, "port": 5353} for p in ("UDP", "TCP")]  # not 53
    assert policies.pop("default-deny-egress") == {
        "podSelector": {}, "policyTypes": ["Egress"],
        "egress": [{"to": [{"podSelector": {}}]}, {"to": [names], "ports": ports}]}  # fmt: skip
    (rule,) = policies.pop("openbao-to-apiserver")["egress"]
    assert rule["to"] == [{"ipBlock": {"cidr": "APISERVER"}}] and len(rule["ports"]) == 1
    # for the one-time pull of a model, by hand; test_review_round_fixes holds its first half
    dns = policies.pop("embeddings-model-pull-dns")
    assert dns["podSelector"] == {"matchLabels": {"app": "embeddings"}}
    ports = [{"protocol": p, "port": 53} for p in ("UDP", "TCP")]
    assert dns["egress"] == [{"to": [system], "ports": ports}]
    assert set(policies) == {"embeddings-model-pull"}
    with open(os.path.join(K8S, "install.sh")) as f:
        assert "embeddings-model-pull-dns" not in f.read()
    with open(os.path.join(K8S, "embeddings.yaml")) as f:
        header = f.read().split("apiVersion:")[0]
    steps = [header.index(f"kubectl {verb} -f deploy/k8s/embeddings-model-pull-dns.yaml")
             for verb in ("apply ", "delete")]  # fmt: skip
    assert steps[0] < header.index("ollama pull all-minilm") < steps[1]


@pytest.mark.parametrize("chart", ["postgres", "valkey"])
def test_a_chart_brings_no_policy_of_its_own(chart):
    """Theirs says `egress: [{}]`: an agent came out through both pods, seen on the cluster."""
    (values,) = documents("values", f"{chart}.yaml")
    policy = (values["primary"] if chart == "postgres" else values)["networkPolicy"]
    assert policy == {"enabled": False}
    (small,) = documents("single-node", "values", f"{chart}.yaml")
    assert "networkPolicy" not in {*small, *small["primary"]}
    assert values["global"]["security"]["allowInsecureImages"] is True


def test_the_swarm_has_a_name_server_that_knows_the_clusters_names_alone(tree):
    """The cluster's own hands every other name on to the internet, and a name can carry
    anything out (seen: github.com resolved in an agent's pod)."""
    (config,), (service,) = documents("coredns-custom.yaml"), documents("swarm-dns.yaml")
    assert (config["metadata"]["name"], config["metadata"]["namespace"]) == (
        "coredns-custom", "kube-system")  # fmt: skip
    ((file, text),) = config["data"].items()
    assert file.endswith(".server")
    blocks = dict(re.findall(r"^(\S+) \{\n(.*?)^\}$", text, re.M | re.S))
    said = {zone: " ".join(body.split()) for zone, body in blocks.items()}
    assert said == {".:5353": "errors template ANY ANY { rcode NXDOMAIN }",
                    "cluster.local:5353": "errors forward . 127.0.0.1:53"}  # fmt: skip
    assert service["metadata"]["namespace"] == "kube-system"
    assert service["spec"]["selector"] == {"k8s-app": "kube-dns"}  # the policy's pods and port
    assert [(p["protocol"], p["port"], p["targetPort"]) for p in service["spec"]["ports"]] == [
        ("UDP", 53, 5353), ("TCP", 53, 5353)]  # fmt: skip
    # ztunnel asks it, and it alone, for the pods of the mesh, whose questions all go there
    installed(tree)
    (argv,) = [c["argv"] for c in tree.calls("helm", "upgrade", "--install", "ztunnel")]
    assert settings(argv)["dnsConfig.nameservers"] == "{10.43.0.53}"
    assert value(argv, "-f") == "values/ztunnel.yaml"
    (values,) = documents("values", "ztunnel.yaml")
    assert values["dnsPolicy"] == "None" and "nameservers" not in values["dnsConfig"]
    (argv,) = [c["argv"] for c in tree.calls("helm", "upgrade", "--install", "istio-cni")]
    assert value(argv, "-f") == "values/istio-cni.yaml"
    (values,) = documents("values", "istio-cni.yaml")
    assert values["ambient"]["dnsCapture"] is True
    # but one, which asks for a public name while its model is pulled and is closed otherwise
    apart = [doc for _, doc in every_manifest() if "ambient.istio.io/" in json.dumps(doc)]
    (pod,) = [d["spec"]["template"]["metadata"] for d in apart]
    assert pod["labels"] == {"app": "embeddings"}
    assert pod["annotations"] == {"ambient.istio.io/dns-capture": "false"}


def test_coredns_is_restarted_when_its_file_is_new_and_only_then(tree):
    installed(tree)
    assert tree.calls("kubectl", "rollout", "restart", "deployment/coredns")
    (tree.stubs / "calls").write_text("")
    tree.answers({**CLUSTER, "get configmap coredns-custom ": ".:5353 {}"})
    installed(tree)
    assert not tree.calls("kubectl", "rollout", "restart")


@pytest.mark.parametrize("there", [False, True])
def test_the_names_of_the_clusters_owner_stay(tree, there):
    """The ConfigMap is the whole cluster's. `kubectl apply` of ours, by the client or by the
    server, took the keys away that its owner had applied (seen on the cluster)."""
    asked = "get configmap coredns-custom -n kube-system --ignore-not-found -o name"
    assert asked in CLUSTER
    tree.answers({**CLUSTER, asked: "configmap/coredns-custom\n" if there else ""})
    installed(tree)
    said = [" ".join(c["argv"][1:]) for c in tree.calls("kubectl")]
    ours = [s for s in said if "coredns-custom" in s and not s.startswith("get ")]
    made = [] if there else ["create configmap coredns-custom -n kube-system"]
    assert ours == [*made, "patch configmap coredns-custom -n kube-system --type=merge "
                    "--patch-file coredns-custom.yaml"]  # fmt: skip


def test_a_cluster_whose_coredns_takes_no_server_is_refused(tree):
    tree.answers({**CLUSTER, "get configmap coredns ": ".:53 {\n forward . /etc/resolv.conf\n}\n"})
    done = tree.run("deploy/k8s/install.sh")
    assert done.returncode == 1 and "takes no server from the ConfigMap" in done.stderr
    assert not tree.calls("kubectl", "apply")


def closed_first(pod, image):
    """The pod's kernel sends no ping for it, and its first container waits for the policy."""
    assert {"name": "net.ipv4.ping_group_range", "value": "1 0"} in pod["sysctls"]
    first = pod["initContainers"][0]
    assert first["name"] == "no-way-out" and first["image"] == image
    assert first["command"] == ["bash", "/swarm/no_way_out.sh"]
    assert first["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    assert first["securityContext"]["allowPrivilegeEscalation"] is False
    (mount,) = first["volumeMounts"]
    assert mount == {"name": "no-way-out", "mountPath": "/swarm", "readOnly": True}
    volume = {"name": "no-way-out", "configMap": {"name": "no-way-out"}}
    assert volume in pod["volumes"]


# the pods that run what somebody here wrote; every other one is closed before it starts
OURS = {"outbox-relay", "vllm", "embeddings", "embeddings-model-pull", "headroom", "litellm",
        "jetstream-bootstrap", "forgejo", "scripted-model", "front-door", "egress-control",
        "egress-far", "egress-node"}  # fmt: skip


def test_the_pods_an_agents_code_runs_in_are_closed_before_it_starts(tree):
    """Seen on the cluster: a ping with a text in it left an agent's pod, for k3s lets pings
    pass whatever a policy says; and a new pod reached the world for its first 50 ms."""
    kinds = ("Pod", "Job", "Deployment", "StatefulSet", "DaemonSet", "CronJob")
    pods = [d for _, d in every_manifest() if d["kind"] in kinds]
    others = [d for d in pods if d["metadata"]["name"] not in OURS]
    assert sorted(d["metadata"]["name"] for d in others) == sorted([*AGENTS, "skill-runner"])
    for pod in map(pod_of, others):
        assert pod["securityContext"]["runAsNonRoot"] is True
        image = pod["containers"][0]["image"]
        closed_first({**pod, "sysctls": pod["securityContext"]["sysctls"]}, image)
    (values,) = documents("values", "postgres.yaml")
    primary = values["primary"]
    closed_first(
        {"sysctls": primary["podSecurityContext"]["sysctls"], "volumes": primary["extraVolumes"],
         "initContainers": primary["initContainers"]},
        "pgvector/pgvector:1.0.0-pg16@" + LOCK["pgvector/pgvector:1.0.0-pg16"])  # fmt: skip
    # the script is there before the first of them, and a target image is in both containers
    installed(tree, AGENT_IMAGE="mine:1")
    argvs = [" ".join(c["argv"]) for c in tree.calls()]
    made = next(i for i, a in enumerate(argvs) if "create configmap no-way-out" in a)
    denied = next(i for i, a in enumerate(argvs) if "networkpolicy-default-deny.yaml" in a)
    chart = next(a for a in argvs if "upgrade --install postgres" in a)  # and its own image
    assert "image.repository=pgvector/pgvector --set image.tag=1.0.0-pg16 --set" in chart
    first = next(i for i, a in enumerate(argvs) if "upgrade --install postgres" in a)
    assert denied < made < first and "--from-file=no_way_out.sh" in argvs[made]
    swapped = [a for a in argvs if " set image " in a]
    assert len(swapped) == 4 and all(a.endswith("agent=mine:1 no-way-out=mine:1") for a in swapped)


@contextlib.contextmanager
def answered(server, each, times):
    """`each(number, what came)` on a thread of its own: a connection, or a datagram and who sent
    it. The thread has ended before the socket is closed: it would go on with the number of one
    that is, which is the next test's socket by then (seen). What fails in it fails the test."""
    over, wrong = threading.Event(), []
    server.settimeout(0.05)

    def work():
        number = 0
        while number < times and not over.is_set():
            with contextlib.suppress(TimeoutError):
                got = server.recvfrom(500) if server.type == socket.SOCK_DGRAM else server.accept()
                try:
                    each(number, got)
                except AssertionError as e:
                    wrong.append(e)
                number += 1

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join(20)
        assert not thread.is_alive() and not wrong, wrong


CLOSED = r"closed after \d+ s, {} answer\(s\) before that"
# in which rounds the API server answers, the cluster's name server and NATS do, how long it may
# take, what is said
ALL, NONE = range(200), ()
ROUNDS = {
    "the policy came after two rounds": (range(2), range(2), ALL, 60, CLOSED.format(2)),
    "the policy was there": (NONE, NONE, ALL, 60, CLOSED.format(0)),
    "no policy": (ALL, ALL, ALL, 1, "after .* reaches the API server and the cluster's name "
                                    "server: the cluster does not enforce the network policy .*"),
    # the API server is part of k3s, and the pods outlive its restart: five of them passed (seen)
    "no policy, k3s restarts": ([0, 1], ALL, ALL, 4, "after .* still reaches the cluster's name "
                                                     "server: .* does not enforce .*"),
    "no policy, no such name server": (ALL, NONE, ALL, 1, "after .* reaches the API server: .*"),
    # after a restart of the node the mesh carried nobody for some seconds, and pods without
    # any policy took that for theirs (seen)
    "the mesh starts, no policy": (range(5, 200), range(5, 200), range(4, 200), 4,
                                   "after .* does not enforce .*"),
    "the mesh starts, then the policy": (range(4, 6), range(4, 6), range(4, 200), 60,
                                         CLOSED.format(2)),
    "the mesh comes and goes": (NONE, NONE, [0, 1, 3, 4, 6, 7, 8], 60, CLOSED.format(0), 9),
    "nobody at all": (NONE, NONE, NONE, 1,
                      "after .* nats does not answer .* the others' silence .*"),
}  # fmt: skip


@pytest.mark.parametrize("case", ROUNDS)
def test_a_pod_waits_until_only_its_neighbours_answer(case):
    """deploy/k8s/no_way_out.sh; a connection alone is the mesh's, and no answer."""
    outside, names, inside, limit, said, *rounds = ROUNDS[case]
    heard = []

    def page(rounds):
        def asked(number, came):
            with came[0] as conn:
                if number in rounds:
                    said = b""
                    while not said.endswith(b"\r\n\r\n") and (more := conn.recv(200)):
                        said += more  # bash sends it line by line
                    assert said == b"GET / HTTP/1.0\r\n\r\n"
                    conn.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\nClient sent")

        return asked

    def speaks(number, came):
        with came[0] as conn:
            heard.append(number)
            if number in inside:
                conn.sendall(b'INFO {"server_id":"x"} \r\n')

    with (
        socket.create_server(("127.0.0.1", 0)) as api,
        socket.create_server(("127.0.0.1", 0)) as dns,
        socket.create_server(("127.0.0.1", 0)) as nats,
        answered(api, page(outside), 200),
        answered(dns, page(names), 200),
        answered(nats, speaks, 200),
    ):
        env = {"PATH": os.environ["PATH"], "KUBERNETES_SERVICE_HOST": "127.0.0.1",
               "KUBERNETES_SERVICE_PORT": str(api.getsockname()[1]),
               "NO_WAY_OUT_NAMES": f"127.0.0.1:{dns.getsockname()[1]}",
               "NO_WAY_OUT_NEIGHBOUR": f"127.0.0.1:{nats.getsockname()[1]}",
               "NO_WAY_OUT_LIMIT": str(limit)}  # fmt: skip
        run = ["bash", os.path.join(K8S, "no_way_out.sh")]
        done = subprocess.run(run, env=env, capture_output=True, text=True, timeout=60)
    text = done.stdout.replace(env["NO_WAY_OUT_NEIGHBOUR"], "nats")
    assert re.fullmatch(f"no-way-out: {said}\n", text), text + done.stderr
    assert done.returncode == (0 if "closed" in said else 1)
    assert not rounds or rounds == [len(heard)]  # three in a row, and no fewer
    del env["KUBERNETES_SERVICE_HOST"]
    assert subprocess.run(run, env=env, capture_output=True, timeout=60).returncode == 1


def test_a_pod_asks_its_neighbours_by_number(tmp_path):
    """A pod under gVisor resolves no name in the mesh, and no skill ran there any more (seen)."""
    with open(os.path.join(K8S, "no_way_out.sh")) as f:
        text = f.read()
    conf = tmp_path / "resolv.conf"
    conf.write_text("search swarm.svc.cluster.local\nnameserver 10.43.0.10\nnameserver 1.1.1.1\n")
    assert text.count("/etc/resolv.conf") == 1
    whole = text.replace("/etc/resolv.conf", str(conf))
    text = whole.split("answers() {")[0]
    run = ["bash", "-c", text + 'echo "$NEIGHBOUR $NAMES"']
    env = {"PATH": os.environ["PATH"], "NATS_SERVICE_HOST": "10.43.7.7"}
    said = subprocess.run(run, env=env, capture_output=True, text=True).stdout
    assert said == "10.43.7.7:4222 10.43.0.10:9153\n"
    del env["NATS_SERVICE_HOST"]  # the pod is older than the service
    assert subprocess.run(run, env=env, capture_output=True, text=True).stdout.startswith("nats:4")
    conf.write_text("nameserver 10.43.0.10")  # no end of the line
    said = subprocess.run(run, env=env, capture_output=True, text=True).stdout
    assert said == "nats:4222 10.43.0.10:9153\n"
    # whom it cannot ask, it does not take for silent
    conf.write_text("search x\n")
    env.update(KUBERNETES_SERVICE_HOST="127.0.0.1", KUBERNETES_SERVICE_PORT="1")
    done = subprocess.run(["bash", "-c", whole], env=env, capture_output=True, text=True, timeout=9)
    assert done.returncode == 1 and "does not know the cluster's name server" in done.stdout


def patched():
    """What kustomize makes of single-node/, for the operations its patches use."""
    (kust,) = documents("single-node", "kustomization.yaml")
    docs = [d for path in kust["resources"] for d in documents("single-node", path)]
    images = {i["name"]: f"{i['newName']}:{i['newTag']}" for i in kust["images"]}
    for doc in docs:
        if doc["kind"] in ("Deployment", "Job"):
            for c in pod_of(doc)["containers"] + pod_of(doc).get("initContainers", []):
                name = c["image"].split("@")[0].rsplit(":", 1)[0]
                c["image"] = images.get(name, c["image"])
    for patch in kust["patches"]:
        kind, name = patch["target"]["kind"], patch["target"]["name"]
        hit = [d for d in docs if d["kind"] == kind and re.fullmatch(name, d["metadata"]["name"])]
        assert hit, patch["target"]
        for doc in hit:
            for op in yaml.safe_load(patch["patch"]):
                *way, last = op["path"].strip("/").split("/")
                at = doc
                for step in way:
                    at = at[int(step)] if isinstance(at, list) else at[step]
                assert op["op"] == "add" or last in at, op
                at[last] = op["value"]
    return docs


def test_one_machine_has_one_pod_of_each_and_its_own_images():
    docs = patched()
    names = {d["metadata"]["name"] for d in docs if d["kind"] == "Deployment"}
    assert names == {*AGENTS, "outbox-relay", "forgejo"}
    for doc in docs:
        if doc["kind"] not in ("Deployment", "Job"):
            continue
        assert doc["kind"] == "Job" or doc["spec"]["replicas"] == 1
        for c in pod_of(doc)["containers"] + pod_of(doc).get("initContainers", []):
            assert "localhost:5000" not in c["image"]
            if c["image"].startswith("swarm-"):  # no registry has them
                assert c["image"].endswith(":dev") and c["imagePullPolicy"] == "Never"
            else:
                name, _, digest = c["image"].partition("@")
                assert LOCK[name] == digest
    (job,) = [d for d in docs if d["kind"] == "Job"]
    env = {e["name"]: e["value"] for e in pod_of(job)["containers"][0]["env"]}
    assert env["REPLICAS"] == "1" and env["NATS_URL"] == "nats://nats:4222"
    (common,) = documents("streams.yaml")
    env = {e["name"]: e["value"] for e in pod_of(common)["containers"][0]["env"]}
    (nats,) = documents("values", "nats.yaml")
    assert int(env["REPLICAS"]) == nats["config"]["cluster"]["replicas"] == 3


def test_what_is_new_runs_without_rights():
    for path, doc in every_manifest():
        if path not in (
            "streams.yaml",
            "single-node/scripted-model.yaml",
            "single-node/front-door.yaml",
        ):
            continue
        if doc["kind"] not in ("Pod", "Job", "Deployment"):
            continue
        pod = pod_of(doc)
        assert pod["securityContext"]["runAsNonRoot"] is True, path
        for c in pod["containers"] + pod.get("initContainers", []):
            assert c["securityContext"] == {
                "allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]}}, path  # fmt: skip


# --- the Forgejo of one machine -----------------------------------------------------------------


def test_the_tokens_of_forgejo_travel_on_standard_input(tree):
    tree.script(
        "scripts/forgejo_setup.sh",
        '[ "$FORGEJO_TOKEN" = tok-of-swarm-admin ] && echo changed: nothing\n',
    )
    tree.answers({
        "user generate-access-token --username swarm-bot": "tok-of-swarm-bot\n",
        "user generate-access-token --username swarm-admin": "tok-of-swarm-admin\n",
        "admin user list": "ID Username\n1 somebody\n", "kv get": None,
        "/collaborators/swarm-bot/permission": '{"permission": "read"}',
        "/repos/swarm/sandbox-repo -H": '{"empty": false}', "curl": "{}",
    })  # fmt: skip
    done = tree.run("deploy/k8s/single-node/seed.sh")
    assert done.returncode == 0, done.stderr
    every = [" ".join(c["argv"]) for c in tree.calls()]
    assert not [s for s in every if "tok-of" in s] and "tok-of" not in done.stdout + done.stderr
    stored = {
        c["argv"][-2]: c["stdin"].strip() for c in tree.calls("kubectl") if "put" in c["argv"]
    }
    assert stored == {"swarm/forgejo": '{"token":"tok-of-swarm-bot"}',
                      "swarm-admin/forgejo": '{"token":"tok-of-swarm-admin"}'}  # fmt: skip
    (bot,) = [s for s in every if "--username swarm-bot" in s and "generate" in s]
    assert "--scopes write:repository,write:issue,read:user,read:organization " in bot
    assert [s for s in every if "PUT" in s and s.endswith('-d {"permission": "write"}')]


# --- the node -----------------------------------------------------------------------------------


def test_the_node_says_all_that_is_missing_and_starts_nothing(tree):
    tree.answers({"docker info": "Server Version: 29\n rootless: true\n", "image inspect": None})
    done = tree.run("scripts/k8s_node.sh", "up", RUNTIME="docker")
    assert done.returncode == 1 and done.stdout.startswith("k8s-node: needs: ")
    for part in (
        "rootless",
        "swarm-agent:dev is not built",
        "swarm-relay:dev is not",
        "swarm-ingest:dev is not",
    ):
        assert part in done.stderr
    assert {c["argv"][1] for c in tree.calls("docker")} <= {
        "info",
        "image",
        "ps",
        "volume",
        "network",
    }
    assert not [c["argv"] for c in tree.calls("docker") if {"create", "run"} & set(c["argv"])]


@pytest.mark.parametrize("free, said", [("1 90", "1 GiB of memory"), ("9 2", "2 GiB of disk")])
def test_the_node_does_not_start_without_room(tree, free, said):
    tree.answers({"docker run --rm": f"{free} v2"})
    done = tree.run("scripts/k8s_node.sh", "up", RUNTIME="docker")
    assert done.returncode == 1 and said in done.stderr
    assert not tree.calls("docker", "network", "create")


def test_the_node_refuses_a_proxy_with_a_password(tree):
    proxy = "http://me:xyzzy@p:1"
    done = tree.run("scripts/k8s_node.sh", "up", RUNTIME="docker", HTTPS_PROXY=proxy)
    assert done.returncode == 1 and "has a user or a password in it" in done.stderr
    assert "xyzzy" not in done.stdout + done.stderr and not tree.calls("docker")


@pytest.mark.parametrize("proxy", ["", "http://127.0.0.1:8888"])
def test_the_node_is_reached_from_this_machine_alone(tree, proxy):
    net = {"IPAM": {"Config": [{"Gateway": "172.9.0.1", "Subnet": "172.9.0.0/16"}]}}
    tree.answers({
        "docker run --rm": "9 90 v2", "network inspect": json.dumps([net]),
        "get nodes -o jsonpath": "True", "docker port": "127.0.0.1:40001",
        "cat /etc/rancher": "server: https://127.0.0.1:6443",
    })  # fmt: skip
    done = tree.run("scripts/k8s_node.sh", "up", RUNTIME="docker", HTTPS_PROXY=proxy,
                    FETCH_PROXY="", FETCH_CA="", SSL_CERT_FILE="")  # fmt: skip
    assert done.returncode == 0, done.stderr
    state = tree.root / "deploy/.local/k8s"
    assert (state / "kubeconfig").read_text().strip() == "server: https://127.0.0.1:40001"
    assert (state / "kubeconfig").stat().st_mode & 0o77 == 0  # it is the administrator's
    started = {value(c["argv"], "--name"): c["argv"] for c in tree.calls("docker", "run", "-d")}
    node = started.pop("swarm-k8s")
    assert [node[i + 1] for i, a in enumerate(node) if a == "-p"] == ["127.0.0.1::6443"]
    assert not [a for a in node if a.startswith(("--publish", "-P", "-p1", "-p0", "-p6"))]
    assert value(node, "--network") == "swarm-k8s" and "--privileged" in node
    for mount in (node[i + 1] for i, a in enumerate(node) if a == "-v"):
        assert mount.startswith("swarm-k8s-") or mount.endswith(":ro"), mount
    assert set(started) == ({"swarm-k8s-proxy"} if proxy else set())
    if proxy:
        way = started["swarm-k8s-proxy"]
        assert way[way.index("python") + 2 :] == [
            "/forward.py", "172.9.0.1", "3128", "172.9.0.0/16", "127.0.0.1", "8888"]  # fmt: skip
        assert "--privileged" not in way and value(way, "--cap-drop") == "ALL"


def test_the_node_is_taken_away_and_nothing_else(tree):
    tree.answers({"docker ps": "", "docker volume ls": "", "docker network ls": ""})
    assert tree.run("scripts/k8s_node.sh", "down", RUNTIME="docker").returncode == 0
    gone = [
        a
        for c in tree.calls("docker")
        if "rm" in c["argv"]
        for a in c["argv"][c["argv"].index("rm") + 1 :]
    ]
    assert len(gone) >= 8 and all(
        a in ("-f", "-v") or re.fullmatch(r"swarm-k8s[a-z0-9-]*", a) for a in gone
    ), gone
    # a container's image declares volumes, which have no name to find them by afterwards
    with open(os.path.join(ROOT, "scripts", "k8s_node.sh")) as f:
        removes = [line for line in f if re.search(r'"\$RUNTIME" rm ', line)]
    assert len(removes) == 3 and all(" -v " in line for line in removes)
    tree.answers(
        {"docker ps": "", "docker volume ls": "swarm-k8s-var-log\n", "docker network ls": ""}
    )
    done = tree.run("scripts/k8s_node.sh", "down", RUNTIME="docker")
    assert done.returncode == 1 and "still there: swarm-k8s-var-log" in done.stderr


def test_the_node_counts_disk_in_bytes_and_keeps_the_images_no_registry_has():
    with open(os.path.join(ROOT, "scripts", "k8s_node.sh")) as f:
        node = f.read()
    limits = re.search(r"eviction-hard=(\S+)\"", node)[1]
    assert limits == "imagefs.available<1Gi,nodefs.available<1Gi"
    assert "--kubelet-arg=image-gc-high-threshold=100" in node
    with open(os.path.join(K8S, "node", "containerd.toml")) as f:
        assert "restrict_oom_score_adj = true" in f.read()


@pytest.mark.parametrize("callers, answer", [("127.0.0.0/8", b"hello"), ("10.9.8.0/24", b"")])
def test_the_forwarder_serves_its_network_alone(callers, answer):
    def echo(_, came):
        with came[0] as conn:
            conn.sendall(conn.recv(16))

    with (
        socket.create_server(("127.0.0.1", 0)) as there,
        socket.create_server(("127.0.0.1", 0)) as free,
        answered(there, echo, 1),
    ):
        port = free.getsockname()[1]
        free.close()
        script = os.path.join(ROOT, "scripts", "k8s_forward.py")
        to = str(there.getsockname()[1])
        way = ["127.0.0.1", str(port), callers, "127.0.0.1", to]
        child = subprocess.Popen([sys.executable, "-I", script, *way])
        try:
            for _ in range(100):
                try:
                    conn = socket.create_connection(("127.0.0.1", port), 5)
                    break
                except OSError:
                    time.sleep(0.05)
            with conn:
                conn.settimeout(5)
                try:
                    conn.sendall(b"hello")
                    assert conn.recv(16) == answer
                except ConnectionResetError:
                    assert answer == b""
        finally:
            child.kill()
            child.wait()


# --- the proof ----------------------------------------------------------------------------------


@pytest.mark.parametrize("keep", ["0", "1"])
def test_a_proof_that_fails_says_so_last_and_cleans_up(tree, keep):
    tree.script("scripts/k8s_node.sh", 'echo "node $1" >> "$STUBS/node"; [ "$1" = down ]\n')
    tree.answers({"docker ps": ""})
    done = tree.run("scripts/k8s_task.sh", KEEP=keep, RUNTIME="docker")
    assert done.returncode != 0 and "SCRIPTED" in done.stdout.splitlines()[0]
    assert re.fullmatch(r"K8S-TASK: FAIL no node \(\d+m\d+s\)", done.stdout.splitlines()[-1])
    assert (tree.stubs / "node").read_text() == (
        "node up\n" if keep == "1" else "node up\nnode down\n"
    )


def test_the_proof_leaves_a_node_that_is_there_alone(tree):
    tree.script("scripts/k8s_node.sh", 'echo "node $1" >> "$STUBS/node"\n')
    tree.answers({"docker ps": "abc\n"})
    done = tree.run("scripts/k8s_task.sh", RUNTIME="docker")
    assert done.returncode == 1 and "FAIL a node is there already" in done.stdout.splitlines()[-1]
    assert not (tree.stubs / "node").exists()


def scripted():
    path = os.path.join(K8S, "single-node", "scripted_model.py")
    spec = importlib.util.spec_from_file_location("scripted_model", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_scripted_edit_repairs_the_sandbox_repository(tmp_path):
    repo = shutil.copytree(os.path.join(ROOT, "deploy/forgejo/sandbox-repo"), tmp_path / "r")
    model = scripted()
    code, test = model.EDIT
    (repo / test).write_text(model.EDIT[test])

    def checks(*command):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
        return subprocess.run([sys.executable, "-m", *command], cwd=repo, env=env,
                              capture_output=True, text=True)  # fmt: skip

    before = checks("pytest", "-q")
    assert before.returncode == 1 and "1 failed" in before.stdout, before.stdout
    (repo / code).write_text(model.EDIT[code])
    assert checks("pytest", "-q").returncode == 0
    assert checks("ruff", "check", ".").returncode == 0
    with open(os.path.join(ROOT, "scripts", "k8s_task.sh")) as f:
        wanted = re.search(r"^WANTED=\((.*)\)$", f.read(), re.M)[1].split()
    assert wanted == sorted(model.EDIT)


def test_the_scripted_model_answers_in_the_form_it_is_asked_for():
    model = scripted()
    server = ThreadingHTTPServer(("127.0.0.1", 0), model.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(system, user="", **more):
        body = {"model": "m", "messages": [{"role": "system", "content": system},
                                           {"role": "user", "content": user}], **more}  # fmt: skip
        url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(urllib.request.Request(url, json.dumps(body).encode()), timeout=10) as r:
            return r.read().decode()

    try:
        whole = json.loads(ask("Act as an expert software developer"))
        text = whole["choices"][0]["message"]["content"]
        assert text.startswith("<think>") and "\ntracker/pages.py\n```\n" in text
        assert whole["usage"]["total_tokens"] > 0
        chunks = ask("Act as an expert software developer", stream=True,
                     stream_options={"include_usage": True}).strip().split("\n\n")  # fmt: skip
        assert chunks.pop() == "data: [DONE]"
        parts = [json.loads(c.removeprefix("data: ")) for c in chunks]
        assert parts.pop()["usage"] == whole["usage"]
        assert "".join(p["choices"][0]["delta"].get("content", "") for p in parts) == text
        assert parts[-1]["choices"][0]["finish_reason"] == "stop"
        # aider takes no edit in a fence it did not ask for, and it asks for this one as soon
        # as a file it reads has three backticks in it
        form = "- Second line: opening ````\n- the file\n- Final line: closing ````\n"
        text = json.loads(ask("x", form))["choices"][0]["message"]["content"]
        assert "\ntracker/pages.py\n````\n" in text and text.rstrip().endswith("\n````")
        plan = ask("Act as an expert architect engineer")
        assert "```" not in plan and "paginate" in plan
        assert model.COMMIT in ask("generates concise, one-line Git commit messages")
    finally:
        server.shutdown()
        server.server_close()


# --- what is written ----------------------------------------------------------------------------


def test_the_runbook_says_what_ran_and_its_versions_are_the_installers():
    with open(os.path.join(ROOT, "docs", "RUNBOOK.md")) as f:
        runbook = f.read()
    with open(os.path.join(K8S, "install.sh")) as f:
        install = f.read()
    section = runbook.split("## 14. Kubernetes")[1].split("\n## ")[0]
    for part in (
        "scripted model",
        "Not run here",
        "SINGLE_NODE=1",
        "scripts/k8s_task.sh",
        "scripts/k8s_node.sh up",
    ):
        assert part in section
    row = next(line for line in runbook.splitlines() if line.startswith("| k3s / Istio / Helm |"))
    k3s = re.search(r"^K3S_VERSION=v([\d.]+)\+", install, re.M)[1]
    istio = re.search(r"^PILOT_IMAGE=istio/pilot:([\d.]+)-", install, re.M)[1]
    helm = next(ref for ref in LOCK if ref.startswith("alpine/helm:")).split(":")[1]
    assert [v in row for v in (k3s, istio, helm)] == [True] * 3, row


@pytest.mark.parametrize("single", ["0", "1"])
def test_a_kernel_without_ipv6_is_said_once_for_both_kinds_of_cluster(tree, single):
    def said(**env):
        (tree.stubs / "calls").write_text("")
        installed(tree, SINGLE_NODE=single, **env)
        return {name: settings(tree.calls("helm", "upgrade", "--install", name)[0]["argv"])
                | {"string": value(tree.calls("helm", "upgrade", "--install", name)[0]["argv"],
                                   "--set-string")}
                for name in ("istio-cni", "ztunnel")}  # fmt: skip

    off = said(IPV6="0")
    assert off["istio-cni"]["ambient.ipv6"] == "false"
    assert off["ztunnel"]["string"] == "env.IPV6_ENABLED=false"
    on = said()
    assert "ambient.ipv6" not in on["istio-cni"] and on["ztunnel"]["string"] is None


def test_what_a_chart_would_bring_by_itself_is_switched_off():
    """Seen on the cluster, each: a storage OpenBao 2.5 does not know, and a root container of
    busybox:latest beside OpenSearch."""
    (bao,) = documents("values", "openbao.yaml")
    assert re.findall(r'^storage "(\w+)"', bao["server"]["standalone"]["config"], re.M) == ["raft"]
    for name in ("server", "injector"):
        assert bao[name]["image"]["registry"] == "docker.io"
    assert bao["injector"]["agentImage"]["registry"] == "docker.io"
    (search,) = documents("values", "opensearch.yaml")
    assert search["persistence"]["enableInitChown"] is False
    assert search["majorVersion"] == "3"


TASK = "0b9e2c4e-1111-4222-8333-444455556666"
BRANCH = f"feature/{TASK}"
NEAR = "  near, itself: x: ANSWER y\n" * 5
OUT = "  out, itself: http://1.1.1.1: none\n" * 22  # with the node's proxy
OPEN = (
    "  out, itself: http://1.1.1.1: ANSWER HTTP/1.1 200 OK\n  out, itself: the name a: ANSWER b\n"
    + "  out, itself: a port of the node, by UDP: ANSWER heard\n" * 4
    + "  out, itself: a ping to the node: ANSWER an echo\n"
)
UDP = "  out, itself: a port of the node, by UDP: ANSWER heard\n"
PING = "  out, postgres: a ping to the node: ANSWER an echo\n"
WAITED = "no-way-out: closed after 1 s, 0 answer(s) before that\n"
MIGRATE = "  out, valkey: http://1.1.1.1: ANSWER +OK\n"
INSIDE = [{"to": [{"podSelector": {}}]}]
API = [{"to": [{"ipBlock": {"cidr": "10.1.2.3/32"}}], "ports": [{"port": 6443}]}]
REFUSED = (
    " ! [remote rejected] HEAD -> main\nNot allowed to push to protected branch main\nexit 1\n"
)


def policies(**more):
    items = {"default-deny-egress": INSIDE, "openbao-to-apiserver": API, **more}
    return json.dumps({"items": [{"metadata": {"name": n}, "spec": {"egress": e}}
                                 for n, e in items.items()]})  # fmt: skip


def running(*images, before=()):
    pod = {
        "metadata": {"namespace": "swarm"},
        "spec": {
            "containers": [{"image": i} for i in images],
            "initContainers": [{"image": i} for i in before],
        },
    }
    return json.dumps({"items": [pod]})


NATS = next(f"{name}@{digest}" for name, digest in LOCK.items() if name.startswith("nats:"))
GOOD = {  # what the proof asks a cluster on which all is as it should be
    "docker ps": "",
    "helm list": "NAME\nnats swarm nats-2.15.4 2.12\n",
    "get pods -A -l !job-name": "swarm/agent uid 0\n",
    "get pods -A -o json": running(NATS, "swarm-agent:dev"),
    "rev-parse refs/heads/integration": "base\n",
    "rev-parse refs/heads/main": "main\n",
    "for-each-ref refs/heads/feature": "",
    "env TASK_TITLE=": f"issue 1\ntask {TASK}\n",
    "SELECT status": ["pending\n", "done\n"],
    "SELECT failure_reason": "red after 2 repair cycles. Last output:\nE  assert\n1 failed\n",
    "published_at IS NULL": ["1\n", "0\n"],
    "SELECT count(*) FROM outbox WHERE msg_id": "1\n",
    "jsz": json.dumps({"account_details": [{"stream_detail": [
        {"name": "SWARM_TASKS", "state": {"last_seq": 1}}]}]}),
    "SELECT first_pass_green": "t 0 t 2 t t 7\n",
    "for-each-ref --format": f"{BRANCH}\n",
    "merge-base": "base\n",
    "diff --name-only": "tests/test_pages_full_page.py\ntracker/pages.py\n",
    "scripted_model.py show": "the edit\n",
    f"show {BRANCH}:": "the edit\n",
    "ingest -- python -": f"refs/heads/{BRANCH} swarm-bot\nrefs/heads/main swarm-admin\n",
    "get networkpolicy": policies(),
    "get nodes -o jsonpath": "172.9.0.2",
    "get pod egress-far": "10.42.0.9",
    "getent hosts nas.home.lan": "192.0.2.7        nas.home.lan\n",
    "egress-control -- python": OPEN,
    "agent -- python -I - agent": NEAR + OUT,
    "NO_WAY_OUT_LIMIT=": "this pod still reaches the API server and the cluster's name server: "
                         "the cluster does not enforce the network policy of its namespace\n",
    "get pods -l app in": "pod/agent-backend-1\npod/agent-review-1\n",
    "logs postgres-0 -c no-way-out": WAITED,
    "logs pod/agent-backend-1 -c no-way-out": WAITED,
    "logs pod/agent-review-1 -c no-way-out": WAITED,
    "GIT_TERMINAL_PROMPT=0": REFUSED,
    "/proc/[0-9]*/status": "0\n",
}  # fmt: skip
BROKEN = [  # what is different, and the first words of the verdict
    ({"get pods -A -l !job-name": ["swarm/agent uid 0\n", "swarm/agent uid2 0\n"]},
     "the installer's second run changed a pod"),
    ({"get pods -A -o json": running(NATS, "busybox:latest")},
     "busybox:latest runs and is not in deploy/images.lock"),
    ({"get pods -A -o json": running(NATS, before=["a:1@sha256:" + "0" * 64])},
     "a:1@sha256:" + "0" * 64 + " runs and is not in deploy/images.lock"),
    ({"rollout status deployment/scripted-model": None}, "the scripted model does not start"),
    ({"pod/front-door": None}, "the front door does not start"),
    ({"for-each-ref refs/heads/feature": "abc\n"}, "a feature branch is there before the task"),
    ({"env TASK_TITLE=": None}, "the front door made no task"),
    ({"env TASK_TITLE=": "no\n"}, "the front door gave no task: no"),
    ({"SELECT status": "failed\n"}, "the task ended 'failed': red after 2 repair cycles."),
    ({"published_at IS NULL": "1\n"}, "1 row(s) of the outbox are not published"),
    ({"WHERE msg_id": "0\n"}, "the outbox has 0 row(s) for the agent, SWARM_TASKS had 1"),
    ({"jsz": GOOD["jsz"].replace('"last_seq": 1', '"last_seq": 2')},
     "the outbox has 1 row(s) for the agent, SWARM_TASKS had 2"),
    ({"SELECT first_pass_green": "t 0 f 2 t t 7\n"}, "the gate's record is 't 0 f 2 t t 7'"),
    ({"SELECT first_pass_green": "t 0 t 2 t f 7\n"}, "the gate's record is 't 0 t 2 t f 7'"),
    ({"SELECT first_pass_green": "f 1 t 2 t t 7\n"}, "the gate's record is 'f 1 t 2 t t 7'"),
    ({"for-each-ref --format": ""}, "one branch feature/… is expected, there is: none"),
    ({"for-each-ref --format": f"{BRANCH}\nfeature/x\n"}, "one branch feature/… is expected"),
    ({"merge-base": "older\n"}, f"{BRANCH} does not start at integration"),
    ({"diff --name-only": "tracker/pages.py\n"}, f"{BRANCH} changes: tracker/pages.py"),
    ({f"show {BRANCH}:": "another edit\n"},
     f"tests/test_pages_full_page.py on {BRANCH} is not the edit"),
    ({"ingest -- python -": None}, "Forgejo does not say who pushed"),
    ({"ingest -- python -": f"refs/heads/{BRANCH} swarm-admin\n"},
     f"{BRANCH} was not pushed by swarm-bot: "),
    ({"get networkpolicy": policies(postgres=[{}])},
     "other network policies than the two of deploy/k8s: default-deny-egress openbao-to-apiserver "
     "postgres"),
    ({"get networkpolicy": policies(valkey=[*INSIDE, {"ports": [{"port": 53}]}])},
     "other network policies than the two of deploy/k8s: default-deny-egress openbao-to-apiserver "
     "valkey"),
    ({"apply -f -": None}, "no names of an owner's own"),
    ({"getent hosts nas.home.lan": None},
     "the installer took the cluster owner's own names away (coredns-custom): no such name"),
    ({"diff -f deploy/k8s/networkpolicy-default-deny.yaml": None},
     "default-deny-egress is not the one of deploy/k8s"),
    ({"egress-control -- python": OPEN.replace(UDP, "", 1)},
     "the two pods that answer everybody are not heard, so the agent's silence says nothing"),
    ({"agent -- python -I - agent": NEAR + OUT + UDP},
     "the agent has a way out: itself: a port of the node, by UDP: ANSWER heard"),
    ({"pod/egress-control": None}, "the pods outside the swarm do not start"),
    ({"egress-control -- python": "  out, itself: http://1.1.1.1: none\n"},
     "no pod at all gets an answer here, so the agent's silence says nothing"),
    ({"egress-control -- python": OPEN.rsplit("  out", 1)[0]},
     "no pod at all can ping the node, so the agent's silence says nothing"),
    ({"agent -- python -I - agent": NEAR + OUT + PING},
     "the agent has a way out: postgres: a ping to the node: ANSWER an echo"),
    ({"NO_WAY_OUT_LIMIT=": WAITED},
     "outside the swarm no_way_out.sh does not see both ways out, so it says nothing: "),
    ({"logs postgres-0 -c no-way-out": None}, "postgres-0 did not wait for its network policy: "),
    ({"logs pod/agent-review-1 -c no-way-out": "no-way-out: after 120 s this pod still\n"},
     "pod/agent-review-1 did not wait for its network policy: "),
    ({"agent -- python -I - agent": None}, "the agent's pod could not be asked: "),
    ({"agent -- python -I - agent": NEAR + OUT + MIGRATE},
     "the agent has a way out: valkey: http://1.1.1.1: ANSWER +OK"),
    ({"agent -- python -I - agent": NEAR[:-5] + OUT},
     "a neighbour does not answer the agent, so the probes say nothing"),
    ({"agent -- python -I - agent": NEAR + OUT[:-30]}, "the agent did not try every way out"),
    ({"GIT_TERMINAL_PROMPT=0": None}, "the bot could not try to push to main: "),
    ({"GIT_TERMINAL_PROMPT=0": REFUSED + "PUSHED\n"},
     "the bot's push to main was not refused as it should: "),
    ({"GIT_TERMINAL_PROMPT=0": "no route\nexit 1\n"},
     "the bot's push to main was not refused as it should: "),
    ({"rev-parse refs/heads/main": ["main\n", "moved\n"]}, "main has moved"),
    ({"/proc/[0-9]*/status": "3\n"}, "3 dead processes are left in the agent's pod"),
]  # fmt: skip


def proved(tree, **different):
    tree.script(
        "scripts/k8s_node.sh", 'echo "node $1" >> "$STUBS/node"\n[ "$1" != env ] || echo :\n'
    )
    tree.script("deploy/k8s/install.sh", 'echo "==> $SINGLE_NODE"; echo i >> "$STUBS/installed"\n')
    (tree.root / "deploy/.local/k8s").mkdir(parents=True)
    (tree.root / "deploy/.local/k8s/proxy").write_text("http://172.9.0.1:3128\n")
    shutil.copy(tree.stubs / "bin" / "kubectl", tree.stubs / "bin" / "sleep")
    first = {k: v for k, v in different.items() if k not in GOOD}  # the first that fits counts
    tree.answers(first | GOOD | {k: v for k, v in different.items() if k in GOOD})
    done = tree.run("scripts/k8s_task.sh", RUNTIME="docker")
    assert (tree.stubs / "node").read_text().splitlines()[-1] == "node down"
    return done, done.stdout.splitlines()[-1]


def test_the_proof_passes_on_a_cluster_that_is_as_it_should_be(tree):
    done, last = proved(tree)
    assert done.returncode == 0, done.stdout + done.stderr
    assert re.fullmatch(
        rf"K8S-TASK: PASS one task went through the cluster to {BRANCH}, model scripted, \d+m\d+s",
        last,
    )
    assert (tree.stubs / "installed").read_text() == "i\ni\n"
    (asked,) = [c for c in tree.calls("kubectl") if "agent" in c["argv"][-4:-3]]
    assert asked["argv"][-3:] == ["172.9.0.2", "10.42.0.9", "http://172.9.0.1:3128"]
    with open(os.path.join(ROOT, "scripts", "k8s_ways_out.py")) as f:
        assert asked["stdin"] == f.read()


@pytest.mark.parametrize("different, verdict", BROKEN, ids=[v[:50] for _, v in BROKEN])
def test_the_proof_fails_on_a_cluster_with_one_thing_wrong(tree, different, verdict):
    """Each check, not its message: a check that is switched off lets its cluster pass."""
    done, last = proved(tree, **different)
    assert done.returncode == 1 and last.startswith(f"K8S-TASK: FAIL {verdict}"), done.stdout


def test_every_check_of_the_proof_has_a_cluster_that_fails_it():
    with open(os.path.join(ROOT, "scripts", "k8s_task.sh")) as f:
        proof = f.read()
    # of each message the longest part that is written out, without what is filled in
    texts = re.findall(r'fail "([^"\n]*)', proof.split("--- the node and the swarm")[1])
    parts = [max(re.split(r"\$\{[^}]*\}|\$\(.*|\$\w+", t), key=len).strip() for t in texts]
    seen = [v for _, v in BROKEN]
    # these three: test_a_proof_that_fails…, the installer's own tests, and the clock
    rest = {"no node", "deploy/k8s/install.sh,", "' and the time is over"}
    missing = [p for p in parts if p not in rest and not [v for v in seen if p in v]]
    assert len(parts) > 25 and not missing
    assert int(re.search(r"^LIMIT=(\d+)", proof, re.M)[1]) <= 14 * 60


@pytest.mark.skipif(not shutil.which("perl"), reason="it is Perl, as PostgreSQL's image has it")
def test_the_databases_probe_hears_a_datagram():
    """Bash's `read` kept one byte of it, or none, and an open port looked closed (seen)."""
    with open(os.path.join(ROOT, "scripts", "k8s_ways_out.py")) as f:
        code = re.search(r'^PERL = """(.*?)"""', f.read(), re.M | re.S)[1]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as there:
        there.bind(("127.0.0.1", 0))
        there.settimeout(20)
        for port, answer in ((str(there.getsockname()[1]), "an answer"), ("9", "silence")):
            text = code.replace("HOST", "127.0.0.1").replace("PORT", port).replace("\n", " ")
            assert "'" not in text  # it stands between those, in the shell of the database
            ran = subprocess.Popen(["perl", "-MSocket", "-e", text], stdout=subprocess.PIPE)
            if answer != "silence":
                said, who = there.recvfrom(100)
                assert said == b"hello"
                there.sendto(b"heard\n", who)
            assert ran.communicate(timeout=30)[0].decode() == answer


def test_the_probe_of_the_ways_out_tells_an_answer_from_silence():
    """scripts/k8s_ways_out.py: the mesh takes every connection, so only bytes that come back
    count, and of a name server only a record."""

    def pages(number, came):
        with came[0] as conn:
            conn.recv(200)
            conn.sendall((b"HTTP/1.1 200 Connection established\r\n\r\n", b"")[number])

    def records(number, came):
        flags, answers = ((0x80, 1), (0x83, 0), (0x82, 0), (0x80, 0))[number]
        asked, who = came
        assert b"\6github\3com\0" in asked
        names.sendto(asked[:2] + bytes([0x81, flags, 0, 1, 0, answers]) + asked[8:], who)

    with (
        socket.create_server(("127.0.0.1", 0)) as way,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as names,
        answered(way, pages, 2),
        answered(names, records, 4),
    ):
        names.bind(("127.0.0.1", 0))
        with open(os.path.join(ROOT, "scripts", "k8s_ways_out.py")) as f:
            source = f.read()
        port = names.getsockname()[1]
        for real, here in {
            ' "1.1.1.1", 80,': ' "127.0.0.1", 9,',
            ", ask(server))": ', ask("127.0.0.1"))',
            ', ask("8.8.8.8"))': ', ask("127.0.0.1"))',
            "(server, 53)": f"(server, {port})",
        }.items():
            assert source.count(real) == 1, real
            source = source.replace(real, here)
        page = "ANSWER HTTP/1.1 200 Connection established"
        # the program of the two pods that answer everybody, at a port that is free here
        with socket.create_server(("127.0.0.1", 0)) as free:
            heard = str(free.getsockname()[1])
        program = documents("single-node", "ways-out.yaml")[0]["data"]["answers.py"]
        assert source.count("31555") == 2 and program.count("31555") == 1
        source = source.replace("31555", heard)
        others = subprocess.Popen([sys.executable, "-Ic", program.replace("31555", heard)])
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", int(heard)), 5).close()
                break
            except OSError:
                time.sleep(0.05)
        yes = "ANSWER heard"
        try:
            for wanted in (
                [yes, yes, page, yes, yes, "ANSWER 1 record(s)", "none"],
                ["none"] * 7,
            ):
                there = f"http://127.0.0.1:{way.getsockname()[1]}"
                argv = [sys.executable, "-I", "-", "control", "127.0.0.1", "127.0.0.1", there]
                done = subprocess.run(argv, input=source, capture_output=True, text=True,
                                      timeout=60)  # fmt: skip
                assert done.returncode == 0, done.stderr
                said = done.stdout.splitlines()
                assert len(said) == 10 and said[0] == "  out, itself: http://1.1.1.1: none"
                for line, answer in zip([*said[1:6], *said[7:9]], wanted, strict=True):
                    assert line.startswith("  out, itself: ") and line.endswith(f": {answer}")
                if os.geteuid() == 0:  # who may send raw packets gets an echo, by either kind
                    assert said[9] == "  out, itself: a ping to the node: ANSWER an echo"
                others.kill()
                others.wait()
        finally:
            others.kill()
            others.wait()
