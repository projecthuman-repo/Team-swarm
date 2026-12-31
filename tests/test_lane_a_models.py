# ruff: noqa: E501 - the stand-ins and the headers are read across
"""PHC-fit round, A1: models that fit the computer. The commands against machines that are
made up — cards, a Mac, neither — as tests/test_p1_commands.py makes a runtime up; the
catalogue against the sum its numbers come from."""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tomllib

import pytest

from agent import engines, sandbox
from tests.test_p1_commands import ROOT, Tree

CATALOG = tomllib.load(open(f"{ROOT}/deploy/models.catalog.toml", "rb"))["model"]
BY_NAME = {m["name"]: m for m in CATALOG}
SHIPPED = "maxwell1500/ornith-9b:Q4_K_M"
GiB = 1024


class Machine(Tree):
    """`cards` GiB each, or a Mac; the registry and the model server are stand-ins."""

    def __init__(self, tmp):
        super().__init__(tmp)
        for name in ("models", "models_lib", "model_server", "openbao_access"):
            shutil.copy2(f"{ROOT}/scripts/{name}.sh", self.dir / "scripts")
        for name in ("deploy/models.catalog.toml", "deploy/agent-settings.toml"):
            shutil.copy2(f"{ROOT}/{name}", self.dir / name)
        (self.dir / "mk").mkdir()
        shutil.copy2(f"{ROOT}/mk/lane-a.mk", self.dir / "mk")
        self.server, self.registry = tmp / "server", tmp / "registry"
        self.server.mkdir()
        self.registry.mkdir()
        self.serves({SHIPPED: BY_NAME["ornith-9b"]["digest"]})
        self.tool("df", "printf 'x\\nfs 1 1 900000000 1%% /\\n'")  # 900 GB are free
        # curl: the registry's files by the last part of their address, and /api/ of the server
        real = shutil.which("curl", path="/usr/bin:/bin")
        assert real
        (self.stub / "sha256sum").symlink_to(shutil.which("sha256sum"))
        (self.stub / "curl").write_text(CURL.replace("REGISTRY", str(self.registry))
                                        .replace("SERVER", str(self.server)))  # fmt: skip
        self.script("model_server.sh", f'echo "$3" >> "{self.server}/pulled"\n'
                    f'cat "{self.server}/on-pull" > "{self.server}/tags" 2> /dev/null || true')  # fmt: skip

    def script(self, name, text):
        path = self.dir / "scripts" / name
        path.unlink(missing_ok=True)
        path.write_text(f"#!/bin/bash\n{text}\n")
        path.chmod(0o755)

    def tool(self, name, text):
        path = self.stub / name
        path.unlink(missing_ok=True)
        path.write_text(f"#!/bin/bash\n{text}\n")
        path.chmod(0o755)

    def serves(self, digests, name="tags"):
        said = {"models": [{"name": k, "size": 1, "digest": v} for k, v in digests.items()]}
        (self.server / name).write_text(json.dumps(said, separators=(",", ":")))

    def pulled(self):
        path = self.server / "pulled"
        return path.read_text().split() if path.exists() else []

    def cards(self, *cards):
        """(GiB in all, MiB free) each."""
        rows = [f"{i}, NVIDIA Card {gb}, {gb * GiB}, {free}" for i, (gb, free) in enumerate(cards)]
        best = max(free for _, free in cards)
        self.tool("nvidia-smi", 'case "$*" in\n  -L) echo "GPU 0: a card" ;;\n'
                  f'  *name,memory.total*) printf "%s\\n" {" ".join(map(repr, rows))} ;;\n'
                  f"  *) echo {best} ;;\nesac")  # fmt: skip
        docker = (self.stub / "docker").read_text().replace("24500", str(best))
        (self.stub / "docker").write_text(docker)
        self.state("gpu\n")

    def mac(self, gb, limit=0):
        self.tool("uname", "echo Darwin")
        self.tool("sysctl", 'case "$*" in *memsize) echo ' + str(gb * GiB * 1048576)
                  + f' ;; *wired_limit_mb) echo {limit} ;; *) echo 10 ;; esac')  # fmt: skip
        self.state("ollama\n")

    def put(self, name, data):
        (self.registry / name).write_bytes(data if isinstance(data, bytes) else data.encode())

    def offers(self, tag, bytes_, header, params=None):
        """A model in the registry: its manifest, the first bytes of its weights."""
        layers = [{"mediaType": "application/vnd.ollama.image.model",
                   "digest": "sha256:" + "a" * 64, "size": bytes_}]  # fmt: skip
        self.put("a" * 64, header)
        if params:
            layers.append({"mediaType": "application/vnd.ollama.image.params",
                           "digest": "sha256:" + "b" * 64, "size": 9})  # fmt: skip
            self.put("b" * 64, json.dumps(params))
        self.put(tag, json.dumps({"schemaVersion": 2, "layers": layers}, separators=(",", ":")))
        have = json.loads((self.server / "tags").read_text())["models"]
        self.serves({m["name"]: m["digest"] for m in have} | {tag.replace("@", ":"): "c" * 64},
                    "on-pull")  # fmt: skip

    def starts(self, **env):
        """`make start` itself; what it only calls is a stand-in that says so."""
        for name in ("forgejo_provision", "forgejo_gates", "register_schemas", "bootstrap",
                     "github_issues", "pack", "api_tier", "images", "status", "target_build",
                     "bootstrap_jetstream", "hostports_network"):  # fmt: skip
            self.script(f"{name}.sh", f'echo "{name} $*" >> "$STUB/calls"')
        (self.dir / "deploy/.local/logs").mkdir(parents=True, exist_ok=True)
        with open(self.dir / "scripts/product_lib.sh", "a") as f:
            f.write(
                "reach() { case $1 in 5432 | 4222 | 6379 | 8200) running postgres ;; *) false ;; esac; }\n"
            )
        words = (self.stub / "state").read_text()
        self.state(
            words
            + "up postgres\nup openbao\nup relay\nup nats\nup valkey\n"
            + "".join(f"up agent-{r}\n" for r in ("backend", "frontend", "review", "triage"))
        )
        r = self.make("start", HOSTPORTS="0", **env)
        assert r.returncode == 0, r.stdout[-1500:] + r.stderr
        return r.stdout

    def env_file(self):
        path = self.dir / "deploy/.env"
        return path.read_text() if path.exists() else ""


CURL = r"""#!/bin/bash
out="" range=""; args=("$@")
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; -r) range="$2"; shift ;; -x | --cacert | -m | -d | --noproxy | -T | -X) shift ;;
    --version) echo "curl 8.5.0"; exit 0 ;; http*) url="$1" ;; esac
  shift
done
case "$url" in
  */api/tags) cat "SERVER/tags" ;;
  */api/ps) cat "SERVER/ps" 2> /dev/null || echo '{"models":[]}' ;;
  */api/blobs/*) echo "${args[*]}" >> "SERVER/calls"; exit 0 ;;
  */api/create) echo "${args[*]}" >> "SERVER/calls"; cat "SERVER/on-pull" > "SERVER/tags"; echo '{"status":"success"}' ;;
  */api/generate) echo '{"prompt_eval_count":100,"prompt_eval_duration":1000000000,"eval_count":50,"eval_duration":1000000000}' ;;
  */v2/*/manifests/*) name="${url#*/v2/}"; file="REGISTRY/$(basename "${name%/manifests/*}")@${url##*/}"
    [ -f "$file" ] || { echo "curl: (22) The requested URL returned error: 404" >&2; exit 22; }
    cat "$file" ;;
  */blobs/sha256:*) file="REGISTRY/${url##*sha256:}"; [ -f "$file" ] || exit 22
    if [ -n "$out" ] && [ "$out" != /dev/null ]; then cat "$file" > "$out"; else cat "$file"; fi ;;
  *) [ -z "$out" ] || [ "$out" = /dev/null ] || : > "$out" ;;
esac
exit 0
"""


def gguf(arch="qwen2", **more):
    """The head of a GGUF file as llama.cpp writes one."""

    def text(s):
        return struct.pack("<Q", len(s)) + s.encode()

    keys = {"general.architecture": arch, "general.tags": ["a", "bc"], f"{arch}.block_count": 28,
            f"{arch}.context_length": 32768, f"{arch}.embedding_length": 1536,
            f"{arch}.attention.head_count": 12, f"{arch}.attention.head_count_kv": 2,
            f"{arch}.rope.freq_base": 1e6, f"{arch}.rope.sections": [1, 2, 3]}  # fmt: skip
    keys |= {f"{arch}.{k}": v for k, v in more.items()}
    keys["tokenizer.ggml.model"] = "gpt2"
    out = b"GGUF" + struct.pack("<IQQ", 3, 1, len(keys))
    for key, value in keys.items():
        out += text(key)
        if isinstance(value, str):
            out += struct.pack("<I", 8) + text(value)
        elif isinstance(value, float):
            out += struct.pack("<If", 6, value)
        elif isinstance(value, list) and isinstance(value[0], str):
            out += struct.pack("<IIQ", 9, 8, len(value)) + b"".join(map(text, value))
        elif isinstance(value, list):
            out += struct.pack("<IIQ", 9, 5, len(value)) + struct.pack(f"<{len(value)}i", *value)
        else:
            out += struct.pack("<II", 4, value)
    return out


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


# --- the catalogue -------------------------------------------------------------------------

ORNITH = {"attention.head_count": 16, "attention.key_length": 256, "attention.value_length": 256,
          "ssm.conv_kernel": 4, "ssm.state_size": 128, "ssm.group_count": 16,
          "ssm.inner_size": 4096, "full_attention_interval": 4, "context_length": 262144}  # fmt: skip
# what the header of each file said on 2026-12-30
HEADERS = {
    "ornith-9b": ORNITH | {"block_count": 32, "embedding_length": 4096, "attention.head_count_kv": 4},
    "ornith-35b": ORNITH | {"block_count": 40, "embedding_length": 2048, "attention.head_count_kv": 2},
    "gpt-oss-20b": {"block_count": 24, "context_length": 131072, "embedding_length": 2880,
                    "attention.head_count": 64, "attention.head_count_kv": 8,
                    "attention.key_length": 64, "attention.value_length": 64},
    "qwen2.5-coder-7b": {"embedding_length": 3584, "attention.head_count": 28,
                         "attention.head_count_kv": 4},
}  # fmt: skip


@pytest.mark.parametrize("model", CATALOG, ids=lambda m: m["name"])
def test_the_numbers_of_the_catalogue_are_the_sum_of_its_file(machine, model):
    header = HEADERS[max((h for h in HEADERS if model["name"].startswith(h)), key=len)]
    (machine.tmp / "head").write_bytes(gguf(**header))
    said = machine.bash(
        f"gguf_header < '{machine.tmp}/head' | sums {model['bytes']} {model['window']}"
    )
    assert list(map(int, said.split())) == [model["gpu_mb"], model["per_1k_mb"], model["context"]]
    assert model["ram_mb"] == model["gpu_mb"]


def test_the_catalogue_ships_ornith_and_the_reviewers_with_every_field():
    assert CATALOG[0]["tag"] == SHIPPED == sandbox.MODEL.removeprefix("ollama/")
    names = {"name", "tag", "digest", "license", "bytes", "gpu_mb", "ram_mb", "window",
             "per_1k_mb", "context", "strength", "auto", "roles"}  # fmt: skip
    for m in CATALOG:
        assert names <= set(m), m["name"]
        assert re.fullmatch("[0-9a-f]{64}", m["digest"]) and m["license"] in ("MIT", "Apache-2.0")
        if "ornith" in m["name"]:  # what the agents give the engine for them (agent/sandbox.py)
            [entry] = sandbox.model_settings([f"ollama/{m['tag']}"])
            assert (m["temperature"], m["top_p"], m["top_k"]) == (
                entry["use_temperature"], entry["extra_params"]["top_p"], entry["extra_params"]["top_k"])  # fmt: skip
            assert (m["edit_format"], m["editor_edit_format"], m["reasoning_tag"]) == (
                entry["edit_format"], entry["editor_edit_format"], entry["reasoning_tag"])  # fmt: skip
    lock = open(f"{ROOT}/deploy/models.lock").read()
    assert f"{SHIPPED}\t{CATALOG[0]['digest']}\n" in lock


# --- what fits, and what would be chosen -------------------------------------------------------

MACHINES = {
    "8 GB": ([(8, 8000)], "ornith-9b", "ornith-9b-q8"),
    "16 GB": ([(16, 16000)], "ornith-9b-q8", "ornith-9b-bf16"),
    "24 GB": ([(24, 24100)], "ornith-35b", "ornith-35b-q8"),
    "48 GB": ([(48, 48500)], "ornith-35b-q8", "ornith-35b-bf16"),
    "80 GB": ([(80, 81000)], "ornith-35b-bf16", ""),
    "two of 24 GB": ([(24, 24100), (24, 24100)], "ornith-35b-q8", "ornith-35b-bf16"),
    "6 GB": ([(6, 5900)], "ornith-9b", "ornith-9b-q8"),  # as 4.4: a part of it on the processor
}


def settings(out):
    return dict(re.findall(r"^  ([A-Z_]+)=(\S+)$", out, re.M))


@pytest.mark.parametrize("cards, best, stronger", MACHINES.values(), ids=MACHINES)
def test_doctor_and_start_on_cards_of_each_size(machine, cards, best, stronger):
    machine.cards(*cards)
    out = machine.make("doctor").stdout
    for gb, free in cards:
        assert f"NVIDIA Card {gb}, {gb * GiB} MiB, {free} free" in out
    assert re.search(rf"^choice: {best} \({re.escape(BY_NAME[best]['tag'])}\)", out, re.M), out
    if stronger:
        assert re.search(rf"{stronger}, needs {BY_NAME[stronger]['gpu_mb']} MiB", out)
    else:
        assert "nothing in the catalogue is stronger" in out
    got, tag = settings(out), BY_NAME[best]["tag"]
    assert got["AIDER_MODEL"] == f"ollama/{tag}"
    assert int(got["OLLAMA_CONTEXT_LENGTH"]) == BY_NAME[best]["window"]
    # and make start does it, once
    machine.serves({SHIPPED: BY_NAME["ornith-9b"]["digest"], tag: "x", "all-minilm:latest": "y"},
                   "on-pull")  # fmt: skip
    said = machine.starts()
    assert f"choice: {best} " in said
    text = machine.env_file()
    assert f"AIDER_MODEL=ollama/{tag} # make start\n" in text
    assert f"OLLAMA_CONTEXT_LENGTH={BY_NAME[best]['window']} # make start\n" in text
    assert set(machine.pulled()) == {tag, "all-minilm"}
    held = BY_NAME[best]["gpu_mb"] - 1000  # it is loaded now, on whichever card
    (machine.server / "ps").write_text(json.dumps({"models": [{"size_vram": held * 1048576}]}))
    machine.cards(*[(gb, free - held // len(cards)) for gb, free in cards])
    again = machine.starts()
    assert machine.env_file() == text and len(machine.pulled()) == 2
    assert "A stronger one fits" not in again


@pytest.mark.parametrize("gb, limit, best", [
    (16, 0, "ornith-9b"), (32, 0, "ornith-9b-q8"), (64, 0, "ornith-35b-q8"),
    (96, 0, "ornith-35b-q8"),  # two thirds of 96 hold 35b in bf16 no more
    (32, 28000, "ornith-35b"),  # its owner gave the graphics part more
])  # fmt: skip
def test_a_mac_with_shared_memory(machine, gb, limit, best):
    machine.mac(gb, limit)
    out = machine.make("doctor").stdout
    assert "model: host" in out and f"a Mac with {gb * GiB} MiB of shared memory" in out
    assert re.search(rf"^choice: {best} ", out, re.M), out


def test_without_a_card_the_default_stays_and_says_why(machine):
    out = machine.make("doctor").stdout
    assert re.search(r"^choice: ornith-9b .*on the processor", out, re.M), out
    assert "AIDER_MODEL" not in settings(out) and "OLLAMA_CONTEXT_LENGTH" not in settings(out)


def test_what_the_developer_chose_stays_and_the_stronger_one_is_named(machine):
    machine.cards((24, 24100))
    (machine.dir / "deploy/.env").write_text("AIDER_MODEL=ollama/gpt-oss:20b\n")
    out = machine.make("doctor").stdout
    assert "choice: gpt-oss-20b (gpt-oss:20b) — you chose it" in out
    assert "make model-use NAME=ornith-35b" in out and "AIDER_MODEL" not in settings(out)
    (machine.dir / "deploy/.env").write_text("")
    out = machine.make("doctor", MODEL_AUTO="0").stdout  # the switch: as 4.4
    assert re.search(r"^choice: ornith-9b .*MODEL_AUTO=0", out, re.M)
    assert not {"AIDER_MODEL", "OLLAMA_CONTEXT_LENGTH"} & set(settings(out))


def test_memory_of_the_cards_that_others_hold_is_not_ours(machine):
    def room(*cards, held=0):
        (machine.server / "ps").write_text(json.dumps({"models": [{"size_vram": held * 1048576}]}))
        machine.cards(*cards)
        return int(machine.bash("machine container-nvidia; echo $ROOM"))

    assert room((16, 8200)) == 8200  # another program has the other half
    assert room((24, 1500), held=22000) == 23500
    assert room((24, 24000), held=9000) == 24 * GiB  # never more than there is
    assert room((24, 22900), (24, 200)) == 22900  # a full second card takes nothing away
    assert room((24, 24100), (24, 24100)) == 47176


def test_a_server_on_another_machine_is_not_measured(machine):
    machine.cards((24, 24100))
    env = {"MODEL_SERVER": "host", "MODEL_SERVER_HOST": "192.0.2.9"}
    out = machine.make("doctor", **env).stdout
    assert "choice: ornith-9b" in out and "was not measured" in out
    assert "AIDER_MODEL" not in settings(out)
    r = subprocess.run(["bash", "scripts/models.sh", "list"], cwd=machine.dir, text=True,
                       env=machine.env | env, capture_output=True)  # fmt: skip
    assert "too large" not in r.stdout and "yours to know" in r.stdout


def test_a_choice_that_the_disk_cannot_hold_is_not_taken(machine):
    """4.4 started on such a machine, and its successor does."""
    machine.cards((24, 24100))
    machine.tool("df", "printf 'x\\nfs 1 1 15000000 1%% /\\n'")
    r = machine.make("doctor")
    assert r.returncode == 0, r.stdout
    assert "warn     ornith-35b fits the graphics memory and not the disk: 15 GB free" in r.stdout
    assert "choice: ornith-9b" in r.stdout
    assert settings(r.stdout)["AIDER_MODEL"] == f"ollama/{SHIPPED}"


@pytest.mark.parametrize("env", [
    {"AIDER_MODEL": "openai/Ornith-1.0-9B"},
    {"AIDER_MODEL": "openai/Ornith-1.0-9B", "VERIFIER_MODEL": "Ornith-1.0-9B"},
    {"VERIFIER_MODEL": "x", "VERIFIER_API_BASE": "http://elsewhere/v1"},
])  # fmt: skip
def test_the_name_of_a_model_of_vllm_is_never_pulled(machine, env):
    machine.serves({SHIPPED: "x", "all-minilm:latest": "y"})
    (machine.dir / "deploy/.env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    machine.starts()
    assert machine.pulled() == []
    machine.make("models")
    assert set(machine.pulled()) <= {SHIPPED, "all-minilm"}


def test_an_entry_of_ones_own_brings_its_settings_and_counts_only_for_its_roles(machine):
    machine.cards((24, 24100))
    own = machine.dir / "deploy/.local/models.toml"
    own.parent.mkdir(parents=True)
    entry = ('[[model]]\nname = "mine"\ntag = "mine:1"\nbytes = 9\ngpu_mb = 9000\nwindow = 16384\n'
             'strength = 99\nauto = "both"\ntemperature = 0.3\nroles = ')  # fmt: skip
    own.write_text(entry + '"review"\n')
    assert "choice: ornith-35b" in machine.make("doctor").stdout
    own.write_text(entry + '"architect editor"\n')
    machine.serves({"mine:1": "x", "all-minilm:latest": "y"})
    machine.starts()
    assert "AIDER_MODEL=ollama/mine:1 #" in machine.env_file()
    assert "MODEL_PROFILES='ollama/mine:1|0.3|||||' # make start" in machine.env_file()


def test_the_limits_follow_the_model_and_what_was_typed_stays(machine):
    machine.serves({SHIPPED: "x", "all-minilm:latest": "y"})
    slow = machine.dir / "deploy/.local/speed"
    machine.starts(TASK_TIMEOUT_S="9000", MODEL_SERVER="container")  # typed: it has the same mark
    slow.write_text("40 3.2 container other:1\n")  # of a model that is gone: 3600, 7200
    (machine.dir / "deploy/.env").write_text(
        "MODEL_SERVER=container\nTASK_TIMEOUT_S=9000 # make start\nMAX_TASK_WALL_S=7200 # make start\nAIDER_TIMEOUT=3600 # make start\n"
    )
    machine.starts()
    text = machine.env_file()
    assert "TASK_TIMEOUT_S=9000" in text and "AIDER_TIMEOUT" not in text and "WALL" not in text
    assert slow.read_text() == "100.0 50.0 container\n"


def test_a_larger_window_needs_more(machine):
    machine.cards((24, 24100))
    said = machine.bash('machine container-nvidia; need_mb "$(model_row ornith-35b)"')
    more = machine.bash("OLLAMA_CONTEXT_LENGTH=131072; machine container-nvidia; "
                        "need_mb \"$(model_row ornith-35b)\"")  # fmt: skip
    assert int(said) == 22682 and int(more) == 22682 + 96 * 20 + 1280


# --- make models ------------------------------------------------------------------------------


def test_models_lists_the_catalogue_against_this_machine(machine):
    machine.cards((24, 24100))
    r = subprocess.run(["bash", "scripts/models.sh", "list"], cwd=machine.dir, text=True,
                       env=machine.env | {"MODEL_SERVER": "container-nvidia"}, capture_output=True)  # fmt: skip
    assert r.returncode == 0, r.stderr
    rows = {line.split()[0]: line for line in r.stdout.splitlines() if " MiB  " in line}
    assert set(rows) == set(BY_NAME)
    assert "fits" in rows["ornith-35b"] and "too large" in rows["ornith-35b-q8"]
    assert "pulled, in use: architect, editor, review" in rows["ornith-9b"]
    assert "ornith-35b-q8, needs 37689 MiB; here are 24100" in r.stdout


# --- make model-add ---------------------------------------------------------------------------


def test_a_tag_is_measured_pulled_and_written_down(machine):
    machine.offers("tiny-coder@1.5b", 986048576, gguf(), {"temperature": 0.7, "top_k": 40})
    r = machine.make("model-add", "TAG=tiny-coder:1.5b")
    assert r.returncode == 0, r.stderr
    assert machine.pulled() == ["tiny-coder:1.5b"]
    own = tomllib.loads((machine.dir / "deploy/.local/models.toml").read_text())["model"]
    assert own == [{"name": "tiny-coder-1.5b", "tag": "tiny-coder:1.5b", "digest": "c" * 64,
                    "bytes": 986048576, "gpu_mb": 3181, "ram_mb": 3181, "window": 16384,
                    "per_1k_mb": 28, "context": 32768, "strength": 0, "auto": "none",
                    "roles": "architect editor review", "temperature": 0.7, "top_k": 40}]  # fmt: skip
    assert "it needs 3181 MiB with a window of 16384 tokens" in r.stdout
    assert "tiny-coder-1.5b" in machine.make("models").stdout
    ignored = subprocess.run(["git", "check-ignore", "deploy/.local/models.toml"], cwd=ROOT)
    assert ignored.returncode == 0
    again = machine.refused("model-add", "TAG=tiny-coder:1.5b")
    assert "in the catalogue already, as tiny-coder-1.5b" in again


def test_one_that_is_too_large_is_refused_with_the_numbers_and_nothing_is_pulled(machine):
    machine.offers("huge@latest", 40 * 10**9, gguf())
    said = machine.refused("model-add", "TAG=huge")
    assert "huge:latest does not fit: it needs 40387 MiB with a window of 16384 tokens" in said
    assert re.search(r"this machine has \d+ MiB for a model \(\S+ processors", said)
    assert machine.pulled() == [] and not (machine.dir / "deploy/.local/models.toml").exists()


def test_what_is_no_model_is_refused(machine):
    assert "usage: make model-add TAG=" in machine.refused("model-add")
    assert "the model server's registry has no none:latest" in machine.refused(
        "model-add", "TAG=none"
    )
    (machine.tmp / "a.gguf").write_bytes(b"PK\3\4 something else")
    assert "is no GGUF file" in machine.refused("model-add", f"TAG={machine.tmp}/a.gguf")
    assert "no file is there" in machine.refused("model-add", "TAG=/not/here.gguf")


def test_a_file_goes_to_the_model_server_by_its_checksum(machine):
    path = machine.tmp / "My Model.gguf".replace(" ", "-")
    path.write_bytes(gguf())
    machine.serves({"own/my-model:latest": "d" * 64}, "on-pull")
    r = machine.make("model-add", f"TAG={path}", "NAME=mine")
    assert r.returncode == 0, r.stderr
    calls = (machine.server / "calls").read_text()
    sum_ = subprocess.run(["sha256sum", path], capture_output=True, text=True).stdout.split()[0]
    assert f"/api/blobs/sha256:{sum_}" in calls and f'"model.gguf":"sha256:{sum_}"' in calls
    assert '"model":"own/my-model:latest"' in calls and machine.pulled() == []
    own = tomllib.loads((machine.dir / "deploy/.local/models.toml").read_text())["model"]
    assert (own[0]["name"], own[0]["digest"]) == ("mine", "d" * 64)


def test_the_second_set_of_keys_of_a_model_that_sees_does_not_count(machine):
    """mistral-small3.2 and qwen2.5vl have <arch>.vision.attention.… after the text's own."""
    seeing = gguf(**{"vision.attention.head_count": 99, "vision.attention.key_length": 1})
    layers = [{"mediaType": f"application/vnd.ollama.image.{k}", "digest": "sha256:" + d * 64,
               "size": n} for k, d, n in (("model", "a", 986048576), ("projector", "b", 854 * 1048576))]  # fmt: skip
    machine.put("a" * 64, seeing)
    machine.put("eyes@1", json.dumps({"layers": layers}, separators=(",", ":")))
    machine.serves({"eyes:1": "c" * 64}, "on-pull")
    r = machine.make("model-add", "TAG=eyes:1")
    assert r.returncode == 0, r.stderr
    [own] = tomllib.loads((machine.dir / "deploy/.local/models.toml").read_text())["model"]
    assert (own["gpu_mb"], own["per_1k_mb"]) == (3181 + 854, 28)
    assert own["bytes"] == 986048576 + 854 * 1048576


@pytest.mark.parametrize("head", [
    b"GGUF" + struct.pack("<IQQ", 3, 1, 2**60) + struct.pack("<Q", 2**40) + b"x" * 99,
    b"GGUF" + struct.pack("<IQQ", 3, 1, 3) + struct.pack("<Q", 1) + b"k" + struct.pack("<IIQ", 9, 8, 2**50),
    b"GGUF",
])  # fmt: skip
def test_a_broken_header_ends(machine, head):
    (machine.tmp / "head").write_bytes(head)
    machine.bash(f"timeout 10 true; gguf_header < '{machine.tmp}/head' | sums 1 1 || true")


def test_what_a_registry_says_stays_text(machine):
    machine.offers("odd@1", 986048576, gguf())
    said = json.loads((machine.registry / "odd@1").read_text())
    said["layers"].append({"mediaType": "application/vnd.ollama.image.license",
                           "digest": "sha256:" + "e" * 64, "size": 9})  # fmt: skip
    machine.put("odd@1", json.dumps(said, separators=(",", ":")))
    machine.put("e" * 64, '\r\n  An "odd" licence \\ é' + "é" * 80 + "\r\nmore\r\n")
    assert machine.make("model-add", "TAG=odd:1").returncode == 0
    [own] = tomllib.loads((machine.dir / "deploy/.local/models.toml").read_text())["model"]
    assert own["license"].startswith("An odd licence")
    pwned = machine.tmp / "pwned"
    machine.make("model-add", f"TAG=x'; touch {pwned}; '")
    machine.make("model-use", f"NAME=x'; touch {pwned}; '")
    assert not pwned.exists()
    said = machine.refused("model-add", "TAG=none:2", "FETCH_PROXY=http://me:pw@proxy:1")
    assert "user or a password" in said and "pw" not in said.replace("password", "")


# --- make model-use ---------------------------------------------------------------------------


def added(machine, **params):
    machine.offers("tiny-coder@1.5b", 986048576, gguf(), params)
    assert machine.make("model-add", "TAG=tiny-coder:1.5b").returncode == 0


def test_a_model_for_the_review_role_alone(machine):
    added(machine)
    r = machine.make("model-use", "NAME=tiny-coder-1.5b", "ROLE=review")
    assert r.returncode == 0, r.stderr
    assert "VERIFIER_MODEL=tiny-coder:1.5b # make start" in machine.env_file()
    # with its server: the one who writes may be another's (vLLM, the api tier's gateway)
    assert "VERIFIER_API_BASE=http://ollama:11434/v1 # make start" in machine.env_file()
    assert "AIDER_MODEL" not in machine.env_file()
    assert "note: no review is switched on" in r.stdout and "RUBRIC_ENABLED=1" in r.stdout
    assert "RUBRIC" not in machine.make("model-use", "NAME=tiny-coder-1.5b", "ROLE=review",
                                        RUBRIC_ENABLED="1").stdout  # fmt: skip


def test_a_model_for_the_code_brings_its_settings_and_new_time_limits(machine):
    added(machine, temperature=0.7, top_p=0.8, top_k=40)
    env = machine.dir / "deploy/.env"
    env.write_text("AIDER_EDITOR_MODEL=ollama/x # mine\nTASK_TIMEOUT_S=7200 # make start\n"
                   "AIDER_TIMEOUT=99\n")  # fmt: skip
    (machine.dir / "deploy/.local/speed").write_text("20 0.9 container\n")  # what 7200 is of
    r = machine.make("model-use", "NAME=tiny-coder-1.5b")
    assert r.returncode == 0, r.stderr
    text = machine.env_file()
    assert "AIDER_MODEL=ollama/tiny-coder:1.5b # make start\n" in text
    assert 'AIDER_EDITOR_MODEL=""' in text  # it follows
    assert "MODEL_PROFILES='ollama/tiny-coder:1.5b|0.7|0.8|40|||' # make start" in text
    assert "TASK_TIMEOUT_S" not in text and "AIDER_TIMEOUT=99\n" in text  # it is fast; theirs stays
    speed = (machine.dir / "deploy/.local/speed").read_text()
    assert speed == "100.0 50.0 container tiny-coder:1.5b\n"
    machine.serves({SHIPPED: BY_NAME["ornith-9b"]["digest"], "tiny-coder:1.5b": "c" * 64})
    machine.make("model-use", "NAME=ornith-9b")  # and back: nothing of it stays
    assert "MODEL_PROFILES" not in machine.env_file()
    assert (machine.dir / "deploy/.local/speed").read_text() == "100.0 50.0 container\n"


def test_what_is_the_users_own_stays(machine):
    added(machine, temperature=0.7)
    env = machine.dir / "deploy/.env"
    env.write_text("MODEL_PROFILES='ollama/tiny-coder:1.5b|0.2|||||'\n")
    r = machine.make("model-use", "NAME=tiny-coder-1.5b")
    assert r.returncode == 0 and "is your own and stays" in r.stdout
    assert "MODEL_PROFILES='ollama/tiny-coder:1.5b|0.2|||||'\n" in machine.env_file()


def test_a_file_that_the_server_lost_is_given_again_and_never_pulled(machine):
    path = machine.tmp / "o'brien's model.gguf"
    path.write_bytes(gguf())
    name = "own/o-brien-s-model:latest"
    machine.serves({name: "d" * 64}, "on-pull")
    assert machine.make("model-add", f"TAG={path}", "NAME=mine").returncode == 0
    machine.serves({SHIPPED: "x"})
    assert "make model-add TAG=<the file>" in machine.refused("model-use", "NAME=mine")
    assert machine.make("model-add", f"TAG={path}").returncode == 0
    assert machine.make("model-use", "NAME=mine").returncode == 0
    assert machine.pulled() == []
    assert (machine.dir / "deploy/.local/models.toml").read_text().count("[[model]]") == 1


def test_only_the_role_that_is_named_changes(machine):
    added(machine)
    machine.make("model-use", "NAME=tiny-coder-1.5b", "ROLE=architect")
    text = machine.env_file()
    assert "AIDER_MODEL=ollama/tiny-coder:1.5b" in text
    assert f"AIDER_EDITOR_MODEL=ollama/{SHIPPED}" in text


def test_what_does_not_fit_or_is_for_another_role_is_refused(machine):
    said = machine.refused("model-use", "NAME=ornith-35b-q8")
    assert "ornith-35b-q8 does not fit: it needs 37369 MiB" in said or "37689 MiB" in said
    said = machine.refused("model-use", "NAME=qwen2.5-coder-7b")
    assert "is for: review" in said
    assert "no model x here" in machine.refused("model-use", "NAME=x")
    assert "ROLE=boss" in machine.refused("model-use", "NAME=ornith-9b", "ROLE=boss")
    assert machine.env_file() == "" and machine.pulled() == []


def test_other_weights_under_the_same_name_are_said(machine):
    machine.serves({SHIPPED: "e" * 64})
    r = machine.make("model-use", "NAME=ornith-9b")
    assert r.returncode == 0 and "other weights than those it speaks of" in r.stdout


# --- what the agents make of it -----------------------------------------------------------------


def test_the_settings_of_a_chosen_model_reach_the_engine(monkeypatch):
    name = "ollama/tiny-coder:1.5b"
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)
    assert sandbox.model_settings([name]) == []  # as before: only what somebody chose
    monkeypatch.setenv(
        "MODEL_PROFILES", f"{name}|0.7|0.8|40|diff|editor-diff|think;ollama/y|0.1|||||"
    )
    [entry] = sandbox.model_settings([name])
    assert entry == {"name": name, "edit_format": "diff", "editor_edit_format": "editor-diff",
                     "use_temperature": 0.7, "reasoning_tag": "think",
                     "extra_params": {"top_p": 0.8, "top_k": 40}}  # fmt: skip
    # what aider knows of a model stays where the catalogue says nothing of its edit format
    assert sandbox.model_settings(["ollama/y"]) == [
        {"name": "aider/extra_params", "extra_params": {"temperature": 0.1}}]  # fmt: skip
    assert (
        sandbox.model_settings(["ollama/y", f"ollama/{SHIPPED}"])[0]["name"] != "aider/extra_params"
    )
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "16384")
    assert sandbox.model_settings(["ollama/y", f"ollama/{SHIPPED}"])[0] == {
        "name": "aider/extra_params", "extra_params": {"num_ctx": 16384}}  # fmt: skip
    assert sandbox.model_settings([name])[0]["extra_params"]["num_ctx"] == 16384
    assert engines.sampling(name)["temperature"] == 0.7
    assert engines.sampling(f"ollama/{SHIPPED}")["temperature"] == 0.6


def test_aider_keeps_what_it_knows_of_a_model(monkeypatch, tmp_path):
    """Asked of aider itself."""
    name = "ollama/qwen2.5-coder:32b-instruct-fp16"
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "16384")
    monkeypatch.setenv("MODEL_PROFILES", f"{name}|0.3||40|||")
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(sandbox.model_settings([name])))
    code = (
        "import json, sys\nfrom aider import models\n"
        "def snap():\n    m = models.Model(sys.argv[2], editor_model=sys.argv[2])\n"
        "    return [m.edit_format, m.use_repo_map, m.extra_params]\n"
        "before = snap()\nmodels.register_models([sys.argv[1]])\nprint(json.dumps([before, snap()]))\n"
    )
    env = {**os.environ, "OLLAMA_API_BASE": "http://127.0.0.1:9"}
    out = subprocess.run([sys.executable, "-c", code, str(path), name], env=env, text=True,
                         capture_output=True, timeout=180, check=True)  # fmt: skip
    before, after = json.loads(out.stdout.strip().splitlines()[-1])
    assert before[:2] == after[:2]
    assert after[2] == {**(before[2] or {}), "temperature": 0.3, "top_k": 40, "num_ctx": 16384}


def test_the_self_tests_second_swarm_chooses_nothing(machine):
    shutil.copy2(f"{ROOT}/scripts/selftest_lib.sh", machine.dir / "scripts")
    (machine.dir / "deploy/.env").write_text("AIDER_MODEL=ollama/a:1\nMODEL_SERVER=container\n")
    said = machine.bash(
        '. scripts/selftest_lib.sh; model_of_the_first; printf "%s\\n" "${GIVE[@]}"'
    )
    assert {"MODEL_AUTO=0", "AIDER_MODEL=ollama/a:1"} <= set(said.splitlines())


def test_the_profile_is_a_setting_of_every_agent():
    text = open(f"{ROOT}/deploy/compose.yaml").read()
    assert 'MODEL_PROFILES: "${MODEL_PROFILES:-}"' in text
    assert os.path.exists(f"{ROOT}/docs/MODELS.md")
