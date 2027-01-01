# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Lane B, row B5: the commands of the engine lanes (make engine-lane, make hosted-key),
what reaches them from deploy/.env, how a task is sent to a lane, and that neither tool is
in an image.
"""

import json
import os
import pty
import re
import shutil
import subprocess
import sys

import pytest
import yaml

from tests.hosted_tools import bao  # noqa: F401
from tests.swarm_fixtures import ROOT

NEW_KEY = "sk-proj-a-new-key-0123456789"


def read(*path):
    with open(os.path.join(ROOT, *path)) as f:
        return f.read()


def tracked(*patterns):
    said = subprocess.run(["git", "ls-files", *patterns], cwd=ROOT, capture_output=True, text=True)
    return said.stdout.split()


# --- make hosted-key --------------------------------------------------------------------------


@pytest.fixture
def store(bao, tmp_path, monkeypatch):
    """scripts/hosted_key.sh against a stand-in OpenBao; `seen()` is the command line and the
    environment of every curl and jq it started."""
    real, fake, log = {}, tmp_path / "bin", tmp_path / "seen"
    fake.mkdir()
    for name in ("curl", "jq"):
        real[name] = shutil.which(name)
        if real[name] is None:
            pytest.skip(f"no {name} on this machine")
        noted = f'{{ printf "%s\\n" "$0 $*"; env; }} >> {log}'
        (fake / name).write_text(f'#!/bin/bash\n{noted}\nexec {real[name]} "$@"\n')
        (fake / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    monkeypatch.setenv("OPENBAO_ADDR", bao.url)
    # LA-12: a swarm that runs in this checkout has a root token of its own on disk, and a
    # token from the shell is not used (LA-11): the script runs in a tree without secrets
    tree = tmp_path / "tree"
    shutil.copytree(os.path.join(ROOT, "scripts"), tree / "scripts")
    (tree / "deploy").mkdir()

    def run(provider="openai", file=None, trace=False, **kw):
        env = {**os.environ, "PROVIDER": provider, **({"FILE": str(file)} if file else {})}
        command = ["bash", *(["-x"] if trace else []), str(tree / "scripts/hosted_key.sh")]
        given = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True}
        done = subprocess.run(command, env=env, **{**given, **kw})
        return done.returncode, (done.stdout or "") + (done.stderr or "")

    run.held = bao.held
    run.seen = lambda: log.read_text()
    run.file = tmp_path / "key"
    run.file.write_text(NEW_KEY + "\r\n")
    return run


def test_a_key_from_a_file(store):
    code, said = store(file=store.file, trace=True)  # bash -x shows every command it runs
    assert code == 0 and store.held["hosted-openai"] == {"api_key": NEW_KEY}
    assert "stored the key for openai in OpenBao (secret/swarm/hosted-openai)" in said
    assert "forgets" in said or "after it restarts (make down, a reboot) run this again" in said
    assert NEW_KEY not in said and NEW_KEY not in store.seen()
    assert "dev-root" not in store.seen()  # nor OpenBao's own token


def test_a_key_that_is_typed_is_not_shown(store):
    main, side = pty.openpty()
    os.write(main, NEW_KEY.encode() + b"\n")
    code, said = store(provider="mistral", stdin=side)
    os.close(side)
    assert code == 0 and store.held["hosted-mistral"] == {"api_key": NEW_KEY}
    assert "the API key for mistral (it is not shown)" in said and NEW_KEY not in said
    os.close(main)


@pytest.mark.parametrize("provider, text, said", [
    ("openai", "", "the key is empty"), ("openai", "a key\n", "it has a space in it"),
    ("openai", f"{NEW_KEY}\nmore\n", "more than one line"),
    ("", NEW_KEY, "usage: make hosted-key"), ("../forgejo", NEW_KEY, "usage: make hosted-key"),
    ("Open AI", NEW_KEY, "usage: make hosted-key"),
])  # fmt: skip
def test_what_is_no_key_or_no_provider(store, provider, text, said):
    before = dict(store.held)
    store.file.write_text(text)
    code, told = store(provider=provider, file=store.file)
    assert code == 1 and said in told and store.held == before
    assert NEW_KEY not in told


def test_nothing_is_said_to_be_stored_when_it_is_not(store, bao):
    assert store()[1].startswith("hosted-key: give the key as FILE=<file>")
    code, said = store(file=store.file.with_name("none"))
    assert code == 1 and "no such file" in said
    bao.sealed = True
    code, said = store(file=store.file)
    assert code == 1 and "make start" in said and "stored the key" not in said


# --- make engine-lane --------------------------------------------------------------------------


@pytest.fixture
def lane(tmp_path, monkeypatch):
    """A tree with the lane's script, and a `uv` whose Python prints how it was started."""
    root, bin_dir = tmp_path / "tree", tmp_path / "bin"
    scripts = [
        f"scripts/{name}.sh"
        for name in ("engine_lane", "engine_env", "product_lib", "dotenv_value")
    ]
    settings = ["deploy/agent-settings.toml", ".env.example", "Makefile", "mk/lane-b.mk"]
    for path in scripts + settings:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.path.join(ROOT, path), root / path)
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(
        "#!/bin/bash\necho \"$*\" > \"$TMPDIR/uv\"\nmkdir -p \"$UV_PROJECT_ENVIRONMENT/bin\"\n"
        "printf '#!/bin/bash\\necho \"RUNS $*\"; env\\n' > \"$UV_PROJECT_ENVIRONMENT/bin/python\"\n"
        "chmod +x \"$UV_PROJECT_ENVIRONMENT/bin/python\"\n")  # fmt: skip
    (bin_dir / "uv").chmod(0o755)
    for name in list(os.environ):
        if name.startswith(("HOSTED_", "FORGEJO_", "SWARM_")) or name in ("ENGINE", "DATABASE_URL"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.delenv("no_proxy", raising=False)  # this machine's own would win
    monkeypatch.setenv("NO_PROXY", "example.com")

    def run(*make, env="", **shell):
        (root / "deploy" / ".env").write_text(env)
        done = subprocess.run(["make", "-s", "engine-lane", *make], cwd=root, text=True,
                              capture_output=True, env={**os.environ, **shell})  # fmt: skip
        return done.returncode, done.stdout + done.stderr

    run.synced = lambda: (tmp_path / "uv").read_text() if (tmp_path / "uv").exists() else ""
    return run


def test_the_lane_is_off_and_only_a_typed_engine_counts(lane):
    code, said = lane(env="HOSTED_ENGINES=claude\n")
    assert code and "usage: make engine-lane ENGINE=claude|codex" in said  # ENGINE ?= mini
    code, said = lane("ENGINE=mini", env="HOSTED_ENGINES=claude\n")
    assert code and "usage" in said
    code, said = lane("ENGINE=claude", env="HOSTED_ENGINES=codex\n")
    assert code and "HOSTED_ENGINES in deploy/.env names it" in said
    assert "Nothing was taken from the queue" in said and lane.synced() == ""


def test_make_expands_nothing_of_what_is_typed(lane, tmp_path):
    made = tmp_path / "made"
    code, said = lane(f"ENGINE=$(shell touch {made})", env="HOSTED_ENGINES=claude\n")
    assert code and "usage: make engine-lane" in said and not made.exists()
    done = subprocess.run(["make", "-s", "hosted-key", f"PROVIDER=$(shell touch {made})",
                           f"FILE=$(shell touch {made})"], cwd=ROOT, text=True,
                          capture_output=True, stdin=subprocess.DEVNULL)  # fmt: skip
    assert done.returncode and "PROVIDER=" in done.stderr + done.stdout and not made.exists()


TYPED = {"engine-lane": ["ENGINE"], "hosted-key": ["PROVIDER", "FILE"], "pack-status": ["PACK"],
         "pack-check": ["FILE", "REPO"], "pack-continue": ["PACK", "ANYWAY"],
         "pack": ["FILE", "REPO", "FROM", "TO", "ENGINE", "MODEL"],
         "pack-write": ["SPEC", "REPO", "OUT", "ENGINE", "MODEL"]}  # fmt: skip


def test_what_is_typed_for_a_target_of_the_lane_is_never_run(tmp_path):
    """make would run $(shell …) of a variable on its command line as soon as it exports it."""
    for part in ("Makefile", "mk", "deploy", "scripts", ".env.example"):
        source = os.path.join(ROOT, part)
        if os.path.isdir(source):
            shutil.copytree(source, tmp_path / part, ignore=shutil.ignore_patterns(".env"))
        else:
            shutil.copy(source, tmp_path / part)
    for script in ("pack", "engine_lane", "hosted_key"):
        (tmp_path / f"scripts/{script}.sh").write_text("#!/bin/bash\nenv\n")
    ran = tmp_path / "ran"
    lane = (tmp_path / "mk/lane-b.mk").read_text()
    for target, names in TYPED.items():
        if f"\n{target}: ##" not in lane:
            continue  # its row is not here yet
        typed = [f"{name}=$(shell touch {ran})" for name in names]
        done = subprocess.run(["make", "-s", target, *typed], cwd=tmp_path, text=True,
                              capture_output=True, timeout=120)  # fmt: skip
        assert done.returncode == 0, (target, done.stderr)
        assert done.stdout.count(f"=$(shell touch {ran})") >= len(names), (target, done.stdout)
        assert not ran.exists(), target


def test_make_of_a_mac_reads_the_lanes_file():
    """GNU Make 3.81 reads only one word after `override` (read.c): it takes the rest of
    `target: override export X := …` for a rule, and stops, whatever target was asked for."""
    folder = os.path.join(ROOT, "mk")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name)) as f:
            assert not re.search(r"^[^#\n]*:\s*(override\s+export|export\s+override)\b",
                                 f.read(), re.M), name  # fmt: skip


def test_the_lane_has_the_settings_the_agents_have(lane):
    env = ("HOSTED_ENGINES = Codex, claude\nFORGEJO_REPO=phc\nHOSTED_MAX_TURNS=50 # a night\n"
           "MAX_REPAIR_CYCLES=3\nSWARM_GUIDANCE_FILES=\nAGENT_IMAGE=swarm-target-phc:dev\n"
           "HOSTED_TASK_USD='4'\nDATABASE_URL=postgres://inside\nMY_OWN_SECRET=x\n")  # fmt: skip
    code, said = lane("ENGINE=claude", env=env, MAX_REPAIR_CYCLES="1")
    assert code == 0 and "RUNS -m agent.hosted.lane claude" in said
    got = dict(line.split("=", 1) for line in said.splitlines() if "=" in line)
    assert got["FORGEJO_REPO"] == "phc" and got["HOSTED_MAX_TURNS"] == "50"
    assert got["HOSTED_TASK_USD"] == "4" and got["AGENT_IMAGE"] == "swarm-target-phc:dev"
    assert got["MAX_REPAIR_CYCLES"] == "1"  # the shell's own word goes before the file's
    assert got["SWARM_GUIDANCE_FILES"] == ""  # empty switches it off
    assert "DATABASE_URL" not in got and "MY_OWN_SECRET" not in got  # a container's, a stranger's
    assert got["FORGEJO_URL"] == "http://localhost:3000"
    assert set(got["NO_PROXY"].split(",")) == {"example.com", "localhost", "127.0.0.1"}
    assert "--group agent --group gate" in lane.synced() and "--frozen" in lane.synced()
    assert "escalation" not in lane.synced()  # no SDK: the lane runs the tool itself


@pytest.mark.parametrize("module", ["lane", "session", "status", "crossreview"])
def test_a_module_that_is_started_or_imported_first_finds_what_it_needs(module, tmp_path):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", f"import agent.hosted.{module}"], cwd=ROOT,
                          env=env, capture_output=True, text=True)  # fmt: skip
    assert (done.returncode, done.stderr) == (0, "")


def test_every_setting_of_the_lanes_is_written_down():
    names = set()
    for path in tracked("agent/hosted/*.py") or ["agent/hosted/settings.py"]:
        names |= set(re.findall(r'"(HOSTED_[A-Z_]+)"', read(path)))
        names |= {f"{p}{e}" for p in re.findall(r'f"(HOSTED_[A-Z]+_)\{', read(path))
                  for e in ("CLAUDE", "CODEX")}  # fmt: skip
    written = set(re.findall(r"^#(HOSTED_(?!ROUTE)[A-Z_]+)=", read(".env.example"), re.M))
    assert names and names == written
    text = read(".env.example")
    for name, value in (("HOSTED_ENGINES", ""), ("HOSTED_BUDGET_USD", "0"),
                        ("HOSTED_TASK_USD", "0"), ("HOSTED_SANDBOX", "required")):  # fmt: skip
        assert re.search(rf"^#{name}={value}\s+# ", text, re.M), name  # off until it is set


# --- how a task gets to a lane ------------------------------------------------------------------


def test_the_engine_of_a_hard_task_reaches_every_way_in(tmp_path):
    assert '-e "SWARM_HARD_ENGINE=$(chosen SWARM_HARD_ENGINE)"' in read("scripts", "task.sh")
    ingest = yaml.safe_load(read("deploy", "compose.yaml"))["services"]["chat-ingress"]
    assert ingest["environment"]["SWARM_HARD_ENGINE"] == "${SWARM_HARD_ENGINE:-}"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "python").write_text('#!/bin/sh\necho "hard=$SWARM_HARD_ENGINE"\n')
    (tmp_path / "bin" / "python").chmod(0o755)
    for path in ("Makefile", "mk/lane-b.mk", "scripts/dotenv_value.sh"):
        (tmp_path / path).parent.mkdir(exist_ok=True)
        shutil.copy(os.path.join(ROOT, path), tmp_path / path)
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / ".env").write_text("SWARM_HARD_ENGINE=codex\n")
    env = {k: v for k, v in os.environ.items() if k != "SWARM_HARD_ENGINE"}
    env["PATH"] = f"{tmp_path}/bin:{env['PATH']}"
    for more, wanted in (({}, "codex"), ({"SWARM_HARD_ENGINE": "claude"}, "claude")):
        said = subprocess.run(["make", "-s", "ingest"], cwd=tmp_path, env={**env, **more},
                              capture_output=True, text=True)  # fmt: skip
        assert f"hard={wanted}" in said.stdout


@pytest.mark.parametrize("on, wanted", [
    ("", []), ("Codex", ["engine:codex"]), ("claude, codex", ["engine:claude", "engine:codex"]),
])  # fmt: skip
def test_a_repository_gets_the_labels_of_the_engines_that_are_on(on, wanted):
    code = ("from scripts import forgejo_admin as f; made = []\n"
            "def api(method, path, missing_ok=False, json=None):\n"
            "    if json and path.endswith('/labels'): made.append(json['name'])\n"
            "    return [] if path.endswith('limit=50') else {}\n"
            "f.access(api); print(*[n for n in made if n.startswith('engine:')])")  # fmt: skip
    env = {**os.environ, "HOSTED_ENGINES": on}
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, text=True,
                          capture_output=True, check=True)  # fmt: skip
    assert done.stdout.splitlines()[-1].split() == wanted
    assert '-e "HOSTED_ENGINES=$(chosen HOSTED_ENGINES)"' in read("scripts", "product_lib.sh")


# --- no image holds either tool ------------------------------------------------------------------

# the sealed Codex engine of 4.4: Codex CLI (Apache-2.0) in an image of its own, on the
# self-hosted model, started by `make codex-engine`. The lanes have nothing to do with it.
# Lane D's Containerfile puts the same into a repository's own image.
SEALED_CODEX = {"deploy/Containerfile.codex", "deploy/codex/package.json",
                "deploy/codex/package-lock.json", "deploy/codex/config.toml",
                "deploy/Containerfile.codex-target"}  # fmt: skip


def test_neither_tool_is_in_an_image_a_compose_file_or_a_manifest():
    ships = tracked("deploy", "requirements*.txt", "relay/package*.json", "pyproject.toml",
                    ".forgejo", ".github", "*Containerfile*", "*Dockerfile*")  # fmt: skip
    assert "deploy/compose.yaml" in ships and "requirements-ingest.txt" in ships
    tool = re.compile(r"@anthropic-ai/|(?<!nano-)\bclaude-code\b|@openai/codex|openai/codex\b"
                      r"|claude\.ai/install|agent\.hosted\.(?!api_tier\b)|HOSTED_(?!ROUTE)",
                      re.IGNORECASE)  # fmt: skip
    named = {path for path in ships if tool.search(read(path))}
    assert named - SEALED_CODEX == set()
    assert "@anthropic-ai/" not in "".join(read(path) for path in SEALED_CODEX)
    lock = json.loads(read("deploy", "codex", "package-lock.json"))
    assert lock["packages"]["node_modules/@openai/codex"]["license"] == "Apache-2.0"


def test_nothing_in_an_image_imports_what_runs_the_tools():
    """agent/hosted is source code in the agents' image, as the rest of agent/ is. There it
    is imported for `make status` only, which starts nothing."""
    users = [path for path in tracked("agent", "ingest", "scripts")
             if path.endswith((".py", ".sh")) and not path.startswith("agent/hosted/")
             and "agent.hosted" in read(path)]  # fmt: skip
    assert set(users) <= {"scripts/lane_b_status.py", "scripts/engine_lane.sh"} | {
        path for path in users if path.startswith(("agent/packs/", "scripts/pack"))}  # fmt: skip
    for name in ("api_tier", "routes_status"):  # the gateway's routes (row B6), no tool
        used = re.findall(r"^ *(?:from|import) .*", read("agent", "hosted", f"{name}.py"), re.M)
        assert not [line for line in used if "agent.hosted" in line], name
    imports = re.findall(r"^(?:from|import) .*", read("agent", "hosted", "status.py"), re.M)
    assert imports == ["from __future__ import annotations",
                       "from agent.hosted import ledger, settings",
                       "from ingest.engine_route import HOSTED"]  # fmt: skip
