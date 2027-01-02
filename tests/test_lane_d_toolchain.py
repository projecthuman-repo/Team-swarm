"""Toolchains of a target image (PHC-fit round, lane D, D1): the tools a profile names, the
files the build fetches, the caches of bun, deno and poetry, a Containerfile of the
repository's own, and what `make profile-init` proposes. The images themselves are built
by scripts/lane_d_proofs.sh (tools, checksum, containerfile, unchanged)."""

import asyncio
import bz2
import gzip
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import textwrap
import tomllib
import types
import zipfile

import pytest

from agent import canon, checks_profile, sandbox, stack_gate, toolchain
from scripts import profile_gpu, profile_init, target_conformance, target_image
from tests.swarm_fixtures import BASE_FILES, make_remote, scripted  # noqa: F401
from tests.test_r11_flow import new_task as lane_task

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOOLS = os.path.join(ROOT, "tests/fixtures/toolchains/tools")
SUM = "a" * 64


@pytest.fixture(autouse=True)
def the_switch_as_shipped(monkeypatch):
    monkeypatch.delenv("PROFILE_STACK", raising=False)  # whatever this machine has chosen


@pytest.fixture(autouse=True)
def shipped(monkeypatch):
    """The proposals answer the canon as it was shipped; the live one is the owner's to edit."""
    path = os.path.join(ROOT, "tests", "fixtures", "canon", "shipped.toml")
    monkeypatch.setattr(canon, "PATH", path)


def read(path):
    with open(os.path.join(ROOT, path)) as f:
        return f.read()


def chain(text):
    return tomllib.loads("[toolchain]\n" + textwrap.dedent(text))["toolchain"]


def own(**more):
    entry = {"name": "squawk", "version": "2.0.0", "license": "MIT",
             "url": "https://x.example/{version}/{arch}", "sha256": {"amd64": SUM},
             **more}  # fmt: skip
    return {"tools": [{k: v for k, v in entry.items() if v is not None}]}


# --- the form ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "given, why",
    [
        ({"tools": {}}, "array of tables"),
        ({"tools": ["buf"]}, "must be a table"),
        (own(home="x"), "unknown key"),
        (own(name="Squawk"), "`name`"),
        (own(name="../x"), "`name`"),
        (own(name="x\n"), "`name`"),
        (own(version="1 && x"), "`version`"),
        (own(version=2), "`version`"),
        (own(url="http://x.example/a"), "https://"),
        (own(url="https://x.example/a b"), "https://"),
        (own(url=None), "`url` is missing"),
        (own(license=None), "`license`"),
        (own(license=" "), "`license`"),
        (own(sha256=None), "`sha256`"),
        (own(sha256={}), "`sha256`"),
        (own(sha256={"riscv": SUM}), "`sha256`"),
        (own(sha256={"amd64": SUM[1:]}), "`sha256`"),
        (own(sha256={"amd64": SUM.upper()}), "`sha256`"),
        (own(arch={"amd64": "a/../b"}), "`arch`"),
        (own(bin="../../etc/passwd"), "`bin`"),
        (own(bin="/bin/sh"), "`bin`"),
        (own(bin={"a": "", "b": "b"}), "`bin`"),
        (own(bin={"python3": "x"}), "the agent itself runs"),
        (own(bin={"git": "x"}), "the agent itself runs"),
        (own(bin={"python3.12": "x"}), "the agent itself runs"),
        ({"tools": own()["tools"] * 2}, "twice"),
        ({**own(name="opa"), "opa": "1"}, "twice"),
        ({"python_skip": "torch"}, "python_skip"),
        ({"python_skip": ["torch; rm"]}, "python_skip"),
        ({"python_skip": ["--index-url"]}, "python_skip"),
        ({"containerfile": "Containerfile"}, "under .swarm/"),
        ({"containerfile": ".swarm/../Containerfile"}, "under .swarm/"),
        ({"containerfile": "/etc/passwd"}, "under .swarm/"),
        ({"containerfile": 1}, "under .swarm/"),
    ],
)
def test_a_form_nobody_can_build_is_refused(given, why):
    with pytest.raises(toolchain.ToolchainError) as err:
        toolchain.parse(given)
    assert why in str(err.value)


def test_the_gate_reads_the_same_form_and_keeps_the_images_sources_safe():
    text = '[[full]]\nrun = ["true"]\n[toolchain]\ncontainerfile = ".swarm/Containerfile"\n'
    assert ".swarm/**" in checks_profile.parse(text).protected_paths
    assert ".swarm/**" not in checks_profile.parse(text.split("[toolchain]")[0]).protected_paths
    with pytest.raises(checks_profile.ProfileError, match="under .swarm/"):
        checks_profile.parse(text.replace(".swarm/C", "C"))


# --- which files ------------------------------------------------------------------------


def test_a_profile_takes_the_newest_recorded_version_that_begins_so(tmp_path):
    lock = tmp_path / "tools.lock"
    lock.write_text("".join(f'[[tool]]\nname = "x"\nversion = "{v}"\n' for v in
                            ("1.9.0", "1.10.1", "1.10.0", "2.0.0")))  # fmt: skip

    def version(wanted):
        return toolchain.resolve({"x": wanted}, str(lock))[0]["version"]

    assert [version(w) for w in ("1", "1.9", "1.10", "1.10.0", "2")] == [
        "1.10.1", "1.9.0", "1.10.1", "1.10.0", "2.0.0"]  # fmt: skip
    for wanted in ("3", "1.1", "", "1."):
        with pytest.raises(toolchain.ToolchainError, match="no recorded checksum"):
            version(wanted)


def test_a_tool_of_the_profiles_own():
    [tool] = toolchain.resolve(own(arch={"amd64": "x64"}, sha256={"amd64": SUM, "arm64": "b" * 64}))
    assert tool["files"] == {
        "amd64": {"url": "https://x.example/2.0.0/x64", "sha256": SUM},
        "arm64": {"url": "https://x.example/2.0.0/arm64", "sha256": "b" * 64},
    }
    assert tool["bin"] == {"squawk": ""}
    [recorded] = toolchain.resolve({"tools": [{"name": "kyverno", "version": "1.19.2"}]})
    assert recorded["version"] == "1.19.2" and recorded["files"]
    with pytest.raises(toolchain.ToolchainError, match="no recorded checksum"):
        toolchain.resolve({"tools": [{"name": "unheard-of", "version": "1"}]})


def test_every_recorded_tool_is_whole_licensed_and_in_a_fixture():
    with open(os.path.join(TOOLS, ".swarm/checks.toml"), "rb") as f:
        named = tomllib.load(f)["toolchain"]
    named = set(named) | {t["name"] for t in named["tools"]}
    licences = read("conventions/licensing.md")
    for name, entries in toolchain.recorded().items():
        assert name in named, f"{name} is at work in no fixture"
        for tool in entries:
            version = re.escape(tool["version"])
            row = re.search(rf"^\| `{name}` \| [^|]*`{version}`[^|]* \| ([^|]+) \|", licences, re.M)
            assert row, f"{name} {tool['version']} has no licence row"
            assert tool["license"] in row[1]
            toolchain.parse({"tools": [{"name": name, "version": tool["version"]}]})
            assert tool["bin"] and (tool.get("asks") or tool.get("from") == "npm")
            assert not any(toolchain.RESERVED.match(c) for c in tool["bin"])
            locked = os.path.join(ROOT, "deploy/tools", name)
            if tool.get("from") == "pypi":
                text = read(f"deploy/tools/{name}/requirements.txt")
                assert f"{name}=={tool['version']}" in text
                pins = re.findall(r"^[a-z0-9].*?(?=^[a-z0-9]|\Z)", text, re.M | re.S)
                assert len(pins) > 5 and all("--hash=sha256:" in p and "==" in p for p in pins)
            elif tool.get("from") == "npm":
                with open(os.path.join(locked, "package-lock.json")) as f:
                    packages = json.load(f)["packages"]
                assert packages[f"node_modules/{name}"]["version"] == tool["version"]
                assert all("integrity" in p for k, p in packages.items() if k)
            else:
                assert set(tool["files"]) == set(toolchain.ARCHES)
                for file in tool["files"].values():
                    assert file["url"].startswith("https://") and tool["version"] in file["url"]
                    assert re.fullmatch("[0-9a-f]{64}", file["sha256"])


@pytest.mark.parametrize("name", ["pnpm", "yarn"])
def test_the_package_managers_of_before_have_their_row_too(name):
    assert f"\n| `{name}` | " in read("conventions/licensing.md")


# --- the fetch, while the image is built ------------------------------------------------


@pytest.fixture
def fetch(tmp_path, monkeypatch):
    """place_tools.py on a plan, with `served` in place of the network."""
    spec = importlib.util.spec_from_file_location(
        "place_tools", os.path.join(ROOT, "deploy/target/place_tools.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    served = {}
    monkeypatch.setattr(module, "download", lambda url: served[url])
    monkeypatch.setattr(module.platform, "machine", lambda: "x86_64")
    dest = tmp_path / "opt"

    def run(data, *, url="https://x.example/t", digest=None, **more):
        shutil.rmtree(dest, ignore_errors=True)
        served[url] = data
        files = {"amd64": {"url": url, "sha256": digest or hashlib.sha256(data).hexdigest()}}
        tool = {"name": "t", "version": "1.2.3", "bin": {"t": ""}, "files": files, **more}
        toolchain.write_plan([tool], str(tmp_path / "tools.json"))
        return module.main(str(tmp_path), str(dest))

    run.dest, run.module = dest, module
    return run


SAYS = b"#!/bin/sh\necho t 1.2.3 [$T_QUIET] $*\n"


def tar(members, mode="w:gz"):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def zipped(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return out.getvalue()


def answer(fetch, *args, **env):
    env = {"PATH": os.environ["PATH"], **env}
    return subprocess.run([str(fetch.dest / "bin/t"), *args], env=env, capture_output=True,
                          text=True, check=True).stdout  # fmt: skip


@pytest.mark.parametrize(
    "data, url, member",
    [
        (SAYS, "https://x.example/t-linux", ""),
        (gzip.compress(SAYS), "https://x.example/t.gz", ""),
        (tar({"a/bin/t": SAYS}), "https://x.example/t.tar.gz", "a/bin/t"),
        (tar({"a/bin/t": SAYS}, "w:xz"), "https://x.example/t.tar.xz", "a/bin/t"),
        (zipped({"bin/t": SAYS}), "https://x.example/t.zip?x=1", "bin/t"),
        (bz2.compress(SAYS), "https://x.example/t.bz2", ""),
    ],
)
def test_each_kind_of_file_becomes_a_command(fetch, data, url, member):
    assert fetch(data, url=url, bin={"t": member}, asks=["--version"]) == 0
    assert answer(fetch, "x") == "t 1.2.3 [] x\n"


def test_another_checksum_ends_the_build_before_anything_reads_the_file(fetch, capsys, monkeypatch):
    monkeypatch.setattr(fetch.module, "unpack", lambda *a: pytest.fail("it was read"))
    assert fetch(SAYS, digest=SUM) == 1
    assert f"WRONG CHECKSUM: https://x.example/t is sha256:{hashlib.sha256(SAYS).hexdigest()}" in (
        capsys.readouterr().err
    )
    assert not os.path.lexists(fetch.dest / "bin/t")


def test_what_else_ends_the_build(fetch, capsys, monkeypatch):
    def why(*args, **more):
        assert fetch(*args, **more) == 1
        return capsys.readouterr().err

    assert "it does not say it is 1.2.3" in why(b"#!/bin/sh\necho 9\n", asks=["-v"])
    assert "there is no b in it" in why(
        tar({"a": SAYS}), url="https://x.example/t.tgz", bin={"t": "b"}
    )
    outside = tar({"../../out": SAYS})
    assert why(outside, url="https://x.example/t.tgz", bin={"t": "out"})
    assert not (fetch.dest.parent / "out").exists() and not (fetch.dest / "out").exists()
    monkeypatch.setattr(fetch.module.platform, "machine", lambda: "riscv64")
    assert "no checksum is recorded for riscv64" in why(SAYS)


def test_an_archive_changes_nothing_beside_it(fetch, tmp_path):
    (tmp_path / "victim").write_text("x")
    (tmp_path / "victim").chmod(0o600)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name in ("t", "../../victim"):
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o777 << 16
            archive.writestr(info, SAYS)
    assert fetch(out.getvalue(), url="https://x.example/t.zip") == 0
    assert (tmp_path / "victim").stat().st_mode & 0o777 == 0o600


def test_a_form_it_cannot_unpack_is_no_program(fetch, capsys):
    assert fetch(b"x", url="https://x.example/t.deb") == 1
    assert "does not unpack" in capsys.readouterr().err


def test_a_link_out_of_the_archive_is_no_command(fetch, capsys):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        info = tarfile.TarInfo("t")
        info.type, info.linkname = tarfile.SYMTYPE, "/bin/sh"
        archive.addfile(info)
    assert fetch(out.getvalue(), url="https://x.example/t.tgz", bin={"t": "t"}) == 1
    assert capsys.readouterr().err


def test_a_tools_settings_are_set_unless_the_caller_did(fetch):
    assert fetch(SAYS, env={"T_QUIET": "it's on"}) == 0
    # the launcher names the place in the image: here it stands for this one
    launcher = fetch.dest / "bin/t"
    text = launcher.read_text()
    assert "exec /opt/swarm-tools/t/t " in text
    launcher.write_text(text.replace("/opt/swarm-tools", str(fetch.dest)))
    assert answer(fetch, "a b") == "t 1.2.3 [it's on] a b\n"
    assert answer(fetch, T_QUIET="") == "t 1.2.3 []\n"
    assert stat.S_IMODE(launcher.stat().st_mode) == 0o755


def test_only_https_answers_are_read(fetch, monkeypatch):
    class Answer(io.BytesIO):
        def geturl(self):
            return "http://x.example/t"

    spec = importlib.util.spec_from_file_location("again", fetch.module.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.urllib.request, "urlopen", lambda *a, **k: Answer(b"x"))
    with pytest.raises(module.Refused, match="leads to http://"):
        module.download("https://x.example/t")


# --- the build's context ----------------------------------------------------------------


def checkout(path, files):
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(textwrap.dedent(text))
    who = ["-c", "user.name=x", "-c", "user.email=x@y.z"]
    for args in (["init", "-q"], ["add", "-A"], [*who, "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=path, check=True)
    return str(path)


@pytest.fixture
def context(tmp_path):
    def write(files, name="target"):
        (tmp_path / name).mkdir()
        target = checkout(tmp_path / name, files)
        out = tmp_path / f"{name}-context"
        out.mkdir()
        return *target_image.write_context(target, str(out)), out

    return write


def key(text):
    return hashlib.sha256(textwrap.dedent(text).encode()).hexdigest()


def test_a_profile_with_none_of_it_builds_what_it_built(context):
    got, caches, out = context(
        {
            ".swarm/checks.toml": '[toolchain]\nnode = "22"\npython = "3.12"\n',
            "package.json": "{}", "package-lock.json": "{}",
            "pyproject.toml": "", "uv.lock": "", "a/requirements.txt": "x",
            # not the business of a profile that does not name their tool, as before
            "b/bun.lock": "{}", "b/package.json": "{}", "deno.lock": "{}", "c/poetry.lock": "",
        }
    )  # fmt: skip
    assert sorted(kind for _, kind, _ in caches) == ["npm", "pip", "uv"]
    there = {os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs}
    assert not {p for p in there if "tools" in p or p.endswith(("/kinds", "excludes.txt"))}
    assert (out / f"deploy/target/deps/{key('')}/sync-args").read_text() == ""
    assert "tools" not in " ".join(target_image.build_args(got, "a:b"))
    # and then the last stage begins with the agent image, not with the stage that has tools
    text = read("deploy/Containerfile.target")
    assert "\nARG TARGET_BASE=${AGENT_IMAGE}\n" in text.split("\nFROM ")[0]
    body = text.rsplit("\nFROM ", 1)[1]
    assert body.startswith("${TARGET_BASE}\n")
    assert "tools" not in re.sub(r"(?m)^#.*$", "", body)


DENO_LOCK = json.dumps({"version": "5",
                        "specifiers": {"npm:ms@2": "2.1.3", "jsr:@std/x@1": "1.0.0"},
                        "npm": {"ms@2.1.3": {"integrity": "sha512-x"}},
                        "remote": {"https://x.example/a.ts": SUM}})  # fmt: skip


def test_deno_gets_everything_its_lockfile_records():
    """What a source file asks for by itself is in the lockfile and in no manifest."""
    config, lock, remote = (x for x in toolchain.deno_stand_in(DENO_LOCK))
    assert set(json.loads(config)["imports"].values()) == {"npm:ms@2", "jsr:@std/x@1"}
    there, was = json.loads(lock), json.loads(DENO_LOCK)
    # all but this is the lock's own
    assert there.pop("workspace") == {"dependencies": ["jsr:@std/x@1", "npm:ms@2"]}
    assert there == was and remote == 'import "https://x.example/a.ts";\n'
    with pytest.raises(toolchain.ToolchainError, match="version 4 or 5"):
        toolchain.deno_stand_in('{"version": "3"}')


def test_the_tools_and_their_caches(context):
    got, caches, out = context(
        {
            ".swarm/checks.toml": '[toolchain]\nnode = "22"\npython = "3.12"\nbun = "1"\n'
            'deno = "2"\npoetry = "2"\nwrangler = "4"\n',
            "bun.lock": "{ }", "package.json": "{}", "d/deno.lock": DENO_LOCK, "d/deno.json": "{}",
            "p/poetry.lock": "# p", "p/pyproject.toml": "", "x/node_modules/y/bun.lock": "{   }",
        }
    )  # fmt: skip
    deps = out / "deploy/target/deps"
    assert {(p, k) for p, k, _ in caches} == {("bun.lock", "bun"), ("d/deno.lock", "deno"),
                                              ("p/poetry.lock", "poetry")}  # fmt: skip
    assert (deps / "kinds").read_text() == "bun deno poetry\n"
    assert (deps / key("{ }") / "kind").read_text() == "bun\n"
    assert (deps / key(DENO_LOCK) / "deno.json").exists()
    tools = out / "deploy/target/tools"
    assert (tools / "place_tools.py").read_text() == read("deploy/target/place_tools.py")
    assert {t["name"] for t in json.loads((tools / "tools.json").read_text())} == {
        "bun", "deno", "poetry", "wrangler"}  # fmt: skip
    assert json.loads((deps / key(DENO_LOCK) / "stand-in/deno.lock").read_text())["npm"]
    assert "x.example" in (deps / key(DENO_LOCK) / "stand-in/remote.ts").read_text()
    assert (tools / "pypi/poetry.txt").exists()
    launcher = (tools / "npm/wrangler/bin/wrangler").read_text()
    assert "exec node /opt/swarm-tools/wrangler/node_modules/wrangler/" in launcher
    assert "WRANGLER_SEND_METRICS=false" in launcher
    assert ["--build-arg", "TARGET_BASE=with-tools"] == target_image.build_args(got, "a:b")[-2:]


@pytest.mark.parametrize(
    "text, files, why",
    [
        ('bun = "0"', {}, "no recorded checksum"),
        ('wrangler = "4"', {}, "wrangler needs"),
        ('rustup = "1"', {}, "not supported"),
        ('node = "22"\npnpm = "12"', {}, "`node` alone brings pnpm"),
        ('bun = "1"', {"bun.lock": "{}"}, "no package.json beside it"),
        ('deno = "2"', {"deno.lock": "{}", "package.json": "{}"}, "no deno.json or deno.jsonc"),
        ('deno = "2"', {"deno.lock": "{}", "deno.json": "{}"}, "version 4 or 5"),
        ('bun = "1"', {"bun.lock": "{}", "package.json": '{"workspaces": ["p/*"]}'}, "workspaces"),
        ('poetry = "2"\npython_skip = ["torch"]', {"poetry.lock": "", "pyproject.toml": ""},
         "python_skip works with"),
        ("[[toolchain.tools]]\nname = 1", {}, "nothing built"),
    ],
)  # fmt: skip
def test_what_cannot_be_built_says_so(context, text, files, why):
    with pytest.raises(SystemExit) as err:
        context({".swarm/checks.toml": f"[toolchain]\n{text}\n", **files})
    assert why in str(err.value)


def test_the_agent_image_has_all_the_build_reads(tmp_path):
    """`make add-repo` writes the context inside the agent image, with what is copied there."""
    app = tmp_path / "app"
    app.mkdir()
    for words in re.findall(r"^COPY (?!--)(.+)$", read("deploy/Containerfile.agent"), re.M):
        *sources, to = words.split()
        for source in sources:
            there = app / (source if to in (".", "./") else to)
            there.parent.mkdir(parents=True, exist_ok=True)
            if os.path.isdir(os.path.join(ROOT, source)):
                shutil.copytree(os.path.join(ROOT, source), there,
                                ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
            else:
                shutil.copy(os.path.join(ROOT, source), there)
    repo = tmp_path / "repo"
    shutil.copytree(TOOLS, repo)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "scripts/target_image.py", str(repo), "--tag", "t:1",
                           "--context-only", str(tmp_path / "out"), "--args-file",
                           str(tmp_path / "args")], cwd=app, env=env, capture_output=True,
                          text=True)  # fmt: skip
    assert done.returncode == 0, done.stderr[-800:]
    assert (tmp_path / "out/deploy/target/tools/place_tools.py").exists()
    assert (app / "deploy/target/no_child.cjs").exists()  # for a later Yarn's lockfile


def test_every_index_is_asked_with_the_locks_sums(fetch, monkeypatch):
    """pip, npm, bun, Deno and the older ones: each refuses what its lock does not record."""
    ran = []
    monkeypatch.setattr(fetch.module.subprocess, "run", lambda cmd, **k: ran.append(cmd)
                        or subprocess.CompletedProcess(cmd, 0, "", ""))  # fmt: skip
    fetch.module.from_pypi({"name": "x"}, "/home", "/plan")
    assert {"--require-hashes", "--no-deps", "--only-binary=:all:"} <= set(ran[-1])
    for name in ("semgrep", "poetry"):
        lines = read(f"deploy/tools/{name}/requirements.txt").replace("\\\n", "").splitlines()
        wanted = [x for x in lines if x.strip() and not x.lstrip().startswith("#")]
        assert wanted and all("--hash=sha256:" in x for x in wanted), name
    text = re.sub(r"\\\n\s*", "", read("deploy/Containerfile.target"))
    assert (
        not re.search(r"\bnpm (install|i|add) ", text)
        and text.count("npm ci --ignore-scripts") == 2
    )
    for line in ("pnpm install --frozen-lockfile", "yarn install --frozen-lockfile",
                 "bun install --frozen-lockfile", "poetry sync"):  # fmt: skip
        assert line in text
    # the stand-in may add what a package needs and the lock has not said; the sums stay
    assert "deno cache remote.ts; fi" not in text and "--kept ../deno.lock deno.lock" in text


LATER = """__metadata:
  version: 10

"ms@npm:2.1.3":
  version: 2.1.3
  resolution: "ms@npm:2.1.3"

"@x/y@patch:@x/y@npm%3A1.0.0#~/.yarn/patches/y.patch":
  version: 1.0.0
  resolution: "@x/y@patch:@x/y@npm%3A1.0.0#~/.yarn/patches/y.patch::version=1.0.0&hash=1a2b"

"resolve@patch:resolve@npm%3A^1#optional!builtin<compat/resolve>":
  version: 1.0.0
  resolution: "resolve@patch:resolve@npm%3A1.0.0#optional!builtin<compat/resolve>::version=1&hash=c"

"app@workspace:.":
  version: 0.0.0-use.local
  resolution: "app@workspace:."
"""


def test_a_lock_of_a_later_yarn_says_which_yarn_it_is_of(context):
    given = "4.19.0+sha224.953c8233f7a92884eee2de69a1b92d1f2ec1655e66d08071ba9a02fa"
    package = json.dumps({"packageManager": f"yarn@{given}", "dependencies": {"x": "1"}})
    settings = (
        "compressionLevel: 0\n\nyarnPath: .yarn/releases/yarn-4.1.0.cjs\nnpmScopes:\n  x:\n"
        '    npmAuthToken: "${TOKEN}"\ncatalog:\n  # npmAuthToken: one\n  x: ^1\n\n  y: ^2\n'
        "# another password\nplugins:\n  - path: .yarn/plugins/a.cjs\nnodeLinker: pnp\n"
    )
    profile = '[toolchain]\nnode = "22"\n'
    _, caches, out = context({
        ".swarm/checks.toml": profile, "package.json": package, "yarn.lock": LATER,
        ".yarnrc.yml": settings, ".yarn/patches/y.patch": "p", ".yarn/patches/other": "x",
        "old/package.json": "{}", "old/yarn.lock": "# yarn lockfile v1\n",
        "old/.yarnrc.yml": settings,
    })  # fmt: skip
    assert [kind for _, kind, _ in caches] == ["yarn", "yarn"]
    deps = out / "deploy/target/deps"
    there = deps / key(LATER)
    assert (there / "yarn").read_text() == given  # with the checksum corepack holds it to
    # what the lockfile was made with; nothing that names a file or a password
    assert (there / ".yarnrc.yml").read_text() == (
        "compressionLevel: 0\ncatalog:\n  x: ^1\n\n  y: ^2\n"
    )
    assert os.listdir(there / ".yarn/patches") == ["y.patch"]  # what the lockfile names
    old = deps / key("# yarn lockfile v1\n")
    assert sorted(os.listdir(old)) == ["kind", "package.json", "yarn.lock"]  # as before
    # and nobody but the build says what is loaded before Yarn
    assert (there / "no_child.cjs").read_text() == read("deploy/target/no_child.cjs")


@pytest.mark.parametrize("way", ["file", "folder", "gone"])
def test_a_patch_is_a_file_of_the_repository(tmp_path, way):
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret/y.patch").write_text("bot.password")
    where = tmp_path / "r/.yarn"
    (where / "patches").mkdir(parents=True)
    if way == "file":
        (where / "patches/y.patch").symlink_to(tmp_path / "secret/y.patch")
    if way == "folder":
        (where / "patches").rmdir()
        (where / "patches").symlink_to(tmp_path / "secret")
    (tmp_path / "r/yarn.lock").write_text(LATER)
    (tmp_path / "r/package.json").write_text('{"packageManager": "yarn@4.19.0"}')
    (tmp_path / "home").mkdir()
    with pytest.raises(target_image.TargetError, match="is not there" if way == "gone" else "link"):
        target_image.write_yarn(str(tmp_path / "r"), "yarn.lock", str(tmp_path / "home"))
    assert not list((tmp_path / "home").rglob("*.patch"))


@pytest.mark.parametrize(
    ("package", "settings", "said"),
    [
        ({}, "", 'needs `"packageManager": "yarn@<version>"`'),
        ({"packageManager": "pnpm@9.0.0"}, "", "nothing says which Yarn"),
        ({"packageManager": "yarn@2.4.3"}, "", "3 and later"),
        ({"packageManager": "yarn@4.1.0; rm -rf /"}, "", "nothing says which Yarn"),
        ({"packageManager": "yarn@4.1.0+sha512.x y"}, "", "nothing says which Yarn"),
        ({"packageManager": "yarn@4.1.0", "workspaces": ["a"]}, "", "it has workspaces"),
        ([], "", "nothing says which Yarn"),
        ({}, "yarnPath: .yarn/releases/yarn-3.8.7.cjs\n", "3.8.7"),
        ({}, 'yarnPath: ".yarn/releases/yarn-berry.cjs"\n', "nothing says which Yarn"),
    ],
)
def test_a_later_yarn_nobody_can_build_is_refused_by_name(package, settings, said):
    if said == "3.8.7":
        got = toolchain.yarn_later(LATER, json.dumps(package), settings)
        assert got == ("3.8.7", "", [".yarn/patches/y.patch"])
        return
    with pytest.raises(toolchain.ToolchainError, match=re.escape(said)):
        toolchain.yarn_later(LATER, json.dumps(package), settings)


@pytest.mark.parametrize(
    "one",
    [
        "gen@exec:./.yarn/patches/gen.js#./.yarn/patches/gen.js::hash=1&locator=app%40workspace%3A.",
        "x@https://github.com/x/x.git#commit=abc",
        "@x/y@git@github.com:x/y.git#commit=abc",
        "foo@link:./packages/foo::locator=app%40workspace%3A.",
        "foo@portal:./packages/foo::locator=app%40workspace%3A.",
        "foo@file:./foo.tgz#./foo.tgz::hash=1&locator=app%40workspace%3A.",
        "foo@workspace:packages/foo",
        "ms@patch:ms@npm%3A2.1.3#~/builtin<compat/ms>::version=2.1.3&hash=1",
        "ms@patch:ms@npm%3A2.1.3#./ms.patch::version=2.1.3&hash=1&locator=app%40workspace%3A.",
        "ms@patch:ms@npm%3A2.1.3#~/.yarn/patches/../../x::version=2.1.3&hash=1",
    ],
)
def test_what_a_later_yarn_would_run_or_look_for_is_refused_by_name(one):
    """`exec:` runs a script of the repository in the build, whatever --mode says."""
    for end in ("\n", "\r\n"):
        lock = f'{LATER}\n"foo@x":\n  version: 1\n  resolution: "{one}"\n'.replace("\n", end)
        with pytest.raises(toolchain.ToolchainError, match="in a cache|has to lie in"):
            toolchain.yarn_later(lock, '{"packageManager": "yarn@4.5.0"}', "")
    # Yarn's own patches, as 3 and as 4 write them
    for mark in ("~", "optional!"):
        lock = (
            f'{LATER}\n"typescript@patch:x":\n  version: 5.3.3\n  resolution: "typescript@patch:'
            f'typescript@npm%3A5.3.3#{mark}builtin<compat/typescript>::version=5.3.3&hash=1"\n'
        )
        assert toolchain.yarn_later(lock, '{"packageManager": "yarn@3.8.7"}', "")[2] == [
            ".yarn/patches/y.patch"]  # fmt: skip
    lock = LATER.replace("\n", "\r\n")
    assert toolchain.yarn_later(lock, '{"packageManager": "yarn@4.5.0"}', "")[0] == "4.5.0"


def test_a_program_that_loads_no_child_starts_none(tmp_path):
    """Yarn resolves an `exec:` package that the lockfile lacks, and so runs its script, before
    it compares the two; seen with 4.5.0 to 4.17.0, whatever --mode and enableScripts say."""
    if not shutil.which("node"):
        pytest.skip("no node here; scripts/lane_d_proofs.sh tools builds with it")
    (tmp_path / "try.cjs").write_text("""
        const c = require("child_process"), told = [], ran = ["ran"];
        const tried = (f) => {
          try { f(); told.push("no word"); } catch (e) { told.push(e.message.split(":")[0]); }
        };
        tried(() => c.spawn("touch", ran)); tried(() => c.spawnSync("touch", ran));
        tried(() => c.exec("touch ran")); tried(() => c.execSync("touch ran"));
        tried(() => c.execFile("touch", ran)); tried(() => c.execFileSync("touch", ran));
        tried(() => c.fork("./try.cjs"));
        tried(() => new c.ChildProcess().spawn({file: "touch"}));
        import("node:child_process").then((m) => {
          tried(() => m.spawnSync("touch", ran));
          console.log(JSON.stringify(told));
        });
    """)
    run = ["node", "--require", os.path.join(ROOT, "deploy/target/no_child.cjs"), "try.cjs"]
    done = subprocess.run(run, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    told = ["a target image's build starts no program for a lockfile"] * 9
    assert json.loads(done.stdout) == told, done.stderr
    assert os.listdir(tmp_path) == ["try.cjs"]


@pytest.mark.parametrize("ignored", [False, True])
@pytest.mark.parametrize("lock", ["yarn.lock", "bun.lock"])
def test_a_lock_no_cache_can_hold_goes_with_a_containerfile(context, lock, ignored):
    """What the refusal says to do is what works."""
    chain = '[toolchain]\nnode = "22"\nbun = "1"\ncontainerfile = ".swarm/Containerfile"\n'
    files = {"package.json": '{"packageManager": "yarn@4.1.0", "workspaces": ["p/*"]}',
             lock: LATER, ".swarm/Containerfile": "FROM x",
             ".swarm/checks.toml": chain + f'ignore = ["{lock}"]\n' * ignored}  # fmt: skip
    if ignored:
        assert lock not in [path for path, _, _ in context(files)[1]]
        return
    with pytest.raises(target_image.TargetError, match=re.escape(toolchain.OWN)):
        context(files)


def test_the_build_installs_a_later_yarns_lock_without_its_scripts():
    text = re.sub(r"(?m)^ *#.*\n", "", read("deploy/Containerfile.target"))
    text = re.sub(r"\\\n\s*", "", text)
    assert 'NODE_OPTIONS="--require $dir/no_child.cjs" COREPACK_NPM_REGISTRY=' in text
    assert 'corepack "yarn@$(cat "$dir/yarn")" install --immutable --mode=skip-build' in text
    assert "YARN_NODE_LINKER=node-modules" in text
    assert "yarn install --frozen-lockfile --ignore-scripts" in text  # Yarn 1's, as before


def test_a_lock_that_deno_changed_ends_the_build(fetch, tmp_path):
    was = {
        "specifiers": {"jsr:a@1": "1.0"},
        "jsr": {"a@1.0": {"integrity": "x"}},
        "remote": {"u": "y"},
    }
    now = {**was, "jsr": {"a@1.0": {"integrity": "x", "dependencies": ["b"]}, "b@1": {}}}
    paths = [str(tmp_path / n) for n in ("was", "now", "other")]
    for path, data in zip(paths, (was, now, {**now, "remote": {"u": "z"}, "jsr": {}}), strict=True):
        with open(path, "w") as f:
            json.dump(data, f)
    assert fetch.module.kept(paths[0], paths[1]) == []
    assert fetch.module.kept(paths[0], paths[2]) == ["a@1.0", "u"]


def test_packages_that_need_a_gpu_are_left_out_of_the_cache(context):
    profile = '[toolchain]\npython = "3.12"\npython_skip = ["cupy-cuda12x", "torch"]\n'
    _, _, out = context({".swarm/checks.toml": profile, "uv.lock": "", "pyproject.toml": "",
                         "r/requirements.txt": "x"})  # fmt: skip
    deps = out / "deploy/target/deps"
    assert (deps / key("") / "sync-args").read_text().split() == [
        "--no-install-package=cupy-cuda12x", "--no-install-package=torch"]  # fmt: skip
    assert (deps / key("x") / "excludes.txt").read_text() == "cupy-cuda12x\ntorch\n"


def test_an_own_containerfile_is_the_image_the_target_stands_on(context, monkeypatch, tmp_path):
    got, _, out = context({".swarm/checks.toml": '[toolchain]\ncontainerfile = ".swarm/C"\n',
                           ".swarm/C": "FROM x"})  # fmt: skip
    assert (out / "containerfile").read_text() == ".swarm/C\n"
    assert target_image.base_tag("swarm-target-x:dev") == "swarm-target-x-base:dev"
    assert target_image.base_tag("h:5000/x") == "h:5000/x-base"
    ran = []
    done = subprocess.CompletedProcess([], 0, "", "")
    monkeypatch.setattr(target_image.subprocess, "run", lambda cmd, **k: ran.append(cmd) or done)
    monkeypatch.setattr(target_image, "write_context", lambda *a: (got, []))
    monkeypatch.setenv("RUNTIME", "docker")
    assert (
        target_image.main([str(tmp_path / "target"), "--tag", "t:1", "--agent-image", "a:1"]) == 0
    )
    base, build = ran[-2:]
    assert base[0].endswith("scripts/target_base.sh") and base[-3:] == [
        ".swarm/C",
        "a:1",
        "t-base:1",
    ]
    assert "AGENT_IMAGE=t-base:1" in build


CONFIG = {"User": "swarm", "Env": ["PATH=/opt/venv/bin:/usr/bin", "LANG=C"], "Cmd": ["python"],
          "WorkingDir": "/app", "ArgsEscaped": True}  # fmt: skip


@pytest.mark.parametrize(
    "more, why",
    [
        ({"Labels": {"a": "b"}, "Volumes": None, "OnBuild": []}, ""),
        ({"Env": ["PATH=/opt/j/bin:/opt/venv/bin:/usr/bin:/x", "LANG=C", "JAVA_HOME=/opt/j"]}, ""),
        ({"User": "root"}, "does it end with USER swarm"),
        ({"User": "0"}, "User is"),
        ({"OnBuild": ["RUN echo x >> /app/agent/sandbox.py"]}, "OnBuild is"),
        ({"Volumes": {"/app": {}}}, "Volumes is"),
        ({"Healthcheck": {"Test": ["CMD", "x"]}}, "Healthcheck is"),
        ({"Entrypoint": ["/x"]}, "Entrypoint is"),
        ({"Shell": ["/x"]}, "Shell is"),
        ({"Env": ["PATH=/usr/bin", "LANG=C"]}, "PATH has lost"),
        *[({"Env": [f"PATH={x}:/opt/venv/bin:/usr/bin", "LANG=C"]}, "where the code under test")
          for x in ("", ".", "bin", "/tmp/bin", "/home/swarm/.local/bin", "/opt/../tmp",
                    "/workspace/bin", "/workspace", "//tmp/bin", "/opt/..//workspace")],
        ({"Env": ["PATH=/opt/venv/bin:/usr/bin", "LANG=de"]}, "LANG=C is gone"),
        *[({"Env": [*CONFIG["Env"], f"{name}=x"]}, f"it sets {name}") for name in (
            "LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONSTARTUP", "BASH_ENV", "ENV",
            "GIT_CONFIG_GLOBAL", "GIT_SSH", "NODE_OPTIONS", "SWARM_CANON", "THE_SETTING", "HOME",
            "OPENSSL_CONF", "XDG_CONFIG_HOME", "AIDER_NOTIFICATIONS_COMMAND", "PERL5OPT",
            "GLIBC_TUNABLES")],
    ],
)  # fmt: skip
def test_the_settings_of_an_image_of_the_agents(more, why):
    said = target_conformance.judge(CONFIG, {**CONFIG, **more}, {"THE_SETTING"})
    assert (why in "\n".join(said) and said) if why else said == []


ACCOUNTS = "root:x:0:0::/:/bin/sh\nswarm:x:10001:10001::/home/swarm:/bin/sh\n"


def files(more=(), without=()):
    """The listing of a small image, as `docker cp` hands it over: one tar after the other."""
    there = {"app/agent/x.py": "x", "venv/pyvenv.cfg": "home = /usr", "python3.12/os.py": "os",
             "bin/python3.12": "elf", "bin/pip": "pip", "git": "git", "sh": ("link", "dash"),
             "passwd": ACCOUNTS, **dict(more)}  # fmt: skip
    streams = b""
    for name, said in there.items():
        if name in without:
            continue
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as t:
            info = tarfile.TarInfo(name)
            info.mtime = random.randrange(10**9)  # a build's own time is no difference
            if isinstance(said, tuple):
                info.type, info.linkname = tarfile.SYMTYPE, said[1]
                t.addfile(info)
            else:
                info.size, info.mode = len(said), 0o755
                t.addfile(info, io.BytesIO(said.encode()))
        streams += out.getvalue()
    return target_conformance.listing(io.BytesIO(streams))


@pytest.mark.parametrize(
    "more, why",
    [
        ({}, ""),
        ({"bin/count": "x", "python3.12/site-packages/x.pth": "import x", "bin/pip": "new"}, ""),
        ({"passwd": ACCOUNTS + "pg:x:9:9::/:/x\n"}, ""),
        ({"passwd": ACCOUNTS.replace("swarm:x:10001", "swarm:x:0")}, "passwd/swarm is"),
        ({"passwd": "swarm:x:0:0::/root:/bin/sh\n" + ACCOUNTS}, "passwd/swarm is there twice"),
        ({"app/agent/x.py": "y"}, "app/agent/x.py is"),
        ({"app/tomllib": ("link", "/evil")}, "app/tomllib was added"),
        ({"venv/lib/site-packages/x.pth": "import x"}, "x.pth was added"),
        ({"python3.12/__pycache__/os.cpython-312.pyc": "x"}, "os.cpython-312.pyc was added"),
        ({"python3.12/os.py": ("link", "/evil")}, "python3.12/os.py is"),
        ({"git": "git2"}, "git is"),
        ({"sh": ("link", "bash")}, "sh is"),
        ({"bin/git": "x"}, "bin/git was added"),
        ({"bin/python": "x"}, "bin/python was added"),
        ({"gitconfig": "[core]"}, "gitconfig was added"),
        ({"ld.so.preload": "/evil.so"}, "ld.so.preload was added"),
    ],
)  # fmt: skip
def test_the_files_of_an_image_of_the_agents(more, why):
    said = target_conformance.compare(files(), files(more))
    assert (why in "\n".join(said) and said) if why else said == []


def test_a_file_the_agent_stands_on_may_not_be_gone():
    assert target_conformance.compare(files(), files(without=("git",))) == [
        "git is gone or another"
    ]


@pytest.mark.parametrize("link", ["file", "folder", "none"])
def test_a_containerfile_behind_a_link_is_none(tmp_path, link):
    """What the link leads to is outside `.swarm/`, where a pull request may change it."""
    repo = checkout(tmp_path, {"docker/C": "FROM x"})
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/docker").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "bin/docker").chmod(0o755)
    if link == "folder":
        os.symlink("docker", os.path.join(repo, ".swarm"))
    else:
        os.mkdir(os.path.join(repo, ".swarm"))
        if link == "file":
            os.symlink("../docker/C", os.path.join(repo, ".swarm/C"))
        else:
            shutil.copy(os.path.join(repo, "docker/C"), os.path.join(repo, ".swarm/C"))
    env = {**os.environ, "RUNTIME": str(tmp_path / "bin/docker")}
    script = os.path.join(ROOT, "scripts/target_base.sh")
    done = subprocess.run([script, repo, ".swarm/C", "a", "t"],
                          env=env, capture_output=True, text=True)  # fmt: skip
    assert done.returncode == 1
    assert ("does not build" if link == "none" else "a link is none") in done.stderr


RUNTIME = """#!/bin/sh
case "$1" in
  create) for x; do :; done; echo "$x"; exit ;;
  cp) x="{root}/${{2%%:*}}/files${{2#*:}}"
      tar -C "$(dirname "$x")" -cf - "$(basename "$x")"; exit ;;
  rm) exit ;;
esac
exec {python} "$0.py" "$@"
"""
RUNTIME_PY = """
import json, os, subprocess, sys
root, a = {root!r}, sys.argv[1:]
def config(image):
    return json.load(open(os.path.join(root, image, "config.json")))
if a[:2] == ["image", "inspect"]:
    for image in a[4:]:
        c = config(image)
        print(c["layers"] if "Layers" in a[3] else json.dumps(c["Config"]))
elif a[0] == "run":
    i = next(i for i, x in enumerate(a) if x in ("agent", "own"))
    image, command = a[i], a[i + 1:]
    open(os.path.join(root, "ran"), "a").write(f"{{image}} {{command[0]}}\\n")
    if command[0] == "python":
        sys.exit(subprocess.run([sys.executable, *command[1:]]).returncode)
    print(config(image)["says"].replace("NONCE", sys.stdin.readline().strip()))
"""
SAYS_ALL = "".join(f"{n} {d}/{n} NONCE\n" for n, d in (
    ("python", "/opt/venv/bin"), ("git", "/usr/bin"), ("sh", "/usr/bin"), ("bash", "/usr/bin"),
    ("env", "/usr/bin"))) + (
    "folder NONCE /opt/venv/bin\nfolder NONCE /opt/own/bin\n"
    'SWARM-GATE-RESULT NONCE {"green": true}\nSWARM-GATE-RESULT NONCE {"green": false}\n'
)  # fmt: skip


@pytest.fixture
def base(tmp_path):
    """scripts/target_base.sh --check on two images that are folders."""
    root = tmp_path / "images"
    for image in ("agent", "own"):
        for path in ("app/agent/sandbox.py", "opt/venv/pyvenv.cfg", "usr/local/bin/python3.12",
                     "usr/local/lib/python3.12/os.py", "usr/local/lib/libpython3.12.so.1.0",
                     "usr/bin/git", "usr/lib/git-core/git-add", "usr/share/git-core/templates/x",
                     "usr/bin/sh", "usr/bin/dash", "usr/bin/bash", "usr/bin/env", "etc/passwd",
                     "etc/group", "etc/ssl/openssl.cnf", "usr/lib/ssl/x"):  # fmt: skip
            (root / image / "files" / path).parent.mkdir(parents=True, exist_ok=True)
            (root / image / "files" / path).write_text(f"{path}:x:1:1\n")
        layers = "sha256:a sha256:b " + ("sha256:c " if image == "own" else "")
        said = {"layers": layers, "Config": CONFIG, "says": SAYS_ALL}
        (root / image / "config.json").write_text(json.dumps(said))
    runtime = tmp_path / "docker"
    runtime.write_text(RUNTIME.format(python=sys.executable, root=str(root)))
    runtime.chmod(0o755)
    (tmp_path / "docker.py").write_text(RUNTIME_PY.format(root=str(root)))

    def check(path=None, **change):
        if path:
            (root / "own/files" / path).parent.mkdir(parents=True, exist_ok=True)
            (root / "own/files" / path).write_text("another")
        said = json.loads((root / "own/config.json").read_text())
        (root / "own/config.json").write_text(json.dumps({**said, **change}))
        script = os.path.join(ROOT, "scripts/target_base.sh")
        done = subprocess.run([script, "--check", "own", "agent"],
                              env={**os.environ, "RUNTIME": str(runtime)}, capture_output=True,
                              text=True)  # fmt: skip
        ran = [x for x in (root / "ran").read_text().splitlines() if x.startswith("own ")] \
            if (root / "ran").exists() else []  # fmt: skip
        return done.returncode, done.stdout + done.stderr, ran

    return check


def test_an_image_on_the_agents_passes_the_check(base):
    code, said, ran = base()
    assert code == 0, said
    assert ran == ["own /usr/bin/bash"]  # never a program its own PATH finds


@pytest.mark.parametrize(
    "path",
    ["app/tomllib.py", "opt/venv/lib/x.pth", "usr/local/bin/git", "usr/local/lib/python3.12/os.py",
     "usr/local/lib/python312.zip", "usr/local/lib/libpython3.12.so.1.0", "usr/bin/git",
     "usr/lib/git-core/git-add", "usr/share/git-core/templates/hooks/post-checkout", "usr/bin/sh",
     "usr/bin/dash", "usr/bin/bash", "usr/bin/env", "etc/passwd", "etc/group", "etc/gitconfig",
     "etc/ld.so.preload", "etc/ssl/openssl.cnf", "usr/lib/ssl/openssl.cnf"],
)  # fmt: skip
def test_nothing_of_it_runs_when_a_file_of_the_agents_is_another(base, path):
    code, said, ran = base(path)
    assert code == 1 and "the agent's own files" in said and ran == []


@pytest.mark.parametrize(
    "change, why, ran",
    [
        ({"layers": "sha256:a sha256:x "}, "does not stand on agent", 0),
        ({"Config": {**CONFIG, "User": "root"}}, "does it end with USER swarm", 0),
        ({"says": SAYS_ALL.replace("git /usr/bin", "git /opt/x")}, "another git is before", 1),
        ({"says": SAYS_ALL.replace("bash /usr/bin", "bash /x")}, "another bash is before", 1),
        ({"says": SAYS_ALL.replace("/opt/own/bin", "/tmp/bin")}, "PATH leads to /tmp/bin,", 1),
        ({"says": SAYS_ALL.replace("folder ", "")}, "does not tell where the folders", 1),
        ({"says": SAYS_ALL.replace("false", "true")}, "the gate does not work", 1),
        ({"says": SAYS_ALL.replace('NONCE {"green": true}', "")}, "the gate does not work", 1),
    ],
)
def test_what_else_the_check_of_an_image_refuses(base, change, why, ran):
    code, said, there = base(**change)
    assert code == 1 and why in said and len(there) == ran, said


@pytest.mark.parametrize("own", [True, False])
def test_add_repo_builds_the_repositorys_own_image_first(tmp_path, own):
    script = read("scripts/target_build.sh")
    part = script[script.index("args=()\n") : script.index('say "built $tag"')]
    (tmp_path / "context").mkdir()
    (tmp_path / "context/args").write_text("--build-arg\nAGENT_IMAGE=a b\n")
    if own:
        (tmp_path / "context/containerfile").write_text(".swarm/Containerfile\n")
    head = (f"set -euo pipefail; RUNTIME=docker AGENT_TAG=agent:dev tag=t:dev work={tmp_path}\n"
            "LOGS=logs; say() { :; }; fetch_flags() { FETCH=(--secret x); }\n"
            "logged() { printf '%s|' \"$@\"; echo; }\n")  # fmt: skip
    out = subprocess.run(["bash", "-c", head + part], capture_output=True, text=True, check=True)
    lines = [x.split("|")[:-1] for x in out.stdout.splitlines()]
    base = [["build-base", "./scripts/target_base.sh", f"{tmp_path}/repo", ".swarm/Containerfile",
             "agent:dev", "t-base:dev"]]  # fmt: skip
    assert lines == base * own + [[
        "build-target", "docker", "build", "-f", "deploy/Containerfile.target", "-t", "t:dev",
        "--build-arg", "AGENT_IMAGE=a b", f"{tmp_path}/context", "--secret", "x"]]  # fmt: skip


def test_the_image_with_tools_has_all_that_was_built_for_it():
    text = read("deploy/Containerfile.target")
    stages = {x.split("\n")[0]: x for x in re.split(r"(?m)^FROM ", text)[1:]}
    body = stages["${AGENT_IMAGE} AS with-tools"]
    assert re.findall(r"^COPY --from=(\S+) (\S+) (\S+)$", body, re.M) == [
        ("tools", "/opt/swarm-tools/", "/opt/swarm-tools/"),
        ("node-tools", "/opt/swarm-tools/", "/opt/swarm-tools/"),
        ("tool-deps", "/out/", "/opt/swarm-deps/")]  # fmt: skip
    assert "ENV PATH=/opt/swarm-tools/bin:$PATH\nUSER swarm\n" in body
    # what Debian's own scripts run as root is Debian's, whatever tools the profile names
    apt = stages["${TARGET_BASE}"].split("APT_PACKAGES=\n")[1].split("fi\n")[0]
    assert apt.index("export PATH=/usr/local/sbin:") < apt.index("apt-get update")


# --- the gate's side --------------------------------------------------------------------


@pytest.fixture
def image(tmp_path, monkeypatch):
    """SWARM_DEPS_ROOT of an image with caches of the new kinds."""
    root = tmp_path / "deps"
    root.mkdir()
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(root))

    def cache(text, *folders):
        for folder in folders:
            (root / key(text) / folder).mkdir(parents=True)
        return root / key(text)

    (root / "kinds").write_text("bun deno poetry\n")
    return root, cache


async def at(repo):
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True)
    return done.stdout.strip()


ENV = {"PATH": os.environ["PATH"], "HOME": "/tmp"}
FILES = {"w/bun.lock": "{ }", "w/package.json": "{}", "deno.lock": "{  }", "deno.jsonc": "{}",
         "poetry.lock": "# p", "pyproject.toml": "[tool.poetry]\nname='x'\n"}  # fmt: skip


async def test_each_cache_is_put_in_its_place(image, tmp_path):
    root, cache = image
    (tmp_path / "r").mkdir()
    repo = checkout(tmp_path / "r", FILES)
    bun, deno = cache("{ }", "node_modules"), cache("{  }", "deno")
    poetry = cache("# p", "venv/bin")
    env = await sandbox.prepare_dependencies(repo, ENV, await at(repo), str(root))
    assert os.readlink(os.path.join(repo, "w/node_modules")) == str(bun / "node_modules")
    assert env["DENO_DIR"] == str(deno / "deno") and env["DENO_NO_UPDATE_CHECK"] == "1"
    assert env["PATH"].startswith(str(poetry / "venv/bin") + ":")
    assert env["VIRTUAL_ENV"] == str(poetry / "venv")
    status = subprocess.run(["git", "status", "--short"], cwd=repo, capture_output=True, text=True)
    assert status.stdout == ""
    shutil.rmtree(deno)
    with pytest.raises(sandbox.DependencyError, match="deno.lock"):
        await sandbox.prepare_dependencies(repo, ENV, await at(repo), str(root))


async def test_a_member_of_a_deno_workspace_follows_its_lockfile(image, tmp_path):
    (tmp_path / "r").mkdir()
    repo = checkout(tmp_path / "r", {"deno.lock": "{}", "deno.jsonc": '{"workspace": ["./m"], }',
                                     "m/deno.json": "{}", "x/deno.json": "{}"})  # fmt: skip
    base = await at(repo)
    (tmp_path / "r/m/deno.json").write_text('{"imports": {"x": "jsr:@x/x"}}')
    assert await sandbox.dependency_changes(repo, ENV, base) == ["m/deno.json"]
    (tmp_path / "r/deno.jsonc").write_text("{}")
    assert "m/deno.json" not in await sandbox.dependency_changes(repo, ENV, base)


async def test_deno_beside_a_package_json_has_its_node_modules(image, tmp_path):
    root, cache = image
    (tmp_path / "r").mkdir()
    repo = checkout(tmp_path / "r", {"deno.lock": "{}", "deno.json": "{}", "package.json": "{}"})
    there = cache("{}", "deno", "node_modules")
    env = await sandbox.prepare_dependencies(repo, ENV, await at(repo), str(root))
    assert os.readlink(os.path.join(repo, "node_modules")) == str(there / "node_modules")
    assert env["DENO_DIR"] == str(there / "deno") and "VIRTUAL_ENV" not in env


async def test_an_image_without_the_kinds_does_what_it_did(image, tmp_path):
    root, _ = image
    (root / "kinds").unlink()
    (tmp_path / "r").mkdir()
    repo = checkout(tmp_path / "r", FILES)
    base = await at(repo)
    assert await sandbox.lockfiles_at(repo, ENV, base) == []
    assert await sandbox.prepare_dependencies(repo, ENV, base, str(root)) == ENV
    for name in ("poetry.lock", "deno.jsonc", "w/bun.lock"):
        (tmp_path / "r" / name).write_text('{"imports": {"a": "b"}}')
    assert await sandbox.dependency_changes(repo, ENV, base) == []


@pytest.mark.parametrize(
    "path, text, changed",
    [
        ("w/bun.lock", "{}", True),
        ("w/package.json", '{"dependencies": {"x": "1"}}', True),
        ("w/package.json", '{"scripts": {"x": "1"}}', False),
        ("w/package.json", '{"catalog": {"x": "1"}}', True),
        ("w/package.json", '{"patchedDependencies": {"x": "y"}}', True),
        ("deno.jsonc", '{"imports": {"x": "jsr:@x/x"}} // more', True),
        ("deno.jsonc", '{"tasks": {"x": "1"}, /* , */ }', False),
        ("pyproject.toml", "[tool.poetry]\nname='y'\n", False),
        ("pyproject.toml", "[tool.poetry]\nname='x'\n[tool.poetry.dependencies]\na='1'\n", True),
        ("pyproject.toml", "[tool.poetry.group.dev.dependencies]\na='1'\n", True),
        ("poetry.lock", "# other", True),
    ],
)
async def test_a_change_of_dependencies_is_seen(image, tmp_path, path, text, changed):
    (tmp_path / "r").mkdir()
    repo = checkout(tmp_path / "r", FILES)
    (tmp_path / "r" / path).write_text(text)
    assert await sandbox.dependency_changes(repo, ENV, await at(repo)) == (
        [path] if changed else []
    )


# --- what `make profile-init` proposes --------------------------------------------------


def proposed(tmp_path, files):
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(textwrap.dedent(text))
    text = profile_init.render(profile_init.propose(str(tmp_path)))
    checks_profile.parse(text)  # what is proposed is a profile
    toolchain.resolve(tomllib.loads(text).get("toolchain", {}))
    return tomllib.loads(text), text


def runs(profile, stage="full"):
    return [" ".join(c["run"]) for c in profile.get(stage, [])]


def test_bun_and_vite(tmp_path):
    got, _ = proposed(tmp_path, {
        "bun.lock": "{}", "index.html": "",
        "package.json": '{"scripts": {"test": "bun test"}, '
                        '"devDependencies": {"vite": "7"}}'})  # fmt: skip
    assert got["toolchain"]["bun"] == "1" and got["tests"]["run"] == ["bun", "test"]
    assert runs(got)[-1] == ("node node_modules/vite/bin/vite.js build --outDir /tmp/vite-build "
                             "--emptyOutDir")  # fmt: skip
    assert "bun test" in runs(got) and "node --test" not in runs(got)


REFERS = '{"files": [], "references": [{"path": "./tsconfig.app.json"}, {"path": "./e2e"}]}'


@pytest.mark.parametrize(
    "files, checks",
    [
        ({"tsconfig.json": REFERS, "tsconfig.app.json": '{/* x */ "include": ["src"],}',
          "e2e/tsconfig.json": "{}"}, ["--noEmit -p tsconfig.app.json", "--noEmit -p e2e"]),
        ({"tsconfig.json": REFERS, "tsconfig.app.json": "{}",
          "e2e/tsconfig.json": '{"references": [{"path": "../tsconfig.app.json"}]}'}, ["-b"]),
        # this one checks files of its own
        ({"tsconfig.json": REFERS.replace('"files": []', '"include": ["src"]')}, ["--noEmit"]),
        ({"tsconfig.json": '{"files": []}'}, ["--noEmit"]),
        ({}, ["--noEmit"]),
    ],
)  # fmt: skip
def test_the_projects_a_tsconfig_refers_to_are_checked(tmp_path, files, checks):
    got, _ = proposed(tmp_path, {"package.json": '{"devDependencies": {"typescript": "6"}}',
                                 **files})  # fmt: skip
    assert runs(got, "types") == [f"node node_modules/typescript/bin/tsc {c}" for c in checks]


def test_deno(tmp_path):
    got, _ = proposed(tmp_path, {
        "deno.jsonc": '{"tasks": {"test": "deno test --allow-read tests/"}, }',
        "deno.lock": "{}"})  # fmt: skip
    assert got["toolchain"] == {"deno": "2"}
    assert runs(got) == ["deno test --cached-only --allow-read tests/"]
    assert got["fast"][0]["run"] == ["deno", "lint", "--permit-no-files"]
    got, _ = proposed(tmp_path, {"deno.jsonc": '{"tasks": {"test": "deno test && rm -rf x"}}'})
    assert runs(got) == ["deno test --cached-only"]  # no shell here: only what it can run
    got, _ = proposed(tmp_path, {"deno.jsonc": '{"tasks": {"test": "deno test --watch -A"}}'})
    assert runs(got) == ["deno test --cached-only -A"]  # it would never end


def test_poetry_and_requirements(tmp_path):
    got, _ = proposed(tmp_path / "a", {"poetry.lock": "", "pyproject.toml": """
        [tool.poetry.group.dev.dependencies]
        pytest = "^8"
        ruff = "*"
    """})  # fmt: skip
    assert got["toolchain"] == {"python": "3.12", "poetry": "2"}
    assert runs(got) == ["ruff check .", "pytest -q"]
    got, _ = proposed(tmp_path / "b", {"requirements.txt": "pytest==8\nmypy\n"})
    assert runs(got) == ["pytest -q"] and runs(got, "types") == ["mypy ."]


def test_groups_and_extras_that_hold_the_checks(tmp_path):
    got, _ = proposed(tmp_path, {"uv.lock": "", "pyproject.toml": """
        [project]
        name = "x"
        [project.optional-dependencies]
        test = ["pytest>=8"]
        docs = ["sphinx"]
        [dependency-groups]
        dev = ["ruff"]
        lint = ["mypy"]
        [tool.pytest.ini_options]
        [tool.ruff]
        [tool.mypy]
    """})  # fmt: skip
    assert got["toolchain"]["uv_groups"] == ["lint"] and got["toolchain"]["uv_extras"] == ["test"]


GUARDED = """
    import pytest
    cupy = pytest.importorskip("cupy")
"""
MARKED = """
    [tool.pytest.ini_options]
    markers = ["gpu: needs a GPU", "slow"]
"""


def locked(wants, project=(), extras=()):
    """A uv.lock: `wants` says what each package brings, `project` what the project asks for."""

    def table(name, brings=(), source='{ registry = "https://pypi.org/simple" }', more=()):
        version = "2.9.0+cpu" if name == "torch-cpu" else "1"
        lines = [
            f'[[package]]\nname = "{name.removesuffix("-cpu")}"\nversion = "{version}"',
            f"source = {source}",
            "dependencies = [" + ", ".join(f'{{ name = "{n}" }}' for n in brings) + "]",
        ]
        if more:
            lines.append("[package.optional-dependencies]")
        lines += [f'{x} = [{", ".join(f"{{ name = {chr(34)}{n}{chr(34)} }}" for n in names)}]'
                  for x, names in dict(more).items()]  # fmt: skip
        return "\n".join(lines) + "\n"

    extra = {k: v for k, v in wants.items() if isinstance(v, dict)}
    return table("x", project, '{ virtual = "." }', extras) + "".join(
        table(n, () if n in extra else v, more=extra.get(n, ())) for n, v in wants.items()
    )


def of_lock(tmp_path, files):
    """What is proposed for a project of uv's."""
    return proposed(tmp_path, {"pyproject.toml": '[project]\nname = "x"\n', **files})


CUDA = {"torch": ["nvidia-nccl-cu12", "triton"], "nvidia-nccl-cu12": [], "triton": []}
# as in their real lockfiles: CuPy loads nvidia-* too, and does not say so
CUPY = {"cupy-cuda12x": ["cuda-core", "nvmath-python"], "cuda-core": [], "nvmath-python": []}
JAX = {"jax": {"cuda12": ["jax-cuda12-plugin"]}, "jax-cuda12-plugin": [
    "jax-cuda12-pjrt", "nvidia-cublas-cu12"], "jax-cuda12-pjrt": [],
    "nvidia-cublas-cu12": []}  # fmt: skip
BROUGHT = sorted(set(JAX) - {"jax"})


def test_what_jax_brings_for_a_gpu_is_left_out_and_listed(tmp_path):
    lock = locked({"numpy": [], "pytest": [], **JAX}, ["numpy", "jax", "pytest"])
    got, text = of_lock(tmp_path, {"uv.lock": lock, "x.py": "import jax\n", "pyproject.toml": f"""
        [project]
        name = "x"
        dependencies = ["numpy", "jax[cuda12]", "pytest"]
        {textwrap.dedent(MARKED).strip().replace(chr(10), chr(10) + " " * 8)}
    """})  # fmt: skip
    assert got["toolchain"]["python_skip"] == BROUGHT
    assert (
        f"# Not installed and not tested here, for want of a GPU: {', '.join(BROUGHT)}.\n" in text
    )
    assert runs(got) == ["pytest -q -m not gpu"] and got["tests"]["run"][-1] == "not gpu"
    assert "# Tests marked gpu are not run" in text and "not left out" not in text
    # a second proposal, with the first one's profile there, says the same
    (tmp_path / ".swarm").mkdir()
    (tmp_path / ".swarm" / "checks.toml").write_text(text)
    assert proposed(tmp_path, {})[1] == text


@pytest.mark.parametrize("name", ["xgboost", "tensorflow", "jaxlib"])
def test_the_others_that_compute_without_their_gpu_part(tmp_path, name):
    lock = locked({name: ["nvidia-nccl-cu12"], "nvidia-nccl-cu12": []}, [name])
    got, text = of_lock(tmp_path, {"uv.lock": lock, "x.py": f"import {name}\n"})
    assert got["toolchain"]["python_skip"] == ["nvidia-nccl-cu12"]
    assert "for want of a GPU" in text and "not left out" not in text


ALSO = {  # what else the lockfile has, and what the project asks for
    "CuPy, which loads them and does not say so": (CUPY, ["jax", "cupy-cuda12x"]),
    "torch": (CUDA, ["jax", "torch"]),
    "a package that brings torch": ({**CUDA, "openai-whisper": ["torch"]},
                                    ["jax", "openai-whisper"]),
    "RAPIDS": ({"cudf-cu12": []}, ["jax", "cudf-cu12"]),
    "NVIDIA's own Python": ({"cuda-core": []}, ["jax", "cuda-core"]),
    "onnxruntime": ({"onnxruntime-gpu": []}, ["jax", "onnxruntime-gpu"]),
    "something that wants one of them": ({"signals": ["nvidia-cublas-cu12"]}, ["jax", "signals"]),
    "the project itself": ({}, ["jax", "nvidia-cublas-cu12"]),
}  # fmt: skip


@pytest.mark.parametrize("where", ["dependencies", "Test_All, an extra", "Test_All, a group",
                                   "a group of a root that is no package"])  # fmt: skip
@pytest.mark.parametrize("case", ALSO)
def test_one_reason_to_need_one_of_them_keeps_them_all(tmp_path, case, where):
    """Whether the image installs that extra or group is not asked: 4.4 installed it all."""
    more, asked = ALSO[case]
    if where == "dependencies":
        lock = locked({**JAX, **more}, asked)
    else:  # uv.lock has the name in its own spelling, pyproject.toml in the project's
        lock = locked({**JAX, **more}, ["jax"], {"test-all": asked[1:]})
    if where == "Test_All, a group":
        lock = lock.replace("[package.optional-dependencies]", "[package.dev-dependencies]", 1)
    if where.endswith("no package"):
        names = ", ".join(f'{{ name = "{n}" }}' for n in asked)
        lock = f"[manifest.dependency-groups]\ndev = [{names}]\n" + locked({**JAX, **more})
        lock = re.sub(r'(?s)\[\[package\]\]\nname = "x"\n.*?(?=\[\[package)', "", lock, count=1)
    got, said = of_lock(tmp_path, {"uv.lock": lock, "x.py": GUARDED, "pyproject.toml": MARKED})
    assert "python_skip" not in got.get("toolchain", {})
    assert "# For a GPU, in a lockfile and not left out: " in said


@pytest.mark.parametrize("name", [
    "cupy-cuda13x", "cuda-bindings", "cudf-cu12", "cuml-cu12", "cugraph-cu12", "pylibcudf-cu12",
    "rmm-cu12", "dask-cudf-cu12", "tensorrt-cu12", "flash-attn", "nvmath-python", "triton", "vllm",
    "bitsandbytes", "deepspeed", "onnxruntime-gpu", "faiss-gpu-cu12", "torch", "torchvision",
    "torchaudio"])  # fmt: skip
def test_every_other_library_for_a_gpu_counts(tmp_path, name):
    got, said = of_lock(tmp_path, {"uv.lock": locked({**JAX, name: []}, ["jax", name])})
    assert "python_skip" not in got["toolchain"]
    named = ", ".join(sorted([*BROUGHT, name]))
    if name.startswith("torch"):  # found by its own name, the manifest's names come first
        named = ", ".join([name, *BROUGHT])
    assert f"# For a GPU, in a lockfile and not left out: {named}. Where the checks" in said


def test_a_package_locked_twice_counts_with_both(tmp_path):
    """uv's own way with an extra for the processor and one for CUDA: two versions of one name."""
    twice = locked({"torch": []}, ["torch"])
    for one, two in (("2.7.1+cpu", "2.7.1+cu128"), ("2.7.1+cu128", "2.7.1+cpu")):
        lock = twice.replace('"torch"\nversion = "1"', f'"torch"\nversion = "{one}"')
        lock += f'[[package]]\nname = "torch"\nversion = "{two}"\n'
        _, said = of_lock(tmp_path, {"uv.lock": lock, "x.py": "import torch\n"})
        assert "not left out: torch." in said
    # the first of the two alone wants one of jax's
    lock = locked({**JAX, "signals": ["nvidia-cublas-cu12"]}, ["jax", "signals"])
    lock += '[[package]]\nname = "signals"\nversion = "2"\n'
    assert "python_skip" not in of_lock(tmp_path, {"uv.lock": lock})[0]["toolchain"]


@pytest.mark.parametrize(
    ("path", "text", "alone"),
    [
        ("requirements-dev.txt", "torch==2.9.0\n", True),  # no image installs it
        ("requirements.txt", "jax==1\nsentence-transformers\n", False),
        ("ml/uv.lock", locked(CUDA, ["torch"]), False),
        ("ml/uv.lock", locked({"xgboost": []}, ["xgboost"]), False),
        ("ml/requirements.txt", "torch==2.9.0\n", False),
        # it brings torch, which needs what jax's list would leave out there, and nothing says so
        ("ml/requirements.txt", "sentence-transformers\n", False),
        ("ml/poetry.lock", "", False),
    ],
)
def test_the_list_serves_every_lockfile_so_there_has_to_be_one(tmp_path, path, text, alone):
    got, said = of_lock(tmp_path, {"uv.lock": locked(JAX, ["jax"]), path: text})
    assert ("python_skip" in got["toolchain"]) is alone
    assert ("not left out: " in said) is not alone
    if not alone and path != "ml/poetry.lock":  # which of them is at the root makes no difference
        other = {"uv.lock": "", path: "", "ml/uv.lock": locked(JAX, ["jax"])}
        other[path.removeprefix("ml/")] = text
        got, said = of_lock(tmp_path / "turned", {k: v for k, v in other.items() if v})
        assert "python_skip" not in got.get("toolchain", {}) and "not left out: " in said


def test_the_note_says_only_what_the_owner_can_do(tmp_path):
    """The build refuses python_skip with Poetry, which has no way to leave a package out."""
    pip = {"requirements.txt": "torch==2.9.0\n"}
    _, said = proposed(tmp_path / "pip", pip)
    assert "not left out: torch. Where the checks are green without one, `python_skip`" in said
    got, said = of_lock(tmp_path / "poetry", {"poetry.lock": "", **pip})
    assert "poetry" in got["toolchain"] and "python_skip" not in said
    assert "not left out: torch. What only an extra or a group wants" in said


def test_a_project_without_a_gpu_library_is_not_read_for_one(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(profile_gpu, "named", asked.append)
    of_lock(tmp_path, {"uv.lock": locked({"numpy": []}, ["numpy"])})
    assert not asked


@pytest.mark.parametrize(
    ("path", "text", "names"),
    [
        ("vendor/x.py", "import nvidia.cublas\n", True),
        ("x.py", "from nvidia import cublas\n", True),
        ("x.py", "HAS = version('nvidia-cublas-cu12')\n", True),
        ("x.py", "HAS = version('nvidia_cublas_cu12')\n", True),
        ("tests/test_x.py", "assert find_spec('jax_cuda12_plugin')\n", True),
        ("x.pyi", "import jax_plugins.xla_cuda12\n", True),
        ("x.py", "print 'no Python 3'\nimport jaxlib_cuda12\n", True),
        ("pytest.ini", "[pytest]\nfilterwarnings = ignore::nvidia.cublas.Slow\n", True),
        ("setup.cfg", "[tool:pytest]\nfilterwarnings = ignore::nvidia.cublas.Slow\n", True),
        ("deptry.toml", "ignore = ['nvidia-cublas-cu12']\n", True),
        ("run.sh", "python -c 'import nvidia.cublas'\n", True),
        ("x.py", "import jax\n# an NVIDIA card: https://developer.nvidia.com\n", False),
        ("x.py", "import pynvml  # nvidia-ml-py\nrun(['nvidia-smi', '-L'])\n", False),
        (".venv/x.py", "import nvidia.cublas\n", False),
    ],
)
def test_what_a_file_of_the_project_names_is_installed_as_before(tmp_path, path, text, names):
    (tmp_path / "gone.py").symlink_to("nowhere")
    got, said = of_lock(tmp_path, {"uv.lock": locked(JAX, ["jax"]), path: text})
    assert ("python_skip" not in got["toolchain"]) is names
    assert ("not left out: " in said) is names


def test_what_asks_the_driver_is_no_gpu_library(tmp_path):
    lock = locked({**JAX, "nvidia-ml-py": []}, ["nvidia-ml-py", "jax"])
    got, text = of_lock(tmp_path, {"uv.lock": lock, "x.py": "import pynvml\n"})
    assert got["toolchain"]["python_skip"] == BROUGHT
    assert "nvidia-ml-py" not in text


def test_a_requirements_file_is_installed_whole(tmp_path):
    """It does not say who wants what."""
    text = "torch==2.9.0\nsentence-transformers\ncupy-cuda12x\n"
    got, said = proposed(tmp_path, {"requirements.txt": text, "x.py": GUARDED})
    assert "python_skip" not in got.get("toolchain", {})
    assert "not left out: cupy-cuda12x, torch." in said  # PyPI's torch is a CUDA one
    index = "--index-url https://download.pytorch.org/whl/cpu\n"
    _, said = proposed(tmp_path, {"requirements.txt": index + "torch==2.9.0\n"})
    assert "GPU" not in said


@pytest.mark.parametrize(
    ("code", "more", "run"),
    [  # the image holds a project's packages, and not the project
        ("src/x/__init__.py", {}, "pytest -q -o pythonpath=src"),
        ("src/x.py", {}, "pytest -q -o pythonpath=src"),
        ("x/__init__.py", {}, "pytest -q -o pythonpath=."),
        ("tests/__init__.py", {}, "pytest -q"),  # there is no package
        ("src/x/__init__.py", {"pytest.ini": "[pytest]\npythonpath = src\n"}, "pytest -q"),
        ("src/x/__init__.py", {"pyproject.toml": "[tool.pytest.ini_options]\n"}, "pytest -q"),
        ("src/x/__init__.py", {"pyproject.toml": """
            [build-system]
            [tool.uv]
            package = false
            [tool.pytest.ini_options]
        """}, "pytest -q"),
    ],
)  # fmt: skip
def test_the_project_itself_is_found_without_being_installed(tmp_path, code, more, run):
    built = "[build-system]\n[tool.pytest.ini_options]\n"
    got, _ = proposed(tmp_path, {code: "", "pyproject.toml": built, **more})
    assert runs(got) == [run] and " ".join(got["tests"]["run"]) == run


def test_a_torch_that_brings_its_own_cuda_and_what_goes_with_it(tmp_path):
    torch = 'name = "torch"\nversion = "'
    lock = locked({"torch": []}, ["torch"])
    for build, large in (("+cu118", True), ("+rocm6.3", True), ("+cpu", False), ("", False)):
        own = lock.replace(f"{torch}1", f"{torch}2.7.1{build}")
        got, text = proposed(tmp_path, {"x.py": GUARDED, "uv.lock": own,
                                        "pyproject.toml": """
            [tool.mypy]
            [tool.pytest]
            markers = ["gpu: needs one"]
        """})  # fmt: skip
        assert ("not left out: torch." in text) is large
        assert runs(got)[-1].endswith("-m not gpu")
    for name, section in (("pytest.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        got, _ = proposed(tmp_path / section[:4], {name: f"[{section}]\nmarkers =\n    gpu: x\n",
                                                   "requirements.txt": "pytest\n"})  # fmt: skip
        assert runs(got)[-1] == "pytest -q -m not gpu", name


def test_a_choice_of_tests_the_repository_made_stays(tmp_path):
    got, _ = proposed(tmp_path, {"pyproject.toml": """
        [tool.pytest.ini_options]
        addopts = "-q -m 'not slow'"
        markers = ["gpu: needs one", "slow"]
    """})  # fmt: skip
    assert runs(got) == ["pytest -q -m (not slow) and not gpu"]


def test_poetry_leaves_nothing_out_and_is_not_asked_to(tmp_path):
    got, _ = proposed(tmp_path, {"poetry.lock": "", "requirements.txt": "torch==2.9.0\n",
                                 "pyproject.toml": "[tool.poetry]\n"})  # fmt: skip
    assert "python_skip" not in got["toolchain"]


def test_what_cannot_be_checked_here_is_said(tmp_path):
    _, text = proposed(tmp_path, {
        "package.json": '{"dependencies": {"expo": "54"}}', "buf.yaml": "version: v2\n",
        "buf.lock": "version: v2\ndeps:\n  - name: buf.build/x/y\n"})  # fmt: skip
    assert "# Only the JavaScript tests run here. Native iOS and Android builds" in text
    assert "# buf.lock names modules of a registry" in text


def test_policies_rules_and_protobuf(tmp_path):
    got, _ = proposed(tmp_path, {
        "policy/a.rego": "", "policy/a_test.rego": "", "rules/x.py": "",
        "rules/x.yaml": "rules:\n  - id: x\n    languages: [python]\n",
        "k/kyverno-test.yaml": "", "k/p.yaml": "apiVersion: kyverno.io/v1\nkind: ClusterPolicy\n",
        "proto/a.proto": "", "supabase/config.toml": "",
        "supabase/migrations/1.sql": ""})  # fmt: skip
    assert got["toolchain"] == {"opa": "1", "semgrep": "1", "kyverno": "1.19", "protoc": "37",
                                "supabase": "3", "squawk": "2"}  # fmt: skip
    assert set(runs(got)) == {
        "opa check --strict policy", "opa test policy",
        "semgrep scan --metrics=off --config rules /media",  # --test is green over a broken rule
        "semgrep scan --test rules", "kyverno test k",
        "protoc --proto_path=proto --descriptor_set_out=/dev/null proto/a.proto"}  # fmt: skip
    # the change's own migrations: the older ones have run and stay as they are
    assert got["fast"] == [{"run": ["squawk", "--exclude=prefer-robust-stmts"],
                            "files": ["supabase/migrations/*.sql"]}]  # fmt: skip
    # the tests its runner does not know are kept as they are too
    assert got["tests"]["also"] == ["**/kyverno-test.yaml", "rules/**/*.py"]
    # a new test file is appended to it, and is nothing without the policies
    assert got["tests"]["run"] == ["opa", "test", "policy"]


def test_rules_between_other_yaml_are_named_one_by_one(tmp_path):
    rule = "rules:\n  - id: x\n    languages: [yaml]\n"
    got, _ = proposed(tmp_path, {
        "rules/a.yaml": rule, "rules/a.test.yaml": "a: 1\n",  # a rule and its example
        "ops/b.yml": rule, "ops/values.yaml": "a: 1\n"})  # fmt: skip
    assert "semgrep scan --metrics=off --config ops/b.yml --config rules /media" in runs(got)
    assert got["tests"]["also"] == ["rules/**/*.test.yaml"]


@pytest.mark.parametrize(
    "text",
    ['node_writes = ".vite"', 'node_writes = ["vite"]', 'node_writes = [".bin"]',
     'node_writes = [".pnpm"]', 'node_writes = [".a/../b"]', 'node_writes = [".."]',
     'node_writes = [3]', 'ignore = "a"', 'ignore = [""]', 'ignore = [1]'],
)  # fmt: skip
def test_what_node_writes_and_ignore_may_say(text):
    with pytest.raises(checks_profile.ProfileError, match=text.split()[0]):
        checks_profile.parse(f"[toolchain]\n{text}\n")


def test_node_writes_leads_out_of_the_image_and_is_there_for_the_gate(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    lock = '{"lockfileVersion": 3}\n'
    for name, text in {"package.json": "{}", "package-lock.json": lock, "bun.lock": "{}\n",
                       ".swarm/checks.toml": '[toolchain]\nnode = "22"\nbun = "1"\n'
                       'node_writes = [".vite-temp", ".tmp"]\n'}.items():  # fmt: skip
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text)
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    target_image.write_context(str(repo), str(tmp_path / "out"))
    deps = tmp_path / "out/deploy/target/deps"
    for text in (lock, "{}\n"):
        assert (deps / key(text) / "writes").read_text() == ".vite-temp\n.tmp\n"
    # the build turns each into a link, and the gate makes what it leads to
    assert read("deploy/Containerfile.target").count('ln -s "/tmp/swarm-deps/$key/$name"') == 2
    monkeypatch.setattr(toolchain, "SCRATCH", str(tmp_path / "scratch"))
    modules = tmp_path / "deps/k/node_modules"
    (modules / "vite").mkdir(parents=True)
    (modules / ".vite-temp").symlink_to(tmp_path / "scratch/k/.vite-temp")
    (modules / ".other").symlink_to(tmp_path / "elsewhere")
    toolchain.fresh(str(tmp_path / "deps"))
    (modules / ".vite-temp/x").write_text("x")
    assert not (tmp_path / "elsewhere").exists()


@pytest.mark.parametrize("left", ["file", "closed", "closed all", "link", "links", "a file for it"])
async def test_no_gate_reads_what_the_one_before_left(left, tmp_path, monkeypatch):
    """Vitest keeps translated modules, and its key does not know tsconfig.json: with that
    changed, the second gate of a task was green and one of its own red. The code under test
    may also put there what it likes, and close it."""
    scratch, keep = tmp_path / "scratch", tmp_path / "keep"
    modules = tmp_path / "deps/k/node_modules"
    modules.mkdir(parents=True)
    keep.mkdir()
    (keep / "x").write_text("x")
    (modules / ".vite").symlink_to(scratch / "k/.vite")
    monkeypatch.setattr(toolchain, "SCRATCH", str(scratch))
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(tmp_path / "deps"))
    toolchain.fresh(str(tmp_path / "deps"))
    there = scratch / "k/.vite"
    (there / "sub").mkdir()
    (there / "sub/x").write_text("x")
    if left.startswith("closed"):
        for path in (there / "sub", there, scratch / "k", scratch)[: 4 if "all" in left else 2]:
            path.chmod(0o500)
    elif left == "link":
        shutil.rmtree(there)
        there.symlink_to(keep)
    elif left == "links":
        scratch.rename(tmp_path / "moved")
        scratch.symlink_to(tmp_path / "moved")
    elif left == "a file for it":
        shutil.rmtree(scratch)
        scratch.write_text("x")
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "x"], ["config", "user.email", "x@y.z"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    (repo / ".swarm").mkdir()
    (repo / ".swarm/checks.toml").write_text(
        f'[[full]]\nrun = ["sh", "-c", "test -z \\"$(ls -A {modules}/.vite)\\" && echo x > {modules}/.vite/y"]\n')  # fmt: skip # noqa: E501
    for args in (["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    for _ in range(2):  # and the second one of these does not see the first one's either
        green, said = await sandbox.check_workspace(str(repo), dict(os.environ), base="HEAD")
        assert green, said
    assert (keep / "x").read_text() == "x"
    assert not list(tmp_path.glob("swarm-deps-*"))


def test_lockfiles_that_are_not_the_projects_are_ignored(tmp_path, monkeypatch):
    """`ignore`: neither the image nor the gate asks for what a fixture's lockfile names."""
    repo = tmp_path / "repo"
    files = {
        "package.json": "{}",
        "package-lock.json": "{}\n",
        "fix/a/package.json": "{}",
        "fix/a/package-lock.json": '{"a": 1}\n',
        "fix/a/bun.lock": "{}",
        ".swarm/checks.toml": '[toolchain]\nnode = "22"\nbun = "1"\nignore = ["fix/**"]\n',
    }
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *args], cwd=repo, check=True)
    _, caches = target_image.write_context(str(repo), str(tmp_path / "out"))
    assert [path for path, *_ in caches] == ["package-lock.json"]
    env = dict(os.environ)
    assert asyncio.run(sandbox.lockfiles_at(str(repo), env, "HEAD")) == ["package-lock.json"]
    for name in ("package-lock.json", "fix/a/package-lock.json", "fix/a/package.json"):
        (repo / name).write_text('{"dependencies": {"x": "1"}}\n')
    changed = asyncio.run(sandbox.dependency_changes(str(repo), env, "HEAD"))
    assert changed == ["package-lock.json"]


def test_tests_another_check_runs_are_protected_too(tmp_path):
    repo = tmp_path / "repo"
    files = {
        "a_test.rego": "",
        "rules/x.py": "",
        "src/x.py": "",
        ".swarm/checks.toml": '[tests]\npaths = ["*_test.rego"]\nrun = ["opa", "test"]\n'
        'also = ["rules/*.py"]\n',
    }
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *args], cwd=repo, check=True)
    tests, _ = asyncio.run(sandbox.protection(str(repo), dict(os.environ), "HEAD", False))
    assert tests == {"a_test.rego", "rules/x.py"}
    # and none of them is given to the runner, whose exit code would say nothing about it
    (repo / "rules/y.py").write_text("")
    (repo / "rules/y_test.rego").write_text("")
    (repo / ".swarm/checks.toml").write_text(
        '[tests]\npaths = ["**/*_test.rego"]\nrun = ["opa", "test"]\nalso = ["rules/**"]\n'
    )
    subprocess.run([*git, "commit", "-qm", "y", ".swarm"], cwd=repo, check=True)
    env = dict(os.environ)
    files = asyncio.run(sandbox.changed_test_files(str(repo), env, "HEAD"))
    also = asyncio.run(stack_gate.tests_also(sandbox._run, str(repo), env, "HEAD"))
    said = asyncio.run(
        stack_gate.tests_collected(sandbox.tests_collected, files, ["pytest"], str(repo), env, also)
    )
    assert said == (
        None,
        ["rules/y.py", "rules/y_test.rego"],
    )  # a person is told that nobody counted them
    assert asyncio.run(sandbox.new_test_files(str(repo), dict(os.environ), "HEAD")) == []


def test_an_example_between_other_code_is_named_by_itself(tmp_path):
    rule = "rules:\n  - id: x\n    languages: [python]\n"
    got, _ = proposed(tmp_path, {"r/x.yaml": rule, "r/x.py": "", "r/tool.py": "", "y.yaml": rule,
                                 "y.py": "", "p/.kyverno-test/kyverno-test.yaml": "",
                                 "p/.kyverno-test/pods.yaml": ""})  # fmt: skip
    assert got["tests"]["also"] == ["**/.kyverno-test/**", "r/x.py", "y.py"]


def test_the_repositorys_own_settings_of_squawk_have_the_say(tmp_path):
    got, _ = proposed(tmp_path, {"supabase/migrations/1.sql": "", ".squawk.toml": ""})
    assert runs(got, "fast") == ["squawk"]


@pytest.mark.parametrize(
    ("package", "full", "fast"),
    [
        ({"mocha": "11"}, "node_modules/mocha/bin/mocha.js", ""),
        ({"jest-expo": "58"}, "node_modules/jest/bin/jest.js", ""),
        ({"jest": "30", "mocha": "11"}, "node_modules/jest/bin/jest.js", ""),
        (
            {"oxlint": "1"},
            "--test",
            "node_modules/oxlint/bin/oxlint --no-error-on-unmatched-pattern",
        ),
    ],
)
def test_the_runners_and_linters_of_node(tmp_path, package, full, fast):
    text = json.dumps({"scripts": {"test": "x"}, "devDependencies": package})
    got, _ = proposed(tmp_path, {"package.json": text})
    assert runs(got) == [f"node {full}"] == [" ".join(got["tests"]["run"])]
    assert runs(got, "fast") == ([f"node {fast}"] if fast else [])


def test_a_script_of_nodes_own_tests_keeps_its_runner(tmp_path):
    """Another runner beside it is another suite's, and that one is named."""
    text = json.dumps({"scripts": {"test": "node --test", "test:old": "mocha"},
                       "devDependencies": {"mocha": "11"}})  # fmt: skip
    got, said = proposed(tmp_path, {"package.json": text})
    assert runs(got)[0] == "node --test" and got["tests"]["run"] == ["node", "--test"]
    assert "node node_modules/mocha/bin/mocha.js" in runs(got) or "`test:old`" in said


def test_the_proposal_of_before_can_be_had(tmp_path, monkeypatch):
    files = {"package.json": json.dumps({
        "scripts": {"test": "mocha"}, "dependencies": {"express": "5", "pg": "8"},
        "devDependencies": {"mocha": "11"}}), "package-lock.json": "{}"}  # fmt: skip
    got, _ = proposed(tmp_path, files)
    assert {"services", "canon"} <= set(got)
    monkeypatch.setenv("PROFILE_STACK", "0")
    got, text = proposed(tmp_path, files)
    assert got == {
        "full": [{"run": ["node", "--test"]}],
        "tests": {"paths": profile_init.JS_TESTS, "run": ["node", "--test"]},
        "protected": {"paths": [".forgejo/**", ".github/**"]},
        "toolchain": {"node": "22"},
    }
    assert text.count("#") == 2  # and no word more at its head
    assert "PROFILE_STACK=$(chosen PROFILE_STACK)" in read("scripts/add_repo.sh")
    assert re.search(
        r"(?m)^PROFILE_STACK \?= .*dotenv_value.sh PROFILE_STACK", read("mk/lane-d.mk")
    )


@pytest.mark.parametrize("told", [None, "0"])
def test_the_switch_reaches_the_proposal_and_no_other_target(tmp_path, told):
    """With it in deploy/.env, `make test` would test another program."""
    for name in ("mk", "scripts", "deploy"):
        (tmp_path / name).mkdir()
    shutil.copy(os.path.join(ROOT, "mk/lane-d.mk"), tmp_path / "mk")
    shutil.copy(os.path.join(ROOT, "scripts/dotenv_value.sh"), tmp_path / "scripts")
    (tmp_path / "deploy/.env").write_text(f"PROFILE_STACK={told}\n" if told else "")
    say = "\t@echo $@ $${PROFILE_STACK-unset}\n"
    (tmp_path / "Makefile").write_text(f"test:\n{say}profile-init:\n{say}-include mk/*.mk\n")
    env = {k: v for k, v in os.environ.items() if k != "PROFILE_STACK" and "MAKE" not in k}
    done = subprocess.run(["make", "test", "profile-init"], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)  # fmt: skip
    assert done.stdout.splitlines() == ["test unset", f"profile-init {told or 'unset'}"], done


@pytest.mark.parametrize(
    ("files", "named"),
    [
        ({"package.json": {"test": "vitest run", "test:e2e": "playwright test"}}, "`test:e2e`"),
        ({"package.json": {"test": "vitest run", "test:db": "supabase test db"}}, "`test:db`"),
        ({"package.json": {"test": "bun run --filter frontend test"}}, "`test`"),
        ({"package.json": {"test": "npx turbo run test && echo ok"}}, "`test`"),
        ({"package.json": {"test": "vitest run"}, "web/package.json": {"test": "jest"},
          "api/pyproject.toml": '[tool.pytest]\nx = 1\n'}, "api/pyproject.toml, web/package.json"),
        ({"package.json": {"test": "vitest run", "test:e2e": "cd e2e && vitest run"}}, "test:e2e"),
        ({"package.json": {"test": "vitest run", "test:e2e": "vitest --root e2e"}}, "`test:e2e`"),
        ({"package.json": {"test": "vitest run", "e2e": "playwright test"}}, "`e2e`"),
        ({"package.json": {"test": "vitest run", "test_e2e": "cypress run"}}, "`test_e2e`"),
        ({"package.json": {"test": "vitest run", "web-e2e": "cypress run"}}, "`web-e2e`"),
        ({"package.json": {"test": "vitest", "test:docker": "docker compose run app pytest"}},
         "`test:docker`"),
        ({"package.json": {"test": "vitest", "test:e2e:open": "cypress open"}}, "`test:e2e:open`"),
        ({"package.json": {"test": "vitest", "test:e2e":
                           "vitest run --workspace vitest.workspace.e2e.ts"}}, "`test:e2e`"),
        ({"package.json": {}, "my-[app]/requirements.txt": "pytest\n", "my-[app]/test_a.py": ""},
         "my-[app]/requirements.txt"),
        ({"package.json": {}, "api/requirements-dev.txt": "pytest\n", "api/pytest.ini": ""},
         ": api/pytest.ini."),
        ({"package.json": {}, "api/requirements.txt": "pytest==9\n", "api/t/test_a.py": ""},
         ": api/requirements.txt."),
        # one of these, or another way to run one, or nobody's test
        ({"package.json": {"test": "cd . && vitest", "test:ci": "npm test -- --reporter=junit",
                           "contest": "x", "latest": "y"}, "api/requirements.txt": "flask\n"}, ""),
        ({"package.json": {"test": "vitest run --root .", "build:test": "webpack",
                           "start:test": "next start", "docker:test": "docker compose up",
                           "e2e:install": "playwright install", "db:reset:test": "prisma x"},
          "requirements/requirements-dev.txt": "pytest\n", "tests/test_a.py": ""}, ""),
        ({"package.json": {"test": "vitest run --workspace vitest.workspace.ts"}}, ""),
        ({"package.json": {"test": "tsc --noEmit && vitest", "test:watch": "vitest --watch",
                           "test:unit": "npm run test -- src", "test:cov": "c8 vitest run"}}, ""),
        ({"package.json": {"test": "NODE_ENV=test vitest", "pretest": "docker compose up"},
          "web/package.json": {"test": "vitest run"}, "tests/x/package.json": {"test": "jest"},
          "docs/package.json": {"test": 'echo "Error: no test specified" && exit 1'}}, ""),
    ],
)  # fmt: skip
def test_tests_that_nothing_runs_are_named(tmp_path, files, named):
    there = {p: v if isinstance(v, str) else json.dumps({"scripts": v}) for p, v in files.items()}
    root = {"scripts": files["package.json"], "devDependencies": {"vitest": "5", "typescript": "6"}}
    got, text = proposed(tmp_path, {**there, "package.json": json.dumps(root)})
    notes = [x for x in text.splitlines() if "none of these commands" in x or "Not run by" in x]
    assert (named in " ".join(notes)) if named else not notes, notes


@pytest.mark.parametrize(
    ("example", "services", "env"),
    [
        # FastAPI's own template says it like this
        ("POSTGRES_SERVER=localhost\nPOSTGRES_PORT=5432\nPOSTGRES_DB=app\nPOSTGRES_USER=postgres\n"
         "POSTGRES_PASSWORD=changethis\nPOSTGRES_POOL=3\n", {"postgres"},
         {"POSTGRES_SERVER": "{host}", "POSTGRES_PORT": "{port}", "POSTGRES_DB": "{database}",
          "POSTGRES_USER": "{user}", "POSTGRES_PASSWORD": "{password}"}),
        ("DB_HOST=db\nDB_PORT=5432\nDB_NAME=app\nDB_USERNAME=x\nDB_PASS=x\n", {"postgres"},
         {"DB_HOST": "{host}", "DB_PORT": "{port}", "DB_NAME": "{database}",
          "DB_USERNAME": "{user}", "DB_PASS": "{password}"}),
        ("APP_REDIS_HOST=localhost\nAPP_REDIS_PORT=6379\nAPP_REDIS_PASSWORD=\n", {"valkey"},
         {"APP_REDIS_HOST": "{host}", "APP_REDIS_PORT": "{port}"}),
        # another database, the server's own address, and a part without the others
        ("DB_HOST=db\nDB_PORT=3306\nDB_NAME=app\n", set(), {}),
        ("APP_HOST=0.0.0.0\nAPP_PORT=8080\nHOST=x\nPORT=5432\n", set(), {}),
        ("POSTGRES_PASSWORD=x\n", set(), {}),
    ],
)  # fmt: skip
def test_an_address_in_parts_is_an_address(tmp_path, example, services, env):
    got, text = proposed(tmp_path, {"pyproject.toml": "", "a.py": "", ".env.example": example})
    assert set(got.get("services", {})) == services
    for name in services:
        assert env.items() <= got["services"][name]["env"].items()
        assert not {"POSTGRES_POOL", "APP_REDIS_PASSWORD"} & set(got["services"][name]["env"])
    checks_profile.parse(text)


@pytest.mark.parametrize(
    ("scripts", "files", "more", "note"),
    [
        # a new Nest project, of version 12 and of 11
        ({"test:e2e": "vitest run --config ./vitest.config.e2e.ts"}, ["vitest.config.e2e.ts"],
         ["vitest.mjs run --config ./vitest.config.e2e.ts"], ""),
        ({"test:e2e": "jest --config ./test/jest-e2e.json"}, ["test/jest-e2e.json"],
         ["jest.js --config ./test/jest-e2e.json"], ""),
        ({"test:db:watch": "jest --watch -c db.js", "test:db": "jest --runInBand -c db.js",
          "test:db:slow": "jest -c db.js"}, ["db.js"], ["jest.js --runInBand -c db.js"], ""),
        # the runner's usual settings, another form of the first suite, and no file at all
        ({"test:unit": "vitest run --config vitest.config.ts", "test:cov": "vitest --coverage",
          "test:x": "jest --config x.json"}, ["vitest.config.ts"], [], ""),
        ({"lint:e2e": "jest --config x.json"}, ["x.json"], [], ""),
        # the one that writes the snapshots anew is green whatever the code does
        ({"test:visual:update": "vitest run --config v.ts -u", "test:visual": "vitest run -c v.ts"},
         ["v.ts"], ["vitest.mjs run -c v.ts"], ""),
        ({"test:v": "vitest run --config v.ts --update"}, ["v.ts"], [], "`test:v`"),
        # by any name of a test, and with any word that leaves nothing out
        ({"e2e": "vitest --run --config v.ts --bail=1 --retry=2 --mode test"}, ["v.ts"],
         ["vitest.mjs run --config v.ts --bail=1 --retry=2 --mode test"], ""),
        ({"test:docker": "jest -c x.json"}, ["x.json"], ["jest.js -c x.json"], ""),
        ({"test_e2e": "jest --config x.json --watchAll=false --rootDir ."}, ["x.json"],
         ["jest.js --config x.json --watchAll=false --rootDir ."], ""),
        # nor does the one that takes some of them
        ({"test:e:smoke": "vitest run --config v.ts -t smoke", "test:e:1": "vitest -c v.ts a.ts",
          "test:e": "vitest run --config=v.ts --reporter dot"}, ["v.ts"],
         ["vitest.mjs run --config=v.ts --reporter dot"], ""),
        ({"test:e:1": "vitest run --config v.ts --shard=1/2",
          "test:e:2": "vitest run --config v.ts --shard=2/2"}, ["v.ts"], [], "`test:e:1`"),
        # what it cannot take over it names
        ({"test:e2e": "NODE_ENV=test jest --config x.json"}, ["x.json"], [], "`test:e2e`"),
        ({"test:e2e": "jest --config x.json && rm -r y"}, ["x.json"], [], "`test:e2e`"),
    ],
)  # fmt: skip
def test_a_suite_with_settings_of_its_own_is_run_too(tmp_path, scripts, files, more, note):
    runner = "vitest" if "vitest" in str(scripts) else "jest"
    package = {"scripts": {"test": runner, **scripts}, "devDependencies": {runner: "1"}}
    there = {"package.json": json.dumps(package), **dict.fromkeys(files, "")}
    got, text = proposed(tmp_path, there)
    first, *further = runs(got)
    home = first[: first.rindex("/") + 1]
    assert [r.removeprefix(home) for r in further] == more
    assert "--config" not in got["tests"]["run"]
    assert note in text and ("none of these commands" in text) == bool(note)


@pytest.mark.parametrize(
    ("usual", "suite", "also"),
    [
        ({"vitest.config.ts": "include: ['src/**/*.spec.ts']"},
         "test: { include: ['test/**/*.e2e-spec.{ts,js}'] }", ["test/**/*.e2e-spec.ts"]),
        ({"vitest.config.ts": ""}, "{ \"testRegex\": \".e2e-spec.ts$\" }", ["**/*.e2e-spec.ts"]),
        # the usual command runs them too, or nobody can tell: they stay its own
        ({"vitest.config.ts": "include: ['**/*.ts']"}, "include: ['test/**/*.e2e-spec.ts']", None),
        ({"vitest.config.ts": ""}, "include: ['src/**/*.spec.ts']", None),
        ({"vitest.config.ts": ""}, "include: [folder + '/x', `${y}/*.ts`]", None),
        ({"vitest.config.ts": ""}, "include: ['none/**/*.ts']", None),
        # what is measured or bundled is no test
        ({"vitest.config.ts": "coverage: { include: ['src/**/*.ts'], x: {} }"},
         "include: ['src/**/*.spec.ts']", None),
        ({"vitest.config.ts": ""}, "coverage: {include: ['test/**/*.e2e-spec.ts'], thresholds: "
         "{ lines: 80, 'src/**.ts': { statements: 95 } } }", None),
        ({"vitest.config.ts": ""}, "coverage: { // was {\n x: '}', /* { */ include: "
         "['test/**/*.e2e-spec.ts'] }", None),
        ({"vitest.config.ts": ""}, "deps: { x: '{' }, include: ['test/**/*.e2e-spec.ts']",
         ["test/**/*.e2e-spec.ts"]),
        ({"vitest.config.ts": ""}, "optimizeDeps: {include: ['test/**/*.e2e-spec.ts']}", None),
    ],
)  # fmt: skip
def test_the_files_of_such_a_suite_are_not_the_usual_commands(tmp_path, usual, suite, also):
    """A new one, handed to a runner that does not find it, "failed" on the base: exit 1."""
    package = {"scripts": {"test": "vitest", "test:e2e": "vitest run --config e2e.ts"},
               "devDependencies": {"vitest": "5"}}  # fmt: skip
    got, _ = proposed(tmp_path, {"package.json": json.dumps(package), **usual, "e2e.ts": suite,
                                 "src/a.spec.ts": "", "test/b.e2e-spec.ts": ""})  # fmt: skip
    assert got["tests"].get("also") == also


def test_what_vite_writes_into_node_modules_leads_out_of_the_image(tmp_path):
    for name in ("vite", "vitest"):
        got, _ = proposed(tmp_path, {"package.json": json.dumps({"devDependencies": {name: "8"}})})
        assert got["toolchain"]["node_writes"] == [".tmp", ".vite", ".vite-temp"]
    got, _ = proposed(tmp_path, {"package.json": '{"devDependencies": {"jest": "8"}}'})
    assert "node_writes" not in got["toolchain"]


@pytest.mark.parametrize("name", ["config.toml", "config.jsonc", "config.json"])
def test_a_supabase_project(tmp_path, name):
    got, _ = proposed(tmp_path, {f"supabase/{name}": ""})
    assert got["toolchain"] == {"supabase": "3"} and "fast" not in got


def test_the_first_test_of_a_react_native_app_may_take_its_time(tmp_path):
    jest = "node node_modules/jest/bin/jest.js"
    app = {"dependencies": {"react-native": "1"}, "devDependencies": {"jest": "30"}}
    got, _ = proposed(tmp_path, {"package.json": json.dumps(app)})
    assert runs(got) == [f"{jest} --testTimeout=30000"]
    assert " ".join(got["tests"]["run"]) == f"{jest} --testTimeout=30000"
    got, _ = proposed(tmp_path, {"jest.config.js": "module.exports = { testTimeout: 60000 };\n"})
    assert runs(got) == [jest]  # its own; a flag would take the place of it
    (tmp_path / "jest.config.js").unlink()
    got, _ = proposed(tmp_path, {"package.json": '{"devDependencies": {"jest": "30"}}'})
    assert runs(got) == [jest]


def test_at_the_root_the_other_yaml_and_json_is_no_policy_and_no_rule(tmp_path):
    rule = "rules:\n  - id: x\n    languages: [python]\n"
    files = {"a.rego": "", "a_test.rego": "", "semgrep.yml": rule, "compose.yaml": "services: {}",
             "package.json": "{}", "proto/buf.yaml": "version: v2",
             "proto/a.proto": ""}  # fmt: skip
    got, _ = proposed(tmp_path, files)
    ignore = "--ignore *.json --ignore *.yaml --ignore *.yml"
    assert set(runs(got)) == {
        f"opa check --strict {ignore} .", f"opa test {ignore} .",
        "semgrep scan --metrics=off --config semgrep.yml /media",
        "buf lint proto", "buf build proto -o /dev/null"}  # fmt: skip
    got, _ = proposed(tmp_path, {"data.json": "{}"})  # the policies' own data
    assert "opa test ." in runs(got)


def test_a_manifest_nobody_expects_costs_only_its_own_proposal(tmp_path):
    got, text = proposed(tmp_path, {
        "deno.json": '{"tasks": ["x"]}', "a.rego": "", "package.json": '{"scripts": ["x"]}',
        "bun.lock": "{}", "uv.lock": "", "b\U0001f600.proto": "",
        "pyproject.toml": "[tool.pytest]\nini_options = 1\n[tool.poetry.group]\ndev = 'x'\n",
    })  # fmt: skip
    assert "deno test --cached-only" in runs(got) and "opa check" in " ".join(runs(got))
    assert "b\U0001f600.proto" in " ".join(runs(got)) and "Nothing proposed by" in text


def test_a_worker(tmp_path):
    got, _ = proposed(tmp_path, {"wrangler.jsonc": "{}"})
    assert got["toolchain"] == {"node": "22", "wrangler": "4"}
    got, _ = proposed(tmp_path, {"package.json": '{"devDependencies": {"wrangler": "4"}}'})
    assert "wrangler" not in got["toolchain"]  # its own, from the lockfile
    assert "node node_modules/wrangler/bin/wrangler.js deploy --dry-run" in runs(got)[-1]


def test_services_and_their_settings(tmp_path):
    got, _ = proposed(tmp_path, {
        "package.json": '{"dependencies": {"pg": "8", "ioredis": "5"}}',
        ".env.example": "DB_URL=postgres://u:p@localhost:5432/app?sslmode=disable\n# X=nats://x\n"
        "NATS_SERVERS='nats://localhost:4222'\nPORT=3000\n",
        "compose.yaml": "services:\n  s3:\n    image: minio/minio:latest\n"})  # fmt: skip
    services = got["services"]
    assert services["postgres"]["env"]["DB_URL"] == (
        "postgres://{user}:{password}@{host}:{port}/{database}?sslmode=disable")  # fmt: skip
    assert services["nats"]["env"]["NATS_SERVERS"] == "nats://{host}:{port}"
    assert set(services) == {"postgres", "nats", "valkey", "seaweedfs"}


def test_what_the_repository_stands_on_is_allowed(tmp_path):
    got, text = proposed(tmp_path, {"package.json": '{"dependencies": {"express": "5"}}'})
    assert got["canon"] == {"allow": ["Express"]} and "against conventions/canon.toml" in text


def test_a_repository_with_none_of_it_gets_the_proposal_it_got(tmp_path):
    got, text = proposed(tmp_path, {
        "pyproject.toml": "[tool.ruff]\n[tool.pytest.ini_options]\n",
        "node_modules/x/a.rego": "", "tests/fixtures/x/a.rego": ""})  # fmt: skip
    assert set(got) == {"fast", "full", "tests", "protected", "toolchain"}
    assert got["toolchain"] == {"python": "3.12"} and "# " not in text.split("\n\n", 1)[1]


def test_the_tools_of_the_fixture_are_what_the_profile_commands_run():
    profile = checks_profile.parse(read("tests/fixtures/toolchains/tools/.swarm/checks.toml"))
    commands = set()
    for c in (*profile.fast, *profile.full):  # in `sh -ec`: what each of its commands begins with
        inside = c.run[2].split(";") if c.run[:2] == ["sh", "-ec"] else []
        commands |= {c.run[0], *(x.split()[0] for x in inside)}
    assert {t for t in toolchain.recorded()} <= commands


@pytest.mark.parametrize("paths", ["", 'paths = ["checks/**"]\n'])
def test_also_is_of_one_repository_not_of_the_worker(tmp_path, monkeypatch, scripted, paths):  # noqa: F811
    """A task that may change tests names those of `also` in its pull request, and leaves
    the paths every later task of this worker is judged by as they were."""
    checks = f'[[full]]\nrun = ["true"]\n[tests]\n{paths}also = ["policy/**"]\n'
    files = {**BASE_FILES, ".swarm/checks.toml": checks, "policy/x.txt": "1\n"}
    bare = make_remote(tmp_path / "p", files=files)
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    before = list(sandbox.DEFAULT_TEST_PATHS)

    async def spend(tokens):
        pass

    def run(title, wrote):
        scripted.play([{"write": wrote}])
        task = lane_task(title=title)
        budget = types.SimpleNamespace(spend=spend)
        return asyncio.run(sandbox.run_sandboxed_aider(task, "tok", budget=budget))

    result = run("[swarm-tests-change] one", {"policy/x.txt": "2\n"})
    assert result.extra["pr_sections"]["Existing tests changed"] == ["policy/x.txt"]
    assert list(sandbox.DEFAULT_TEST_PATHS) == before
    # a new one that pytest would find no test in is named, not red: another check runs it
    result = run("two", {"policy/test_none.py": "", "a.txt": "a\n"})
    assert result.extra["pr_sections"][sandbox.UNCOUNTED] == ["policy/test_none.py"]


def test_the_lane_leaves_the_tests_of_another_check_uncounted(tmp_path, monkeypatch):
    """The escalation lane's checks after its gate; and with nothing left to collect, no
    services are asked for."""
    files = {".swarm/checks.toml": '[tests]\nrun = ["pytest", "-q"]\nalso = ["policy/**"]\n'}
    bare = make_remote(tmp_path / "p", files=files)
    where = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(bare), str(where)], check=True)
    (where / "policy").mkdir()
    (where / "policy/test_none.py").write_text("")
    work = str(tmp_path / "work")
    os.mkdir(work)

    def beside(env):
        raise AssertionError("services for nothing")

    monkeypatch.setattr(stack_gate.services, "beside", beside)

    async def after():
        plan = await sandbox.prepare_after_gate(
            str(where), dict(os.environ), "HEAD", work, False, "off", collect=True
        )
        return await sandbox.run_after_gate(plan, work), plan.uncounted

    assert asyncio.run(after()) == ((None, None), ["policy/test_none.py"])
