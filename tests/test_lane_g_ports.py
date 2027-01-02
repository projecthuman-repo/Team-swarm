"""Lane G: a machine whose port 2222 is another program's (a GitHub codespace: its own SSH
server). Nothing in the swarm uses Forgejo's SSH, so `make start` goes to the next free port."""

import re

import pytest
from test_p1_commands import DOCKER, ROOT, tree  # noqa: F401  (tree is the fixture)

# where the running Forgejo's SSH is published: a line "published <port>" of the state
PORT = """  port*22) echo "127.0.0.1:$(sed -n 's/^published //p' "$STUB/state")" ;;\n"""


@pytest.fixture
def machine(tree):  # noqa: F811
    (tree.stub / "docker").write_text(DOCKER.replace('case "$*" in\n', 'case "$*" in\n' + PORT, 1))
    text = (tree.dir / "scripts/start.sh").read_text()
    head = text[text.index('found="$(./scripts/doctor.sh)"') : text.index("# --- the images -")]
    tree.head = f"set -u; ME=start; mkdir -p $LOGS; {head}"
    tree.settings = tree.dir / "deploy/.env"
    return tree


def port_of(tree):  # noqa: F811
    return re.findall(r"^FORGEJO_SSH_PORT=(.*)$", tree.settings.read_text(), re.M)


def test_doctor_takes_the_next_free_port_and_changes_nothing(machine):
    machine.state("port 2222\nport 2223\n")
    r = machine.make("doctor")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ok       port 2222 is another program's: Forgejo's SSH goes to 2224\n" in r.stdout
    assert "\n  FORGEJO_SSH_PORT=2224\n" in r.stdout
    assert "ok       ports: none that is needed is taken\n" in r.stdout
    assert not machine.settings.exists()


@pytest.mark.parametrize("state", ["", "port 2222\nup forgejo\npublished 2222\n"])
def test_the_port_stays_where_nothing_else_has_it(machine, state):
    machine.state(state)  # the second: an upgrade beside the running 4.4
    r = machine.make("doctor")
    assert r.returncode == 0 and "FORGEJO_SSH_PORT" not in r.stdout and "2222" not in r.stdout


def test_a_port_somebody_chose_is_not_moved(machine):
    machine.state("port 2222\nport 2300\n")
    says = "another program: 2300 (Forgejo's SSH, FORGEJO_SSH_PORT)\n"
    r = machine.make("doctor", "FORGEJO_SSH_PORT=2300")
    assert r.returncode != 0 and says in r.stdout
    machine.settings.write_text("FORGEJO_SSH_PORT=2300\n")
    assert says in machine.make("doctor").stdout
    # Forgejo runs, but the port is not its own: 2223 is
    machine.state("port 2300\nport 2223\nup forgejo\npublished 2223\n")
    assert says in machine.make("doctor").stdout
    machine.settings.write_text("FORGEJO_SSH_PORT=2301\n")
    r = machine.make("doctor")
    assert r.returncode == 0 and "FORGEJO_SSH_PORT" not in r.stdout


def test_no_port_is_free(machine):
    machine.state("".join(f"port {n}\n" for n in range(2222, 2243)))
    r = machine.make("doctor")
    assert r.returncode != 0 and "2222 to 2242 (Forgejo's SSH" in r.stdout


def test_start_remembers_the_port(machine):
    machine.state("port 2222\n")
    assert "Forgejo's SSH goes to port 2223" in machine.bash(machine.head)
    assert port_of(machine) == ["2223 # make start"]
    env = machine.settings.read_text()
    machine.state("port 2222\nport 2223\nup forgejo\npublished 2223\n")  # a second start
    assert "SSH goes" not in machine.bash(machine.head)
    assert machine.settings.read_text() == env


@pytest.mark.parametrize("state,then", [
    ("port 2222\nport 2223\n", "2224"),  # somebody took it while the swarm was stopped
    ("port 2223\n", "2222"),
])  # fmt: skip
def test_a_port_start_took_itself_may_move_again(machine, state, then):
    machine.settings.write_text("FORGEJO_SSH_PORT=2223 # make start\n")
    machine.state(state)
    machine.bash(machine.head)
    assert port_of(machine) == [f"{then} # make start"]


def test_a_lost_settings_file_finds_the_running_forgejos_port(machine):
    machine.state("port 2222\nport 2223\nup forgejo\npublished 2223\n")
    machine.bash(machine.head)
    assert port_of(machine) == ["2223 # make start"]


def test_a_port_given_in_the_shell_is_remembered_and_an_empty_one_is_none(machine):
    machine.bash(f"export FORGEJO_SSH_PORT=2300; {machine.head}")
    assert port_of(machine) == ["2300 # make start"]
    machine.settings.unlink()
    machine.state("port 2222\n")
    out = machine.bash(
        f'export FORGEJO_SSH_PORT=; {machine.head}\necho "${{FORGEJO_SSH_PORT-unset}}"'
    )
    assert port_of(machine) == ["2223 # make start"] and out.endswith("unset\n")


@pytest.mark.parametrize("line", ["FORGEJO_SSH_PORT=2300", "export FORGEJO_SSH_PORT = 2300"])
def test_the_users_line_is_never_rewritten(machine, line):
    machine.settings.write_text(f"FORGEJO_SSH_PORT=2223 # make start\n{line}\n")
    machine.state("port 2222\nport 2223\n")
    machine.bash(f"export FORGEJO_SSH_PORT=; {machine.head}")
    assert line in machine.settings.read_text().splitlines()
    machine.state("port 2300\n")
    assert "2300 (Forgejo's SSH" in machine.make("doctor").stdout


def test_compose_publishes_it():
    compose = open(f"{ROOT}/deploy/compose.yaml").read()
    assert re.search(r'127\.0\.0\.1\}:\$\{FORGEJO_SSH_PORT-2222\}:22"', compose)
