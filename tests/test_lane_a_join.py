# ruff: noqa: F811 - fixtures are imported, then requested by name
"""PHC-fit round, A5: where the lanes meet. Lane D's services beside the checks and lane G's
one window, with lane C's several repositories."""

import json
import shutil
import subprocess

import pytest

from tests.test_lane_c_commands import ROOT, rendered, tree  # noqa: F401
from tests.test_r19_agent_limits import compose_cli

GATES = ("gate-sandbox", "agent-backend", "agent-frontend", "agent-review", "agent-triage",
         "mini-engine", "codex-engine")  # fmt: skip

# `down <name>` in the state: that service does not run
SERVICES = r"""case "$1" in
  of) sed -n 's/^services = //p' "$2/.swarm/checks.toml" ;;
  up)
    all="${CHECK_SERVICES-$(./scripts/dotenv_value.sh CHECK_SERVICES)}" down=""
    echo "up with $all" >> "$STUB/calls"
    for name in $(tr ',' ' ' <<< "$all"); do
      ! grep -qx "down $name" "$STUB/state" || down="$down $name"
    done
    [ -z "$down" ] || { echo "services: not up:$down" >&2; exit 4; } ;;
esac"""


@pytest.fixture
def both(tree):
    """`app` and `Lib.x` are served; lane D's library is there, its script a stand-in."""
    shutil.copy2(f"{ROOT}/scripts/services_lib.sh", tree.dir / "scripts")
    tree.script("services.sh", SERVICES)
    tree.two()
    return tree


def checkout(tree, name, names):
    path = tree.tmp / f"checkout-{name}"
    (path / ".swarm").mkdir(parents=True, exist_ok=True)
    (path / ".swarm/checks.toml").write_text(f"services = {names}\n" if names else "x = 1\n")
    return path


def named(tree, name, names):
    """`check_base` of that repository, as far as its services go: the sockets it gives."""
    said = tree.bash(f"on_repo {name}; services_of '{checkout(tree, name, names)}'; "
                     'printf "%s\\n" "${BESIDE[@]+"${BESIDE[@]}"}"')  # fmt: skip
    return [x.split(":")[1] for x in said.split() if x.startswith("deploy_check-")]


def sockets(tree, service):
    at = [v["target"] for v in rendered(tree)["services"][service].get("volumes", [])]
    return [t.removeprefix("/run/services/") for t in at if t.startswith("/run/services/")]


def chosen(tree):
    lines = (tree.dir / "deploy/.env").read_text().splitlines()
    return [x for x in lines if x.startswith("CHECK_SERVICES=")]


def test_the_services_are_those_of_every_repository_served(both):
    at = "/run/services/"
    assert named(both, "app", "postgres,nats") == [at + "postgres", at + "nats"]
    both.bash("repos_compose")
    assert chosen(both) == ["CHECK_SERVICES=nats,postgres # make start"]
    # the second one gets the sockets of its own alone, and takes nothing from the first
    assert named(both, "Lib.x", "valkey,nats") == [at + "valkey", at + "nats"]
    assert "up with nats,postgres,valkey\n" in both.calls()
    both.bash("repos_compose")
    assert chosen(both) == ["CHECK_SERVICES=nats,postgres,valkey # make start"]


def test_a_repositorys_containers_have_the_sockets_of_its_own(both):
    named(both, "app", "postgres")
    named(both, "Lib.x", "valkey")
    both.bash("repos_compose")
    services = rendered(both)["services"]
    for part in ("agent", "gate-sandbox"):
        assert sockets(both, f"repo-{both.key}-{part}") == ["valkey"], part
    assert "/run/gates" in str(services[f"repo-{both.key}-gate-sandbox"]["volumes"])
    for part in ("actions-runner", "gate-checker"):  # these run no gate
        assert sockets(both, f"repo-{both.key}-{part}") == []


def of_the_first(tree):
    """The first repository's containers as compose reads them, the Makefile's files in order."""
    where = tree.tmp / "rendered/deploy"
    where.mkdir(parents=True, exist_ok=True)
    for name in ("compose.yaml", "compose.services.yaml"):
        shutil.copy2(f"{ROOT}/deploy/{name}", where)
    (where / "first.yaml").write_text(tree.local("compose.first.yaml"))
    out = {}
    for files in (["compose.yaml"], ["compose.yaml", "compose.services.yaml", "first.yaml"]):
        cmd = [compose_cli(), "compose", *(x for f in files for x in ("-f", f"deploy/{f}")),
               "--profile", "*", "config", "--format", "json"]  # fmt: skip
        r = subprocess.run(cmd, cwd=where.parent, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-600:]
        out[len(files)] = json.loads(r.stdout)["services"]
    return out[1], out[3]


def test_the_first_ones_are_not_touched_by_what_another_needs(both):
    """Else its sandbox would be made anew, and a check under way in it would be lost."""
    named(both, "app", "")
    named(both, "Lib.x", "valkey")
    both.bash("repos_compose")
    before, now = of_the_first(both)
    for name in GATES:
        assert before[name].get("volumes", []) == now[name].get("volumes", []), name
    named(both, "app", "nats")
    both.bash("repos_compose")
    _, now = of_the_first(both)
    for name in GATES:
        at = [v["target"] for v in now[name]["volumes"]]
        assert [t for t in at if "services" in t] == ["/run/services/nats"], name


def test_make_takes_that_file_only_for_the_services_it_was_written_for(both):
    shutil.copy2(f"{ROOT}/mk/lane-d.mk", both.dir / "mk")
    named(both, "app", "nats")
    both.bash("repos_compose")
    both.setting((both.dir / "deploy/.env").read_text() + "X=1\n")
    for more, there in (((), True), (("CHECK_SERVICES=postgres",), False),
                        (("CHECK_SERVICES=postgres nats",), False)):  # fmt: skip
        out = both.make("-n", "compose", "ARGS=ps", *more).stdout
        assert "compose.services.yaml" in out and ("compose.first.yaml" in out) is there


def test_what_nobody_needs_any_more_goes(both):
    named(both, "app", "postgres")
    named(both, "Lib.x", "valkey")
    both.bash("repos_compose")
    r = both.make("remove-repo", "NAME=Lib.x")
    assert r.returncode == 0, r.stderr
    assert chosen(both) == ["CHECK_SERVICES=postgres # make start"]
    assert both.calls().splitlines()[-1:] != [] and "up with postgres\n" in both.calls()
    named(both, "app", "")
    both.bash("repos_compose")
    assert chosen(both) == ['CHECK_SERVICES="" # make start']


def test_one_repositorys_broken_service_is_not_the_others_matter(both):
    named(both, "app", "postgres")
    named(both, "Lib.x", "valkey")
    both.bash("repos_compose")
    both.also("down valkey")
    ask = "services_for app 2>&1 && echo app goes on; services_for Lib.x 2>&1 || echo it does not"
    down = "services: not up: valkey"
    assert both.bash(ask).splitlines() == [down, "app goes on", down, "it does not"]
    ask = f"on_repo Lib.x; services_of '{checkout(both, 'Lib.x', 'valkey')}' 2> /dev/null"
    said = both.bash(ask + ' || echo "$gate"')
    assert said.strip() == "the services the profile names do not run"


def test_a_choice_from_before_these_files_is_the_first_ones(both):
    """What `make add-repo` wrote when one repository was served: it goes with that one."""
    both.setting((both.dir / "deploy/.env").read_text() + "CHECK_SERVICES=postgres # make start\n")
    named(both, "Lib.x", "nats")
    both.bash("repos_compose")
    assert chosen(both) == ["CHECK_SERVICES=nats,postgres # make start"]
    both.bash('rm -f "$REGISTRY/Lib.x"; repos_compose')
    assert chosen(both) == ["CHECK_SERVICES=postgres # make start"]
    both.bash("services_none app; repos_compose")
    assert chosen(both) == ['CHECK_SERVICES="" # make start']


def test_what_a_further_one_brought_is_never_taken_for_the_first_ones(both):
    """After an upgrade from 4.4: no list of the first repository, and none was ever needed."""
    named(both, "Lib.x", "nats")
    both.bash("repos_compose")
    both.bash("unset CHECK_SERVICES; repos_compose")
    assert chosen(both) == ["CHECK_SERVICES=nats # make start"]
    both.also("down nats")
    assert both.bash("services_for app > /dev/null 2>&1 && echo goes on").strip() == "goes on"
    both.bash('rm -f "$REGISTRY/Lib.x"; repos_compose')
    assert chosen(both) == ['CHECK_SERVICES="" # make start']


def test_a_line_of_the_users_own_stays(both):
    shutil.copy2(f"{ROOT}/mk/lane-d.mk", both.dir / "mk")
    before, mine = (both.dir / "deploy/.env").read_text(), "CHECK_SERVICES=postgres,nats"
    both.setting(before + mine + "\n")
    named(both, "app", "postgres")
    both.bash("unset CHECK_SERVICES; repos_compose")
    assert chosen(both) == [mine]
    assert "compose.first.yaml" in both.make("-n", "compose", "ARGS=ps").stdout  # in any order
    named(both, "Lib.x", "valkey")  # what the user named is not lost where more is needed
    both.bash("repos_compose")
    assert chosen(both) == ["CHECK_SERVICES=nats,postgres,valkey # make start"]
    both.bash('rm -f "$REGISTRY/Lib.x"; repos_compose')
    assert chosen(both) == ["CHECK_SERVICES=nats,postgres # make start"]
    both.setting(before)  # and goes when the user takes the line away
    both.bash("repos_compose")
    assert chosen(both) == ["CHECK_SERVICES=postgres # make start"]


@pytest.mark.parametrize("its, yours, said", [
    ("postgres", None, "postgres"), ("", None, ""), ("nats,postgres", "postgres,valkey",
    "nats,postgres,valkey"), (None, None, "from the settings")])  # fmt: skip
def test_the_escalation_lane_takes_its_repositorys_services(tmp_path, its, yours, said):
    """The lines of the script itself, under its own `set -euo pipefail`."""
    text = open(f"{ROOT}/scripts/escalation_lane.sh").read()
    part = text[text.index('its="deploy/.local/services/') : text.index("SWARM_CANON=")]
    at = tmp_path / "deploy/.local/services"
    at.mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/dotenv_value.sh").write_text("#!/bin/sh\necho from the settings\n")
    (tmp_path / "scripts/dotenv_value.sh").chmod(0o755)
    for name, names in (("app", its), (".yours", yours)):
        if names is not None:
            (at / name).write_text(names + "\n")
    run = ["bash", "-c", f'set -euo pipefail; FORGEJO_REPO=app\n{part}\necho "[$CHECK_SERVICES]"']
    r = subprocess.run(run, cwd=tmp_path, capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (0, f"[{said}]\n"), r.stderr


def test_one_repository_at_a_time_too(both):
    both.setting((both.dir / "deploy/.env").read_text() + "SWARM_REPOS_AT_ONCE=0\n")
    named(both, "app", "postgres")
    both.bash("services_settle")
    assert chosen(both) == ["CHECK_SERVICES=postgres # make start"]


def test_a_profile_that_names_others_than_before_is_noticed(both):
    ask = "on_repo Lib.x; services_of '{}'; echo \"changed: $SERVICES_CHANGED\""
    for names, changed in (("", ""), ("nats", "1"), ("nats", ""), ("", "1")):
        said = both.bash(ask.format(checkout(both, "Lib.x", names)))
        assert said.splitlines()[-1].strip() == f"changed: {changed}".strip()


def test_without_lane_ds_file_nothing_is_asked_for(tree):
    tree.two()
    assert chosen(tree) == [] and "check-" not in tree.yaml()
    assert tree.bash("services_of x; services_settle; services_none x; echo ok").strip() == "ok"


@pytest.mark.parametrize("on", ["", "MODEL_ONE_WINDOW=1\n"])
def test_a_further_repositorys_agents_name_the_same_window(both, on):
    both.setting((both.dir / "deploy/.env").read_text() + "OLLAMA_CONTEXT_LENGTH=16384\n" + on)
    both.bash("repos_compose")
    env = rendered(both)["services"][f"repo-{both.key}-agent"]["environment"]
    assert env.get("OLLAMA_CONTEXT_LENGTH") == ("16384" if on else None)
