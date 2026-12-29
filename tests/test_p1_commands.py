"""Product round P1: the user's seven commands. Each runs in a tree of its own with a
stub container runtime and a PATH that holds only what the charter allows a user's
machine; what they do to a real runtime is proven live (docs/loop/product-evidence.tsv).
"""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COMMANDS = ("doctor", "start", "add-repo", "task", "status", "results", "stop")
SCRIPTS = ("doctor", "start", "add_repo", "task", "status", "results", "stop", "help",
           "product_lib", "dotenv_value", "runtime_inputs", "forgejo_gates", "forgejo_setup",
           "forgejo_provision", "register_schemas", "bootstrap", "target_build", "jq")  # fmt: skip
# git, make, bash, curl, and what every Linux and macOS has (POSIX and coreutils)
TOOLS = """git make bash curl sh env cat cp mv rm mkdir rmdir ln chmod ls touch head tail wc sort
uniq tr cut tee seq sleep date dirname basename mktemp od printf test true false expr id uname pwd
df du cmp diff comm paste stat cksum sed awk grep find xargs tar gzip ps kill""".split()
# answers of the runtime: $STUB/state holds a word a line
DOCKER = r"""#!/bin/bash
echo "$*" >> "$STUB/calls"
is() { grep -qx "$1" "$STUB/state"; }
case "$*" in
  info) is down && exit 1; echo "Runtimes: runc" ;;
  *MemTotal*) is small && echo 4000000000 || echo 32000000000 ;;
  *DockerRootDir*) is desktop && echo /only/in/the/vm || echo / ;;
  --version) echo "Docker version 29.9.3" ;;
  "compose version --short") is old && echo 2.10.0 || echo 5.7.1 ;;
  "buildx version") ;;
  "images -q") echo 123 ;;
  "image inspect"*) is empty && exit 1; exit 0 ;;
  "volume inspect"*) is empty && exit 1; exit 0 ;;
  *--gpus*) is gpu && echo 24500 ;;
  "ps -aq"*) is other && echo 9; exit 0 ;;
  inspect*working_dir*) echo /elsewhere/deploy ;;
  "ps -q"*service=*) all="$*" name="${all##*service=}"; is "up ${name%% *}" && echo 1; exit 0 ;;
  "ps -q"*) grep -q "^up" "$STUB/state" && echo 1; exit 0 ;;
  exec*psql*) is busy && echo 2 || echo 0 ;;
  run*new_task*)
    printf 'title %s\nrole %s\n' "$TASK_TITLE" "$TASK_ROLE" >> "$STUB/calls"
    cat >> "$STUB/calls"
    echo "task 0a1b2c3d-0000-0000-0000-000000000000"; echo "issue http://localhost:3000/x" ;;
  run*forgejo_admin.py\ repo*) is there && echo "exists $(cat "$STUB/sha")" || echo missing ;;
  run*swarm_status.py\ checking*) if is "in review"; then echo -n "#3"; fi ;;
  run*profile_init*) cat > /dev/null; printf '# nothing\n\n[protected]\npaths = []\n' ;;
  run*) cat > /dev/null 2>&1; echo "(from the image)" ;;
esac
"""
CURL = r"""#!/bin/bash
case "$*" in
  --version) echo "curl 8.5.0 (x)" ;;
  *11434*) grep -qx ollama "$STUB/state" ;;
  *registry.ollama.ai*) ! grep -qx "no models" "$STUB/state" ;;
esac
"""
SPINE = "up postgres\nup openbao\nup forgejo\nup relay\nup agent-backend\n"


class Tree:
    def __init__(self, tmp):
        self.dir, self.stub, self.tmp = tmp / "swarm", tmp / "stub", tmp
        self.stub.mkdir()
        (self.dir / "scripts").mkdir(parents=True)
        (self.dir / "deploy/.secrets").mkdir(parents=True)
        (self.dir / "agent").mkdir()
        for name in SCRIPTS:
            shutil.copy2(f"{ROOT}/scripts/{name}.sh", self.dir / "scripts")
        for name in ("Makefile", "agent/capacity.py", "deploy/images.lock"):
            shutil.copy2(f"{ROOT}/{name}", self.dir / name)
        # this machine may run the swarm itself: its ports are what a test says they are
        with open(self.dir / "scripts/product_lib.sh", "a") as f:
            f.write('reach() { grep -qx "port $1" "$STUB/state"; }\n')
        for tool in TOOLS:
            real = shutil.which(tool, path="/usr/bin:/bin")
            assert real, tool
            (self.stub / tool).symlink_to(real)
        for name, text in (("docker", DOCKER), ("curl", CURL)):
            (self.stub / name).unlink(missing_ok=True)
            (self.stub / name).write_text(text)
            (self.stub / name).chmod(0o755)
        for name in ("swarm-admin", "swarm-bot"):
            (self.dir / f"deploy/.secrets/{name}.token").write_text("s3cret-value\n")
        self.state("")
        self.env = {"PATH": str(self.stub), "HOME": str(tmp), "STUB": str(self.stub),
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": str(tmp / "gitconfig")}  # fmt: skip
        (tmp / "gitconfig").write_text("[user]\nname = u\nemail = u@example.invalid\n")

    def state(self, words):
        (self.stub / "state").write_text(words)
        (self.stub / "calls").write_text("")

    def calls(self):
        return (self.stub / "calls").read_text()

    def make(self, *args, **env):
        return subprocess.run(["make", "-s", *args], cwd=self.dir, env=self.env | env, text=True,
                              capture_output=True, timeout=60)  # fmt: skip

    def refused(self, *args):
        r = self.make(*args)
        assert r.returncode != 0, r.stdout
        return r.stderr

    def bash(self, code):
        r = subprocess.run(["bash", "-c", f". scripts/product_lib.sh; {code}"], cwd=self.dir,
                           env=self.env, text=True, capture_output=True)  # fmt: skip
        assert r.returncode == 0, r.stderr
        return r.stdout

    def git(self, where, *args):
        return subprocess.run(["git", *args], cwd=where, env=self.env, text=True, check=True,
                              capture_output=True).stdout.strip()  # fmt: skip

    def repo(self, name="app"):
        path = self.tmp / name
        path.mkdir()
        (path / "a.txt").write_text("a\n")
        self.git(path, "init", "-q", "-b", "main")
        self.git(path, "add", "-A")
        self.git(path, "commit", "-qm", "a")
        return path


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def listing(path):
    """Every file with its content and time: what must not change."""
    return {str(p): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"")
            for p in sorted(path.rglob("*"))}  # fmt: skip


# --- help --------------------------------------------------------------------------------


def test_help_shows_the_seven_first_and_hides_nothing(tree):
    out = tree.make("help").stdout
    named = re.findall(r"^ +make ([a-z-]+)", out, re.M)
    assert tuple(named) == COMMANDS
    targets = set(
        re.findall(r"^([a-z][a-z0-9-]*):.*## ", (tree.dir / "Makefile").read_text(), re.M)
    )
    assert targets - {"help"} <= set(re.findall(r"^ +(?:make )?([a-z][a-z0-9-]+)", out, re.M))


def test_no_command_needs_a_newer_bash_than_a_mac_has():
    for name in SCRIPTS:
        text = open(f"{ROOT}/scripts/{name}.sh").read()
        code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
        found = re.search(
            r"mapfile|readarray|declare -A|\$\{\w+(\^\^|,,)|&>>|sed -i|local -n", code
        )
        assert not found, (name, found)


# --- doctor ------------------------------------------------------------------------------


def test_doctor_on_a_machine_that_has_everything(tree):
    before = listing(tree.dir)
    r = tree.make("doctor")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "missing " not in r.stdout.replace("nothing missing", "")
    assert "model: container" in r.stdout and "  MODEL_SERVER=container\n" in r.stdout
    assert listing(tree.dir) == before  # changes nothing
    asked = tree.calls()
    assert not re.search(r"^(pull|build |compose .*up|rm|network create)", asked, re.M)


@pytest.mark.parametrize("state,says,fix", [
    ("down", "docker is installed but does not answer", "sudo systemctl start docker"),
    ("small", "memory: 4 GB", "give the runtime more"),
    ("old", "compose 2.24 or newer (here: 2.10.0)", "docs.docker.com/compose"),
    ("other", "another checkout uses this machine: /elsewhere/deploy", "make -C '/elsewhere' stop"),
    ("no models", "do not answer: registry.ollama.ai", "docs/USER_GUIDE.md"),
])  # fmt: skip
def test_doctor_names_what_is_missing_and_the_fix(tree, state, says, fix):
    tree.state(state + "\n")
    r = tree.make("doctor")
    assert r.returncode != 0
    at = r.stdout.index(says)
    line, repair = r.stdout[: at + len(says)].splitlines()[-1], r.stdout[at:].splitlines()[1]
    assert line.startswith("missing ") and repair.strip().startswith("->") and fix in repair


def test_doctor_without_a_runtime(tree):
    (tree.stub / "docker").unlink()
    r = tree.make("doctor")
    assert r.returncode != 0 and "missing  a container runtime" in r.stdout


def test_doctor_finds_where_the_model_can_run(tree):
    smi = tree.stub / "nvidia-smi"
    smi.write_text("#!/bin/bash\necho 'GPU 0: a card'\n")
    smi.chmod(0o755)
    tree.state("gpu\n")
    out = tree.make("doctor").stdout
    assert "model: container-nvidia" in out and "24500 MB free" in out
    assert "fits: 9b-q4 9b-bf16 35b-q4" in out  # agent/capacity.py's own table
    tree.state("")  # a card no container can use
    out = tree.make("doctor").stdout
    assert "model: container —" in out and "Container Toolkit" in out
    smi.unlink()
    tree.state("ollama\n")
    assert "model: host" in tree.make("doctor").stdout
    assert "you chose it" in tree.make("doctor", MODEL_SERVER="container").stdout


def test_a_port_another_program_has(tree):
    tree.state("port 8333\nport 5432\nup postgres\n")
    r = tree.make("doctor")
    assert r.returncode != 0
    assert "missing  ports in use by another program: 8333 (SeaweedFS)\n" in r.stdout


def test_reach_tells_a_port_that_listens():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        ask = ["bash", "-c", f". scripts/product_lib.sh; reach {port}"]
        assert subprocess.run(ask, cwd=ROOT).returncode != 0
        s.listen(1)
        assert subprocess.run(ask, cwd=ROOT).returncode == 0


# --- settings ----------------------------------------------------------------------------


def test_a_value_the_user_set_is_never_overwritten(tree):
    env = tree.dir / "deploy/.env"
    env.write_text("MODEL_SERVER=host\nexport TASK_TIMEOUT_S = 99")
    tree.bash("add_setting MODEL_SERVER container; add_setting TASK_TIMEOUT_S 1; add_setting A 1")
    assert env.read_text() == "MODEL_SERVER=host\nexport TASK_TIMEOUT_S = 99\nA=1 # make start\n"
    assert tree.bash("ours MODEL_SERVER || echo no; ours A && echo yes; ours NEW && echo yes") \
        == "no\nyes\nyes\n"  # fmt: skip
    tree.bash("put_setting A 2; put_setting A 2; put_setting MODEL_SERVER container")
    now = "export TASK_TIMEOUT_S = 99\nA=2 # make start\nMODEL_SERVER=container # make start\n"
    assert env.read_text() == now


def test_what_the_shell_says_is_remembered_and_the_file_keeps_its_mode(tree):
    env = tree.dir / "deploy/.env"
    env.write_text("SWARM_LOCAL_CI=0\nMODEL_TURNS=\n")
    env.chmod(0o600)
    tree.bash("MODEL_SERVER=host; SWARM_LOCAL_CI=1; keep_setting MODEL_SERVER; keep_setting "
              "SWARM_LOCAL_CI; keep_setting HOSTPORTS; add_setting MODEL_TURNS 1")  # fmt: skip
    text = env.read_text()
    assert "MODEL_SERVER=host # make start\n" in text and "SWARM_LOCAL_CI=0\n" in text
    assert "SWARM_LOCAL_CI=1" not in text and "HOSTPORTS" not in text
    assert tree.bash("env_value MODEL_TURNS") == "1"  # an empty value is no choice
    assert env.stat().st_mode & 0o777 == 0o600


def test_a_password_in_the_proxy_is_refused_and_not_repeated(tree):
    r = tree.make("doctor", "FETCH_PROXY=http://me:pw-1234@proxy:1")
    assert r.returncode != 0 and "FETCH_PROXY has a user or a password" in r.stdout
    r2 = subprocess.run(["scripts/runtime_inputs.sh", "build"], cwd=tree.dir, text=True,
                        env=tree.env | {"FETCH_PROXY": "http://me:pw-1234@proxy:1"},
                        capture_output=True)  # fmt: skip
    assert r2.returncode != 0 and "none is taken" in r2.stderr
    assert "pw-1234" not in r.stdout + r.stderr + r2.stdout + r2.stderr


def test_doctor_asks_as_a_build_will_not_as_this_shell_can(tree):
    text = CURL.replace("case", 'echo "$HTTPS_PROXY $SSL_CERT_FILE" >> "$STUB/proxy"\ncase', 1)
    (tree.stub / "curl").write_text(text)
    tree.make("doctor", HTTPS_PROXY="http://p:1", SSL_CERT_FILE="/ca.pem")
    asked = (tree.stub / "proxy").read_text().splitlines()
    assert asked.count(" ") >= 9  # the nine sources, without them


def test_start_stops_where_doctor_finds_something_missing(tree):
    tree.state("small\n")
    r = tree.make("start")
    assert r.returncode != 0 and "memory: 4 GB" in r.stdout
    assert not (tree.dir / "deploy/.env").exists() and "build -f" not in tree.calls()


@pytest.mark.parametrize("prompt,output,limit", [
    (1000, 60, None), (40, 3.2, 3600), (20, 0.9, 7200), (0, 0, 7200),
])  # fmt: skip
def test_time_limits_fit_what_was_measured(tree, prompt, output, limit):
    text = (tree.dir / "scripts/start.sh").read_text()
    rule = text[text.index('run="$(awk') : text.index("# --- the local check, the relay")]
    tree.bash(f"prompt={prompt} output={output}; {rule}\n:")
    env = tree.dir / "deploy/.env"
    if limit is None:
        assert not env.exists()  # the defaults in the code stay
    else:
        assert f"TASK_TIMEOUT_S={limit} " in env.read_text()
        assert f"MAX_TASK_WALL_S={2 * limit} " in env.read_text()


def test_start_never_makes_a_users_repository_out_of_the_sample(tree):
    """Forgejo's volume is gone, deploy/ is not: back to the sample, and it says so."""
    text = (tree.dir / "scripts/start.sh").read_text()
    part = text[text.index("# --- Forgejo -") : text.index('case "$(chosen AGENT_IMAGE)" in')]
    env = tree.dir / "deploy/.env"
    calls = tree.stub / "provision"
    (tree.dir / "scripts/forgejo_provision.sh").write_text(
        f'#!/bin/bash\necho "$FORGEJO_REPO ${{FORGEJO_SEED:-1}}" >> {calls}\n'
        '[ "${FORGEJO_SEED:-1}" = 1 ] || exit $(cat "$STUB/rc")\n'
    )
    (tree.dir / "deploy/.local/repos").mkdir(parents=True)

    def run(rc):
        env.write_text("FORGEJO_REPO=app # make start\nAGENT_IMAGE=swarm-target-app:dev\n")
        (tree.dir / "deploy/.local/repos/app").write_text("/home/u/app\n")
        (tree.stub / "rc").write_text(rc)
        calls.write_text("")
        code = f"set -u; ME=start; . scripts/product_lib.sh; mkdir -p $LOGS; {part}"
        return subprocess.run(["bash", "-c", code], cwd=tree.dir, env=tree.env, text=True,
                              capture_output=True)  # fmt: skip

    r = run("4")
    assert r.returncode == 0 and calls.read_text() == "app 0\nsandbox-repo 1\n", r.stderr
    assert "make add-repo SRC='/home/u/app' NAME=app brings it back" in r.stdout
    assert "FORGEJO_REPO=sandbox-repo" in env.read_text()
    assert "AGENT_IMAGE=swarm-agent:dev" in env.read_text()
    assert not (tree.dir / "deploy/.local/repos/app").exists()
    r = run("0")
    assert r.returncode == 0 and calls.read_text() == "app 0\n" and "app" in env.read_text()
    assert run("1").returncode == 1 and "FORGEJO_REPO=app" in env.read_text()


def test_the_name_of_a_target_image(tree):
    tags = tree.bash(
        "target_tag app; target_tag my-app; target_tag My.App; target_tag my_app"
    ).split()
    assert tags[0] == "swarm-target-app:dev" and tags[1] == "swarm-target-my-app:dev"
    assert len(set(tags)) == 4 and all(re.fullmatch(r"[a-z0-9-]+:dev", t) for t in tags)


# --- add-repo ----------------------------------------------------------------------------


def test_add_repo_refuses_what_it_cannot_take(tree):
    assert "usage" in tree.refused("add-repo")
    assert "make start" in tree.refused("add-repo", "SRC=/x")  # nothing runs
    tree.state(SPINE)
    repo = tree.repo()
    (repo / "sub").mkdir()
    plain = tree.tmp / "plain"
    plain.mkdir()
    bare = tree.tmp / "nothing-yet"
    bare.mkdir()
    tree.git(bare, "init", "-q")
    tree.git(tree.tmp, "clone", "-q", "--depth", "1", f"file://{repo}", "shallow")
    for src, why in (
        ("https://me:pw@example.invalid/x.git", "user or a password"),
        ("git@example.invalid:x/y.git", "Clone it yourself"),
        ("ssh://example.invalid/x", "Clone it yourself"),
        ("/no/such/place", "no such directory"),
        (plain, "not a git repository"),
        (repo / "sub", f"SRC={repo}"),
        (bare, "no commit yet"),
        (tree.tmp / "shallow", "fetch --unshallow"),
    ):
        assert why in tree.refused("add-repo", f"SRC={src}"), src
    for name in ("a b", "../x", "x.git", "-x", "a" * 101):
        assert "NAME=" in tree.refused("add-repo", f"SRC={repo}", f"NAME={name}")
    tree.state(SPINE + "busy\n")
    assert "2 task(s)" in tree.refused("add-repo", f"SRC={repo}")
    assert not (tree.dir / "deploy/.env").exists()  # nothing was switched


def test_add_repo_without_any_check_asks_for_a_profile(tree):
    tree.state(SPINE)
    repo = tree.repo()
    before = listing(repo)
    said = tree.refused("add-repo", f"SRC={repo}")
    assert "no checks were found" in said and ".swarm/checks.toml" in said
    assert listing(repo) == before  # SRC is read, never written
    assert "forgejo_admin.py create" not in tree.calls()


def test_add_repo_goes_back_to_one_a_human_has_promoted(tree):
    """main in Forgejo is then a commit SRC does not have."""
    repo = tree.repo()
    (tree.stub / "sha").write_text("1" * 40)
    tree.state(SPINE + "there\n")
    (tree.dir / "deploy/.local/repos").mkdir(parents=True)
    (tree.dir / "deploy/.local/repos/app").write_text(f"{repo}\n")
    r = tree.make("add-repo", f"SRC={repo}")
    assert "made the active repository again" in r.stdout and "something else" not in r.stderr


def test_the_name_comes_from_the_command_line_only(tree):
    """WSL has NAME in the environment: the machine's."""
    repo = tree.repo()
    (tree.stub / "sha").write_text("1" * 40)
    tree.state(SPINE + "there\n")
    assert "swarm/app in Forgejo" in tree.make("add-repo", f"SRC={repo}", NAME="DESKTOP").stderr
    assert "swarm/other in Forgejo" in tree.refused("add-repo", f"SRC={repo}", "NAME=other")


def test_add_repo_does_not_mix_two_repositories_of_one_name(tree):
    repo = tree.repo()
    (repo / ".swarm").mkdir()
    (repo / ".swarm/checks.toml").write_text('[[full]]\nrun = ["true"]\n')
    tree.git(repo, "add", "-A")
    tree.git(repo, "commit", "-qm", "b")
    (tree.stub / "sha").write_text("1" * 40)
    tree.state(SPINE + "there\n")
    assert "copy of something else" in tree.refused("add-repo", f"SRC={repo}")


def test_add_repo_waits_for_the_check_of_a_pull_request(tree):
    """Its task is `done` by then; the checker and the runner would go with the switch."""
    repo = tree.repo()
    (tree.stub / "sha").write_text("1" * 40)
    tree.state(SPINE + "there\nin review\n")
    assert "the check of #3 has not ended" in tree.refused("add-repo", f"SRC={repo}")
    assert "swarm-target" not in tree.calls()
    (tree.dir / "deploy/.env").write_text("FORGEJO_REPO=app\n")  # no switch: nothing to wait for
    assert "copy of something else" in tree.refused("add-repo", f"SRC={repo}")


def test_the_target_image_is_built_where_the_runtime_is_a_virtual_machine(tree):
    """Docker Desktop's root directory is no directory here: `df` on it fails."""
    (tree.dir / "deploy/.env").write_text("AGENT_IMAGE=swarm-target-app:dev\nFORGEJO_REPO=app\n")
    said = {}
    for state in ("", "desktop\n"):
        tree.state(SPINE + state)
        r = subprocess.run(["./scripts/target_build.sh"], cwd=tree.dir, env=tree.env, text=True,
                           capture_output=True)  # fmt: skip
        said[state] = r.stderr
    assert said["desktop\n"].strip() == said[""].strip() != ""  # both come to the clone


@pytest.mark.parametrize("env,wanted", [
    ({}, "localhost,127.0.0.1"),
    ({"no_proxy": "corp.example"}, "localhost,127.0.0.1,corp.example"),
    ({"NO_PROXY": "corp.example"}, "localhost,127.0.0.1,corp.example"),
    ({"no_proxy": "localhost,127.0.0.1,.x"}, "localhost,127.0.0.1,.x"),
    ({"no_proxy": "*"}, "*"),
])  # fmt: skip
def test_a_proxy_in_the_shell_is_not_asked_for_this_machine(tree, env, wanted):
    tree.env |= {"http_proxy": "http://proxy.invalid:3128"} | env
    assert tree.bash('echo "$no_proxy $NO_PROXY"') == f"{wanted} {wanted}\n"


# --- task --------------------------------------------------------------------------------


def test_task_passes_the_text_on_as_it_is(tree):
    tree.state(SPINE)
    title = "cost $5 `id` \"q\" $(shell id) 'x' — ü"
    body = tree.tmp / "body.md"
    body.write_text("line $(id)\n")
    r = tree.make("task", f"TITLE={title}", f"BODY={body}")
    assert r.returncode == 0, r.stderr
    assert f"title {title}\nrole backend\nline $(id)\n" in tree.calls()
    assert "make status TASK=0a1b2c3d" in r.stdout


def test_task_refuses(tree):
    assert "usage" in tree.refused("task")
    assert "make start" in tree.refused("task", "TITLE=x")
    tree.state(SPINE)
    assert "no such file" in tree.refused("task", "TITLE=x", "BODY=/no/such")
    assert "agent-review is not running" in tree.refused("task", "TITLE=x", "ROLE=review")
    tree.state(SPINE.replace("up relay\n", ""))
    assert "relay is not running" in tree.refused("task", "TITLE=x")


# --- status, results, stop ---------------------------------------------------------------


def test_status_says_when_nothing_is_started(tree):
    r = tree.make("status")
    assert (r.returncode, r.stdout) == (0, "nothing is started: make start\n")
    tree.state(SPINE)
    r = tree.make("status")
    assert "not running: nats" in r.stdout and "(from the image)" in r.stdout
    tree.state("up nats\n")
    assert "unknown while postgres is down" in tree.make("status").stdout


def test_stop(tree):
    assert tree.make("stop").stdout == "nothing is running\n"
    tree.state("other\nup nats\n")
    assert "another checkout" in tree.refused("stop")
    tree.state(SPINE)
    assert "are kept" in tree.make("stop").stdout
    asked = tree.calls()
    assert "--profile * stop" in asked and " down" not in asked and " -v" not in asked
    assert asked.index("stop relay agent-backend") < asked.index("--profile * stop\n")


@pytest.fixture
def home(tree):
    """A checkout, and the copy of it Forgejo would serve."""
    tree.state(SPINE)
    repo = tree.repo()
    tree.git(tree.tmp, "clone", "-q", "--bare", str(repo), "served.git")
    work = tree.tmp / "work"
    tree.git(tree.tmp, "clone", "-q", "served.git", "work")
    tree.git(work, "checkout", "-qb", "integration")

    def merge(name):
        (work / name).write_text("x\n")
        tree.git(work, "add", "-A")
        tree.git(work, "commit", "-qm", name)
        tree.git(work, "push", "-q", "origin", "integration")
        return tree.git(work, "rev-parse", "HEAD")

    with open(tree.tmp / "gitconfig", "a") as f:
        f.write(f'[url "{tree.tmp}/served.git"]\ninsteadOf = http://localhost:3000/swarm/app.git\n')
    (tree.dir / "deploy/.env").write_text("FORGEJO_REPO=app\n")
    (tree.dir / "deploy/.local/repos").mkdir(parents=True)
    (tree.dir / "deploy/.local/repos/app").write_text(f"{repo}\n")
    tree.merge, tree.home = merge, repo
    return tree


def test_results_brings_one_branch_home_and_nothing_else(home):
    first = home.merge("one.txt")
    (home.home / "notes").write_text("not committed\n")
    refs, config = home.git(home.home, "for-each-ref"), (home.home / ".git/config").read_text()
    r = home.make("results")
    assert r.returncode == 0, r.stderr
    after = set(home.git(home.home, "for-each-ref").splitlines())
    assert after - set(refs.splitlines()) == {f"{first} commit\trefs/heads/swarm-integration"}
    assert home.git(home.home, "status", "--porcelain") == "?? notes"
    assert home.git(home.home, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert (home.home / ".git/config").read_text() == config
    assert not (home.home / ".git/FETCH_HEAD").exists()
    second = home.merge("two.txt")  # and it follows
    assert home.make("results").returncode == 0
    assert home.git(home.home, "rev-parse", "swarm-integration") == second
    assert "up to date" in home.make("results").stdout
    assert "s3cret" not in r.stdout + r.stderr


def test_results_never_overwrites_the_users_work(home):
    home.merge("one.txt")
    home.make("results")
    home.git(home.home, "checkout", "-q", "swarm-integration")
    home.merge("two.txt")
    assert "is checked out" in home.refused("results")
    home.git(home.home, "commit", "-q", "--allow-empty", "-m", "mine")
    mine = home.git(home.home, "rev-parse", "HEAD")
    home.git(home.home, "checkout", "-q", "main")
    assert "commits of its own" in home.refused("results")
    assert home.git(home.home, "rev-parse", "swarm-integration") == mine


def test_results_follows_another_copy_of_the_same_checkout(home):
    """add-repo with a new NAME=: its integration does not descend from the first one's."""
    first = home.merge("one.txt")
    home.make("results")
    work = home.tmp / "work"
    home.git(work, "checkout", "-q", "--orphan", "again")
    home.git(work, "commit", "-qm", "the second copy")
    home.git(work, "push", "-qf", "origin", "again:integration")
    r = home.make("results")
    assert r.returncode == 0, r.stderr
    assert f"was an earlier copy's, at {first[:9]}" in r.stdout
    assert home.git(home.home, "rev-parse", "swarm-integration") == home.git(
        work, "rev-parse", "again"
    )
    # a branch the user has moved is theirs, whatever it descends from
    home.git(home.home, "branch", "-f", "swarm-integration", "main")
    home.git(work, "commit", "-q", "--amend", "-m", "a third")
    home.git(work, "push", "-qf", "origin", "again:integration")
    assert "another copy's" in home.refused("results")
    assert home.git(home.home, "rev-parse", "swarm-integration") == home.git(
        home.home, "rev-parse", "main"
    )


def test_results_never_forgets_that_a_commit_is_the_users(home):
    """Their commit came back through a second copy: up to date, and still theirs."""
    home.merge("one.txt")
    home.make("results")
    home.git(home.home, "checkout", "-q", "swarm-integration")
    home.git(home.home, "commit", "-q", "--allow-empty", "-m", "mine")
    mine = home.git(home.home, "rev-parse", "HEAD")
    home.git(home.home, "checkout", "-q", "main")
    home.git(
        home.home, "push", "-qf", str(home.tmp / "served.git"), f"{mine}:refs/heads/integration"
    )
    assert "up to date" in home.make("results").stdout
    work = home.tmp / "work"
    home.git(work, "commit", "-q", "--amend", "-m", "a third copy")
    home.git(work, "push", "-qf", "origin", "HEAD:integration")
    assert "commits of its own" in home.refused("results")
    assert home.git(home.home, "rev-parse", "swarm-integration") == mine


def test_results_writes_into_no_repository_around_a_deleted_one(home):
    home.merge("one.txt")
    around = home.tmp / "around"
    (around / "app").mkdir(parents=True)
    home.git(around, "init", "-q")
    (home.dir / "deploy/.local/repos/app").write_text(f"{around}/app\n")
    assert "is no checkout any more" in home.refused("results")
    assert home.git(around, "for-each-ref") == ""


def test_results_of_a_url_prints_the_two_commands(home):
    (home.dir / "deploy/.local/repos/app").write_text("https://example.invalid/app.git\n")
    out = home.make("results").stdout
    assert "git fetch http://localhost:3000/swarm/app.git integration:swarm-integration" in out
    assert "git diff HEAD...swarm-integration" in out and "s3cret" not in out
