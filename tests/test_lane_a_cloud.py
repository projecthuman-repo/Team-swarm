# ruff: noqa: E501, F811 - fixtures are imported, then requested by name
"""PHC-fit round, A3: `make cloud-model up|status|down` against stand-ins for `gh` and for a
cloud's command line. No real codespace and no real cloud was asked: docs/CLOUD.md says so."""

import functools
import os
import re
import shutil
import signal
import subprocess
import time

import pytest

from tests.test_lane_a_models import BY_NAME, Machine
from tests.test_p1_commands import ROOT

GH = r"""#!/bin/bash
echo "gh $*" >> "$STUB/gh-calls"
at="$STUB/spaces"; mkdir -p "$at"
case "$*" in
  "auth status") [ ! -e "$STUB/signed-out" ] ;;
  "api user"*) [ ! -e "$STUB/no-answer" ] || exit 1; cat "$STUB/login" 2> /dev/null || echo me ;;
  api*codespaces/machines*) printf 'basicLinux32gb\t0\t8192\t2000000\npremiumLinux\t0\t32768\t8000000\nlargePremiumLinux\t0\t65536\t16000000\nxLargePremiumLinux\t0\t131072\t32000000\n' ;;
  "codespace create"*) [ ! -e "$STUB/no-create" ] || { echo "HTTP 402: spending limit" >&2; exit 1; }
    shift 2; while [ $# -gt 0 ]; do [ "$1" != -d ] || name="$2"; shift; done
    echo "$name" > "$at/space-1"; echo space-1 ;;
  "codespace ssh"*" -L "*) if [ -e "$STUB/stopped" ]; then echo swarm-model-stopped; else exec sleep 300; fi ;;
  "codespace ssh"*) cat > "$STUB/sent"; printf '%s' "${@: -1}" > "$STUB/far-$(ls "$STUB" | grep -c '^far-')"
    if [ -e "$STUB/hangs" ]; then sleep 30; fi; [ ! -e "$STUB/no-ssh" ] ;;
  "codespace list"*state*) [ ! -e "$at/space-1" ] || cat "$STUB/space-state" 2> /dev/null || echo Available ;;
  "codespace list"*displayName*) [ ! -e "$STUB/no-answer" ] || exit 1; echo "other-1 somebody's"; [ ! -e "$at/space-1" ] || echo "space-1 $(cat "$at/space-1")" ;;
  "codespace delete"*) [ -e "$STUB/sticky" ] || rm -f "$at/space-1" ;;
  *) echo "gh: what is $*?" >&2; exit 2 ;;
esac
"""

# a job of a shell's background ignores Ctrl-C, and so would what these tests start
HEARS = functools.partial(signal.signal, signal.SIGINT, signal.SIG_DFL)


class Cloud(Machine):
    def __init__(self, tmp):
        super().__init__(tmp)
        for name in ("cloud_model.sh", "cloud_standin.sh", "model_remote.sh"):
            shutil.copy2(f"{ROOT}/scripts/{name}", self.dir / "scripts")
        shutil.copytree(f"{ROOT}/deploy/cloud", self.dir / "deploy/cloud")
        self.tool("gh", GH.removeprefix("#!/bin/bash\n"))
        for tool in ("nohup", "setsid", "pgrep"):
            (self.stub / tool).symlink_to(shutil.which(tool))
        self.env |= {"CLOUD_STANDIN": str(tmp / "cloud"), "CLOUD_WAIT": "3", "CLOUD_SETTLE_S": "0", "CLOUD_LOOK_S": "0.1",
                     "CLOUD_CODESPACE_REPO": "me/app", "CLOUD_STANDIN_ADDRESS": "swarm@192.0.2.7"}  # fmt: skip
        self.script(
            "start.sh",
            'echo "start with $(tr "\\n" " " < deploy/.env)" >> "$STUB/calls"\n[ ! -e "$STUB/no-start" ]',
        )
        # the tunnel's image: it makes a key, and takes what is sent to the other machine
        docker = (self.stub / "docker").read_text()
        (self.stub / "docker").write_text(docker.replace("#!/bin/bash\n", """#!/bin/bash
case "$*" in
  *"--entrypoint ssh swarm-tunnel:dev"*) echo "$*" >> "$STUB/calls"
    cat > "$STUB/sent"; printf '%s' "${@: -1}" > "$STUB/far-$(ls "$STUB" | grep -c '^far-')"
    if [ -e "$STUB/hangs" ]; then sleep 30; fi
    case "$*" in *api/version*) [ ! -e "$STUB/no-ollama" ]; exit ;; esac
    if [ -e "$STUB/no-sudo" ]; then echo "this user cannot stop the machine" >&2; exit 1; fi
    [ ! -e "$STUB/no-ssh" ]; exit ;;
  *"--entrypoint ssh-keygen swarm-tunnel:dev"*" -R "*) echo "$*" >> "$STUB/calls"; exit 0 ;;
  *"--entrypoint ssh-keygen swarm-tunnel:dev"*) echo "ssh-ed25519 AAAApublic swarm-model"; exit 0 ;;
  *"--entrypoint sh swarm-tunnel:dev"*ssh-keygen*) echo "PRIVATE KEY"; exit 0 ;;
  "network inspect bridge") echo '"Gateway": "172.17.0.1"'; exit 0 ;;
esac
""", 1))  # fmt: skip
        self.state("up postgres\nup openbao\nup forgejo\n")
        (self.dir / "deploy/.local/logs").mkdir(parents=True)

    def says(self, word):
        (self.stub / word).touch()

    def make(self, *args, **env):  # as Machine's, with time for a busy machine
        return subprocess.run(["make", "-s", *args], cwd=self.dir, env=self.env | env, text=True,
                              capture_output=True, timeout=240)  # fmt: skip

    def cloud(self, *words, ok=True, **env):
        r = self.make("cloud-model", *words, **env)
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        return r.stdout + r.stderr

    def gh_calls(self):
        path = self.stub / "gh-calls"
        return path.read_text() if path.exists() else ""

    def machines(self):
        return (
            sorted(p.name for p in (self.tmp / "cloud").iterdir())
            if (self.tmp / "cloud").exists()
            else []
        )

    def name(self):
        [path] = (self.dir / "deploy/.local/cloud").glob("swarm-model-*")
        return path.name

    def kept(self, vm):
        return (self.tmp / "cloud" / vm).read_text()

    def far(self, n):  # the n-th command that was sent to the machine
        return (self.stub / f"far-{n}").read_text()

    def toml(self, name, words):  # another command in the cloud's file; what it was
        path = self.dir / "deploy/cloud/example.toml"
        was = path.read_text()
        lines = [f"{name} = {words}" if x.startswith(f"{name} =") else x for x in was.splitlines()]
        path.write_text("\n".join(lines) + "\n")
        return was

    def noted(self):
        [path] = (self.dir / "deploy/.local/cloud").glob("swarm-model-*")
        return dict(x.split("=", 1) for x in path.read_text().splitlines())


@pytest.fixture
def cloud(tmp_path):
    made = Cloud(tmp_path)
    yield made
    for path in (made.dir / "deploy/.local/cloud").glob("swarm-model-*"):  # its tunnel
        for line in path.read_text().splitlines():
            if line.startswith("tunnel="):
                subprocess.run(["pkill", "-P", line.removeprefix("tunnel=")])
                try:
                    os.kill(int(line.removeprefix("tunnel=")), signal.SIGTERM)
                except ProcessLookupError:
                    pass


UP = ("up", "MODEL=ornith-35b")
MINE = {"CLOUD": "example", "CLOUD_BUDGET_USD": "5"}
SPACE = {"CLOUD": "codespace", "CLOUD_CORE_HOURS": "40"}


# --- the limits ---------------------------------------------------------------------------


@pytest.mark.parametrize("env, says", [
    ({"CLOUD": "example"}, "off: CLOUD_BUDGET_USD is 0"),
    ({"CLOUD": "codespace"}, "off: CLOUD_CORE_HOURS is 0"),
    ({"CLOUD": "example", "CLOUD_CORE_HOURS": "99"}, "off: CLOUD_BUDGET_USD is 0"),  # not the other one's
    ({"CLOUD": "example", "CLOUD_BUDGET_USD": "1.19"}, "that is over the limit: nothing was made"),  # 2 h at 0.60
    ({"CLOUD": "codespace", "CLOUD_CORE_HOURS": "19"}, "that is over the limit: nothing was made"),  # 2.5 h of 8
    ({"CLOUD": "codespace", "CLOUD_CORE_HOURS": "99", "CLOUD_IDLE_MINUTES": "241"}, "240 at most"),
    ({"CLOUD": "machine", "CLOUD_SSH": "-oProxyCommand=x@h"}, "CLOUD=machine needs CLOUD_SSH"),
    ({**MINE, "CLOUD_MAX_HOURS": "9"}, "over the limit"),
    ({**MINE, "CLOUD_BUDGET_USD": "5; touch x"}, "dollars, as 5 or 2.50"),
    ({**MINE, "CLOUD_MAX_HOURS": "two"}, "a whole number"),
    ({**MINE, "CLOUD_MAX_HOURS": "99999999999999"}, "at most 9999"),  # it would count past the end
    ({**MINE, "CLOUD_MAX_HOURS": "010"}, "a whole number"),
    ({**MINE, "CLOUD_IDLE_MINUTES": "0"}, "CLOUD_IDLE_MINUTES from 5"),
    ({**MINE, "CLOUD": "none"}, "CLOUD=none: machine, codespace, or a file"),
    ({**MINE, "CLOUD": "../example"}, "CLOUD=../example"),
    ({"CLOUD_BUDGET_USD": "5"}, "CLOUD=machine (one you have)"),
])  # fmt: skip
def test_nothing_is_made_without_a_limit_that_holds(cloud, env, says):
    assert says in cloud.cloud(*UP, ok=False, **env)
    assert cloud.machines() == [] and "create" not in cloud.gh_calls()
    assert not list((cloud.dir / "deploy/.local/cloud").glob("swarm-model-*"))
    assert cloud.env_file() == "" and "start with" not in cloud.calls()


def test_what_was_used_before_counts(cloud):
    old = cloud.dir / "deploy/.local/cloud/swarm-model-1"
    old.parent.mkdir(parents=True)
    old.write_text(
        "kind=example\nunit=priced\ntype=x\nbegun=1000\nrate=1000000\nhours=9\nmodel=m\nended=15400\n"
    )
    said = cloud.cloud(*UP, ok=False, **MINE)  # 4 h at $1, and 1.20 more
    assert "$1.20 for 2 hour(s), and $4.00 used before; the limit is $5.00" in said
    assert "over the limit" in said and cloud.machines() == []
    assert cloud.cloud(*UP, **MINE | {"CLOUD_BUDGET_USD": "5.20"})


def test_a_model_that_no_machine_holds(cloud):
    own = cloud.dir / "deploy/.local/models.toml"
    own.write_text('[[model]]\nname = "big"\ntag = "big:1"\nbytes = 9\ngpu_mb = 90000\nram_mb = 200000\n'
                   'window = 16384\nroles = "architect editor"\n')  # fmt: skip
    assert "no machine in deploy/cloud/example.toml holds big, which needs 90000 MiB" in cloud.cloud(
        "up", "MODEL=big", ok=False, **MINE)  # fmt: skip
    assert "no codespace of me/app holds big" in cloud.cloud("up", "MODEL=big", ok=False, **SPACE)


# --- a cloud's own command line ---------------------------------------------------------------


def test_up_and_down_with_a_command_line_of_ones_own(cloud):
    before = "X=1\nMODEL_SERVER=container # make start\nAIDER_MODEL=ollama/mine:1\n"
    (cloud.dir / "deploy/.env").write_text(before)
    said = cloud.cloud(*UP, **MINE)
    assert (
        "machine:  small-gpu, 24000 MiB of graphics memory, $0.60 an hour" in said
    )  # the cheapest that holds it
    [vm] = cloud.machines()
    name = cloud.name()
    # 2: the cloud's own limit; the stand-in refuses without the key
    assert cloud.kept(vm).split() == [name, "small-gpu", "2"]
    # the timer, on the machine: hours, minutes; then the model server is waited for
    assert "sh watch.sh 2 30 machine" in cloud.far(0) and "swarm@192.0.2.7" in cloud.calls()
    assert "/api/version" in cloud.far(1)
    text = cloud.env_file()
    tag = BY_NAME["ornith-35b"]["tag"]
    for line in ("MODEL_SERVER=remote", "MODEL_SSH=swarm@192.0.2.7", f"AIDER_MODEL=ollama/{tag}"):
        assert f"{line} # make start\n" in text
    assert "start with" in cloud.calls() and "mine:1" not in text
    assert "one is there already" in cloud.cloud(*UP, ok=False, **MINE)
    status = cloud.cloud("status", CLOUD_BUDGET_USD="5")
    assert (
        f"{name}  example small-gpu, ornith-35b, 0.0 h of 2, $0.0" in status
        and "is there" in status
    )
    assert "of $5.00 (CLOUD_BUDGET_USD)" in status
    said = cloud.cloud("down")
    assert f"{name} is deleted, and its cloud does not have it any more" in said
    assert cloud.machines() == [] and cloud.env_file() == before
    assert "ssh-keygen" in cloud.calls() and "-R 192.0.2.7" in cloud.calls()  # another may get it
    assert "deleted" in cloud.cloud("status")
    assert "there is nothing to delete" in cloud.cloud("down")


def test_the_words_are_no_targets_of_their_own(cloud):
    """`down` alone takes the whole swarm down."""
    for words in (("status",), ("down",), ("up",), ("down", "-j4"), ("up", "-j4")):
        said = cloud.make("cloud-model", *words, "-n").stdout
        assert cloud.make(words[0], "cloud-model", *words[1:], "-n").stdout == said
        assert (
            "compose" not in said
            and "status.sh" not in said
            and "cloud_model.sh " + words[0] in said
        )
    cloud.cloud("down")
    assert "compose" not in cloud.calls()
    for others in (("stop",), ("status", "stop"), ("up", "start")):
        r = cloud.make("cloud-model", *others)
        assert r.returncode != 0 and "nothing else on that line" in r.stderr
    assert "compose" not in cloud.calls()
    assert "compose" in cloud.make("down", "-n").stdout


@pytest.mark.parametrize("fails, says", [
    ("no-ssh", "its timer could not be set"), ("no-address", "it has no address"),
    ("no-sudo", "its timer could not be set: this user cannot stop the machine"),
    ("no-ollama", "no model server came up there"), ("no-id", "the machine was not made"),
])  # fmt: skip
def test_one_that_is_half_there_is_deleted(cloud, fails, says):
    before = "MODEL_SERVER=container\n"
    (cloud.dir / "deploy/.env").write_text(before)
    if fails == "no-address":
        toml = cloud.dir / "deploy/cloud/example.toml"
        toml.write_text(toml.read_text().replace('"address", "{id}"', '"address", "nobody"'))
    if fails == "no-id":  # an option of the cloud's own command
        cloud.toml(
            "create",
            '["sh", "-c", "scripts/cloud_standin.sh create $0 $1 2 $2; echo --all", "{name}", "{type}", "{public_key}"]',
        )
    cloud.says(fails)
    said = cloud.cloud(*UP, ok=False, **MINE)
    assert says in said and "nothing of swarm-model-" in said and cloud.machines() == []
    assert cloud.env_file() == before and "ended" in cloud.noted()


@pytest.mark.parametrize("command, words", [
    ("delete", '["true"]'),  # it is still there
    ("list", '["sh", "-c", "exit 1"]'),  # nobody knows: the network, a login that ran out
    ("list", '["cat", "/nowhere"]'),
])  # fmt: skip
def test_a_machine_that_is_not_gone_is_said(cloud, command, words):
    cloud.cloud(*UP, **MINE)
    was = cloud.toml(command, words)
    said = cloud.cloud("down", ok=False)
    assert "is not known to be gone" in said and "look at your cloud yourself" in said
    assert "ended" not in cloud.noted()
    assert "MODEL_SERVER=remote" not in cloud.env_file()  # the settings are back in any case
    assert (cloud.machines() == []) is (command == "list")  # it is asked for in any case
    (cloud.dir / "deploy/cloud/example.toml").write_text(was)
    assert "is deleted" in cloud.cloud("down")


def test_a_machine_whose_file_is_gone(cloud):
    """The settings come back, and it is not said to be deleted."""
    cloud.cloud(*UP, **MINE)
    toml = cloud.dir / "deploy/cloud/example.toml"
    toml.rename(toml.with_suffix(".away"))
    said = cloud.cloud("down", ok=False)
    assert "is not known to be gone" in said and "example.toml is not there" in said
    assert cloud.env_file() == "" and "may be there" in cloud.cloud("status")


@pytest.mark.parametrize("env, at", [(MINE, "far-0"), (SPACE, "far-0"), (MINE, "made")])
def test_interrupted_it_leaves_no_machine(cloud, env, at):
    """Until its timer runs nothing but this stops it."""
    if at == "made":  # made, and its id not said yet
        cloud.toml(
            "create",
            '["sh", "-c", "scripts/cloud_standin.sh create $0 $1 2 $2 > /dev/null; touch $STUB/made; sleep 1", "{name}", "{type}", "{public_key}"]',
        )
    cloud.says("hangs")
    up = subprocess.Popen(["make", "-s", "cloud-model", *UP], cwd=cloud.dir, env=cloud.env | env | {"STUB": str(cloud.stub)},
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=HEARS)  # fmt: skip
    end = time.monotonic() + 30
    while not (cloud.stub / at).exists() and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.3)
    os.killpg(up.pid, signal.SIGINT)
    said = up.communicate(timeout=60)[0]
    end = time.monotonic() + 20  # make goes first
    while "ended" not in cloud.noted() and time.monotonic() < end:
        time.sleep(0.1)
    assert "ended" in cloud.noted(), said
    assert cloud.machines() == [] and not (cloud.stub / "spaces/space-1").exists()
    assert cloud.env_file() == ""


def started(cloud, env, *words, **popen):
    return subprocess.Popen(["make", "-s", "cloud-model", *(words or UP)], cwd=cloud.dir, env=cloud.env | env | {"STUB": str(cloud.stub)},
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=HEARS, **popen)  # fmt: skip


def until(what, seconds=30):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.05)
    assert what()


SLOW = ('["sh", "-c", "touch $STUB/asked; sleep 2; scripts/cloud_standin.sh create $0 $1 2 $2", '
        '"{name}", "{type}", "{public_key}"]')  # fmt: skip


def test_down_does_not_close_what_up_is_making(cloud):
    cloud.toml("create", SLOW)
    up = started(cloud, MINE)
    until((cloud.stub / "asked").exists)
    assert "is being made" in cloud.cloud("status")
    assert "is at work here" in cloud.cloud("down", ok=False)
    assert "ended" not in cloud.noted()
    said = up.communicate(timeout=60)[0]
    assert up.returncode == 0, said
    assert "is there" in cloud.cloud("status") and "is deleted" in cloud.cloud("down")
    assert cloud.machines() == []


def test_a_list_that_never_showed_it_proves_nothing(cloud):
    """Another region's list, or a create that timed out here and goes on there."""
    was = cloud.toml("list", '["true"]')
    said = cloud.cloud(*UP, ok=False, CLOUD_SETTLE_S="900", **MINE)
    assert "it is not in the list of your cloud" in said and "is no proof yet" in said
    assert "may still be there and cost" in said and "ended" not in cloud.noted()
    assert "is not known to be gone" in cloud.cloud("down", ok=False, CLOUD_SETTLE_S="900")
    assert "one is there already" in cloud.cloud(*UP, ok=False, **MINE)
    (cloud.dir / "deploy/cloud/example.toml").write_text(was)
    assert "is deleted" in cloud.cloud("down")  # a quarter of an hour later


def test_a_list_with_tabs(cloud):
    cloud.toml(
        "create",
        '["sh", "-c", "scripts/cloud_standin.sh create $0 $1 2 $2 > /dev/null; exit 1", "{name}", "{type}", "{public_key}"]',
    )
    (cloud.dir / "scripts/tabs.sh").write_text(
        "#!/bin/bash\nscripts/cloud_standin.sh list | tr ' ' '\\t'\n"
    )
    (cloud.dir / "scripts/tabs.sh").chmod(0o755)
    cloud.toml("list", '["scripts/tabs.sh"]')
    said = cloud.cloud(*UP, ok=False, **MINE)  # made, and its id never said
    assert "nothing of swarm-model-" in said and cloud.machines() == []


def test_a_list_whose_id_is_an_option_is_no_list(cloud):
    cloud.cloud(*UP, **MINE)
    (cloud.dir / "scripts/odd.sh").write_text(f"#!/bin/bash\necho '--all {cloud.name()}'\n")
    (cloud.dir / "scripts/odd.sh").chmod(0o755)
    was = cloud.toml("list", '["scripts/odd.sh"]')
    (cloud.dir / "scripts/del.sh").write_text('#!/bin/bash\necho "$*" >> "$STUB/deleted"\n')
    (cloud.dir / "scripts/del.sh").chmod(0o755)
    cloud.toml("delete", '["scripts/del.sh", "{id}"]')
    assert "is not known to be gone" in cloud.cloud("down", ok=False)
    assert "--all" not in (cloud.stub / "deleted").read_text()
    (cloud.dir / "deploy/cloud/example.toml").write_text(was)
    assert "is deleted" in cloud.cloud("down")


@pytest.mark.parametrize("sticky", [False, True])
def test_interrupted_with_a_pipe_behind_it(cloud, sticky):
    """`… | tee log`: tee goes first, and what is said then must not end the clean-up; and
    what cannot be deleted is said on the terminal, not in a log."""
    cloud.says("hangs")
    if sticky:
        cloud.toml("delete", '["false"]')
    read, write = os.pipe()
    terminal = cloud.tmp / "terminal"
    with open(terminal, "wb") as err:
        up = subprocess.Popen(["bash", "scripts/cloud_model.sh", "up"], cwd=cloud.dir, stdout=write if not sticky else err,
                              stderr=write if not sticky else err, start_new_session=True, preexec_fn=HEARS,
                              env=cloud.env | MINE | {"STUB": str(cloud.stub), "MODEL_TYPED": "ornith-35b"})  # fmt: skip
    os.close(write)
    until((cloud.stub / "far-0").exists)
    os.close(read)
    os.killpg(up.pid, signal.SIGINT)
    up.wait(timeout=60)
    assert (cloud.machines() == []) is not sticky and ("ended" in cloud.noted()) is not sticky
    if sticky:
        assert (
            "interrupted" in terminal.read_text()
            and "may still be there and cost" in terminal.read_text()
        )


def test_its_hours_are_counted_from_when_it_was_asked_for(cloud):
    cloud.toml("create", SLOW)
    cloud.cloud(*UP, **MINE)
    over = int(cloud.far(0).split("watch.sh 2 30 machine ")[1].split()[0])
    assert over >= 2


def test_a_name_in_the_shell_is_not_a_codespace_of_ours(cloud):
    cloud.cloud(*UP, SPACE="theirs", ADDRESS="x@theirs", **MINE)
    assert "theirs" not in cloud.gh_calls() + cloud.calls() and "sh watch.sh" in cloud.far(0)


@pytest.mark.parametrize("ends, counts", [("yes", "20.00"), ("", "960.00")])
def test_what_has_stopped_by_itself_counts_no_more(cloud, ends, counts):
    old = cloud.dir / "deploy/.local/cloud/swarm-model-1"
    old.parent.mkdir(parents=True)
    old.write_text(
        f"kind=codespace\nunit=cores\ntype=x\nbegun={int(time.time()) - 5 * 86400}\nhours=2\nmodel=m\nidle=30\nends={ends}\nrate=8000000\n"
    )
    said = re.search(r"([0-9.]+) core hours", cloud.cloud("status"))
    # by the clock, and a minute that has begun counts: two of them on a busy machine
    assert said and 0 <= float(said[1]) - float(counts) < 0.3, said


def test_one_word_and_no_second(cloud):
    assert "one of up, status and down, not up down" in cloud.cloud(
        "up", "down", "MODEL=ornith-35b", ok=False, **MINE
    )
    assert cloud.machines() == []


def test_while_a_machine_of_ones_own_is_connected(cloud):
    cloud.cloud(*UP, CLOUD="machine", CLOUD_SSH="me@far:2222")
    said = cloud.cloud(*UP, ok=False, **MINE)
    assert "is connected: make cloud-model down first" in said and cloud.machines() == []


def test_two_at_once_and_one_that_was_killed(cloud):
    lock = cloud.dir / "deploy/.local/cloud/lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(str(os.getpid()))
    assert "another make cloud-model is at work" in cloud.cloud(*UP, ok=False, **MINE)
    assert cloud.machines() == []
    gone = subprocess.Popen(["true"])
    gone.wait()
    (lock / "pid").write_text(str(gone.pid))
    cloud.cloud(*UP, **MINE)
    assert not lock.exists()


def test_without_its_record_nothing_is_made(cloud):
    (cloud.dir / "deploy/.local/cloud").write_text("in the way\n")
    assert "nothing was made" in cloud.cloud(*UP, ok=False, **MINE)
    assert cloud.machines() == [] and cloud.env_file() == ""


def test_when_start_fails_the_machine_stays_known(cloud):
    cloud.says("no-start")
    said = cloud.cloud(*UP, ok=False, **MINE)
    assert "make start did not end well. The machine is there and counts" in said
    assert len(cloud.machines()) == 1 and "ended" not in cloud.noted()
    assert "is there" in cloud.cloud("status")
    assert "is deleted" in cloud.cloud("down") and cloud.env_file() == "" and not cloud.machines()


def test_settings_of_another_model_server_do_not_stand_in_the_way(cloud):
    before = ("MODEL_SERVER=host\nMODEL_SERVER_HOST=172.17.0.1\nMODEL_SERVER_PORT=8000\n"
              "OLLAMA_API_BASE=http://172.17.0.1:11434\n")  # fmt: skip
    (cloud.dir / "deploy/.env").write_text(before)
    cloud.cloud(*UP, MODEL_SERVER_PORT="7000", OLLAMA_CONTEXT_LENGTH="4096", **MINE)
    text = cloud.env_file()
    for name in ("MODEL_SERVER_HOST", "MODEL_SERVER_PORT", "OLLAMA_API_BASE", "7000", "4096"):
        assert name not in text, text
    assert "is deleted" in cloud.cloud("down") and cloud.env_file() == before
    cloud.cloud(*UP, **MINE)  # and a second time
    assert "is deleted" in cloud.cloud("down") and cloud.env_file() == before


def test_a_price_that_is_no_number_is_no_price(cloud):
    toml = cloud.dir / "deploy/cloud/example.toml"
    toml.write_text(toml.read_text().replace("usd_per_hour = 0.60", "usd_per_hour = 0,60"))
    said = cloud.cloud(*UP, **MINE)
    assert "small-gpu is left out" in said and "machine:  large-gpu" in said


def test_a_clock_that_went_back_gives_no_money_back(cloud):
    old = cloud.dir / "deploy/.local/cloud/swarm-model-1"
    old.parent.mkdir(parents=True)
    old.write_text(
        "kind=example\nunit=priced\ntype=x\nbegun=15400\nrate=1000000\nhours=4\nmodel=m\nended=1000\n"
    )
    assert "and $4.00 used before" in cloud.cloud(*UP, ok=False, **MINE)


def test_a_cloud_that_does_not_delete_by_itself_is_warned_of(cloud):
    toml = cloud.dir / "deploy/cloud/example.toml"
    toml.write_text(toml.read_text().replace("deletes_itself = true", "deletes_itself = false"))
    assert "whether your cloud then stops asking for money is yours to know" in cloud.cloud(
        *UP, **MINE
    )


def test_no_shell_reads_a_clouds_words(cloud):
    toml = cloud.dir / "deploy/cloud/example.toml"
    pwned = cloud.tmp / "pwned"
    toml.write_text(toml.read_text().replace('type = "small-gpu"', f'type = "$(touch {pwned});x"'))
    cloud.cloud(*UP, **MINE)
    assert not pwned.exists() and f"$(touch {pwned});x" in cloud.kept(cloud.machines()[0])


# --- a codespace ------------------------------------------------------------------------------


def test_up_and_down_with_a_codespace(cloud):
    said = cloud.cloud(*UP, **SPACE)
    # 22,682 MiB and 2 GiB for the rest: the one with 32 GB
    assert "a codespace premiumLinux of me/app, 8 cores, 32768 MiB of memory" in said
    assert (
        "20.00 core hours for 2 hour(s) and the 30 minutes after which GitHub stops it, and 0.00 used"
        in said
    )
    [create] = [x for x in cloud.gh_calls().splitlines() if "codespace create" in x]
    assert (
        "-R me/app -m premiumLinux" in create
        and "--idle-timeout 30m --retention-period 24h" in create
    )
    assert "sh watch.sh 2 30 codespace" in cloud.far(0)
    end = time.monotonic() + 5
    while "-L 172.17.0.1:11435:127.0.0.1:11434" not in cloud.gh_calls() and time.monotonic() < end:
        time.sleep(0.05)
    assert (
        "-L 172.17.0.1:11435:127.0.0.1:11434" in cloud.gh_calls()
    )  # where containers reach it, and no network
    text = cloud.env_file()
    for line in ("MODEL_SERVER=host", "MODEL_SERVER_HOST=172.17.0.1", "MODEL_SERVER_PORT=11435",
                 "OLLAMA_API_BASE=http://172.17.0.1:11435", "MODEL_WAIT=1"):  # fmt: skip
        assert f"{line} # make start\n" in text
    pid = int(cloud.noted()["tunnel"])
    os.kill(pid, 0)
    assert "0.0 h of 2" in cloud.cloud("status") and "core hours; is there" in cloud.cloud("status")
    assert "is deleted" in cloud.cloud("down")
    assert "codespace delete -c space-1 --force" in cloud.gh_calls()
    end = time.monotonic() + 5
    while (
        time.monotonic() < end
        and subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0
    ):
        time.sleep(0.05)
    assert subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode != 0
    assert cloud.env_file() == ""


def test_a_codespace_that_was_not_made_leaves_nothing(cloud):
    cloud.says("no-create")
    said = cloud.cloud(*UP, ok=False, **SPACE)
    assert "gh made no codespace: HTTP 402: spending limit" in said
    assert "ended" in cloud.noted() and cloud.env_file() == ""


def test_no_codespace_where_containers_could_not_reach_it(cloud):
    docker = cloud.stub / "docker"
    docker.write_text(docker.read_text().replace('"Gateway": "172.17.0.1"', ""))
    assert "no bridge with an address" in cloud.cloud(*UP, ok=False, **SPACE)
    assert "codespace create" not in cloud.gh_calls()


def test_after_a_restart_status_brings_the_tunnel_back(cloud):
    cloud.cloud(*UP, **SPACE)
    subprocess.run(["pkill", "-P", cloud.noted()["tunnel"]])
    os.kill(int(cloud.noted()["tunnel"]), signal.SIGTERM)
    assert the_tunnel(cloud) == "ended"
    assert "its tunnel had ended and is tried again" in cloud.cloud("status")
    assert the_tunnel(cloud) == "there" and "tried again" not in cloud.cloud("status")


def the_tunnel(cloud):
    """Its process, looked at until it ends or three seconds are over."""
    pid, end = cloud.noted()["tunnel"], time.monotonic() + 3
    while time.monotonic() < end:
        if (
            subprocess.run(
                ["ps", "-ww", "-o", "args=", "-p", pid], capture_output=True, text=True
            ).stdout.count("swarm-cloud")
            == 0
        ):
            return "ended"
        time.sleep(0.05)
    return "there"


@pytest.mark.parametrize("state, stopped, tunnels, end", [
    ("ShuttingDown", False, 0, "ended"), ("Shutdown", False, 0, "ended"), ("Starting", False, 0, "there"),
    ("Available", True, 1, "ended"), ("Available", False, 1, "there"),
])  # fmt: skip
def test_the_tunnel_does_not_wake_a_codespace_that_has_stopped(cloud, state, stopped, tunnels, end):
    """`gh codespace ssh` starts one that is stopped: its timer would stop it for nothing."""
    (cloud.stub / "space-state").write_text(state + "\n")
    if stopped:
        cloud.says("stopped")
    cloud.cloud(*UP, CLOUD_AGAIN_S="0.2", **SPACE)
    assert the_tunnel(cloud) == end
    assert sum(" -L " in x for x in cloud.gh_calls().splitlines()) == tunnels


def test_what_a_cloud_says_is_counted_only_when_it_is_a_number(cloud):
    gh, pwned = cloud.stub / "gh", cloud.tmp / "pwned"
    gh.write_text(gh.read_text().replace("\\t8000000\\n", f"\\ta[$(touch {pwned})]\\n"))
    assert "largePremiumLinux" in cloud.cloud(
        *UP, **SPACE | {"CLOUD_CORE_HOURS": "99"}
    )  # the next one
    assert not pwned.exists()


def test_a_cloud_without_one_of_its_commands_makes_nothing(cloud):
    toml = cloud.dir / "deploy/cloud/example.toml"
    toml.write_text(toml.read_text().replace("\ndelete =", "\n#delete ="))
    assert "has no `delete`" in cloud.cloud(*UP, ok=False, **MINE) and cloud.machines() == []


def test_gh_that_does_not_answer_is_no_proof_that_it_is_gone(cloud):
    cloud.cloud(*UP, **SPACE)
    cloud.says("no-answer")
    assert "is not known to be gone" in cloud.cloud("down", ok=False)
    assert "nobody could be asked" in cloud.cloud("status")
    (cloud.stub / "no-answer").unlink()
    (cloud.stub / "login").write_text("another\n")  # gh auth switch: that one's list is empty
    assert "is not known to be gone" in cloud.cloud("down", ok=False)
    (cloud.stub / "login").unlink()
    assert "is deleted" in cloud.cloud("down")


def test_without_a_login_of_ones_own(cloud):
    cloud.says("signed-out")
    assert "gh is not signed in: gh auth login" in cloud.cloud(*UP, ok=False, **SPACE)


# --- a machine one has -----------------------------------------------------------------------------


def test_a_machine_that_is_there_already_costs_nothing_new(cloud):
    env = {"CLOUD": "machine", "CLOUD_SSH": "me@far:2222"}
    said = cloud.cloud(*UP, **env)
    assert "is yours: no limit holds there and nothing stops it" in said
    assert "MODEL_SSH=me@far:2222 # make start" in cloud.env_file()
    assert cloud.machines() == [] and "watch.sh" not in cloud.calls()
    assert "settings are back" in cloud.cloud("down") and cloud.env_file() == ""


# --- the timer on the machine ------------------------------------------------------------------------


class Far:
    """The machine that was made: a home, and the programs watch.sh asks for."""

    def __init__(self, tmp, loaded=True, **tools):
        self.bin, self.home, self.did_at = tmp / "bin", tmp / "home", tmp / "did"
        self.bin.mkdir()
        self.home.mkdir()
        say = f'echo "$(basename "$0") $*" >> {self.did_at}'
        model = '{"name":1}' if loaded else ""
        programs = {
            "ollama": f'echo "ollama $* on $OLLAMA_HOST" >> {self.did_at}', "id": "echo 1000",
            "sudo": f'[ "$2" = true ] || {say}', "gh": f"{say}; exit 1", "pkill": say, "shutdown": "exit 0",
            "curl": f"case \"$*\" in *api/ps*) echo '{{\"models\":[{model}]}}' ;; *) exit 7 ;; esac"} | tools  # fmt: skip
        for name, text in programs.items():
            (self.bin / name).write_text(f"#!/bin/sh\n{text}\n")
            (self.bin / name).chmod(0o755)
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "CODESPACE_NAME": "space-1",
                    "WATCH_EVERY_S": "1", "HOUR_S": "4", "MINUTE_S": "2"}  # fmt: skip

    def watch(self, kind, until, seconds=90):
        """Runs until the log or what was done says `until`; how long that took."""
        begun = time.monotonic()
        run = subprocess.Popen(
            ["sh", f"{ROOT}/deploy/cloud/watch.sh", "1", "1", kind],
            env=self.env,
            start_new_session=True,
            preexec_fn=HEARS,
        )
        try:
            while until not in self.did() + self.log() and time.monotonic() - begun < seconds:
                time.sleep(0.05)
        finally:
            os.killpg(run.pid, signal.SIGKILL)
            run.wait()
        assert until in self.did() + self.log(), self.log()
        return time.monotonic() - begun

    def did(self):
        return self.did_at.read_text() if self.did_at.exists() else ""

    def log(self):
        path = self.home / ".swarm-model/watch.log"
        return path.read_text() if path.exists() else ""


@pytest.mark.parametrize("kind", ["machine", "codespace"])
@pytest.mark.parametrize(
    "loaded, reason", [(True, "its 1 hours are over"), (False, "nobody asked for 1 minutes")]
)
def test_the_machine_stops_by_itself(tmp_path, kind, loaded, reason):
    """An hour of four seconds, a minute of two."""
    there = Far(tmp_path, loaded)
    ends = (
        "sudo -n shutdown -h now" if kind == "machine" else "sshd"
    )  # where gh may not, nothing is left
    there.watch(kind, ends)
    assert f"stopping: {reason}" in there.log()
    assert "pkill -x ollama" in there.did() and "ollama serve on 127.0.0.1:11434" in there.did()
    assert (there.home / ".swarm-model/stopped").exists()  # what an open tunnel looks at
    assert ("gh codespace stop -c space-1" in there.did()) is (kind == "codespace")


def test_a_download_that_hangs_does_not_hold_the_clock(tmp_path):
    there = Far(tmp_path, curl='case "$*" in *install.sh*) sleep 60 ;; *) exit 7 ;; esac')
    (there.bin / "ollama").unlink()
    if shutil.which("ollama", path="/usr/bin:/bin"):
        pytest.skip("this machine has an ollama")
    assert there.watch("machine", "sudo -n shutdown -h now") < 8


def test_a_stop_that_is_refused_is_tried_again(tmp_path):
    there = Far(
        tmp_path,
        loaded=False,
        sudo='[ "$2" = true ] || { echo x >> "$HOME/tried"; echo "sudo again $(grep -c x "$HOME/tried")" >> "$HOME/../did"; exit 1; }',
    )
    there.watch("machine", "sudo again 4")  # shutdown and poweroff, twice


def test_a_user_who_cannot_stop_the_machine_says_so(tmp_path):
    there = Far(tmp_path, sudo="exit 1")
    there.watch("machine", "this user cannot stop the machine")
    assert "watching" not in there.log()


def test_a_model_that_is_being_fetched_counts_as_a_request(tmp_path):
    there = Far(
        tmp_path,
        loaded=False,
        df='n=$(cat "$HOME/n" 2> /dev/null || echo 0); echo $((n + 20000)) > "$HOME/n"; printf "h\\nd 1 %s 1 1 /\\n" "$n"',
    )
    there.watch("machine", "its 1 hours are over")


def test_what_up_sends_starts_the_timer(cloud, tmp_path):
    """The command itself, run as the machine's shell would."""
    cloud.cloud(*UP, **MINE)
    (tmp_path / "far").mkdir()
    there = Far(tmp_path / "far")
    with open(cloud.stub / "watched", "wb") as out, open(f"{ROOT}/deploy/cloud/watch.sh") as script:
        r = subprocess.run(
            ["sh", "-c", cloud.far(0)],
            stdin=script,
            env=there.env,
            stdout=out,
            stderr=out,
            timeout=30,
        )
    try:
        assert r.returncode == 0 and "watching: 2 hours at most, 30 minutes" in there.log()
    finally:
        subprocess.run(["pkill", "-f", "sh watch.sh 2 30 machine"])


def test_the_guide_and_the_settings_say_what_is_so():
    guide, example = open(f"{ROOT}/docs/CLOUD.md").read(), open(f"{ROOT}/.env.example").read()
    for name, value in (("CLOUD_BUDGET_USD", "0"), ("CLOUD_CORE_HOURS", "0"), ("CLOUD_MAX_HOURS", "2"),
                        ("CLOUD_IDLE_MINUTES", "30")):  # fmt: skip
        assert f"`{name}=" in guide and f"\n#{name}={value} " in example
    assert (
        "A real codespace is not proven here" in guide
        and "nor is a machine with a graphics card" in guide
    )
