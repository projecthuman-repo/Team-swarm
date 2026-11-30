"""Review R15 check: the sealed gate really is sealed (`make verify-integration`).

    scripts/escalation_lane.sh --sealed-check

Hands the escalation lane's gate a patch whose test passes only outside the
seal: it opens a TCP connection to the host's Forgejo and looks for this
process (the lane, a host PID) under /proc. In the container — no network,
its own PID namespace — the test fails, so the gate must be red and nothing
pushed. Exit 0 when it is red for that reason, 1 otherwise.

Needs the spine's Forgejo, the bot token at OpenBao, a container runtime and
the gate image (the script builds it when absent). No Claude key: the patch
is fixed, not written by a model.
"""

from __future__ import annotations

import asyncio
import os
import sys
import urllib.parse
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "gen"))

from swarm.v1 import task_pb2  # noqa: E402

TEST_FILE = "test_seal_r15.py"


def snoop_patch(host: str, port: int, pid: int) -> str:
    body = [
        "import os",
        "import socket",
        "",
        "",
        "def test_sees_the_host_network_and_processes():",
        f"    socket.create_connection(({host!r}, {port}), timeout=3).close()",
        f"    assert os.path.exists('/proc/{pid}')",
    ]
    lines = [f"+{line}" for line in body]
    return (
        f"diff --git a/{TEST_FILE} b/{TEST_FILE}\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/{TEST_FILE}\n"
        f"@@ -0,0 +1,{len(body)} @@\n" + "\n".join(lines) + "\n"
    )


async def main() -> int:
    from agent import sealed_gate
    from agent.openbao import lease_secret
    from agent.sandbox import PoisonError, run_escalated_patch

    if sealed_gate.mode() != "container":
        print("FAIL: ESCALATION_GATE is not container; this check is about the sealed gate")
        return 1
    url = urllib.parse.urlsplit(os.environ.get("FORGEJO_URL", "http://localhost:3000"))
    port = url.port or (443 if url.scheme == "https" else 80)
    tid = str(uuid.uuid4())
    task = task_pb2.Task(task_id=tid, role="backend", title="R15 sealed-gate check",
                         branch=f"feature/{tid}")  # fmt: skip
    token = lease_secret("forgejo")
    try:
        await run_escalated_patch(task, token, snoop_patch(url.hostname, port, os.getpid()))
    except PoisonError as err:
        reason = str(err)
        if "escalated patch is red" in reason and TEST_FILE in reason:
            print("sealed: the test that needs the host's network and processes is red")
            return 0
        print(f"FAIL: the gate did not run the check as expected: {reason[:600]}")
        return 1
    print(f"FAIL: the patch was green — the gate is not sealed (pushed {task.branch})")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
