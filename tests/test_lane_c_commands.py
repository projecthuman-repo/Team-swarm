"""Lane C, C1: the commands with several repositories. As tests/test_p1_commands.py: a
tree of its own, a stub container runtime, a user's PATH. On a running swarm:
docs/loop/lane-c/product-evidence.tsv."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_p1_commands import DOCKER, SPINE, Tree
from tests.test_r19_agent_limits import compose_cli

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MINE = ("repos_lib", "source_lib", "repos", "forgejo_gates")
PARTS = ("agent", "actions-runner", "gate-checker", "gate-sandbox")
# what the stub of 4.4's tests answers, and: the words `busy <name>` (tasks of that
# repository are under way) and `has <container service>`
EXTRA = r"""
  exec*psql*"SELECT count"*)
    if is "no database"; then echo "FATAL: the database system is starting up" >&2; exit 2; fi
    n=0
    while read -r word name; do
      [ "$word" = busy ] || continue
      case "$*" in
        *"NOT IN ("*"lower('swarm/$name')"*) ;;
        *"NOT IN ("* | *"lower('swarm/$name')"*) n=2 ;;
      esac
    done < "$STUB/state"
    echo "$n" ;;
  exec*psql*) cat > /dev/null 2>&1 ;;
  "ps -aq"*service=*)
    all="$*" name="${all##*service=}"
    is "up ${name%% *}" && echo "id-$name"
    exit 0 ;;
  "ps -aq"*project=deploy) sed -n 's/^up \([^ ]*\).*/id-\1/p' "$STUB/state" ;;
  inspect*working_dir*) (cd deploy && pwd -P) ;;
  inspect*compose.service*) shift 3; for one; do echo "${one#id-}"; done ;;
  inspect*Config.Image*) echo "image-of-${!#}" ;;
  "rm id-"*) shift; for one; do sed -i "/^up ${one#id-}\$/d" "$STUB/state"; done ;;
  run*:/volume*) tar -xOf - ./config.yaml 2> /dev/null; echo changed ;;
  exec*forgejo-cli*) cat > /dev/null; echo 01234567-89ab-cdef-0123-456789abcdef ;;
  exec*cat\ */pre-receive.d/*) ;;
  run*gate_entry*) is "no container" && exit 125; exit 0 ;;
  "volume inspect deploy_repo-"*) exit 0 ;;
  "image inspect swarm-target-"*) all="$*"; is "no ${all##* }" && exit 1; exit 0 ;;
  run*test\ -f\ agent/repos.py) is "images of 4.4" && exit 1; exit 0 ;;
  compose*"up -d --no-deps postgres") echo "$*" >> "$STUB/calls"
    echo "up postgres" >> "$STUB/state" ;;
  exec*pg_isready*) is "up postgres" && ! is "no database"; exit ;;
  compose*"--profile swarm up"*) echo "ENV $FORGEJO_REPO $AGENT_IMAGE" >> "$STUB/calls" ;;
"""


def links_apart(tree):
    """The links to this machine's own programs in a folder of their own: a stub's file that
    has the name of one is never written through its link, into the program itself."""
    tools = tree.tmp / "tools"
    tools.mkdir()
    for path in tree.stub.iterdir():
        if path.is_symlink():
            path.rename(tools / path.name)
    tree.env["PATH"] = f"{tree.stub}:{tools}"


class Several(Tree):
    def __init__(self, tmp):
        super().__init__(tmp)
        links_apart(self)
        for name in MINE:
            shutil.copy2(f"{ROOT}/scripts/{name}.sh", self.dir / "scripts")
        (self.dir / "mk").mkdir()
        shutil.copy2(f"{ROOT}/mk/lane-c.mk", self.dir / "mk")
        docker = DOCKER.replace('case "$*" in\n', 'case "$*" in' + EXTRA, 1)
        (self.stub / "docker").write_text(docker)
        self.setting("")

    def setting(self, text):
        (self.dir / "deploy/.env").write_text(text)

    def local(self, name, text=None):
        path = self.dir / "deploy/.local" / name
        if text is None:
            return path.read_text() if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def script(self, name, text):
        """A script of the product's that needs more than a stub: what it is asked, and
        `no <name> <repository>` in the state makes it fail."""
        path = self.dir / "scripts" / name
        path.unlink(missing_ok=True)
        said = f'echo "{name} $FORGEJO_REPO $AGENT_IMAGE $*" >> "$STUB/calls"'
        fails = f'! grep -qx "no {name} $FORGEJO_REPO" "$STUB/state" || exit 1'
        path.write_text(f"#!/bin/bash\n{said}\n{fails}\n{text}\n")
        path.chmod(0o755)

    def adds(self):
        """`make add-repo` to its end: a copy to push to, an image, checks."""
        for name in ("target_build.sh", "forgejo_gates.sh", "forgejo_setup.sh",
                     "forgejo_provision.sh"):  # fmt: skip
            self.script(name, "")
        with open(self.dir / "scripts/product_lib.sh", "a") as f:
            f.write("check_base() { green=green base=0123456789 profile_text=checks; gate=no\n"
                    '! grep -qx "no check" "$STUB/state"; }\n')  # fmt: skip
        with open(self.tmp / "gitconfig", "a") as f:
            f.write(f'[url "{self.tmp}/forgejo/"]\ninsteadOf = http://localhost:3000/\n')

    def source(self, name):
        path = self.repo(name)
        (path / ".swarm").mkdir()
        (path / ".swarm/checks.toml").write_text("[[fast]]\n")
        self.git(path, "add", "-A")
        self.git(path, "commit", "-qm", "checks")
        self.git(self.tmp, "init", "-q", "--bare", str(self.tmp / f"forgejo/swarm/{name}.git"))
        return path

    def also(self, *words):
        self.state((self.stub / "state").read_text() + "".join(w + "\n" for w in words))

    def up(self, name="Lib.x"):
        """Every container of a further repository."""
        key = self.bash(f"new_key {name}").strip()
        self.also(*(f"up repo-{key}-{part}" for part in PARTS))
        return key

    def gone(self, key):
        return all(f"rm id-repo-{key}-{part}\n" in self.calls() for part in PARTS)

    def two(self):
        """`app` is the first one, `Lib.x` the second."""
        self.setting(
            "FORGEJO_REPO=app # make start\nAGENT_IMAGE=swarm-target-app:dev # make start\n"
        )
        for name in ("app", "Lib.x"):
            self.local(f"repos/{name}", f"/src/{name}\n")
        self.local("registry/Lib.x", self.key + "\n")
        self.bash("repos_compose")
        self.state(SPINE + f"up repo-{self.key}-agent\n")

    @property
    def key(self):
        return self.bash("new_key Lib.x").strip()

    def yaml(self):
        return self.local("compose.repos.yaml")


@pytest.fixture
def tree(tmp_path):
    return Several(tmp_path)


# --- names ------------------------------------------------------------------------------


def test_a_key_fits_a_host_name_and_two_repositories_never_share_one(tree):
    keys = {n: tree.bash(f"new_key '{n}'").strip() for n in ("app", "App", "a.b", "a-b", "x" * 99)}
    assert keys["app"] == "app" and keys["a-b"] == "a-b"
    assert len(set(keys.values())) == len(keys)
    for key in keys.values():
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", key), key
        assert len(f"repo-{key}-actions-runner") <= 63
    from agent import repos

    assert all(repos.KEY.fullmatch(k) for k in keys.values())


def test_no_container_is_found_by_the_name_of_a_service_it_is_not(tree):
    """`docker ps -f name=forgejo` matches a part of a name."""
    for service in ("forgejo", "postgres", "ollama", "nats"):
        key = tree.bash(f"new_key {service}-tools").strip()
        assert re.fullmatch(r"r[0-9]+", key), key


def test_the_same_key_twice_is_refused(tree):
    tree.local("registry/other", "app\n")
    r = subprocess.run(["bash", "-c", ". scripts/product_lib.sh; enter app"], cwd=tree.dir,
                       env=tree.env, text=True, capture_output=True)  # fmt: skip
    assert r.returncode != 0 and "app and other would share the name app" in r.stderr
    assert tree.local("registry/app") is None


# --- where a repository goes ------------------------------------------------------------


def test_only_the_sample_gives_its_place_up(tree):
    assert tree.bash("place_of app").strip() == "first"  # nothing was added yet
    tree.setting("FORGEJO_REPO=app # make start\n")
    tree.local("repos/app", "/src/app\n")
    assert tree.bash("place_of app; place_of lib").split() == ["first", "more"]
    tree.setting("FORGEJO_REPO=sandbox-repo # make start\n")
    assert tree.bash("place_of lib").strip() == "first"
    tree.local("repos/sandbox-repo", "/src/sandbox-repo\n")  # a user's own of that name
    assert tree.bash("place_of lib").strip() == "more"


def test_the_switch_goes_back_to_one_at_a_time(tree):
    tree.two()
    assert tree.bash("several && echo yes; all_repos").split() == ["yes", "app", "Lib.x"]
    tree.setting((tree.dir / "deploy/.env").read_text() + "SWARM_REPOS_AT_ONCE=0\n")
    said = tree.bash("several || echo no; all_repos; repos_map").split()
    assert said == ["no", "app", "swarm/app="]
    tree.bash("repos_compose")
    assert "repo-" not in tree.yaml()


def test_without_the_library_the_commands_are_those_of_4_4(tree):
    (tree.dir / "scripts/repos_lib.sh").unlink()
    assert tree.bash("several || echo no; worker_of app review; repo_key").split() == [
        "no", "agent-review"]  # fmt: skip
    tree.state(SPINE)
    assert "repos_lib.sh is missing" in tree.refused("task", "TITLE=t", "REPO=x")


# --- the containers ---------------------------------------------------------------------


def test_with_one_repository_there_are_no_containers_more(tree):
    tree.setting("FORGEJO_REPO=app # make start\n")
    tree.bash("repos_compose")
    assert "repo-" not in tree.yaml() and "volumes:" not in tree.yaml()
    assert 'FORGEJO_REPO: "app", SWARM_REPOS: "swarm/app="' in tree.yaml()


def rendered(tree, **more):
    """The services as compose reads them, from this repository's own files."""
    where = tree.tmp / "rendered/deploy"
    where.mkdir(parents=True, exist_ok=True)
    for name in ("compose.yaml", "compose.agent-image.yaml"):
        shutil.copy2(f"{ROOT}/deploy/{name}", where)
    (where / ".local").mkdir(exist_ok=True)
    (where / ".local/compose.repos.yaml").write_text(tree.yaml())
    cmd = [compose_cli(), "compose", "-f", "deploy/compose.yaml", "-f",
           "deploy/compose.agent-image.yaml", "-f", "deploy/.local/compose.repos.yaml",
           "--profile", "*", "config", "--format", "json"]  # fmt: skip
    env = dict(os.environ, FORGEJO_REPO="app", AGENT_IMAGE="swarm-target-app:dev", **more)
    out = subprocess.run(cmd, cwd=where.parent, capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr[-800:]
    return json.loads(out.stdout)


def test_a_further_repository_is_sealed_as_the_first_and_shares_nothing_with_it(tree):
    tree.two()
    key, all_ = tree.key, rendered(tree)
    services, p = all_["services"], f"repo-{tree.key}-"
    pairs = {"agent": "agent-backend", "gate-sandbox": "gate-sandbox",
             "gate-checker": "gate-checker", "actions-runner": "actions-runner"}  # fmt: skip
    assert {n for n in services if n.startswith("repo-")} == {p + n for n in pairs}
    for name, first in pairs.items():
        mine, its = services[p + name], services[first]
        for setting in ("read_only", "cap_drop", "security_opt", "networks", "network_mode",
                        "tmpfs", "pids_limit", "mem_limit", "restart", "profiles", "init",
                        "command", "privileged"):  # fmt: skip
            assert mine.get(setting) == its.get(setting), (name, setting)
        assert not mine.get("ports") and "build" not in mine
        shared = {v["source"] for v in mine.get("volumes", [])} & {
            v["source"] for s in services.values() for v in s.get("volumes", []) if s is not mine
        }
        assert all(v.startswith(p) for v in shared), (name, shared)  # the socket of its own two
    image = tree.bash("target_tag Lib.x").strip()
    assert services[p + "agent"]["image"] == services[p + "gate-sandbox"]["image"] == image
    assert services["agent-backend"]["image"] == services["gate-sandbox"]["image"] == (
        "swarm-target-app:dev")  # fmt: skip
    assert services[p + "gate-checker"]["image"] == services["gate-checker"]["image"]
    # the same settings, but for whose it is
    mine, its = services[p + "agent"]["environment"], services["agent-backend"]["environment"]
    assert {k for k in mine if mine[k] != its.get(k)} == {"FORGEJO_REPO", "SWARM_REPO_KEY"}
    assert (mine["FORGEJO_REPO"], mine["SWARM_REPO_KEY"]) == ("Lib.x", key)
    # and it is judged by a checker of its own
    mine, its = (services[p + "gate-checker"]["environment"],
                 services["gate-checker"]["environment"])  # fmt: skip
    assert {k for k in mine if mine[k] != its.get(k)} == {"FORGEJO_REPO"}
    assert mine["FORGEJO_REPO"] == "Lib.x"
    socket = all_["volumes"][p + "gates-socket"]
    assert socket["driver_opts"] == all_["volumes"]["gates-socket"]["driver_opts"]


def test_the_agents_limits_and_the_number_of_workers_hold_for_it_too(tree):
    tree.two()
    tree.setting((tree.dir / "deploy/.env").read_text() + "SWARM_REPO_WORKERS=2\n")
    tree.bash("repos_compose")
    # given to the command that starts them, as the first one's
    all_ = rendered(tree, AGENT_MEM_LIMIT="3g", AGENT_PIDS_LIMIT="300")
    agent = all_["services"][f"repo-{tree.key}-agent"]
    assert (agent["mem_limit"], agent["pids_limit"], agent["scale"]) == (str(3 << 30), 300, 2)
    tree.setting("SWARM_REPO_WORKERS=many\n")
    r = subprocess.run(["bash", "-c", ". scripts/product_lib.sh; repos_compose"], cwd=tree.dir,
                       env=tree.env, text=True, capture_output=True)  # fmt: skip
    assert r.returncode != 0 and "a number from 1" in r.stderr


def test_one_without_its_image_has_no_containers_and_stops_nobody(tree):
    tree.two()
    tree.state(SPINE + "no swarm-target-" + tree.key + ":dev\n")
    tree.bash("repos_compose")
    assert "repo-" not in tree.yaml()
    assert tree.bash("more_workers") == ""


def test_the_makefile_takes_the_file_up(tree):
    assert ".local" not in tree.make("-n", "up").stdout
    tree.two()
    assert "-f deploy/.local/compose.repos.yaml up -d" in tree.make("-n", "up").stdout
    # what this machine serves does not change what the suite tests, nor does deploy/.env
    tree.env["SWARM_DOTENV_IGNORE"] = str(tree.dir / "deploy/.env")
    assert ".local" not in tree.make("-n", "up").stdout


# --- which one a command means ----------------------------------------------------------


def test_task_goes_to_the_repository_named_and_then_to_the_same(tree):
    tree.two()
    r = tree.make("task", "TITLE=t", "REPO=lib.X")
    assert r.returncode == 0, r.stderr
    assert "repo  swarm/Lib.x" in r.stdout and tree.local("used-repo") == "Lib.x\n"
    for _ in range(2):
        [run] = [c for c in tree.calls().splitlines() if "new_task" in c]
        assert "-e FORGEJO_REPO=Lib.x" in run and f"-e SWARM_REPO_KEY={tree.key} " in run
        tree.state(SPINE + f"up repo-{tree.key}-agent\n")
        assert tree.make("task", "TITLE=t").returncode == 0
    tree.state(SPINE)
    assert tree.make("task", "TITLE=t", "REPO=app").returncode == 0  # the first one's agents
    [run] = [c for c in tree.calls().splitlines() if "new_task" in c]
    assert "-e FORGEJO_REPO=app" in run and "-e SWARM_REPO_KEY= " in run


def test_a_command_refuses_what_is_not_served(tree):
    tree.two()
    for command in (("task", "TITLE=t"), ("status",), ("results",)):
        said = tree.refused(*command, "REPO=nothing")
        assert "REPO=nothing is not served here: app Lib.x" in said, command
    tree.state(SPINE)  # its worker is down
    assert "agent is not running" in tree.refused("task", "TITLE=t", "REPO=Lib.x")


def test_a_variable_of_that_name_in_the_shell_is_not_meant(tree):
    tree.two()
    r = tree.make("status", REPO="nothing")
    assert r.returncode == 0, r.stderr
    assert "swarm/app from /src/app" in r.stdout


def lost_in_bash_3(text):
    """What bash 3.2, a Mac's, gets wrong inside `$( )` and `<( )`, where it only looks for the
    `)`: a `case` whose pattern has no `(` of its own, and a quote in a comment."""
    for found in re.finditer(r"[$<>]\((?!\()", text):
        if re.search(r"(^|\s)#.*$", text[text.rfind("\n", 0, found.start()) + 1 : found.start()]):
            continue  # a comment speaks of one
        depth, at = 1, found.end()
        while depth and at < len(text):  # to its end, as bash 3.2 counts
            depth += {"(": 1, ")": -1}.get(text[at], 0)
            at += 1
        inside = re.split(r"\n\}|\n\n", text[found.end() : at])[0]
        for wrong in (r"\bcase\b[^\n]*?\bin\b\s+(?!\()[^\n]*", r"(?m)^\s*#.*['\"`)].*$"):
            if one := re.search(wrong, inside):
                return one[0]
    return None


def test_every_script_can_be_read_by_the_bash_of_a_mac():
    assert lost_in_bash_3('x < <(\n  case "$1" in *a*) echo ;; esac\n)\n')
    assert lost_in_bash_3('x="$(case $1 in a) echo b ;; esac)"')
    assert not lost_in_bash_3('x < <(\n  case "$1" in (*a*) echo ;; esac\n)\n')
    assert not lost_in_bash_3('x="$(echo in)"\ncase "$x" in a) echo ;; esac')
    assert lost_in_bash_3("x < <(\n  # it's\n  echo\n)\n")
    names = [f for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.sh"],
                                       cwd=ROOT, text=True, capture_output=True).stdout.split()
             if os.path.exists(f"{ROOT}/{f}")]  # fmt: skip
    assert len(names) > 40
    for name in names:
        assert not (at := lost_in_bash_3(Path(ROOT, name).read_text())), (name, at)
        # there this is 3.2 itself
        r = subprocess.run(["/bin/bash", "-n", name], cwd=ROOT, text=True, capture_output=True)
        assert r.returncode == 0, r.stderr


def says(tree, target, *args, env=None, **more):
    """What the script that `target` runs on this machine itself is told."""
    names = ("FORGEJO_REPO", "FORGEJO_OWNER", "SWARM_REPO_KEY", "SWARM_REPOS", "AGENT_IMAGE")
    text = "#!/bin/bash\n" + "".join(f'echo "{n}=${n}"\n' for n in names)
    for path in (tree.stub / "python", tree.dir / "scripts/escalation_lane.sh"):
        path.unlink(missing_ok=True)
        path.write_text(text)
        path.chmod(0o755)
    before, tree.env = tree.env, env or tree.env
    r = tree.make(target, *args, **more)
    tree.env = before
    assert r.returncode == 0, r.stderr
    return dict(line.split("=", 1) for line in r.stdout.splitlines())


def test_inject_and_the_escalation_lane_are_told_whose_they_are(tree):
    bare = says(tree, "inject")
    assert not bare["FORGEJO_REPO"] and bare["SWARM_REPOS"] == "swarm/sandbox-repo="  # as in 4.4
    tree.two()
    key, image = tree.key, tree.bash("target_tag Lib.x").strip()
    both = f"swarm/app= swarm/Lib.x={key}"
    for args, env in ((["REPO=lib.x"], {}), ([], {}), ([], {"FORGEJO_REPO": "Lib.x"})):
        said = says(tree, "inject", *args, **env)  # the second time: the one used last
        assert (said["FORGEJO_REPO"], said["SWARM_REPOS"]) == ("Lib.x", both), (args, env)
        lane = says(tree, "escalation", *args, **env)
        assert (lane["FORGEJO_REPO"], lane["SWARM_REPO_KEY"], lane["AGENT_IMAGE"]) == (
            "Lib.x", key, image)  # fmt: skip
    said = says(tree, "escalation", "REPO=app")
    assert (said["FORGEJO_REPO"], said["SWARM_REPO_KEY"], said["AGENT_IMAGE"]) == (
        "app", "", "swarm-target-app:dev")  # fmt: skip
    assert says(tree, "escalation", AGENT_IMAGE="mine")["AGENT_IMAGE"] == "mine"
    mine, tree.env = tree.env, tree.env | {"MAKELEVEL": "0"}  # half of each is a third thing
    assert "give one of them" in tree.refused("escalation", "REPO=Lib.x", "FORGEJO_REPO=app")
    tree.env = mine
    assert says(tree, "dlq-replay", "TASK=1")["SWARM_REPOS"] == both
    for target in ("inject", "escalation"):
        assert "REPO=nothing is not served here" in tree.refused(target, "REPO=nothing")
    # the word of the command line, which $(shell) does not see before make 4.4
    tree.local("used-repo", "Lib.x\n")
    said = says(tree, "escalation", "FORGEJO_REPO=app")
    assert (said["FORGEJO_REPO"], said["SWARM_REPO_KEY"], said["AGENT_IMAGE"]) == (
        "app", "", "swarm-target-app:dev")  # fmt: skip


def test_another_owner_is_told_as_well(tree):
    """scripts/inject_task.py looks its repository up among those served, with the owner."""
    tree.two()
    tree.setting((tree.dir / "deploy/.env").read_text() + "FORGEJO_OWNER=acme\n")
    tree.local("used-repo", "app\n")
    for target, *args in (
        ["inject"],
        ["ingest"],
        ["escalation"],
        ["dlq"],
        ["dlq-replay", "TASK=1"],
    ):
        assert says(tree, target, *args)["FORGEJO_OWNER"] == "acme", target


def by_old(tree, *state):
    """4.4's user: deploy/.env has `app`, the shell that started everything named `old`."""
    tree.two()
    tree.adds()
    tree.local("repos/old", "/src/old\n")
    mine, tree.env = tree.env, tree.env | {"FORGEJO_REPO": "old"}
    tree.bash("repos_prepare")
    tree.env = mine
    tree.state(SPINE + "".join(f"up agent-{r}\n" for r in ("frontend", "review", "triage")))
    tree.also(f"up repo-{tree.key}-agent", *state)
    return mine | {"FORGEJO_REPO": "old"}


def test_whose_the_four_agents_are_does_not_depend_on_the_shell(tree):
    shell = by_old(tree)
    clean = dict(tree.env)
    lib = f"swarm/Lib.x={tree.key}"
    for tree.env in (
        clean,
        shell,
        clean | {"FORGEJO_REPO": "Lib.x"},
        clean | {"FORGEJO_REPO": "x"},
    ):
        assert tree.bash("first_repo; repos_map").split() == ["old", "swarm/old=", lib]
    tree.env = clean
    r = tree.make("task", "TITLE=t")  # no worker would do one of `app`
    assert r.returncode == 0, r.stderr
    assert "-e FORGEJO_REPO=old " in tree.calls()
    # nor does it change under add-repo, which names another one to what it starts
    before = tree.yaml()
    tree.env = shell
    assert "served beside the others: swarm/lib2" in added(tree, tree.source("lib2"))
    assert before.split("SWARM_REPOS: ")[1].split('"')[1] in tree.yaml()
    assert "FORGEJO_REPO=app" in (tree.dir / "deploy/.env").read_text()


def test_the_agents_are_not_taken_from_tasks_that_wait_for_them(tree):
    """A worker of another repository ends each of them as failed."""
    shell = by_old(tree, "busy old")
    clean = dict(tree.env)
    app = tree.source("app")
    for tree.env in (clean, shell):
        said = tree.refused("add-repo", f"SRC={app}")  # deploy/.env's: it would take the place
        assert "2 task(s) on old have not ended" in said
        said = tree.refused("remove-repo", "NAME=old")
        assert "2 task(s) on old" in said
        assert "2 task(s) on old" in tree.refused("remove-repo", "NAME=old", "DATA=delete")
        assert "deploy/.env, which old took" in tree.refused(
            "remove-repo", "NAME=app", "DATA=delete")  # fmt: skip
        assert "forgejo_admin.py delete" not in tree.calls() and "ENV" not in tree.calls()
    tree.env = clean
    r = subprocess.run(["bash", "-c", "ME=start; . scripts/product_lib.sh; repos_prepare"],
                       cwd=tree.dir, env=tree.env, text=True, capture_output=True)  # fmt: skip
    assert r.returncode == 1 and "FORGEJO_REPO=old make start, or wait" in r.stderr
    assert tree.local("first-repo") == "old\n"
    assert "2 task(s) on old" in tree.refused("swarm")
    # after `make stop` or a start of the machine nobody can be asked before it runs again
    awake = (tree.stub / "state").read_text()
    tree.state(awake.replace("up postgres\n", ""))
    assert "2 task(s) on old" in tree.refused("swarm") and tree.local("first-repo") == "old\n"
    assert "up -d --no-deps postgres" in tree.calls()
    # its container runs from the first try on, and says nothing yet: that is no zero
    tree.state(awake.replace("up postgres\n", "") + "no database\n")
    (tree.stub / "sleep").write_text("#!/bin/bash\n")
    (tree.stub / "sleep").chmod(0o755)
    for _ in range(2):
        assert "does not answer" in tree.refused("swarm") and tree.local("first-repo") == "old\n"
    assert "does not answer" in tree.refused("add-repo", f"SRC={app}")
    assert tree.local("first-repo") == "old\n"
    tree.state(awake)
    # one of a further repository holds nobody up
    tree.state((tree.stub / "state").read_text().replace("busy old", "busy Lib.x"))
    assert tree.make("swarm").returncode == 0 and tree.local("first-repo") == "app\n"


def test_a_further_one_does_not_become_the_first_while_its_tasks_wait(tree):
    """They are in queues of its own, which the four agents do not read."""
    tree.two()
    tree.adds()
    assert tree.make("swarm").returncode == 0
    settings = (tree.dir / "deploy/.env").read_text()
    tree.setting(settings.replace("FORGEJO_REPO=app", "FORGEJO_REPO=Lib.x"))
    tree.also("busy Lib.x")
    said = tree.refused("swarm")
    assert "2 task(s) on Lib.x were given while" in said and "FORGEJO_REPO=app back" in said
    assert tree.local("first-repo") == "app\n" and tree.local("registry/Lib.x")
    # nor by the other way there, nor under another spelling, nor one at a time
    lib = tree.source("Lib.x")
    assert "2 task(s) on Lib.x were given while" in tree.refused("add-repo", f"SRC={lib}")
    tree.setting(settings.replace("FORGEJO_REPO=app", "FORGEJO_REPO=lib.X"))
    assert "2 task(s) on Lib.x were given while" in tree.refused("swarm")
    tree.setting(settings.replace("FORGEJO_REPO=app", "FORGEJO_REPO=Lib.x")
                 + "SWARM_REPOS_AT_ONCE=0\n")  # fmt: skip
    r = subprocess.run(["bash", "-c", "ME=start; . scripts/product_lib.sh; repos_prepare"],
                       cwd=tree.dir, env=tree.env, text=True, capture_output=True)  # fmt: skip
    assert r.returncode == 1 and "deploy/.env and SWARM_REPOS_AT_ONCE=1, make start" in r.stderr
    assert tree.local("first-repo") == "app\n" and tree.local("registry/Lib.x")
    tree.setting(settings.replace("FORGEJO_REPO=app", "FORGEJO_REPO=lib.X"))
    tree.state((tree.stub / "state").read_text().replace("busy Lib.x\n", ""))
    assert tree.make("swarm").returncode == 0 and tree.local("first-repo") == "Lib.x\n"
    assert tree.bash("repos_map").strip() == "swarm/Lib.x="  # once
    # back again: a shell's word would not be heard, so the message does not ask for it
    tree.also("busy Lib.x")
    tree.setting(settings)
    said = tree.refused("swarm")
    assert "would go to app: put FORGEJO_REPO=Lib.x back into deploy/.env, make start" in said


def test_make_forgejo_gates_is_for_whose_the_four_agents_are(tree):
    by_old(tree)
    gates = tree.dir / "scripts/forgejo_gates.sh"
    text = open(f"{ROOT}/scripts/forgejo_gates.sh").read().split('repo="$(active_repo)"')[0]
    gates.write_text(text.replace("umask 077", "each_gate() { :; }")
                     + 'echo "and $(active_repo) on $AGENT_IMAGE"\n')  # fmt: skip
    assert "and old on swarm-target-old:dev" in tree.make("forgejo-gates").stdout
    # where there is nothing to turn round, the shell's image stays, as in 4.4
    tree.local("first-repo", "app\n")
    assert "and app on mine:1" in tree.make("forgejo-gates", "AGENT_IMAGE=mine:1").stdout
    assert "and app on mine:1" in tree.make("forgejo-gates", AGENT_IMAGE="mine:1").stdout


def test_the_escalation_lane_works_on_the_image_of_its_repository(tree):
    by_old(tree)
    said = says(tree, "escalation")
    assert (said["FORGEJO_REPO"], said["AGENT_IMAGE"]) == ("old", "swarm-target-old:dev")


def test_started_with_a_name_in_the_shell_it_works_on_its_own_image(tree):
    shell = by_old(tree)
    prepared = 'repos_prepare; echo "$FORGEJO_REPO ${AGENT_IMAGE:-unset}"'
    tree.env = shell
    assert tree.bash(prepared).split() == ["old", "swarm-target-old:dev"]
    tree.also("no swarm-target-old:dev")  # as 4.4 did
    assert tree.bash(prepared).split() == ["old", "unset"]
    tree.env = shell | {"AGENT_IMAGE": "mine"}
    assert tree.bash(prepared).split() == ["old", "mine"]


def test_make_swarm_is_for_the_first_repository_or_for_nobody(tree):
    """Compose takes the shell's name as it is, and the containers read the first one's queues."""
    assert tree.make("swarm", FORGEJO_REPO="own").returncode == 0  # 4.4: whichever it names
    assert tree.local("first-repo") == "own\n" and "ENV own" in tree.calls()
    (tree.dir / "deploy/.local/first-repo").unlink()
    tree.two()
    tree.local("removed/old", "")
    mine = dict(tree.env)
    for name in ("Lib.x", "lib.X", "old"):
        for target in ("swarm", "engines", "codex-engine", "chat"):
            for words, tree.env in (
                ([f"FORGEJO_REPO={name}"], mine),
                ([], mine | {"FORGEJO_REPO": name}),
            ):
                said = tree.refused(target, *words)
                assert (
                    f"{target}: FORGEJO_REPO={name} is not whose agents these are, app is" in said
                )
                assert " up -d" not in tree.calls()
    tree.env = mine
    assert tree.make("swarm").returncode == 0 and tree.local("first-repo") == "app\n"
    assert tree.make("chat").returncode == 0
    tree.env = mine | {"FORGEJO_REPO": "own"}
    said = tree.refused("chat")
    assert "the four agents work on app, and this would be for own" in said


def test_a_name_that_was_taken_out_is_none_for_any_command(tree):
    tree.two()
    tree.adds()
    assert tree.make("remove-repo", "NAME=Lib.x").returncode == 0
    tree.env = tree.env | {"FORGEJO_REPO": "lib.x"}
    r = tree.make("status")
    assert "swarm/app from /src/app" in r.stdout
    assert "FORGEJO_REPO=lib.x of this shell was taken out" in r.stderr
    assert says(tree, "escalation")["FORGEJO_REPO"] == "app"
    assert "sandbox-repo" not in tree.bash("repos_map 2> /dev/null")
    tree.make("repos")
    assert "Lib.x" not in tree.make("repos").stdout


def test_one_repository_is_not_served_twice_under_two_spellings(tree):
    by_old(tree)
    tree.git(tree.tmp, "init", "-q", "--bare", str(tree.tmp / "forgejo/swarm/app.git"))
    said = added(tree, tree.source("APP"))  # deploy/.env has it as `app`
    assert "the active repository is swarm/app" in said
    assert tree.local("registry/APP") is None and tree.local("first-repo") == "app\n"
    # and one that was taken out comes back as what it was
    assert tree.make("remove-repo", "NAME=Lib.x").returncode == 0
    tree.git(tree.tmp, "init", "-q", "--bare", str(tree.tmp / "forgejo/swarm/Lib.x.git"))
    assert "swarm/Lib.x" in added(tree, tree.source("lib.x"))
    assert os.listdir(tree.dir / "deploy/.local/registry") == ["Lib.x"]
    assert tree.bash("known_as LIB.X; known_as new").split() == ["Lib.x", "new"]
    (tree.dir / "deploy/.local/registry/Lib.x").unlink()
    said = "export SWARM_REPOS_AT_ONCE=0 FORGEJO_REPO=lib.X; known_as Lib.x; known_as LIB.x"
    assert tree.bash(said).split() == ["Lib.x", "Lib.x"]  # this shell's word is no note


@pytest.mark.parametrize("word, image", [
    ("FORGEJO_REPO=sandbox-repo", "swarm-target-app:dev"),
    ("AGENT_IMAGE=swarm-agent:dev", "swarm-target-app:dev"),
])  # fmt: skip
def test_a_word_of_the_command_line_does_not_reach_the_agents(tree, word, image):
    tree.adds()
    tree.state(SPINE)
    added(tree, tree.source("app"), word)
    assert f"ENV app {image}" in tree.calls()


@pytest.mark.parametrize("word", ["FORGEJO_REPO", "FORGEJO_OWNER", "AGENT_IMAGE"])
def test_any_word_that_would_win_is_answered_with_all_three(tree, word):
    tree.two()
    image = tree.bash("target_tag Lib.x").strip()
    want = f"FORGEJO_REPO=Lib.x FORGEJO_OWNER=swarm AGENT_IMAGE={image}"
    tree.env["MAKEFLAGS"] = f"w -- {word}=x"
    assert tree.bash('on_repo Lib.x; echo "$MAKEFLAGS"').strip() == f"w -- {word}=x {want}"
    tree.env["MAKEFLAGS"] = "w -- TITLE=x"
    assert tree.bash('on_repo Lib.x; echo "$MAKEFLAGS"').strip() == "w -- TITLE=x"


def test_one_that_was_held_is_served_again_by_add_repo(tree):
    tree.two()
    tree.adds()
    tree.local("held/Lib.x", "its image does not build\n")
    tree.bash("repos_compose")
    assert "repo-" not in tree.yaml()
    added(tree, tree.source("Lib.x"))
    assert f"repo-{tree.key}-agent:" in tree.yaml() and tree.local("held/Lib.x") is None


def test_make_forgejo_gates_sees_to_every_repository(tree):
    tree.two()
    gates = tree.dir / "scripts/forgejo_gates.sh"
    text = gates.read_text().split('repo="$(active_repo)"')[0]
    gates.write_text(text.replace("umask 077", 'each_gate() { echo "each one"; }')
                     + 'echo "and $(active_repo)"\n')  # fmt: skip
    r = tree.make("forgejo-gates")
    assert r.stdout.splitlines()[-2:] == ["each one", "and app"], r.stderr
    r = tree.make("forgejo-gates", FORGEJO_REPO="Lib.x")
    assert r.stdout.splitlines()[-1:] == ["and Lib.x"] and "each one" not in r.stdout


def test_the_sample_is_provisioned_as_the_settings_say(tree):
    """With SWARM_LOCAL_CI=0 there is no checker's account to make."""
    tree.two()
    tree.adds()
    tree.script("forgejo_provision.sh", 'echo "CI=$SWARM_LOCAL_CI" >> "$STUB/calls"')
    tree.setting((tree.dir / "deploy/.env").read_text() + "SWARM_LOCAL_CI=0\n")
    tree.env["FORGEJO_REPO"] = "app"  # and the file of the containers is right in such a shell
    assert tree.make("remove-repo", "NAME=app").returncode == 0
    assert "CI=0" in tree.calls()
    assert f'"swarm/sandbox-repo= swarm/Lib.x={tree.key}"' in tree.yaml()
    tree.env["FORGEJO_REPO"] = "Lib.x"
    assert tree.make("remove-repo", "NAME=Lib.x").returncode == 0
    assert 'SWARM_REPOS: "swarm/sandbox-repo="' in tree.yaml()


def test_a_runtime_that_does_not_answer_is_not_read_as_no_containers(tree):
    tree.two()
    key = tree.up()
    docker = tree.stub / "docker"
    text = docker.read_text()
    docker.write_text(text.replace('  "ps -aq"*service=*)\n', f'''  "ps -aq"*service=*)
    case "$*" in *repo-{key}-agent*) exit 1 ;; esac
''', 1))  # fmt: skip
    said = tree.refused("remove-repo", "NAME=Lib.x", "DATA=delete")
    assert "could not be taken away" in said and "forgejo_admin.py delete" not in tree.calls()
    assert tree.local("registry/Lib.x")


def test_somebody_who_starts_everything_with_a_name_in_the_shell(tree):
    """As in 4.4: the shell's FORGEJO_REPO is the one repository there is."""
    mine = dict(tree.env)
    tree.env["FORGEJO_REPO"] = "own"
    assert tree.bash("first_repo; repos_map").split() == ["own", "swarm/own="]
    tree.env = mine
    tree.two()
    for name, first in (("Lib.x", "app"), ("app", "app"), ("own", "own")):
        tree.env = mine | {"FORGEJO_REPO": name}
        assert tree.bash("first_repo").strip() == first
    # 4.4 switched away from it, as adding one did: the shell may still mean it
    tree.local("repos/old", "/src/old\n")
    tree.env = mine | {"FORGEJO_REPO": "old"}
    lib = f"swarm/Lib.x={tree.key}"
    assert tree.bash("first_repo").strip() == "old"
    # and what deploy/.env has stays there to be given a task back
    assert tree.bash("repos_map replay").split() == ["swarm/old=", lib, "swarm/app="]
    # whoever reads issues writes tasks for those that are worked on, and for no other
    assert tree.bash("repos_map").split() == ["swarm/old=", lib]
    there = ["swarm/app="]
    for target, more in (("ingest", []), ("inject", []), ("dlq", there), ("dlq-replay", there)):
        for env, word in ((tree.env, ()), (mine, ("FORGEJO_REPO=old",))):
            said = says(tree, target, *word, env=env)["SWARM_REPOS"]
            assert said.split() == ["swarm/old=", lib, *more], target
    tree.local("removed/old", "")  # make remove-repo: not served, whoever says so
    assert tree.bash("repos_map").split() == ["swarm/app=", lib]
    tree.env = mine | {"FORGEJO_REPO": "lib.X"}  # Forgejo's names do not differ by case
    assert tree.bash("active_repo; repo_key").split() == ["Lib.x", tree.key]
    tree.env = mine | {"FORGEJO_REPO": "Lib.x", "SWARM_REPOS_AT_ONCE": "0"}  # 4.4 to the letter
    assert tree.bash("first_repo").strip() == "Lib.x"


def test_start_puts_the_first_repository_in_the_first_place_whatever_the_shell_names(tree):
    tree.two()
    tree.adds()
    tree.script("doctor.sh", 'echo "model: container x; y"')
    for name in ("bootstrap.sh", "register_schemas.sh", "images.sh", "status.sh"):
        tree.script(name, "")
    (tree.stub / "curl").unlink()
    (tree.stub / "curl").write_text(
        """#!/bin/bash\necho '"maxwell1500/ornith-9b:Q4_K_M" "all-minilm:'\n""")  # fmt: skip
    (tree.stub / "curl").chmod(0o755)
    tree.local("speed", "9 9 container\n")
    tree.setting((tree.dir / "deploy/.env").read_text() + "HOSTPORTS=0\nTASK_TIMEOUT_S=1\n")
    state = SPINE + "".join(f"port {p}\n" for p in (5432, 4222, 6379, 8200))
    state += "".join(f"up agent-{r}\n" for r in ("frontend", "review", "triage"))
    image, seen = tree.bash("target_tag Lib.x").strip(), []
    named = {"FORGEJO_REPO": "Lib.x"}
    word = ("FORGEJO_REPO=Lib.x",)
    ways = ((), {}), ((), named), ((), {"FORGEJO_REPO": "lib.x"}), (word, {}), (word, named)
    for words, env in ways:
        tree.state(state + f"up repo-{tree.key}-agent\n")
        r = tree.make("start", *words, **env)
        assert r.returncode == 0, r.stdout[-900:] + r.stderr[-900:]
        words = ("ENV ", "forgejo_gates.sh ", "target_build.sh ", "forgejo_provision.sh ")
        seen.append([c.strip() for c in tree.calls().splitlines() if c.startswith(words)])
    assert "ENV app swarm-target-app:dev" in seen[1]
    assert f"forgejo_gates.sh Lib.x {image}" in seen[1]
    for one in seen[1:]:
        assert [c.split()[:2] for c in one] == [c.split()[:2] for c in seen[0]]


def test_status_names_the_others_and_one_without_a_worker(tree):
    tree.two()
    tree.up()
    r = tree.make("status", "REPO=Lib.x")
    assert "swarm/Lib.x from /src/Lib.x" in r.stdout and "served too: app " in r.stdout
    assert "make start" not in r.stdout.split("served too")[1]
    state = tree.stub.joinpath("state").read_text()
    for part in PARTS:
        tree.state(state.replace(f"up repo-{tree.key}-{part}\n", ""))
        wants = "no worker" if part == "agent" else "its local check does not run"
        assert f"Lib.x: {wants} — make start" in tree.make("status").stdout, part
        assert f"{wants} (make start)" in tree.make("repos").stdout
    tree.local("own-gates/Lib.x", "ci.yaml\n")  # nothing of the swarm's is to run there
    assert "Lib.x: " not in tree.make("status").stdout
    assert f"-e SWARM_REPOS=swarm/app= swarm/Lib.x={tree.key}" in tree.calls()


def test_a_removed_one_that_was_used_last_is_forgotten(tree):
    tree.two()
    tree.local("used-repo", "gone\n")
    assert tree.make("status").returncode == 0
    assert "-e FORGEJO_REPO=app" in tree.calls()


# --- adding -----------------------------------------------------------------------------


def test_one_at_a_time_does_not_switch_while_anybodys_tasks_wait(tree):
    """The agents were started for another one than deploy/.env has: 4.4 counted them all."""
    by_old(tree, "busy old")
    tree.setting((tree.dir / "deploy/.env").read_text() + "SWARM_REPOS_AT_ONCE=0\n")
    source = tree.source("new")
    tree.env = tree.env | {"FORGEJO_REPO": "old"}
    assert "2 task(s) on old have not ended" in tree.refused("add-repo", f"SRC={source}")
    tree.state((tree.stub / "state").read_text().replace("busy old", "busy Lib.x"))
    assert "the active repository is swarm/new" in added(tree, source)


def test_only_the_tasks_of_the_repository_itself_hold_add_repo_up(tree):
    tree.two()
    source = tree.repo("lib2")
    tree.state(tree.stub.joinpath("state").read_text() + "busy app\nbusy Lib.x\n")
    # a third one goes on, to what the stub says of its checks
    assert "no checks were found in lib2" in tree.refused("add-repo", f"SRC={source}")
    for name in ("app", "Lib.x"):
        said = tree.refused("add-repo", f"SRC={source}", f"NAME={name}")
        assert f"2 task(s) on {name} have not ended" in said


def added(tree, source, *args):
    r = tree.make("add-repo", f"SRC={source}", *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def test_one_more_is_served_beside_the_first_which_nobody_touches(tree):
    tree.two()
    tree.adds()
    tree.also("up chat-ingress", "up mini-engine")
    before = (tree.dir / "deploy/.env").read_text()
    assert "served beside the others: swarm/lib2" in added(tree, tree.source("lib2"))
    assert (tree.dir / "deploy/.env").read_text() == before
    calls = tree.calls()
    assert "forgejo_gates.sh lib2 swarm-target-lib2:dev" in calls
    [up] = [c for c in calls.splitlines() if " up -d" in c]
    assert up.endswith("--profile swarm up -d --no-deps repo-lib2-agent")
    assert tree.local("registry/lib2") == "lib2\n" and "repo-lib2-agent:" in tree.yaml()
    assert f"repo-{tree.key}-agent:" in tree.yaml() and tree.local("used-repo") == "lib2\n"


def test_one_that_was_taken_out_can_be_added_again(tree):
    """scripts/target_build.sh reads whose image it is itself: with the real one's head."""
    tree.two()
    tree.adds()
    build = tree.dir / "scripts/target_build.sh"
    head = open(f"{ROOT}/scripts/target_build.sh").read().split("layers() {")[0]
    build.write_text(head + 'echo "builds $repo as $tag" >> "$STUB/calls"\n'
                     'if grep -qx "no build" "$STUB/state"; then exit 1; fi\n')  # fmt: skip
    image = tree.bash("target_tag Lib.x").strip()
    source = tree.source("Lib.x")
    for args in ([], ["DATA=delete"]):
        assert tree.make("remove-repo", "NAME=Lib.x", *args).returncode == 0
        assert tree.local("removed/lib.x") == "" and tree.local("registry/Lib.x") is None
        tree.also("no build")
        assert "Lib.x is not served" in tree.refused("add-repo", f"SRC={source}")
        assert tree.local("removed/lib.x") == ""  # it is out still
        tree.state((tree.stub / "state").read_text().replace("no build\n", "no check\n"))
        tree.refused("add-repo", f"SRC={source}")  # built, and it does not start
        assert tree.local("removed/lib.x") == "" and tree.local("registry/Lib.x") is None
        tree.state((tree.stub / "state").read_text().replace("no check\n", ""))
        assert "served beside the others: swarm/Lib.x" in added(tree, source)
        assert f"builds Lib.x as {image}" in tree.calls()
        assert tree.local("removed/lib.x") is None and tree.local("registry/Lib.x")


@pytest.mark.parametrize("at_once", ["1", "0"])
def test_a_new_copy_that_gets_no_image_does_not_stay(tree, at_once):
    """The next try would find it there, and build the same old commit again."""
    tree.adds()
    tree.state(SPINE)
    source = tree.source("app")
    tree.script("target_build.sh", "exit 1")
    r = tree.make("add-repo", f"SRC={source}", SWARM_REPOS_AT_ONCE=at_once)
    assert r.returncode != 0 and "the target image was not built" in r.stderr
    assert "taken away again" in r.stdout and "forgejo_admin.py delete" in tree.calls()
    # one that was there before is kept
    tree.also("there")
    (tree.stub / "sha").write_text(tree.git(source, "rev-parse", "HEAD"))
    (tree.stub / "calls").write_text("")
    r = tree.make("add-repo", f"SRC={source}", SWARM_REPOS_AT_ONCE=at_once)
    assert r.returncode != 0 and "the target image was not built" in r.stderr
    assert "taken away" not in r.stdout and "forgejo_admin.py delete" not in tree.calls()


def test_with_one_repository_another_owner_takes_no_tasks_from_anybody(tree):
    """As 4.4 while nothing waits; the tasks of `swarm/app` are none of `acme/app`'s."""
    tree.two()
    (tree.dir / "deploy/.local/registry/Lib.x").unlink()
    assert tree.make("swarm").returncode == 0 and tree.local("owner") == "swarm\n"
    tree.also("busy app")
    tree.env = tree.env | {"FORGEJO_OWNER": "acme"}
    said = tree.refused("swarm")
    assert "2 task(s) on swarm/app have not ended" in said and "FORGEJO_OWNER=swarm make" in said
    tree.state((tree.stub / "state").read_text().replace("busy app\n", ""))
    assert tree.make("swarm").returncode == 0 and tree.local("owner") == "acme\n"


def test_one_owner_holds_for_all_that_are_served(tree):
    tree.two()
    tree.adds()
    source, before = tree.source("lib2"), tree.yaml()
    mine, tree.env = tree.env, tree.env | {"FORGEJO_OWNER": "acme"}
    said = tree.refused("add-repo", f"SRC={source}")
    assert "the repositories served here are swarm's" in said
    assert f"FORGEJO_OWNER=swarm make add-repo SRC='{source}'\n" in said
    said = tree.refused("add-repo", f"SRC={source}", "NAME=other")
    assert f"FORGEJO_OWNER=swarm make add-repo SRC='{source}' NAME=other\n" in said
    # not the first one either, whose agents and whose place the others stand beside
    assert "are swarm's, and all" in tree.refused("add-repo", f"SRC={tree.source('app')}")
    assert "FORGEJO_OWNER=swarm make swarm" in tree.refused("swarm")
    assert tree.yaml() == before and tree.local("registry/lib2") is None
    assert "acme" not in (tree.dir / "deploy/.env").read_text()
    # somebody who started everything with it goes on so, and is told without it
    tree.local("owner", "acme\n")
    assert tree.make("swarm").returncode == 0
    tree.env = mine
    assert "the repositories served here are acme's" in tree.refused("add-repo", f"SRC={source}")
    tree.env = mine | {"FORGEJO_OWNER": "Acme"}
    tree.git(tree.tmp, "init", "-q", "--bare", str(tree.tmp / "forgejo/Acme/lib2.git"))
    assert "served beside the others: Acme/lib2" in added(tree, source)


@pytest.mark.parametrize("address", ["git@github.com:me/Lib.x.git", "ssh://git@h/me/Lib.x.git",
                                     "https://github.com/me/Lib.x"])  # fmt: skip
def test_results_of_one_that_came_from_an_address(tree, address):
    tree.two()
    tree.local("repos/Lib.x", address + "\n")
    r = tree.make("results", "REPO=Lib.x")
    assert r.returncode == 0 and f"it came from {address}; in a checkout" in r.stdout, r.stderr


def test_the_images_of_an_earlier_version_serve_no_further_one(tree):
    """4.4's worker knows no queue but the first repository's, and would take its tasks."""
    tree.two()
    tree.adds()
    source = tree.source("lib2")
    tree.also("images of 4.4", "busy app")
    assert "swarm-agent:dev is of an earlier version: make start" in tree.refused(
        "add-repo", f"SRC={source}")  # fmt: skip
    assert "earlier version" in tree.refused("remove-repo", "NAME=Lib.x")
    assert not re.search(r"^(stop|rm|volume rm|compose)", tree.calls(), re.M)
    assert tree.local("registry/lib2") is None and tree.local("registry/Lib.x")


def test_what_names_the_first_repository_is_started_anew_when_that_changes(tree):
    """A chat's task names its repository: one of the sample's would be refused."""
    tree.adds()
    tree.state(SPINE + "up chat-ingress\nup mini-engine\n")
    added(tree, tree.source("app"))
    assert "FORGEJO_REPO=app" in (tree.dir / "deploy/.env").read_text()
    ups = [c.split("--profile ")[-1] for c in tree.calls().splitlines() if " up -d" in c]
    assert "chat up -d --no-deps chat-ingress" in ups
    assert any("mini-engine" in up for up in ups)
    tree.state(SPINE + "up chat-ingress\nup mini-engine\n")
    r = tree.make("remove-repo", "NAME=app")
    assert r.returncode == 0, r.stderr
    ups = [c.split("--profile ")[-1] for c in tree.calls().splitlines() if " up -d" in c]
    assert "chat up -d --no-deps chat-ingress" in ups
    assert any("mini-engine" in up for up in ups)


def test_one_whose_check_does_not_start_is_not_served_and_says_so(tree):
    tree.two()
    tree.adds()
    tree.also("no forgejo_gates.sh lib2")
    said = tree.refused("add-repo", f"SRC={tree.source('lib2')}")
    assert "make remove-repo NAME=lib2" in said
    assert "repo-lib2-" not in tree.yaml() and f"repo-{tree.key}-agent:" in tree.yaml()
    listed = tree.make("repos").stdout
    assert "not served, its local check does not start (make start)" in listed
    assert "up -d --no-deps repo-lib2-agent" not in tree.calls()


@pytest.mark.parametrize("fails,why", [
    ("target_build.sh", "its image does not build"),
    ("forgejo_gates.sh", "its local check does not start"),
])  # fmt: skip
def test_one_that_cannot_be_served_keeps_nobody_else_waiting(tree, fails, why):
    """Nor does it go on with an old image: `make start` built the agents anew."""
    tree.two()
    tree.adds()
    tree.local("registry/lib2", "lib2\n")
    tree.up("lib2")
    key = tree.up()
    tree.also(f"no {fails} Lib.x")
    said = tree.bash("repos_prepare; repos_start; more_workers; repos_wait")
    assert f"Lib.x is not served: {why}. make start tries again" in said
    assert "lib2 is served too" in said and "Lib.x is served too" not in said
    assert tree.gone(key) and f"repo-{key}-" not in tree.yaml()
    assert "repo-lib2-agent:" in tree.yaml() and " repo-lib2-agent" in said
    assert "target_build.sh lib2 swarm-target-lib2:dev --if-older" in tree.calls()
    tree.state(SPINE)
    tree.up("lib2")
    tree.up()
    said = tree.bash("repos_prepare; repos_start; repos_wait")  # repaired
    assert "Lib.x is served too" in said and "not served" not in said


def test_start_sees_to_the_further_ones_around_the_first(tree):
    text = (tree.dir / "scripts/start.sh").read_text()
    order = ["\nrepos_prepare", "\nlogged up make", "\nlogged gates ./scripts/forgejo_gates.sh",
             "\nrepos_start", "\nlogged swarm make", "\nrepos_wait"]  # fmt: skip
    at = [text.index(line) for line in order]
    assert at == sorted(at)


def test_one_at_a_time_leaves_no_container_of_another(tree):
    """SWARM_REPOS_AT_ONCE=0, then `make add-repo` or `make start`: a runner and a checker
    that stay would judge beside those of the first place."""
    env = "FORGEJO_REPO=app # make start\nSWARM_REPOS_AT_ONCE=0\n"
    for code in ("repos_prepare", "put_setting FORGEJO_REPO Lib.x; become_first Lib.x"):
        tree.two()
        key = tree.up()
        tree.also("up agent-backend")
        tree.setting(env)
        tree.bash(code)
        assert tree.gone(key), code
        assert "id-agent-backend" not in re.sub(r"^inspect.*$", "", tree.calls(), flags=re.M)
    assert tree.local("registry/Lib.x") is None


def test_one_at_a_time_says_whose_tasks_wait(tree):
    tree.two()
    tree.adds()
    tree.setting("FORGEJO_REPO=app # make start\nSWARM_REPOS_AT_ONCE=0\n")
    source = tree.source("Lib.x")
    tree.also("busy Lib.x")  # given while it had a queue of its own
    said = tree.refused("add-repo", f"SRC={source}")
    assert "2 task(s) on Lib.x" in said and "SWARM_REPOS_AT_ONCE=1" in said
    other = tree.source("lib2")  # those tasks wait; they hold nobody else up
    assert "the active repository is swarm/lib2" in added(tree, other)
    # nor does another spelling get by
    assert "2 task(s) on Lib.x" in tree.refused("add-repo", f"SRC={source}", "NAME=lib.X")
    run = "ME=start; . scripts/product_lib.sh; repos_prepare"
    r = subprocess.run(["bash", "-c", run], cwd=tree.dir, env=tree.env | {"FORGEJO_REPO": "lib.X"},
                       text=True, capture_output=True)  # fmt: skip
    assert r.returncode == 1 and "2 task(s) on Lib.x" in r.stderr


# --- the local check --------------------------------------------------------------------


def test_each_repositorys_runner_asks_its_own_checker(tree):
    tree.two()
    key = tree.key
    (tree.dir / "deploy/.secrets/swarm-checker.token").write_text("s")
    (tree.dir / "deploy/forgejo").mkdir()
    for hook in Path(f"{ROOT}/deploy/forgejo").glob("*.sh"):
        shutil.copy2(hook, tree.dir / "deploy/forgejo")
    for name, p in (("app", ""), ("Lib.x", f"repo-{key}-")):
        tree.state(SPINE)
        tree.up()
        tree.also(*(f"up {part}" for part in PARTS))
        # `fill` prints what goes into the volume; it is part of the log here
        r = subprocess.run(["bash", "-x", "scripts/forgejo_gates.sh"], cwd=tree.dir, text=True,
                           env=tree.env | {"FORGEJO_REPO": name}, capture_output=True)  # fmt: skip
        assert r.returncode == 0, r.stderr[-900:]
        assert f'GATE_CHECKER: "{p}gate-checker"' in r.stderr
        calls = tree.calls()
        assert f"-v deploy_{p}gates-runner:/volume image-of-id-{p}actions-runner" in calls
        assert f"-v deploy_{p}gates-checker:/volume image-of-id-{p}gate-checker" in calls
        [up] = [c for c in calls.splitlines() if "up -d --no-deps" in c]
        assert up.endswith(f"up -d --no-deps {p}actions-runner {p}gate-checker {p}gate-sandbox")
        assert f"--scope swarm/{name} " in calls


@pytest.mark.parametrize("local_ci", ["1", "0"])
def test_only_a_human_moves_main(tree, local_ci):
    """By a push or by a merge: Forgejo asks the hooks for both, as whoever does it."""
    tree.two()
    (tree.dir / "deploy/.secrets/swarm-checker.token").write_text("s")
    (tree.dir / "deploy/forgejo").mkdir()
    for hook in Path(f"{ROOT}/deploy/forgejo").glob("*.sh"):
        shutil.copy2(hook, tree.dir / "deploy/forgejo")
    tree.up()
    env = tree.env | {"SWARM_LOCAL_CI": local_ci, "FORGEJO_REPO": "Lib.x"}
    subprocess.run(["bash", "scripts/forgejo_gates.sh"], cwd=tree.dir, capture_output=True, env=env)
    assert "/swarm/lib.x.git/hooks/pre-receive.d/swarm-human" in tree.calls()
    assert "/swarm/lib.x.git/hooks/reference-transaction" in tree.calls()
    work, bare = tree.repo("work"), tree.tmp / "served.git"
    tree.git(tree.tmp, "clone", "-q", "--bare", str(work), str(bare))
    text = Path(f"{ROOT}/deploy/forgejo/pre-receive-swarm-human.sh").read_text()
    (bare / "hooks/pre-receive").write_text(text.replace("@BOT@", "swarm-bot"))
    (bare / "hooks/pre-receive").chmod(0o755)
    tree.git(work, "commit", "-q", "--allow-empty", "-m", "more")

    def push(who, ref):
        env = tree.env | {"GITEA_PUSHER_NAME": who}
        cmd = ["git", "push", "-q", str(bare), f"HEAD:{ref}"]
        return subprocess.run(cmd, cwd=work, env=env, text=True, capture_output=True)

    said = push("swarm-bot", "refs/heads/main")
    assert said.returncode != 0 and "swarm-bot is not allowed to push or merge there" in said.stderr
    # make sync's, and what a human settled; `sync` alone leaves no room for them
    for name in ("sync/integration", "sync", "settle", "settle/main-1-2"):
        assert push("swarm-bot", f"refs/heads/{name}").returncode != 0, name
    # whom the bot could have merge there: what a pull request goes into is changed by a call
    assert push("swarm-checker", "refs/heads/main").returncode != 0
    assert push("swarm-checker", "refs/heads/integration").returncode == 0
    assert push("swarm-bot", "refs/heads/feature/x").returncode == 0
    assert push("swarm-admin", "refs/heads/sync/integration").returncode == 0
    assert push("swarm-admin", "refs/heads/main").returncode == 0


def test_what_sync_has_for_one_branch_does_not_go_into_the_other(tree):
    """It merges as the administrator, whom the rules let through, and whoever may write can
    turn a pull request to another branch in the moment before."""
    work, bare = tree.repo("work"), tree.tmp / "served.git"
    tree.git(work, "branch", "integration")
    tree.git(tree.tmp, "clone", "-q", "--bare", str(work), str(bare))
    text = Path(f"{ROOT}/deploy/forgejo/pre-receive-swarm-human.sh").read_text()
    (bare / "hooks/pre-receive").write_text(text.replace("@BOT@", "swarm-bot"))
    (bare / "hooks/pre-receive").chmod(0o755)

    def commit(on):
        tree.git(work, "checkout", "-q", "--detach", on)
        tree.git(work, "commit", "-q", "--allow-empty", "-m", "x")
        return tree.git(work, "rev-parse", "HEAD")

    def push(what, ref):
        return subprocess.run(["git", "push", "-q", str(bare), f"{what}:refs/heads/{ref}"],
                              cwd=work, env=tree.env | {"GITEA_PUSHER_NAME": "swarm-admin"},
                              text=True, capture_output=True)  # fmt: skip

    source = commit("main")
    swarm = commit(source)  # the source's and work that nobody has promoted
    assert push(source, "sync/main").returncode == 0
    said = push(source, "integration")
    assert said.returncode != 0 and "integration takes them from sync/integration" in said.stderr
    assert push(source, "main").returncode == 0
    assert push(swarm, "sync/integration").returncode == 0
    said = push(swarm, "main")
    assert said.returncode != 0 and "main does not take them" in said.stderr
    assert push(swarm, "integration").returncode == 0
    assert push(swarm, "main").returncode == 0  # a human promotes what is there
    # nothing of the swarm's to join: both branches go to the same commit
    last = commit(swarm)
    for ref in ("sync/main", "main", "sync/integration", "integration"):
        assert push(last, ref).returncode == 0, ref


def test_no_branch_is_put_where_main_was(tree):
    """`PATCH /branches/main {"name": …}` is `git branch -m` there, which asks no pre-receive."""
    work, bare = tree.repo("work"), tree.tmp / "served.git"
    tree.git(work, "branch", "integration")
    tree.git(work, "branch", "feature/x")
    tree.git(tree.tmp, "clone", "-q", "--bare", str(work), str(bare))
    hook = bare / "hooks/reference-transaction"
    shutil.copy2(f"{ROOT}/deploy/forgejo/reference-transaction-swarm-human.sh", hook)
    hook.chmod(0o755)

    def ran(*args):
        return subprocess.run(["git", "-C", bare, *args], env=tree.env, text=True,
                              capture_output=True)  # fmt: skip

    for name in ("main", "integration"):
        was = tree.git(bare, "rev-parse", name)
        # the name it gets is the caller's choice, git's own words too
        for new in ("old", "gc", "pack-refs", "maintenance"):
            said = ran("-c", "a.b=gc", "branch", "-m", name, new)
            assert said.returncode != 0, new
            assert f"{name} is neither deleted nor renamed" in said.stderr
        assert ran("update-ref", "-d", f"refs/heads/{name}").returncode != 0
        assert tree.git(bare, "rev-parse", name) == was
    # nor does a branch become one of `make sync`'s, or stop being one; Forgejo deletes those
    tree.git(bare, "branch", "settle/a", "main")
    for names in (("feature/x", "sync"), ("feature/x", "sync/main"), ("settle/a", "b")):
        assert "no branch is renamed to or from" in ran("branch", "-m", *names).stderr
    assert ran("branch", "-D", "--", "settle/a").returncode == 0
    tree.git(bare, "branch", "gc", "main")
    assert ran("branch", "-m", "gc", "feature/gc").returncode == 0
    assert ran("branch", "-D", "--", "feature/gc").returncode == 0
    # what `make sync` offers for one of them stays until it is there: without the branch the
    # other hook does not know what is not for the other one
    for name in ("main", "integration"):
        offered = f"refs/heads/sync/{name}"
        tip = tree.git(work, "commit-tree", "-m", "x", "-p", name, "HEAD^{tree}")
        tree.git(work, "push", "-q", str(bare), f"{tip}:{offered}")
        for merged in (False, True):
            if merged:
                tree.git(bare, "update-ref", f"refs/heads/{name}", tip)
                tree.git(work, "fetch", "-q", str(bare), f"+{name}:refs/heads/was/{name}")
            for how in (["branch", "-D", f"sync/{name}"], ["update-ref", "-d", offered]):
                said = ran(*how)
                assert merged or "stays until its commits are in" in said.stderr, said.stderr
            assert (ran("rev-parse", "-q", "--verify", offered).returncode != 0) is merged
    tree.git(work, "reset", "-q", "--hard", "was/main")
    # what Forgejo does all day goes on: merges, other branches, and tidying up
    more = tree.git(work, "commit-tree", "-m", "more", "-p", "HEAD", "HEAD^{tree}")
    tree.git(work, "push", "-q", str(bare), f"{more}:refs/heads/main", ":refs/heads/feature/x")
    for command in (["pack-refs", "--all", "--prune"], ["gc", "-q", "--prune=now"]):
        assert ran(*command).returncode == 0, command
    assert ran("branch", "-m", "integration", "old").returncode != 0  # packed by now
    assert tree.git(bare, "for-each-ref", "--format=%(refname:short)") == "integration\nmain"
    assert tree.git(bare, "rev-parse", "main") == more


def test_a_base_nobody_could_check_is_not_red(tree):
    tree.two()
    tree.git(tree.tmp, "clone", "-q", "--bare", str(tree.source("Lib.x")),
             str(tree.tmp / "copies/swarm/Lib.x.git"))  # fmt: skip
    tree.git(tree.tmp / "copies/swarm/Lib.x.git", "branch", "integration", "HEAD")
    with open(tree.tmp / "gitconfig", "a") as f:
        f.write(f'[url "{tree.tmp}/copies/"]\ninsteadOf = http://localhost:3000/\n')
    tree.local("base/Lib.x", "green 0123\n")
    tree.also("no container")
    said = tree.make("repos", "CHECK=1", "REPO=Lib.x").stdout
    assert "Lib.x could not be checked" in said and "green at 0123" in said
    assert tree.local("base/Lib.x") == "green 0123\n"


# --- list and remove --------------------------------------------------------------------


def test_repos_lists_what_each_starts_from(tree):
    tree.two()
    tree.up()
    tree.local("base/app", "green 0123456789abcdef\n")
    tree.local("used-repo", "Lib.x\n")
    tree.state(tree.stub.joinpath("state").read_text() + "busy app\n")
    r = tree.make("repos")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0].startswith("  app ") and "green at 012345678" in lines[0]
    assert "the four agents, 2 task(s) under way" in lines[0]
    assert "swarm-target-app:dev, from /src/app" in lines[1]
    assert lines[2].startswith("* Lib.x ") and "unknown (CHECK=1)" in lines[2]
    assert "a worker of its own, 0 task(s)" in lines[2]


def test_remove_repo_refuses(tree):
    tree.two()
    tree.state(tree.stub.joinpath("state").read_text() + "busy Lib.x\n")
    assert "usage" in tree.refused("remove-repo")
    assert "DATA=all" in tree.refused("remove-repo", "NAME=app", "DATA=all")
    assert "x is not served here: app Lib.x" in tree.refused("remove-repo", "NAME=x")
    assert "2 task(s) on Lib.x" in tree.refused("remove-repo", "NAME=Lib.x")
    assert not re.search(r"^(stop|rm|volume rm|image rm)", tree.calls(), re.M)
    assert tree.local("registry/Lib.x") and "repo-" in tree.yaml()
    tree.setting("")
    assert "swarm's own sample" in tree.refused("remove-repo", "NAME=sandbox-repo")


@pytest.mark.parametrize("name", [
    "acme/lib", "/home/me/src/Lib.x", "Lib.x/", ".", "..", "swarm/", "swarm/Lib.x/", "a b", "-x",
])  # fmt: skip
def test_only_a_name_of_this_forgejo_is_taken(tree, name):
    tree.two()
    tree.local("repos/lib", "/src/lib\n")
    tree.also("busy Lib.x", "busy lib")
    assert "is no name of a repository here" in tree.refused(
        "remove-repo", f"NAME={name}", "DATA=delete")  # fmt: skip
    assert "forgejo_admin" not in tree.calls() and "image rm" not in tree.calls()


def test_the_first_one_goes_and_the_sample_takes_its_place(tree):
    tree.two()
    tree.adds()
    env = tree.dir / "deploy/.env"
    before = env.read_text()
    state = tree.stub.joinpath("state").read_text()
    tree.also("no forgejo_provision.sh sandbox-repo")
    tree.refused("remove-repo", "NAME=app")
    assert env.read_text() == before and " stop " not in tree.calls()  # nothing was changed yet
    tree.state(state + "no forgejo_gates.sh sandbox-repo\n")
    assert "app is out, and sandbox-repo in its place does not run yet: make start" in (
        tree.refused("remove-repo", "NAME=app", "DATA=delete"))  # fmt: skip
    assert " stop agent-backend agent-frontend agent-review agent-triage" in tree.calls()
    assert "FORGEJO_REPO=sandbox-repo" in env.read_text()
    assert tree.local("removed/app") == ""  # a shell that names it does not bring it back
    assert "forgejo_admin.py delete" not in tree.calls()
    # none of its workers is left: its data may go
    assert tree.make("remove-repo", "NAME=app", "DATA=delete").returncode == 0
    tree.setting(before)
    tree.local("first-repo", "app\n")
    tree.local("repos/app", "/src/app\n")
    tree.state(state)
    assert tree.make("remove-repo", "NAME=swarm/app").returncode == 0
    assert "forgejo_gates.sh sandbox-repo swarm-agent:dev" in tree.calls()


def test_the_sample_does_not_push_a_repository_of_its_name_aside(tree):
    tree.two()
    tree.adds()
    before = (tree.dir / "deploy/.env").read_text()
    tree.local("registry/sandbox-repo", "sandbox-repo\n")
    tree.local("repos/sandbox-repo", "/src/sandbox-repo\n")
    said = tree.refused("remove-repo", "NAME=app")
    assert "make remove-repo NAME=sandbox-repo DATA=delete first" in said
    # its copy in Forgejo is what would be served as the sample
    assert tree.make("remove-repo", "NAME=sandbox-repo").returncode == 0
    assert "NAME=sandbox-repo DATA=delete first" in tree.refused("remove-repo", "NAME=app")
    tree.state(SPINE)
    # the first place is deploy/.env's to give up, not a shell's
    mine, tree.env = tree.env, tree.env | {"FORGEJO_REPO": "own"}
    assert "unset it" in tree.refused("remove-repo", "NAME=own")
    tree.env = mine
    assert (tree.dir / "deploy/.env").read_text() == before
    tree.setting(before.replace("=app", "=sandbox-repo"))
    said = tree.refused("remove-repo", "NAME=sandbox-repo", "DATA=delete")
    assert "SWARM_REPOS_AT_ONCE=0 make add-repo" in said and "until make start" in said
    assert "forgejo_admin.py delete" not in tree.calls() and " stop " not in tree.calls()


@pytest.mark.parametrize("first", ["Lib.x", "app"])
@pytest.mark.parametrize("written", ["Lib.x", "lib.X"])
def test_a_further_one_that_deploy_env_names_goes_too(tree, written, first):
    """It was made the first one by hand, in whatever letters, and then `make swarm` was run
    alone, or nothing: what it had beside the others is there still."""
    tree.two()
    tree.adds()
    tree.local("first-repo", first + "\n")
    key = tree.up()
    settings = (tree.dir / "deploy/.env").read_text()
    app, image = tree.bash("target_tag app; target_tag Lib.x").split()
    tree.setting(settings.replace("FORGEJO_REPO=app", f"FORGEJO_REPO={written}")
                 .replace(f"AGENT_IMAGE={app}", f"AGENT_IMAGE={image}"))  # fmt: skip
    assert tree.bash("place_of Lib.x; repo_image Lib.x").split() == ["first", image]
    if first == "app":  # started with another name than deploy/.env has: on its own image
        assert tree.bash("repo_image app").strip() == app
    said = tree.make("remove-repo", "NAME=lib.x")
    assert said.returncode == 0, said.stderr
    assert tree.local("registry/Lib.x") is None and tree.local("removed/lib.x") == ""
    assert tree.gone(key) and f"-m agent.repos forget {key}" in tree.calls()
    assert "Lib.x" not in tree.bash("all_repos").split()
    left, its = ("app", app) if first == "app" else ("sandbox-repo", "swarm-agent:dev")
    now = (tree.dir / "deploy/.env").read_text()
    assert f"FORGEJO_REPO={left} " in now and f"AGENT_IMAGE={its} " in now
    assert tree.local("first-repo") == left + "\n"
    assert ("deploy/.env named it: it has app again" in said.stdout) is (first == "app")


@pytest.mark.parametrize("at_once", ["1", "0"])
def test_what_deploy_env_names_can_be_added(tree, at_once):
    tree.two()
    tree.adds()
    settings = (tree.dir / "deploy/.env").read_text()
    tree.setting(settings.replace("FORGEJO_REPO=app", "FORGEJO_REPO=Lib.x")
                 + f"SWARM_REPOS_AT_ONCE={at_once}\n")  # fmt: skip
    tree.local("first-repo", "app\n")
    tree.also("busy Lib.x")
    assert "2 task(s) on Lib.x" in tree.refused("add-repo", f"SRC={tree.source('Lib.x')}")
    assert tree.local("first-repo") == "app\n" and tree.local("registry/Lib.x")


def test_remove_repo_takes_the_containers_and_keeps_the_data(tree):
    tree.two()
    key = tree.up()
    tree.local("used-repo", "Lib.x\n")
    tree.local("base/Lib.x", "green 0\n")
    r = tree.make("remove-repo", "NAME=lib.x")
    assert r.returncode == 0, r.stderr
    calls = tree.calls()
    assert f"stop -t 30 id-repo-{key}-agent" in calls and tree.gone(key)
    for part in ("runner", "checker", "socket"):  # the first two hold copies of secrets
        assert f"volume rm deploy_repo-{key}-gates-{part}" in calls
    assert f"-m agent.repos forget {key}" in calls
    assert "image rm" not in calls and "delete" not in calls and "UPDATE" not in calls
    assert "stop -t 30 id-agent" not in calls
    assert tree.local("registry/Lib.x") is None and "repo-" not in tree.yaml()
    assert tree.local("used-repo") is None
    assert tree.local("repos/Lib.x") == "/src/Lib.x\n" and tree.local("base/Lib.x")
    assert "make add-repo SRC='/src/Lib.x' NAME=Lib.x" in r.stdout
    tree.env["FORGEJO_REPO"] = "Lib.x"  # a shell that still names it
    assert tree.bash("first_repo").strip() == "app"
    tree.bash("enter Lib.x")  # back again
    assert tree.local("removed/lib.x") is None
    tree.local("removed/lib.x", "")
    tree.bash("become_first Lib.x")  # or in the first place
    assert tree.local("removed/lib.x") is None


@pytest.mark.parametrize("served", [True, False])
def test_data_goes_only_when_asked_for(tree, served):
    tree.two()
    image = tree.bash("target_tag Lib.x").strip()
    (tree.dir / "deploy/.secrets/runner-Lib.x.secret").write_text("s")
    notes = ("base/Lib.x", "branch/Lib.x", "source-at/Lib.x", "image-of/Lib.x")
    for note in notes:
        tree.local(note, "x\n")
    if not served:  # taken out before, its data kept
        assert tree.make("remove-repo", "NAME=Lib.x").returncode == 0
    r = tree.make("remove-repo", "NAME=Lib.x", "DATA=delete")
    assert r.returncode == 0, r.stderr
    calls = tree.calls()
    [asked] = [c for c in calls.splitlines() if c.endswith("forgejo_admin.py delete")]
    assert "-e FORGEJO_REPO=Lib.x" in asked and f"image rm {image}" in calls
    assert "-v repo=swarm/Lib.x" in calls
    assert tree.local("repos/Lib.x") is None and tree.local("repos/app")
    assert not (tree.dir / "deploy/.secrets/runner-Lib.x.secret").exists()
    assert not any(tree.local(note) for note in notes)  # another of that name starts anew
