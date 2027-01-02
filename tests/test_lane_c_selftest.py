"""Lane C, C5: `make selftest` and `make report`. The names of the second swarm are written
into a copy of the real tree and read back, by compose too where it is here; the command
itself walks a stand-in for the product, on a stub runtime that remembers what there is.
On a running swarm: docs/loop/lane-c/proofs/selftest.log and report.log."""

import json
import os
import re
import shutil
import signal
import subprocess
import time

import pytest

from tests.test_lane_c_commands import links_apart
from tests.test_p1_commands import CURL, Tree
from tests.test_r19_agent_limits import compose_cli

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GENERATED = (".local", ".secrets", ".env", "__pycache__")  # of this machine, in no commit
LIB = "set -uo pipefail; . scripts/product_lib.sh; . scripts/selftest_lib.sh"


def bash(where, code, **env):
    r = subprocess.run(["bash", "-c", f"{LIB}; {code}"], cwd=where, text=True,
                       capture_output=True, env=os.environ | env)  # fmt: skip
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture(scope="module")
def renamed(tmp_path_factory):
    """The tree of this checkout with the names of the second swarm."""
    to = tmp_path_factory.mktemp("renamed")
    for name in ("Makefile", "pyproject.toml"):
        shutil.copy2(f"{ROOT}/{name}", to)
    for name in ("mk", "scripts", "agent", "ingest", "deploy", "db"):
        shutil.copytree(f"{ROOT}/{name}", to / name,
                        ignore=shutil.ignore_patterns(*GENERATED))  # fmt: skip
    assert bash(ROOT, f"left_over '{to}'").count("\n") > 20  # it sees what is to be changed
    bash(ROOT, f"renamed '{to}'", RUNTIME="/opt/tools/docker")
    return to


def test_no_name_of_the_first_swarm_is_left(renamed):
    assert bash(ROOT, f"left_over '{renamed}'") == ""
    for path in ("scripts/start.sh", "scripts/product_lib.sh", "mk/lane-c.mk"):
        assert os.stat(renamed / path).st_mode == os.stat(f"{ROOT}/{path}").st_mode
        r = subprocess.run(["bash", "-n", renamed / path], capture_output=True, text=True)
        assert path.endswith(".mk") or r.returncode == 0, r.stderr


def test_a_plain_search_finds_none_either(renamed):
    """`left_over` stops the self-test before it starts: so it is not what proves itself."""
    lines = []
    for path in renamed.rglob("*"):
        inside = str(path.relative_to(renamed))
        if path.is_file() and not inside.startswith(("deploy/k8s/", "agent/gen/")):
            text = path.read_text(errors="replace").splitlines()
            lines += [f"{inside}: {x.strip()}" for x in text if not re.match(r"\s*(#|//|--)", x)]
    first = r"deploy_|deploy-[a-z$]|swarm-host\b|:dev\b(?![/@])|:?-[\"']?deploy[\"']?\}"
    said = [x for x in lines if re.search(first, x)]
    assert not said, "\n".join(said)
    # the runtime is the one that this self-test uses, also where there are two
    assert not [x for x in lines if re.search(r"command -v \"?(podman|docker)", x)]
    assert "Makefile: RUNTIME := $(shell echo '/opt/tools/docker')" in lines


@pytest.mark.parametrize("line", [
    'docker volume rm "deploy_pg-data"', "docker compose -p deploy down",
    "docker ps -f name=deploy", 'PROJECT="${COMPOSE_PROJECT_NAME:-deploy}"', "ONE='deploy'",
    "docker rm -f ${PROJECT:-'deploy'}-postgres-1",
    "curl http://localhost:3000/", "docker rmi swarm-agent:dev", "docker network rm swarm-host",
    'ps -q --filter "name=postgres"', "podman compose -f other.yaml up", "reach 5432 || x",
    "docker ps -aq -f name=postgres", "docker ps --filter=name=forgejo", 'ps -aqf "name=nats"',
    "curl http://127.0.0.1:3000/x", "curl http://127.0.0.1:11434", "for p in 3000 5432; do",
    'for port in 5432 11434; do', "docker compose down", '"$RUNTIME" compose --profile x up',
    "docker system prune -f", '"${RUNTIME}" volume prune -f', "5432 postgres Postgres",
    "11434 ollama Ollama", 'echo "${image%:dev}"', 'docker volume rm "${VOL:-deploy_pg-data}"',
    'docker stop "${ONE-deploy-postgres-1}"', 'tag="swarm-x-{name or 1}:dev"',
    "runtime=$(command -v docker)",
])  # fmt: skip
def test_a_line_that_would_reach_the_first_one_is_changed_or_named(tmp_path, line):
    (tmp_path / "scripts").mkdir()
    file = tmp_path / "scripts/some.sh"
    file.write_text(line + "\n")
    assert line in bash(ROOT, f"left_over '{tmp_path}'")
    bash(ROOT, f"renamed '{tmp_path}'")
    left = bash(ROOT, f"left_over '{tmp_path}'")
    assert file.read_text() != line + "\n" or f"scripts/some.sh:1:{line}" in left


def test_what_the_guide_never_runs_is_not_in_the_copy(renamed):
    """`make clean` is of this machine as a whole, and so are the measurements and proofs."""
    there = set(os.listdir(renamed / "scripts"))
    assert not [x for x in there if x.startswith(("clean", "finish_", "lite_smoke", "selftest"))]
    assert {"product_lib.sh", "start.sh", "stop.sh", "doctor.sh", "add_repo.sh"} <= there
    called = set()  # by what the guide runs, one from the other
    todo = ["doctor.sh", "start.sh", "add_repo.sh", "task.sh", "status.sh", "results.sh", "stop.sh"]
    while todo:
        name = todo.pop()
        called.add(name)
        path = renamed / "scripts" / name
        assert path.exists(), name
        lines = [x for x in path.read_text().splitlines() if not x.lstrip().startswith("#")]
        found = re.findall(r"scripts/([a-z_0-9]+\.(?:sh|py))", "\n".join(lines))
        todo += [x for x in found if x not in called and x not in todo and x.endswith(".sh")
                 and "selftest" not in x]  # fmt: skip
    assert len(called) > 15


def test_doctors_ports_are_the_second_ones(renamed):
    text = (renamed / "scripts/doctor.sh").read_text()
    ports = re.findall(r"^(\d+) [a-z]+ [A-Z]", text, re.M)
    assert len(ports) == 9 and all(int(port) > 20000 for port in ports)
    # Forgejo's SSH, which moves where another program has its port (lane G, F-1)
    assert "$(seq 22222 22242)" in text and "${ssh_port:-22222}" in text


@pytest.mark.parametrize("model", ["", "container"])
def test_the_two_swarms_share_nothing_by_composes_own_account(renamed, tmp_path, model):
    """Ports, containers, volumes, networks, images: of every profile, as compose reads them.
    Shared on purpose: the network to the running model server, or the volume with the
    models where there is none."""
    cli = compose_cli()

    def config(where, *files):
        files = ("compose.yaml", "compose.hostports.yaml", *files)
        words = [f"-f{where}/deploy/{name}" for name in files]
        project = ["-p", "swarm-selftest"] if where == renamed else []
        r = subprocess.run(
            [cli, "compose", *project, *words, "--profile", "*", "config", "--format", "json"],
            capture_output=True,
            text=True,
            env=os.environ | {"MODEL_SERVER_HOST": "model-way"},
        )
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    stub = tmp_path / "docker"  # what model_of_the_first asks
    says = 'case "$*" in "ps -q"*service=ollama) echo 1 ;; inspect*) echo /deploy-ollama-1 ;; esac'
    stub.write_text(f"#!/bin/bash\n{says if model else ''}\n")
    stub.chmod(0o755)
    shutil.copy2(f"{ROOT}/scripts/doctor.sh", renamed / "scripts")
    bash(ROOT, f"renamed '{renamed}'")
    given = bash(
        ROOT,
        f"model_of_the_first; second_compose '{renamed}' \"$MODEL_YAML\"; "
        'printf "%s\\n" "${GIVE[@]+"${GIVE[@]}"}"',
        RUNTIME=str(stub),
        MODEL_SERVER=model,
    )
    if model:
        assert "MODEL_SERVER=host\nMODEL_SERVER_HOST=model-way\n" in given
    forwards = ["compose.ollama-host.yaml"] if model else []
    first, second = config(ROOT), config(renamed, *forwards, "compose.selftest.yaml")

    def ports(c):
        return {p["published"] for s in c["services"].values() for p in s.get("ports", [])}

    def names(c, kind):
        return {x["name"] for x in c[kind].values()}

    assert len(ports(first)) > 15 and not ports(first) & ports(second)
    assert bool(second["services"]["ollama"].get("ports")) is not bool(model)
    shared = "deploy_egress" if model else "deploy_ollama"
    both = {n for k in ("networks", "volumes") for n in names(first, k) & names(second, k)}
    assert both == {shared}
    outside = {
        x["name"] for k in ("networks", "volumes") for x in second[k].values() if x.get("external")
    }
    assert outside == {shared, "swarm-selftest-host"}
    images = [s.get("image", "") for s in second["services"].values()]
    assert not [name for name in images if re.search(r"swarm-.*:dev$", name)]
    # commands of the first swarm look for some by a part of the container's name
    called = [s.get("container_name", "") for s in second["services"].values()]
    assert all(re.fullmatch(r"swarm-selftest-(\d+|model-way)", name) for name in called)
    assert len(set(called)) == len(called) > 20
    # where the models are this machine's, doctor does not count them once more
    doctor = (renamed / "scripts/doctor.sh").read_text()
    assert ("volume inspect deploy_ollama" in doctor) is not bool(model)
    if model:  # and on the first one's network is only a forwarder, under a name that no
        # service of the first has: there a service answers to its own name
        services = second["services"].items()
        on_it = {n: s for n, s in services if "first" in (s.get("networks") or {})}
        assert list(on_it) == ["model-way"] and "model-way" not in first["services"]
        way, ollama = on_it["model-way"], second["services"]["ollama"]
        assert way["environment"] == {
            "MODEL_SERVER_HOST": "deploy-ollama-1",
            "MODEL_SERVER_PORT": "11434",
        }
        assert way["image"] == ollama["image"] and "ports" not in way and way["read_only"]
        assert way["volumes"] == ollama["volumes"] and way["entrypoint"] == ollama["entrypoint"]
        assert set(way["networks"]) & set(ollama["networks"]) == {"egress"}
        assert ollama["environment"]["MODEL_SERVER_HOST"] == "model-way"
        assert list(ollama["depends_on"]) == ["model-way"]


# --- the command ---------------------------------------------------------------------------

# a world of lines: `container <id> <project> <service> <name> <running>`, `volume <name>
# <project>`, `network <name> <project>`, `image <tag> <id> <project>`
HERE = ': "${STUB:=$HOME/stub}"\n'  # what the second swarm is told of this shell is a test's matter
WORLD = r"""#!/bin/bash
: "${STUB:=$HOME/stub}"
echo "$*" >> "$STUB/calls"
w="$STUB/world"
drop() {
  awk -v kind="$1" -v at="$2" -v what="$3" '!($1 == kind && $at == what)' "$w" > "$w.new"
  mv "$w.new" "$w"
}
all="$*" project="" service=""
case "$all" in *project=*) project="${all##*project=}" project="${project%% *}" ;; esac
case "$all" in
  *compose.service=*) service="${all##*compose.service=}" service="${service%% *}" ;;
esac
case "$*" in "ps -aq" | "volume ls -q")
  [ ! -e "$STUB/blind" ] || exit 1 ;; esac
case "$*" in
  info) echo ok ;;
  "ps -a"* | "ps -q"*)
    awk -v p="$project" -v s="$service" -v all="$2" '$1 == "container" && (p == "" || $3 == p) \
      && (s == "" || $4 == s) && (all ~ /a/ || $6 == "up") { print $2 }' "$w" ;;
  inspect*AutoRemove*) shift 3; for one; do awk -v i="$one" '$1 == "container" && $2 == i {
    print ($4 == "once" ? "true" : "false"), ($6 == "up" ? "true" : "false"), "/" $5, $3 }' "$w"
    done ;;
  inspect*working_dir*) cat "$STUB/working_dir" ;;
  "volume create"*swarm-selftest-lock) grep -q '^volume swarm-selftest-lock ' "$w" || {
    echo "volume swarm-selftest-lock -" >> "$w"; echo "${4#*=}" > "$STUB/holder"; } ;;
  "volume inspect --format"*) grep -q '^volume swarm-selftest-lock ' "$w" && cat "$STUB/holder" ;;
  inspect*) echo "--- about ${!#}" ;;
  logs*) echo "words of ${!#}" ;;
  "volume ls"*) awk -v p="$project" '$1 == "volume" && (p == "" || $3 == p) { print $2 }' "$w" ;;
  "volume inspect"*) grep -q "^volume $3 " "$w" ;;
  "volume create"*) [ -e "$STUB/no lock" ] || echo "volume ${!#} deploy" >> "$w" ;;
  "network ls"*) awk -v p="$project" '$1 == "network" && (p == "" || $3 == p) { print $2 }' "$w" ;;
  images*) awk -v p="$project" '$1 == "image" && (p == "" || $4 == p) { print $2 }' "$w" ;;
  "image rm"*) shift 2; [ ! -e "$STUB/stuck" ] || exit 1; for one; do drop image 2 "$one"; done ;;
  "volume rm"* | "network rm"*) kind="$1"; shift 2; for one; do drop "$kind" 2 "$one"; done ;;
  "rm -fv"*) [ ! -e "$STUB/waits" ] || { echo > "$STUB/ending"; /bin/sleep 1; }
    shift 2; for one; do drop container 2 "$one"; done ;;
  exec*psql*) cat "$STUB/busy" 2> /dev/null || echo 0 ;;
  run*pytest*) cat > /dev/null; [ ! -e "$STUB/bad change" ] || { echo "1 failed"; exit 1; }
    echo "3 passed" ;;
esac
"""
FIRST = """\
container a1 deploy postgres deploy-postgres-1 up
container a2 deploy ollama deploy-ollama-1 up
container a3 other web other-web-1 up
container a4 - once quick_run up
volume deploy_pg-data deploy
volume swarm-selftest-notes -
network deploy_swarm-internal deploy
network swarm-host -
network swarm-selftest-lab -
image swarm-agent:dev i1 -
image postgres:16 i2 -
image swarm-mine:selftest i3 -
image localhost/swarm-agent-mine:selftest i4 -
"""
# the product, played: it uses the names of the first swarm, as the real one does
START = r"""#!/bin/bash
p=com.docker.compose.project=deploy; p="${p##*=}"
: "${STUB:=$HOME/stub}"
# the stub folder also has links to this machine's tools: never write to the name of one
env | sort > "$STUB/given-env"
grep -q ' postgres ' <(grep "$p" "$STUB/world") || {
  echo "container s1 $p postgres $p-1 up" >> "$STUB/world"
  echo "container s2 $p relay $p-relay-1 up" >> "$STUB/world"
  echo "volume deploy_pg-data $p" >> "$STUB/world"
  echo "network deploy_swarm-internal $p" >> "$STUB/world"
  echo "network swarm-host -" >> "$STUB/world"
  echo "image swarm-agent:dev i9 -" >> "$STUB/world"
  echo "image docker.io/library/swarm-target-numbers:dev i9 -" >> "$STUB/world"
  echo "image $p-relay:latest i9 $p" >> "$STUB/world"
}
sed -i 's/^\(container s.*\) down$/\1 up/' "$STUB/world"
mkdir -p deploy/.local deploy/.secrets; echo "40.1 3.2 host" > deploy/.local/speed
echo "generated-secret" > deploy/.secrets/x
echo "AGENT_IMAGE=swarm-target-numbers:dev" > deploy/.env
[ ! -e "$STUB/gone" ] || sed -i "$(cat "$STUB/gone")" "$STUB/world"
[ ! -e "$STUB/tells" ] || echo "it is generated-secret"
if [ -e "$STUB/waits" ]; then echo > "$STUB/waiting"; /bin/sleep 20; fi
[ ! -e "$STUB/bad start" ]
"""
TASK = r"""#!/bin/bash
: "${STUB:=$HOME/stub}"
n=$(($(cat "$STUB/n" 2> /dev/null || echo 0) + 1)); echo $n > "$STUB/n"
echo "$TITLE $(head -1 "$BODY")" >> "$STUB/given"
echo "task 0a1b2c3d-0000-0000-0000-00000000000$n"
"""
STATUS = r"""#!/bin/bash
: "${STUB:=$HOME/stub}"
n="$(cat "$STUB/n")"
said="$(sed -n "${n}p" "$STUB/states")"
if [ "$TASK" ]; then
  printf 'state     %s, 5 s ago\npull      #2 %s\n' "${said%%|*}" "${said#*|}"
  echo "reason    the tests failed"
else
  word="$(grep -qs stopped "$STUB/world.was" && echo after || echo before)"
  if [ -e "$STUB/$word" ]; then echo "swarm    not running: seaweedfs — make start"
  else echo "swarm    all runs: the spine, Forgejo"; fi
  if [ "$word" = after ] && [ -e "$STUB/forgets" ]; then echo "no tasks"
  else echo "  0a1b2c3d  backend  merged  try 1"; fi
fi
"""
RESULTS = r"""#!/bin/bash
: "${STUB:=$HOME/stub}"
[ ! -e "$STUB/no change" ] || { git -C ../numbers branch swarm-integration; exit; }
cd ../numbers && git checkout -q -b swarm-integration && echo x > evenness.py && git add -A \
  && git commit -qm x && git checkout -q main
[ ! -e "$STUB/dirties" ] || echo x > left.txt
"""
MAKEFILE = """\
doctor: ; @echo fine; true
start: ; @./scripts/start.sh
add-repo: ; @[ -d "$(SRC)/.git" ] && echo "the swarm starts from $$(cat ~/stub/base)"
task: ; @TITLE='$(TITLE)' BODY='$(BODY)' ./scripts/task.sh
status: ; @TASK='$(TASK)' ./scripts/status.sh
results: ; @./scripts/results.sh
stop: ; @echo stopped > ~/stub/world.was; [ -e ~/stub/unstoppable ] || \
sed -i 's/^\\(container s.*\\) up$$/\\1 down/' ~/stub/world
"""


# another test's self-test runs on this machine too
PS = f"""#!/bin/bash
: "${{STUB:=$HOME/stub}}"
[ "$1" != -A ] || {{ cat "$STUB/processes" 2> /dev/null; exit 0; }}
exec {shutil.which("ps")} "$@"
"""


class Beside(Tree):
    """This checkout with the played product in it, and a first swarm that runs."""

    def __init__(self, tmp):
        super().__init__(tmp)
        links_apart(self)
        for name in ("selftest", "selftest_lib", "repos_lib", "source_lib"):
            shutil.copy2(f"{ROOT}/scripts/{name}.sh", self.dir / "scripts")
        for name in ("deploy/compose.yaml", "deploy/compose.ollama-host.yaml", ".env.example"):
            shutil.copy2(f"{ROOT}/{name}", self.dir / name)
        # this machine's memory is what a test says it is
        with open(self.dir / "scripts/selftest_lib.sh", "a") as f:
            f.write('free_gb() { cat "$STUB/free"; }\n')
        (self.stub / "free").write_text("99\n")
        (self.stub / "base").write_text("GREEN\n")
        (self.stub / "doctor").write_text("model: container — x; fits: y\n")
        (tmp / ".gitconfig").symlink_to("gitconfig")
        for name, text in (
            ("doctor", f'#!/bin/bash\n{HERE}cat "$STUB/doctor"\n'),
            ("start", START),
            ("task", TASK),
            ("status", STATUS),
            ("results", RESULTS),
        ):
            (self.dir / f"scripts/{name}.sh").unlink()
            (self.dir / f"scripts/{name}.sh").write_text(text)
            (self.dir / f"scripts/{name}.sh").chmod(0o755)
        (self.dir / "Makefile").write_text(MAKEFILE)
        (self.dir / "mk").mkdir()
        (self.dir / "mk/lane.mk").write_text("")
        (self.dir / "docs").mkdir()
        shutil.copy2(f"{ROOT}/docs/USER_GUIDE.md", self.dir / "docs")
        (self.dir / ".gitignore").write_text("deploy/.local/\ndeploy/.secrets/\n.env\n")
        for name, text in (("docker", WORLD), ("curl", CURL.replace("\n", "\n" + HERE, 1)),
                           ("ps", PS), ("sleep", "#!/bin/bash\n")):  # fmt: skip
            (self.stub / name).unlink(missing_ok=True)
            (self.stub / name).write_text(text)
            (self.stub / name).chmod(0o755)
        self.git(self.dir, "init", "-q", "-b", "main")
        self.git(self.dir, "add", "-A")
        self.git(self.dir, "commit", "-qm", "x")
        self.world = self.stub / "world"
        self.world.write_text(FIRST)
        self.states("merged|")
        (self.stub / "working_dir").write_text(f"{self.dir}/deploy\n")

    def states(self, *each):
        (self.stub / "states").write_text("\n".join(each) + "\n")

    def has(self, *words):
        for word in words:
            (self.stub / word).write_text("")

    def selftest(self, ok=True, **env):
        for name in ("n", "world.was"):
            (self.stub / name).unlink(missing_ok=True)
        r = subprocess.run(["bash", "scripts/selftest.sh"], cwd=self.dir, env=self.env | env,
                           capture_output=True, text=True, timeout=30)  # fmt: skip
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        return r.stdout + r.stderr

    def log(self):
        return (self.dir / "deploy/.local/logs/selftest.log").read_text()

    def result(self):
        return (self.dir / "deploy/.local/selftest/result").read_text()


@pytest.fixture
def beside(tmp_path):
    return Beside(tmp_path)


def test_it_walks_the_guide_and_leaves_what_was_there(beside):
    said = beside.selftest()
    assert said.rstrip().endswith("SELFTEST: PASS")
    assert beside.world.read_text() == FIRST
    for one in ("make doctor", "make start", "make add-repo SRC=../numbers", "make status",
                "make results", "make stop"):  # fmt: skip
        assert f"$ {one}\n" in said
    given = (beside.stub / "given").read_text()
    assert given == "Add evenness.py with a function is_even and its tests Add the file " \
        "evenness.py with a function `is_even(n: int) -> bool` that is true for\n"  # fmt: skip
    result = beside.result()
    assert (
        result.startswith("verdict PASS\ncommit ")
        and "\nspeed 40.1 prompt and 3.2 output" in result
    )
    assert "\nstep make start, " in result and "merged after 1 tries" in result
    # nothing but the log, the lists and the result stays, and the checkout is as it was
    assert sorted(os.listdir(beside.dir / "deploy/.local/selftest")) == [
        "after",
        "before",
        "result",
    ]
    assert beside.git(beside.dir, "status", "--porcelain") == ""


def test_what_this_shell_says_to_the_first_swarm_is_not_passed_on(beside):
    (beside.dir / "deploy/.env").write_text("FETCH_PROXY=http://p:1\nMODEL_TURNS=3\n")
    given = {name: "mine" for name in (
        "FORGEJO_REPO", "AGENT_IMAGE", "REPO", "SWARM_HOST_NET", "TARGET_BRANCH", "TARGET_COMMIT",
        "TASKS_MAX_AGE", "EMBED_MODEL", "COMPOSE_ENV_FILES", "COMPOSE_FILE", "COMPOSE_PROFILES",
        "SOME_NAME_OF_NEXT_YEAR")}  # fmt: skip
    beside.selftest(MAKEFLAGS="REPO=mine", COMPOSE_PROJECT_NAME="deploy",
                    DATABASE_URL="postgres://x", DOCKER_HOST="unix:///x.sock",
                    HTTPS_PROXY="http://q:1", **given)  # fmt: skip
    env = (beside.stub / "given-env").read_text()
    # what this machine and its runtime need
    assert "DOCKER_HOST=unix:///x.sock\n" in env and "HTTPS_PROXY=http://q:1\n" in env
    # and git does not take this checkout for the copy's own
    assert f"GIT_CEILING_DIRECTORIES={beside.dir}/deploy/.local/selftest\n" in env
    assert "mine" not in env and "deploy\n" not in env and "postgres://x" not in env
    assert "FETCH_PROXY=http://p:1\n" in env and "MODEL_TURNS" not in env
    # the model is the running one's
    assert "\nMODEL_SERVER=host\nMODEL_SERVER_HOST=" in env


def recording(where, tool):
    """The tool, which writes down its command line: what everybody on a machine can read."""
    real = shutil.which(tool)
    path = where / tool
    path.unlink(missing_ok=True)
    lines = where / f"{tool}.lines"
    path.write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >> "{lines}"\nexec {real} "$@"\n')
    path.chmod(0o755)
    return lines


def test_no_login_stands_on_a_command_line(beside):
    lines = recording(beside.stub, "env")
    login = {"HTTPS_PROXY": "http://jdoe:hunter22@proxy.example:3128", "DOCKER_AUTH_CONFIG": "aUtH"}
    beside.selftest(**login, **{"npm_config_//r/:_authToken": "t0ken"})
    given = (beside.stub / "given-env").read_text()
    assert "HTTPS_PROXY=http://jdoe:hunter22@" in given and "DOCKER_AUTH_CONFIG=aUtH\n" in given
    assert "t0ken" not in given
    said = lines.read_text()
    assert "bash -c make start" in said
    assert not [x for x in ("hunter22", "aUtH", "t0ken") if x in said]


def test_the_models_work_gets_three_tries(beside):
    beside.states("red|", "in review|red in full: test_x", "merged|")
    assert "SELFTEST: PASS" in beside.selftest()
    beside.states("red|", "declined|", "red|")
    said = beside.selftest(ok=False)
    assert (
        "SELFTEST: FAIL — nothing was merged in three tries, the last: red the tests failed" in said
    )
    assert "words of s1" in said and beside.world.read_text() == FIRST
    assert "verdict FAIL\nwhy nothing was merged" in beside.result()


def test_a_start_that_fails_is_taken_away_too(beside):
    (beside.stub / "bad start").write_text("")
    said = beside.selftest(ok=False)
    assert "SELFTEST: FAIL — make start failed" in said and beside.world.read_text() == FIRST
    # unless it is to be looked at; then the next run takes it away, or OFF=1
    said = beside.selftest(ok=False, KEEP="1")
    assert (
        "left as it is" in said
        and "container s1 swarm-selftest postgres" in beside.world.read_text()
    )
    left = beside.dir / "deploy/.local/selftest"
    assert (left / "swarm").exists() and "selftest-lock" not in beside.world.read_text()
    assert "nothing of the second swarm is left" in beside.selftest(OFF="1")
    assert beside.world.read_text() == FIRST and not (left / "swarm").exists()
    beside.selftest(ok=False, KEEP="1")
    (beside.stub / "bad start").unlink()
    assert "SELFTEST: PASS" in beside.selftest() and beside.world.read_text() == FIRST


def test_a_build_that_goes_on_leaves_no_image(beside):
    """One image does not build: the two others would come after the end, and stay."""
    (beside.dir / "scripts/start.sh").write_text(open(f"{ROOT}/scripts/start.sh").read())
    build = """\
if [ "$1" = build ]; then
  case "$*" in *Containerfile.agent*) exit 1 ;; esac
  /bin/sleep 3; while [ "$1" != -t ]; do shift; done; echo "image $2 i9 -" >> "$STUB/world"; exit
fi
"""
    docker = beside.stub / "docker"
    docker.write_text(docker.read_text().replace('w="$STUB/world"\n', 'w="$STUB/world"\n' + build))
    beside.git(beside.dir, "commit", "-qam", "the real one")
    said = beside.selftest(ok=False)
    assert "the image swarm-agent:selftest does not build" in said, said
    time.sleep(4)
    assert beside.world.read_text() == FIRST


def test_it_fails_when_something_that_was_there_is_gone(beside):
    (beside.stub / "gone").write_text("/^volume deploy_pg-data /d")
    said = beside.selftest(ok=False)
    assert "volume deploy_pg-data\n" in said and "something of this machine is gone" in said
    for one in ("container /other-web-1", "container /deploy-ollama-1", "network swarm-host",
                "image postgres:16",
                "network swarm-selftest-lab"):  # fmt: skip
        beside.world.write_text(FIRST)
        kind, name = one.replace("/", "").split()
        (beside.stub / "gone").write_text(f"/^{kind} .*{name}/d;/^{kind} {name}/d")
        said = beside.selftest(ok=False)
        assert f"any more:\n{one}" in said and "do not now" not in said, one
    # a container of a single command goes by itself; another project's stops; and `make
    # start` here, or a build of the user's, makes an image anew
    for change in ("/ once /d", "/ a3 /s/up/down/", "s/^\\(image .*\\) i\\([12]\\) /\\1 j\\2 /"):
        beside.world.write_text(FIRST)
        (beside.stub / "gone").write_text(change)
        assert "SELFTEST: PASS" in beside.selftest(), change
        assert "is there, and what ran of the swarm here runs" in beside.log()


def test_it_fails_when_a_part_of_the_first_swarm_has_stopped(beside):
    """The kernel takes the model server, where the machine is too small for two."""
    (beside.stub / "gone").write_text("/ a2 /s/up/down/")
    said = beside.selftest(ok=False)
    assert "do not now (make start brings them back):\n/deploy-ollama-1\n" in said
    assert "a part of the swarm here has stopped meanwhile" in said and "is there, and" not in said


def test_what_cannot_be_listed_is_not_as_it_was(beside):
    beside.has("blind")
    said = beside.selftest(ok=False)
    assert "what is on this machine could not be listed" in said and "$ make" not in said


@pytest.mark.parametrize("how", ["HUP", "TERM", "INT", "closed"])
def test_what_ends_it_takes_the_second_swarm_away(beside, how):
    """A terminal that closes, a session that breaks off, a job that is cancelled."""
    beside.has("waits")
    run = subprocess.Popen(["bash", "scripts/selftest.sh"], cwd=beside.dir, env=beside.env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           start_new_session=True,
                           # a shell takes INT from what it runs behind itself, these tests say
                           preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
                           )  # fmt: skip
    for _ in range(200):
        if (beside.stub / "waiting").exists():
            break
        time.sleep(0.05)
    assert "container s1 swarm-selftest postgres" in beside.world.read_text()
    assert "verdict UNFINISHED\nwhy it runs, or it was killed\n" in beside.result()
    run.stdout.close()  # nobody reads any more
    os.killpg(run.pid, getattr(signal, "SIGHUP" if how == "closed" else f"SIG{how}"))
    for _ in range(200):  # and once more, while it takes things away
        if (beside.stub / "ending").exists():
            break
        time.sleep(0.05)
    os.killpg(run.pid, signal.SIGTERM)
    assert run.wait(20) == 1
    assert beside.world.read_text() == FIRST
    assert "verdict FAIL\nwhy " in beside.result()
    assert beside.log().rstrip().splitlines()[-1].startswith("SELFTEST: FAIL — ")


def test_an_end_that_nobody_wrote_takes_it_away_too(beside):
    with open(beside.dir / "scripts/selftest_lib.sh", "a") as f:
        f.write('second_compose() { "$RUNTIME" volume create x; exit 3; }\n')
    assert "SELFTEST: FAIL — ended before its end" in beside.selftest(ok=False)
    left = beside.dir / "deploy/.local/selftest"
    assert not (left / "swarm").exists() and "selftest-lock" not in beside.world.read_text()


def test_in_a_hook_or_an_alias_of_git_it_leaves_this_branch_alone(beside):
    """git tells what it calls which repository it is in: the sample's commit went there."""
    before = beside.git(beside.dir, "log", "--format=%H", "--all")
    git = f"{beside.dir}/.git"
    beside.selftest(GIT_DIR=git, GIT_WORK_TREE=str(beside.dir), GIT_INDEX_FILE=f"{git}/index",
                    GIT_PREFIX="")  # fmt: skip
    assert beside.git(beside.dir, "log", "--format=%H", "--all") == before
    assert beside.git(beside.dir, "status", "--porcelain") == ""


def test_what_the_walk_looks_at(beside):
    for word, said in (
        ("bad change", "the sample's tests do not pass with the change"),
        ("no change", "the change is not on swarm-integration"),
        ("dirties", "make results changed the checkout"),
        ("unstoppable", "something of it still runs after make stop"),
        ("forgets", "the task is forgotten after stop and start"),
        ("before", "make status says that a part of the swarm does not run"),
        ("after", "make status says that a part of the swarm does not run"),
    ):
        beside.has(word)
        assert f"SELFTEST: FAIL — {said}" in beside.selftest(ok=False), word
        (beside.stub / word).unlink()
        assert beside.world.read_text() == FIRST
    (beside.stub / "base").write_text("RED\n")
    assert "the sample's own checks are not green" in beside.selftest(ok=False)


def test_it_fails_when_it_cannot_be_taken_away_or_tells_a_secret(beside):
    (beside.stub / "stuck").write_text("")
    assert "the second swarm could not be taken away" in beside.selftest(ok=False)
    (beside.stub / "stuck").unlink()
    (beside.stub / "tells").write_text("")
    assert "FAIL — a secret is in the log" in beside.selftest(ok=False)


def test_it_does_not_start(beside):
    (beside.stub / "busy").write_text("2\n")
    assert "2 task(s) are under way" in beside.selftest(ok=False)
    (beside.stub / "busy").unlink()
    # another one, of whatever checkout on this machine, and it has no container yet
    world = FIRST + "image swarm-agent:selftest i9 -\nvolume swarm-selftest-lock -\n"
    for env in ({}, {"OFF": "1"}):
        beside.world.write_text(world)
        (beside.stub / "holder").write_text(f"{os.getpid()} /srv/an other/swarm\n")
        said = beside.selftest(ok=False, **env)
        assert f"another self-test runs: process {os.getpid()}, in /srv/an other/swarm." in said
        assert "docker volume rm swarm-selftest-lock" in said and beside.world.read_text() == world
    # one that was killed
    (beside.stub / "holder").write_text("999999999 /srv/an other/swarm\n")
    assert "SELFTEST: PASS" in beside.selftest() and beside.world.read_text() == FIRST
    # and whose `make start` goes on building without it
    for building in (
        "docker build -f deploy/Containerfile.agent -t swarm-agent:selftest .",
        "/usr/bin/docker compose -p swarm-selftest -f deploy/compose.yaml up -d",
    ):
        (beside.stub / "processes").write_text(f"init\n{building}\nvi swarm-selftest.md\n")
        for env in ({}, {"OFF": "1"}):
            said = beside.selftest(ok=False, **env)
            assert f"what it had begun still works: {building}" in said, said
            assert "nothing of the second swarm is left" not in said
    # a build that ends while the rest is taken away has left its image
    beside.world.write_text(FIRST + "image swarm-agent:selftest i9 -\n")
    (beside.stub / "processes").write_text(f"init\n{building}\n")
    docker = (beside.stub / "docker").read_text()
    ends = '#!/usr/bin/env bash\ncase "$*" in image\\ rm*) rm -f "$STUB/processes" ;; esac\n'
    (beside.stub / "docker").write_text(ends + docker)
    assert "what it had begun still works" in beside.selftest(ok=False, OFF="1")
    (beside.stub / "docker").write_text(docker)
    (beside.stub / "processes").write_text("init\nvi swarm-selftest.md\ndocker build -t x:y .\n")
    assert "nothing of the second swarm is left" in beside.selftest(OFF="1")
    beside.has("no lock")
    (beside.stub / "docker").write_text(
        (beside.stub / "docker").read_text().replace("*swarm-selftest-lock) grep", "*nothing) grep")
    )
    assert "by which only one self-test runs at a time, could not" in beside.selftest(ok=False)


def test_who_tidies_up_meanwhile_takes_nothing_from_it(beside):
    """`make clean`, which doctor names when the disk is short: the lock is a volume that no
    container uses."""
    shutil.copy2(f"{ROOT}/scripts/clean.sh", beside.dir / "scripts")
    r = subprocess.run(["bash", "scripts/clean.sh"], cwd=beside.dir, capture_output=True, text=True,
                       env=beside.env | {"COMPOSE_PROJECT_NAME": "other"})  # fmt: skip
    assert "removed swarm-selftest-notes" in r.stdout, r.stdout + r.stderr
    beside.world.write_text(FIRST + "volume swarm-selftest-lock -\n")
    r = subprocess.run(["bash", "scripts/clean.sh"], cwd=beside.dir, capture_output=True, text=True,
                       env=beside.env)  # fmt: skip
    assert "removed swarm-selftest-notes" in r.stdout
    assert "volume swarm-selftest-lock" in beside.world.read_text()
    # and one that was removed by its name is no loss
    beside.world.write_text(FIRST)
    (beside.stub / "gone").write_text("/^volume swarm-selftest-lock/d\n")
    assert "SELFTEST: PASS" in beside.selftest()


def test_the_memory_it_needs(beside):
    """The model takes 8 GB more where nobody has loaded it."""
    (beside.stub / "free").write_text("5\n")
    said = beside.selftest(ok=False)
    assert "5 GB of memory are free, and 11 are needed: 3 for the second swarm, 8 for the" in said
    assert "$ make" not in said and beside.world.read_text() == FIRST
    says = '{"models":[{"name":"x"}]}'
    (beside.stub / "curl").write_text(
        f'#!/bin/bash\ncase "$*" in */api/ps) echo \'{says}\' ;; esac\n')  # fmt: skip
    assert "SELFTEST: PASS" in beside.selftest()
    (beside.stub / "free").write_text("2\n")
    assert "2 GB of memory are free, and 3 are needed" in beside.selftest(ok=False)
    # what an earlier one left has some of it: it goes first
    beside.world.write_text(FIRST + "container z swarm-selftest postgres x up\n")
    beside.selftest(ok=False)
    assert beside.world.read_text() == FIRST


def test_an_archive_without_git_keeps_this_machines_keys(beside):
    shutil.rmtree(beside.dir / ".git")
    for name in (".env", "deploy/.env"):
        (beside.dir / name).write_text("SOME_KEY=my-own-key\n")
    said = beside.selftest(KEEP="1")
    assert "commit none" in said
    tree = beside.dir / "deploy/.local/selftest"
    assert (tree / "swarm/scripts/start.sh").exists()
    found = subprocess.run(["grep", "-rl", "my-own-key", str(tree)], capture_output=True).stdout
    assert found == b""


def test_a_name_it_does_not_know_stops_it_before_anything_starts(beside):
    (beside.dir / "scripts/new.sh").write_text('docker ps --filter "name=deploy"\n')
    beside.git(beside.dir, "add", "-A")
    beside.git(beside.dir, "commit", "-qm", "another lane's")
    said = beside.selftest(ok=False)
    assert 'scripts/new.sh:1:docker ps --filter "name=deploy"' in said
    assert "Nothing was started" in said and "$ make" not in said


def test_without_a_model_server_the_models_stay(beside):
    beside.world.write_text("network bridge -\n")
    said = beside.selftest()
    assert "the models it pulls stay here, in the volume deploy_ollama" in said
    assert beside.world.read_text() == "network bridge -\nvolume deploy_ollama deploy\n"
    assert "MODEL_SERVER" not in (beside.stub / "given-env").read_text()


def test_the_machines_own_ollama_is_found_where_nothing_was_started(beside):
    """`make start` would take it; the copy looks for it on another port."""
    beside.world.write_text("network bridge -\n")
    (beside.stub / "doctor").write_text("model: host — an Ollama runs on this machine; fits: x\n")
    beside.selftest()
    env = (beside.stub / "given-env").read_text()
    assert "\nMODEL_SERVER=host\n" in env and "\nOLLAMA_API_BASE=http://localhost:11434\n" in env
    assert beside.world.read_text() == "network bridge -\n"  # no volume for models


# --- the report -----------------------------------------------------------------------------


PEM = """\
A_KEY="-----BEGIN KEY-----
MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcw
cmV0S2V5VGFpbA==
-----END KEY-----"
"""


@pytest.fixture
def told(beside):
    """`make report`: with a deploy/.env, a last result, an environment."""
    for name in ("report", "images"):
        shutil.copy2(f"{ROOT}/scripts/{name}.sh", beside.dir / "scripts")
    for name in ("pyproject.toml", "deploy/models.lock"):
        shutil.copy2(f"{ROOT}/{name}", beside.dir / name)
    shutil.copy2(f"{ROOT}/scripts/doctor.sh", beside.dir / "scripts/with_addresses.sh")
    local = beside.dir / "deploy/.local"
    (local / "selftest").mkdir(parents=True)

    def report(env="", result="", doctor="", ok=True, **more):
        (beside.dir / "deploy/.env").write_text(env)
        (local / "selftest/result").write_text(result + "\n")
        (beside.stub / "doctor").write_text(doctor + "\n")
        r = subprocess.run(["bash", "scripts/report.sh"], cwd=beside.dir, env=beside.env | more,
                           capture_output=True, text=True, timeout=60)  # fmt: skip
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        return (local / "report.txt").read_text()

    report.beside, report.local = beside, local
    return report


def test_the_report_tells_the_machine_and_no_secret(told):
    (told.local / "repos").mkdir()
    (told.local / "repos/acme-billing").write_text("/home/x/acme-billing\n")
    (told.local / "speed").write_text("45.3 4.0 container\n")
    said = told(
        "FORGEJO_REPO=acme-billing # make start\n"
        "AGENT_IMAGE=swarm-target-acme-billing:dev # make start\n"
        "OPENAI_API_KEY='sk-ant-0123456789'\nMY_OWN_THING=1\n",
        "verdict FAIL\nwhy acme-billing told s3cret-value and ghp_0123456789ab "
        "of key-in-the-environment and pass word",
        "ok       git",
        API_KEY_X="key-in-the-environment", SOME_PASSWORD="pass word",
    )  # fmt: skip
    for part in ("== the system", "== versions", "swarm 4.", "commit ", "== make doctor",
                 "ok       git\n", "== what runs",
                 "measured: 45.3 prompt and 4.0 output tokens a second (container)",
                 "FORGEJO_REPO (written by make start)\n", "\nOPENAI_API_KEY\n", "verdict FAIL",
                 "\nand 1 that it does not know\n",
                 "why [#3] told [#1] and [#1] of [#1] and [#1]\n"):  # fmt: skip
        assert part in said, part
    for part in ("s3cret-value", "ghp_", "sk-ant", "acme", "key-in", "MY_OWN_THING",
                 str(told.beside.dir), str(told.beside.tmp), os.uname().nodename):  # fmt: skip
        assert part not in said, part


def test_every_part_of_a_secret_is_left_out(told):
    said = told(PEM + 'BLOB="the-first-of-it\nthe-second-of-it"\n'
                'B_PASSWORD="correct horse battery" # mine\nexport C_TOKEN = abc12\n',
                "why correct horse battery, horsebattery, a battery and abc12, xabc12",
                "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcw and cmV0S2V5VGFpbA== the-first-of-it, "
                "the-second-of-it")  # fmt: skip
    assert (
        "why [#1], horse[#1], a [#1] and [#1], xabc12" in said
        and "\n[#1] and [#1] [#1], [#1]\n" in said
    )
    assert "\nA_KEY" not in said and "cmV0S2V5VGFpbA" not in said and "horse battery" not in said
    assert "\nand 5 that it does not know\n" in said  # the last line of the key among them


def test_a_name_in_small_letters_is_a_secrets_too(told):
    said = told("github_token=abcd1234efgh\n", "why it said abcd1234efgh and zyxw9876vuts",
                openai_api_key="zyxw9876vuts")  # fmt: skip
    assert "why it said [#1] and [#1]\n" in said


def test_no_secret_stands_on_a_command_line(told):
    lines = [recording(told.beside.stub, tool) for tool in ("grep", "awk", "sed")]
    told("OPENAI_API_KEY=sk-from-dotenv-1234\nMY_AUTH=server\n", GITHUB_TOKEN="ghp_FROMTHESHELL")
    for file in lines:
        said = file.read_text()
        assert not [x for x in ("sk-from", "ghp_FROM", "s3cret-value") if x in said], file


def test_the_registry_of_a_company_is_left_out(told):
    said = told(doctor="DIFFERENT IMAGE: nats:2.12.15 is registry.acme.example/mirror/nats@sha256:"
                "00aa , recorded is sha256:0764\nis localhost:5000/acme/x:3 and "
                "ghcr.io/astral-sh/uv:0.11.33\nscripts/a.sh:3: ./b/c.sh:4: deploy/.env:7: "
                "~/acme.d/x: docs/a.b/c:2")  # fmt: skip
    assert "nats:2.12.15 is [#4]@sha256:00aa , recorded is sha256:0764\n" in said
    assert "\nis [#4]:3 and ghcr.io/astral-sh/uv:0.11.33\n" in said
    assert "scripts/a.sh:3: ./b/c.sh:4: deploy/.env:7: ~/acme.d/x: docs/a.b/c:2\n" in said
    # also in a corner of its own of a public one; and podman writes that one's name out
    for name, seen in (("ghcr.io/acme-corp/billing/nats", "[#4]"), ("acmecorp/nats", "[#4]"),
                       ("docker.io/acmecorp/nats", "[#4]"), ("nats", "nats"),
                       ("docker.io/library/nats", "docker.io/library/nats"),
                       ("docker.io/valkey/valkey", "docker.io/valkey/valkey"),
                       ("pgvector/pgvector", "pgvector/pgvector")):  # fmt: skip
        said = told(doctor=f"DIFFERENT IMAGE: x:1 is {name}@sha256:00aa , recorded is sha256:07")
        assert f"x:1 is {seen}@sha256:00aa , recorded is sha256:07\n" in said, name


def test_a_dummy_is_no_secret(told):
    """What people write where a key is asked for: the words of this repository."""
    said = told("OPENAI_API_KEY=ollama\nDB_PASSWORD=secret\nMY_AUTH=server\n",
                "why the ollama server has no secret", USER="swarm")  # fmt: skip
    assert "why the ollama server has no secret\n" in said and "\nswarm 4." in said


@pytest.mark.parametrize("proxy", ["http://webproxy-acme:8080", "http://proxy.acme.example",
                                   "socks5h://proxy.acme.example:1080", "http://[fd00:acme::1]:3128",
                                   "proxy_a.acme.example:3128"])  # fmt: skip
def test_no_address_of_anybodys_own(told, proxy):
    hints = "https://docs.docker.com/compose/install/ and http://me:pw@localhost:11434/api/tags"
    said = told(f"FETCH_PROXY={proxy}\n", "why it asked https://u:p@git.acme.example/x",
                f"ok       9 of 9 answer through {proxy}\n{hints}")  # fmt: skip
    assert "acme" not in said and "answer through " in said and "asked https://[#4]/x" in said
    assert "u:p" not in said and hints.replace("me:pw@", "") in said


def test_the_folder_of_another_checkout_is_left_out(told):
    (told.beside.stub / "working_dir").write_text("/srv/acme/other-swarm/deploy\n")
    said = told(doctor="missing  the swarm of another checkout: /srv/acme/other-swarm/deploy")
    assert "another checkout: [#6]/deploy\n" in said and "acme" not in said


def test_the_user_is_not_named(told):
    who = told.beside.stub / "id"
    who.unlink(missing_ok=True)
    who.write_text("#!/bin/bash\necho jdoe\n")
    who.chmod(0o755)
    said = told(doctor="usermod jdoe, jdoes, /home/jdoe")
    assert "usermod [#2], jdoes, /home/[#2]\n" in said


def test_a_secret_that_nothing_hid_stops_the_report(told):
    """The last look: here at what `clean` does not do."""
    script = told.beside.dir / "scripts/report.sh"
    text = script.read_text()
    assert text.count("| clean > ") == 1
    script.write_text(text.replace("| clean > ", "| cat > "))
    (told.local / "report.txt").write_text("the one before\n")
    assert told("", "why s3cret-value", ok=False) == "the one before\n"
