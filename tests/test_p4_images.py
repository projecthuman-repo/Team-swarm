"""Product round P4: what is pulled is what was proven. deploy/images.lock and
deploy/models.lock against the tree, this machine and the registries."""

import importlib.util
import os
import re
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OWN = re.compile(r"(localhost:5000/)?swarm-|\$")  # built here, or named by a variable
SETTINGS = ("MODEL_SERVER", "MODEL_SERVER_HOST", "MODEL_SERVER_PORT", "OLLAMA_API_BASE")


def lock(name="images", root=ROOT):
    with open(os.path.join(root, "deploy", f"{name}.lock")) as f:
        return dict(x.rstrip("\n").split("\t") for x in f if x.strip() and x[0] != "#")


def files(pattern):
    for top in ("deploy", ".forgejo/workflows"):
        for folder, _, names in os.walk(os.path.join(ROOT, top)):
            if ".secrets" not in folder and ".local" not in folder:
                yield from (os.path.join(folder, n) for n in names if re.search(pattern, n))


def images_of(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "image" and isinstance(value, str):
                yield value
            else:
                yield from images_of(value)
    elif isinstance(node, list):
        for value in node:
            yield from images_of(value)


class Loader(yaml.SafeLoader):
    """compose's !override and !reset."""


Loader.add_multi_constructor("!", lambda loader, tag, node: None)


# --- the references, read a second time and another way than the script does -----------------


def references():
    for path in files(r"\.ya?ml$"):
        with open(path) as f:
            for doc in yaml.load_all(f, Loader):
                yield from ((path, ref) for ref in images_of(doc))
    for path in files("^Containerfile"):
        text = open(path).read()
        stages = set(re.findall(r"^FROM .* AS (\S+)$", text, re.M))
        found = re.findall(r"^FROM (\S+)|^COPY --from=(\S+)|^ARG \w*IMAGE=(\S+)", text, re.M)
        yield from ((path, r) for r in ("".join(m) for m in found) if r not in stages)


def test_every_reference_is_the_recorded_one():
    recorded, bare = lock(), set()
    seen = [(p, r) for p, r in references() if not OWN.match(r)]
    assert len(seen) > 40
    for path, ref in seen:
        name, _, digest = ref.partition("@")
        assert name in recorded, (path, ref)
        if digest:
            assert digest == recorded[name], (path, ref)
        else:
            bare.add(name)
    # the three whose bare string tests/test_observability.py pins; `verify` compares them
    assert {b.split(":")[0] for b in bare} == {
        "jaegertracing/jaeger", "prom/prometheus", "persesdev/perses"}  # fmt: skip


def test_the_lock_names_versions_and_digests():
    for ref, digest in lock().items():
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest), ref
        tag = ref.rsplit(":", 1)[1]
        assert re.search(r"\d+\.\d+", tag) or ref.startswith("gcr.io/distroless/"), ref
    assert lock()["data.forgejo.org/forgejo/runner:13.3.0"].startswith("sha256:99467ac7")
    assert "ot proven here since" in open(os.path.join(ROOT, "deploy", "images.lock")).read()


def test_the_zone_a_table_agrees():
    spec = importlib.util.spec_from_file_location(
        "license_gate", os.path.join(ROOT, ".forgejo", "scripts", "license_gate.py")
    )
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    table = {r["image"] for r in gate.services_table()}
    recorded = lock()
    ours = {i for i in table if OWN.match(i)}  # the local check runs the swarm's own
    for image in table - {"grafana/grafana (operator-run)"} - ours:
        name, _, digest = image.partition("@")
        assert name in recorded and digest in ("", recorded[name]), image
    run = {ref for path, ref in references()
           if ("/deploy/compose" in path or "/k8s/" in path) and not OWN.match(ref)}  # fmt: skip
    assert run and run <= table, run - table


def test_the_default_models_are_recorded():
    recipe = open(os.path.join(ROOT, "Makefile")).read().split("\nmodels: ")[1].split("\n\n")[0]
    models = lock("models")
    pulled = re.findall(r"ollama pull (\S+)$", recipe, re.M)
    assert pulled[0] in models and "all-minilm:latest" in models
    assert all(re.fullmatch(r"[0-9a-f]{64}", d) for d in models.values())


# --- scripts/images.sh -------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    """The files the script reads, a runtime and registries that answer from files."""
    root = tmp_path / "t"
    ignore = shutil.ignore_patterns(".secrets", ".local", ".env", "headroom-assets", "__pycache__",
                                    "node_modules")  # fmt: skip
    for name in ("deploy", ".forgejo", "scripts", "skills"):
        shutil.copytree(os.path.join(ROOT, name), root / name, ignore=ignore)
    (root / "conventions").mkdir()
    for name in ("Makefile", ".env.example", "conventions/licensing.md"):
        shutil.copy(os.path.join(ROOT, name), root / name)
    stub, answers = tmp_path / "stub", tmp_path / "answers"
    stub.mkdir()
    answers.mkdir()
    # an image is here when $answers/<its reference, / as _> holds its digests
    (stub / "docker").write_text(
        '#!/bin/bash\n[ "$1" != info ] || exit 0\nfor ref; do :; done\n'
        f'cat "{answers}/${{ref//\\//_}}" 2> /dev/null\n'
    )
    (stub / "curl").write_text(
        "#!/bin/bash\nfor url; do :; done\n"
        f'case "$url" in */api/tags) cat "{answers}/tags"; exit ;; esac\n'
        'case "$url" in *token*) echo "{\\"token\\":\\"t\\"}"; exit ;; esac\n'
        'if [[ "$*" != *Bearer* ]]; then\n'
        '  printf \'HTTP/2 401\\r\\nwww-authenticate: Bearer realm="https://a/token",service="s"\\r\\n\'\n'
        "  exit\nfi\n"
        'name="${url#https://}" name="${name/\\/manifests\\//:}"\n'
        f'digest="$(awk -F "\\t" -v n="$name" \'$1 == n {{ print $2 }}\' "{answers}/registry")"\n'
        '[ -n "$digest" ] || exit 22\n'
        "printf 'HTTP/2 200\\r\\nContent-Type: application/vnd.oci.image.index.v1+json\\r\\n"
        'Docker-Content-Digest: %s\\r\\n\' "$digest"\n'
    )
    for name in ("docker", "curl"):
        (stub / name).chmod(0o755)

    def registry(**moved):
        lines = []
        for ref, digest in (lock(root=root) | moved).items():
            name, tag = ref.rsplit(":", 1)
            if "." not in name.split("/")[0]:
                name = "registry-1.docker.io/" + ("" if "/" in name else "library/") + name
            host, _, repo = name.partition("/")
            lines.append(f"{host}/v2/{repo}:{tag}\t{digest}\n")
        (answers / "registry").write_text("".join(lines))

    def tags(**digests):
        models = ",".join(
            f'{{"name":"{n}","model":"{n}","size":1,"digest":"{d}","details":{{"family":"x"}}}}'
            for n, d in (lock("models", root) | digests).items()
        )
        (answers / "tags").write_text(f'{{"models":[{models}]}}')

    def run(*args):
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
        env |= {"PATH": f"{stub}:{os.environ['PATH']}", "RUNTIME": "docker"}
        return subprocess.run([str(root / "scripts" / "images.sh"), *args], env=env,
                              capture_output=True, text=True)  # fmt: skip

    registry()
    tags()
    run.root, run.answers, run.registry, run.tags = root, answers, registry, tags
    return run


def test_the_tree_passes_its_own_check(tree):
    r = tree("check")
    assert r.returncode == 0, r.stdout
    assert re.match(r"images: \d\d references", r.stdout)


@pytest.mark.parametrize("path, line", [
    ("deploy/compose.yaml", "    image: nats:2.12"),
    ("deploy/compose.yaml", "    image: redis:8.0.1"),  # a version nobody recorded
    ("deploy/compose.yaml", "    image: nats"),
    ("deploy/compose.lite.yaml", '    image: "chrislusf/seaweedfs:latest"  # why not'),
    ("deploy/compose.yaml", "    image: nats:2.12.15@sha256:" + "0" * 64),
    ("deploy/compose.yaml", "  x: {image: 'valkey/valkey:9'}"),
    ("deploy/k8s/vllm.yaml", "          image: vllm/vllm-openai:latest"),
    ("deploy/k8s/install.sh", "x --set image.repository=pgvector/pgvector --set image.tag=pg16"),
    (".forgejo/workflows/ci.yaml", "    container: python:3.12-bookworm"),
    (".forgejo/workflows/ci.yaml", "      - uses: docker://alpine:3"),
    (".forgejo/workflows/ci.yaml", "        run: docker run ghcr.io/x/y:1.2.3"),
    ("deploy/Containerfile.agent", "FROM python:3.12-slim"),
    ("deploy/Containerfile.agent", "FROM --platform=linux/amd64 python AS other"),
    ("deploy/Containerfile.agent", "COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv"),
    ("deploy/Containerfile.agent", "RUN --mount=type=bind,from=node:22-slim,target=/x true"),
    ("deploy/Containerfile.target", "ARG OTHER_IMAGE=node:22-slim"),
    ("deploy/Containerfile.target", "FROM node:${NODE_VERSION}-slim"),
    ("scripts/bootstrap.sh", 'docker run --rm "natsio/nats-box:latest" x'),
    ("scripts/bootstrap.sh", "docker run someone/tool:latest"),
    ("scripts/bootstrap.sh", "printf 'FROM alpine:3\\n' | docker build -"),
    ("skills/run_skill.sh", "  python:3.12-slim /skill/run"),
    ("Makefile", "\t$(RUNTIME) run quay.io/a/b:v1"),
    ("scripts/bootstrap.sh", "docker run --rm alpine:3 true"),
    ("scripts/bootstrap.sh", "docker run -p 80:80 redis:latest"),
    ("scripts/bootstrap.sh", "docker run foo/bar:stable"),
    ("scripts/bootstrap.sh", "docker pull ollama/ollama"),
    ("Makefile", "\t$(RUNTIME) run gcr.io/distroless/static-debian12:nonroot"),
    ("deploy/compose.yaml", "    image: ${NATS_IMAGE:-nats:2.12}"),
    ("deploy/Containerfile.agent", "from alpine:3"),
    ("deploy/Containerfile.agent", "ARG BASE=alpine:3"),
    ("deploy/Containerfile.agent", "FROM ${BASE:-alpine:3}"),
])  # fmt: skip
def test_a_floating_or_unrecorded_reference_fails(tree, path, line):
    with open(tree.root / path, "a") as f:
        f.write(f"\n{line}\n")
    count = len((tree.root / path).read_text().splitlines())
    r = tree("check")
    assert r.returncode == 1 and f"{path}:{count}: " in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("path, line", [
    ("deploy/compose.yaml", "# image: nats:2.12"),
    ("deploy/compose.yaml", "    image: ${AGENT_IMAGE:-swarm-agent:dev}"),
    ("deploy/Containerfile.agent", "COPY --from=builder /a /b"),
    ("scripts/bootstrap.sh", "docker run -p 4222:4222 -e URL=openbao:8200 $image localhost:80"),
    ("Makefile", "\t./scripts/model_server.sh ollama pull maxwell1500/ornith-9b:bf16"),
    ("deploy/Containerfile.agent", "ARG URL=http://localhost:3000/"),
    ("scripts/bootstrap.sh", "curl nats://nats:4x http://localhost:3000/a:b # nats:2.12"),
])  # fmt: skip
def test_what_names_no_image_of_others_passes(tree, path, line):
    with open(tree.root / path, "a") as f:
        f.write(f"\n{line}\n")
    assert tree("check").returncode == 0, tree("check").stdout


def test_a_file_without_an_ending_is_read_too(tree):
    for name in ("deploy/Dockerfile.x", "skills/hello/run"):
        (tree.root / name).parent.mkdir(parents=True, exist_ok=True)
        (tree.root / name).write_text("FROM alpine:3\ndocker run alpine:3\n")
        assert name in tree("check").stdout
        (tree.root / name).unlink()


def test_a_longer_tag_in_its_own_comment_does_not_break_the_running_script(tree):
    tag = "2.12.150-alpine3.22-and-longer"
    tree.registry(**{f"nats:{tag}": "sha256:" + "b" * 64})
    r = tree("update", "nats:2.12.15", tag)
    assert r.returncode == 0 and "syntax error" not in r.stderr, r.stderr


def test_verify_compares_what_is_here(tree):
    nats, jaeger = "nats:2.12.15", "jaegertracing/jaeger:2.22.0"
    recorded = lock()
    # pulled by digest: no tag of that name; pulled by tag: its digests are compared
    (tree.answers / f"nats@{recorded[nats]}").write_text("")
    here = tree.answers / jaeger.replace("/", "_")
    here.write_text(f"jaegertracing/jaeger@{recorded[jaeger]} ")
    r = tree("verify")
    assert r.returncode == 0, r.stderr
    assert f"2 as recorded, {len(recorded) - 2} not on this machine" in r.stdout
    here.write_text("jaegertracing/jaeger@sha256:other ")
    r = tree("verify")
    assert r.returncode == 1 and f"DIFFERENT IMAGE: {jaeger}" in r.stderr


def test_another_model_is_loud_and_fails_only_verify(tree):
    name, digest = next(iter(lock("models").items()))
    tree.tags(**{name: "f" * 64})
    loud = tree("models")
    assert loud.returncode == 0  # the bring-up goes on
    assert f"!!! DIFFERENT MODEL: {name}" in loud.stderr
    assert "f" * 64 in loud.stderr and digest in loud.stderr
    assert "all-minilm:latest as recorded" in loud.stdout
    assert tree("verify").returncode == 1
    (tree.answers / "tags").unlink()  # nobody to ask is not "as recorded"
    assert tree("verify").returncode == 1 and tree("models").returncode == 0


def test_the_bring_up_compares_the_models():
    makefile = open(os.path.join(ROOT, "Makefile")).read()
    assert "./scripts/images.sh models" in makefile.split("\nmodels: ")[1].split("\n\n")[0]
    text = open(os.path.join(ROOT, "scripts", "finish_up.sh")).read()
    assert text.index("logged models make") < text.index("./scripts/images.sh models")


def snapshot(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_update_changes_nothing_when_nothing_moved(tree):
    before = snapshot(tree.root)
    r = tree("update")
    assert r.returncode == 0 and "nothing moved" in r.stdout, r.stdout + r.stderr
    assert snapshot(tree.root) == before


def test_update_rewrites_the_lock_every_reference_and_the_table(tree):
    old, new = lock(), "sha256:" + "a" * 64
    model = "f" * 64
    tree.registry(**{"python:3.12.16-slim": new, "pgvector/pgvector:1.0.0-pg16": new})
    tree.tags(**{"all-minilm:latest": model})
    r = tree("update")
    assert r.returncode == 0, r.stdout + r.stderr
    assert lock(root=tree.root) == old | {
        "python:3.12.16-slim": new, "pgvector/pgvector:1.0.0-pg16": new}  # fmt: skip
    assert lock("models", tree.root)["all-minilm:latest"] == model
    everything = b"".join(snapshot(tree.root).values()).decode(errors="replace")
    for ref in ("python:3.12.16-slim", "pgvector/pgvector:1.0.0-pg16"):
        assert old[ref] not in everything and f"{ref}@{new}" in everything
    assert f"`python:3.12.16-slim@{new}`" in (tree.root / "conventions/licensing.md").read_text()
    assert f"image.digest={new}" in (tree.root / "deploy/k8s/install.sh").read_text()
    assert os.access(tree.root / "skills/run_skill.sh", os.X_OK)


def test_update_moves_one_image_to_another_tag(tree):
    digest = "sha256:" + "b" * 64
    tree.registry(**{"nats:2.12.16": digest, "prom/prometheus:v3.16.0": digest,
                     "python:3.12.16-slim": digest})  # fmt: skip
    assert tree("update", "nats:2.12.15", "2.12.16").returncode == 0
    assert tree("update", "prom/prometheus:v3.15.1", "v3.16.0").returncode == 0
    text = (tree.root / "deploy/compose.yaml").read_text()
    assert f"image: nats:2.12.16@{digest}\n" in text and "nats:2.12.15" not in text
    assert "image: prom/prometheus:v3.16.0\n" in text  # it stays without a digest
    assert lock(root=tree.root)["python:3.12.16-slim"] == lock()["python:3.12.16-slim"]
    assert "`prom/prometheus:v3.16.0`" in (tree.root / "conventions/licensing.md").read_text()


def test_an_update_the_registry_does_not_answer_changes_nothing(tree):
    before = snapshot(tree.root)
    r = tree("update", "nats:2.12.15", "9.9.9")
    assert r.returncode == 1 and "nothing changed" in r.stderr
    r = tree("update", "nats:9", "9.9.9")
    assert r.returncode == 1 and "is not in deploy/images.lock" in r.stderr
    assert snapshot(tree.root) == before


def test_it_runs_with_the_tools_of_a_mac():
    text = open(os.path.join(ROOT, "scripts", "images.sh")).read()
    code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    for newer in (r"\b(mapfile|readarray|declare -A|jq|python3?)\b(?!:)", r"\$\{\w+(,,|\^\^)",
                  r"sed -i|sed -E?r|grep -\w*P|readlink -f|sort -V|\bgensub\b"):  # fmt: skip
        assert not re.search(newer, code), newer


def test_the_make_targets():
    out = {t: subprocess.run(["make", "-n", "--no-print-directory", *t.split()], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.strip()
           for t in ("images-check", "images-verify", "images-update",
                     "images-update IMAGE=nats:1.2.3 TO=1.2.4")}  # fmt: skip
    assert list(out.values()) == [f"./scripts/images.sh {x}" for x in (
        "check", "verify", "update", "update nats:1.2.3 1.2.4")]  # fmt: skip


# --- what reads the references ----------------------------------------------------------------


def test_finish_up_finds_forgejo_in_the_compose_file():
    line = re.search(r'^image="\$\((.*)\)"$',
                     open(os.path.join(ROOT, "scripts", "finish_up.sh")).read(), re.M)  # fmt: skip
    out = subprocess.run(["bash", "-c", line.group(1)], cwd=ROOT, capture_output=True, text=True)
    name = next(r for r in lock() if "/forgejo/forgejo:" in r)
    assert out.stdout == f"{name}@{lock()[name]}\n"


def test_a_target_image_takes_its_node_from_the_lock(capsys):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import target_image
    finally:
        sys.path.pop(0)
    name = next(r for r in lock() if r.startswith("node:22."))
    cmd = target_image.build_command("docker", "ctx", {"node": "22"}, "t:1", "a:1")
    assert f"NODE_IMAGE={name}@{lock()[name]}" in cmd
    assert not capsys.readouterr().err
    # another major works as before, and does not pretend to be recorded
    assert target_image.node_image("20") == "node:20-slim"
    assert "not in deploy/images.lock" in capsys.readouterr().err
