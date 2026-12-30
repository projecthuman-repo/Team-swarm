"""Lane G: a directory with a default ACL (every GitHub codespace's /workspaces) ignores the
umask, so what holds the generated secrets has to be closed by name."""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# default:user::rwx, group::rwx, other::rwx, as a codespace's /workspaces has it
OPEN_TO_ALL = bytes.fromhex("0200000001000700ffffffff04000700ffffffff20000700ffffffff")


@pytest.fixture
def codespace(tmp_path):
    here = tmp_path / "swarm"
    (here / "scripts").mkdir(parents=True)
    try:
        os.setxattr(here, "system.posix_acl_default", OPEN_TO_ALL)
    except (AttributeError, OSError):
        pytest.skip("no ACLs here")
    (here / "deploy").mkdir()
    probe = subprocess.run(["bash", "-c", "umask 077; : > deploy/probe; stat -c %a deploy/probe"],
                           cwd=here, text=True, capture_output=True)  # fmt: skip
    assert probe.stdout == "666\n"  # the umask does nothing here
    return here


def test_the_gateways_key_is_nobody_elses(codespace):
    for name in ("gateway_key", "dotenv_value"):
        shutil.copy2(f"{ROOT}/scripts/{name}.sh", codespace / "scripts")
    env = {k: v for k, v in os.environ.items() if k != "LITELLM_MASTER_KEY"}
    r = subprocess.run(["scripts/gateway_key.sh"], cwd=codespace, env=env, text=True,
                       capture_output=True)  # fmt: skip
    assert r.returncode == 0 and r.stdout.startswith("sk-"), r.stderr
    for name in ("", "/litellm-master.key"):
        assert (codespace / f"deploy/.secrets{name}").stat().st_mode & 0o077 == 0


def test_forgejos_secrets_and_the_settings_are_nobody_elses(codespace):
    text = open(f"{ROOT}/scripts/forgejo_provision.sh").read()
    start = open(f"{ROOT}/scripts/start.sh").read()
    lines = re.search(r'^umask 077\nmkdir -p "\$SECRETS"\nchmod .*$', text, re.M)
    made = re.search(r"^\[ -f deploy/\.env \] \|\| .*\nchmod .*$", start, re.M)
    code = f"set -eu; SECRETS=deploy/.secrets; say() {{ :; }}\n{lines[0]}\n{made[0]}"
    subprocess.run(["bash", "-c", code], cwd=codespace, check=True)
    assert (codespace / "deploy/.secrets").stat().st_mode & 0o077 == 0
    assert (codespace / "deploy/.env").stat().st_mode & 0o077 == 0
