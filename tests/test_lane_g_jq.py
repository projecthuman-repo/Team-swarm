"""Lane G: the jq of a machine that has none, on a checkout closed to other users."""

import os
import shutil
import subprocess

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def machine(tmp_path):
    """bash and what jq.sh calls, a runtime that says what it was asked; no jq."""
    for tool in ("bash", "dirname"):
        os.symlink(shutil.which(tool), tmp_path / tool)
    runtime = tmp_path / "docker"
    runtime.write_text('#!/bin/bash\necho "$@"\n')
    runtime.chmod(0o755)
    return tmp_path


def test_it_reads_the_checkout_as_root(machine):
    r = subprocess.run(["bash", "-c", f". '{ROOT}/scripts/jq.sh'; jq -n --rawfile c proto/x ."],
                       env={"PATH": str(machine)}, text=True, capture_output=True)  # fmt: skip
    asked, _, given = r.stdout.strip().partition(" swarm-agent:dev ")
    assert given == "jq -n --rawfile c proto/x .", r.stderr
    # root in there, and nothing else to reach: no network, one folder, not writable
    assert asked == f"run --rm -i --network none --user 0 -v {ROOT}/proto:/app/proto:ro"
