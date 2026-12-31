# ruff: noqa: E501, F811 - fixtures are imported, then requested by name
"""PHC-fit round, A5d (A-1 of lane G): `make start` takes no address from the user's shell.
With DATABASE_URL set for a project of one's own, 4.4 put the swarm's tables into that database."""

import pytest

from tests.test_lane_a_models import Machine

FAR = "stranger.example"
SHELL = {"DATABASE_URL": f"postgres://me:secret@{FAR}/mine", "NATS_URL": f"nats://{FAR}:4222",
         "VALKEY_URL": f"valkey://{FAR}:6379", "OPENBAO_ADDR": f"https://{FAR}:8200", "OPENBAO_TOKEN": "s.mine",
         "APICURIO_URL": f"https://{FAR}/apicurio", "FORGEJO_URL": f"https://{FAR}/git"}  # fmt: skip


@pytest.fixture
def machine(tmp_path):
    """Every program that could go somewhere writes down what it was given, and its environment."""
    m = Machine(tmp_path)
    for name in (
        "bootstrap.sh",
        "register_schemas.sh",
        "forgejo_provision.sh",
    ):  # what 4.4 gave them to
        m.script(name, f'env >> "$STUB/env-{name}"')
    m.script("hostports_network.sh", "exit 0")
    start = m.dir / "scripts/start.sh"  # as if the spine were up
    start.write_text(
        start.read_text().replace(
            ". scripts/product_lib.sh\n", ". scripts/product_lib.sh\nreach() { return 0; }\n", 1
        )
    )
    for name in ("psql", "nats", "curl", "git", "docker"):
        old = m.stub / name
        was = old.read_text() if old.exists() and not old.is_symlink() else ""
        real = f'exec "{old.resolve()}" "$@"\n' if old.is_symlink() else was.split("\n", 1)[-1]
        old.unlink(missing_ok=True)
        old.write_text(
            '#!/bin/bash\n{ echo "'
            + name
            + ' $*"; env | grep -F '
            + FAR
            + '; } >> "$STUB/went"\n'
            + real
        )
        old.chmod(0o755)
    return m


def test_start_goes_to_its_own_services(machine):
    r = machine.make("start", **SHELL)
    for name in ("bootstrap.sh", "register_schemas.sh", "forgejo_provision.sh"):
        got = (machine.stub / f"env-{name}").read_text()
        assert not [x for x in got.splitlines() if x.split("=")[0] in SHELL or FAR in x], r.stderr
    assert FAR not in (machine.stub / "went").read_text()
    assert (
        f"start: not used here, the swarm has its own: {', '.join(SHELL)} (from your shell)"
        in r.stdout
    )
    assert "secret@" not in r.stdout + r.stderr and "s.mine" not in r.stdout + r.stderr


def test_nothing_is_said_where_nothing_is_set(machine):
    assert "from your shell" not in machine.make("start").stdout


def test_a_choice_that_is_the_products_stays(machine):
    r = machine.make("start", MODEL_TURNS="3", **SHELL)
    assert "MODEL_TURNS=3 # make start" in machine.env_file(), r.stderr


@pytest.mark.parametrize("address, stays", [
    ("", True), ("http://localhost:8201", True), ("http://127.0.0.1:9", True), (f"https://{FAR}", False),
    (f"http://localhost.{FAR}:8200", False), ("http://localhost@far:1", False), ("http://127.0.0.1:@far/", False),
])  # fmt: skip
def test_a_key_is_stored_on_this_machine(machine, address, stays):
    said = machine.bash(
        f'OPENBAO_ADDR="{address}"; key_stays_here > /dev/null; echo "[${{OPENBAO_ADDR:-}}]"'
    )
    assert said.strip() == (f"[{address}]" if stays else "[]")
