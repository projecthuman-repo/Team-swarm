"""The escalation lane's gate, sealed in a container (review R15).

The lane is a host-run worker (the Claude Agent SDK is in no image). What
must not run on the host is the step that executes model-written code: the
two-stage gate over the patched clone. With ESCALATION_GATE=container (the
default) it runs in a container started from the agent image:

    <runtime> run --rm --name <unique> --network none --read-only
        --cap-drop ALL --security-opt no-new-privileges
        --user <uid>:<gid> [--userns keep-id]          (podman)
        --pids-limit AGENT_PIDS_LIMIT --memory AGENT_MEM_LIMIT
        --tmpfs /tmp:rw,size=… -v <gate clone>:/workspace:rw
        -w /app -e <allowlisted variables> -i <image> python -P -m agent.gate_entry …

The clone is the only writable mount; nothing else of the host is visible;
no network, no capabilities; the container is removed when it exits (or
killed and removed when it outlives ESCALATION_GATE_TIMEOUT_S). The gate's
code inside the image is agent/gate_entry.py, which calls the same
`check_workspace`. It reads a one-time nonce on stdin before any check runs
and prints its result as one line carrying that nonce; the worker accepts
only that line, and anything it cannot parse is red. Clone, patch, tree
comparison, commit and push stay on the host (agent/sandbox.py), before and
after the container — the token and the gate's processes never coexist.

Flags as documented by Docker 27 (`docker container run`, the `none`
network driver) and Podman 5.4 (`podman run`, `--userns=keep-id`: the
user's UID is mapped to the same UID inside, so the clone stays writable
for the non-root user the gate runs as).

ESCALATION_GATE=host keeps the R11 path (the gate on the host, in its own
process groups, killed when each check returns) for a host where that is
acceptable; the lane logs at start that the gate is not sealed.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil

from agent import acceptance, services

MARKER = "SWARM-GATE-RESULT"
DEFAULT_IMAGE = "swarm-agent:dev"
IMAGE_CODE = "/app"  # where deploy/Containerfile.agent copies agent/

# Variables the gate container gets: the locale, the git identity and the
# gate's own settings — none of the swarm's secrets or service addresses.
# HOME and git's config point inside the container.
_PASSED = (
    "LANG", "LANGUAGE", "TZ", "TERM",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    "QUALITY_FAST_CHECK", "QUALITY_CHECKS", "QUALITY_CHECK_TIMEOUT_S",
    "SWARM_CHECKS_PROFILE",  # Q16 (C12)
    "SWARM_CANON",  # lane D: the stack canon's stage
    "SWARM_DEPS_Q16",  # Q16 (C18): the venv order of prepare_dependencies in the gate
    "GIT_NO_REPLACE_OBJECTS",  # Q16 (C08): the base commit itself, as in the worker
)  # fmt: skip
_FIXED = {
    # the image's code (deploy/Containerfile.agent: WORKDIR /app); with -P the
    # working directory is never on sys.path, so only /app provides `agent`
    "PYTHONPATH": IMAGE_CODE,
    "HOME": "/tmp",  # nosec B108 - the container's own tmpfs, not a host path
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
}


class GateUnavailable(Exception):
    """No runtime, no image, or a lane that would run the gate as root."""


def mode() -> str:
    value = os.environ.get("ESCALATION_GATE", "container")
    if value not in ("container", "host"):
        raise GateUnavailable(f"ESCALATION_GATE={value!r}: use container (default) or host")
    return value


def image() -> str:
    """ESCALATION_GATE_IMAGE, else the agents' AGENT_IMAGE (a target image, Q8),
    else the agent image."""
    return (os.environ.get("ESCALATION_GATE_IMAGE") or os.environ.get("AGENT_IMAGE")
            or DEFAULT_IMAGE)  # fmt: skip


def runtime() -> str | None:
    named = os.environ.get("RUNTIME")
    if named:
        return shutil.which(named) or (
            named if os.path.isabs(named) and os.path.exists(named) else None
        )
    return shutil.which("podman") or shutil.which("docker")


def is_podman(rt: str) -> bool:
    return "podman" in os.path.basename(rt)


def limits() -> tuple[str, str]:
    """(pids, memory): 512 and 2g, or AGENT_PIDS_LIMIT / AGENT_MEM_LIMIT when
    set — the variables that also limit the compose agents (review R19: the
    agents have no limit when they are unset; the gate always has one)."""
    return os.environ.get("AGENT_PIDS_LIMIT", "512"), os.environ.get("AGENT_MEM_LIMIT", "2g")


def timeout_s() -> int:
    return int(os.environ.get("ESCALATION_GATE_TIMEOUT_S", "1800"))


def container_env(env: dict) -> dict:
    """The allowlisted environment, and nothing else."""
    out = {k: v for k, v in env.items() if k in _PASSED or k.startswith("LC_")}
    out.update(_FIXED)
    return out


def command(rt: str, name: str, workspace: str, base: str, verify_cmd: str, env: dict,
            after: tuple[bool, str, bool] = (False, "off", False),
            accept: dict | None = None) -> list[str]:  # fmt: skip
    """The full `run` command line for one gate. Carries no secret. `after`
    (Q16 C11): (pass-to-pass on, fail-to-pass mode, P3: the change's test files
    must hold tests) for the gate's own checks after green, as the worker runs them.
    `accept` (lane B, B3): the change is held to names, which come on stdin."""
    pids, memory = limits()
    beside = services.mounts(os.environ.get("CHECK_SERVICES", ""))  # lane D
    uid, gid = os.getuid(), os.getgid()
    cmd = [rt, "run", "--rm", "--name", name, "--network", "none", "--read-only",
           "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--user", f"{uid}:{gid}"]  # fmt: skip
    if is_podman(rt):
        cmd += ["--userns", "keep-id"]
    tmpfs = os.environ.get("ESCALATION_GATE_TMPFS_SIZE", "1g")
    container_tmp = f"/tmp:rw,size={tmpfs}"  # nosec B108 - a tmpfs mounted in the container
    cmd += ["--pids-limit", pids, "--memory", memory, "--tmpfs", container_tmp,
            "-v", f"{workspace}:/workspace:rw", "-w", IMAGE_CODE,
            *beside]  # fmt: skip
    for key, value in sorted(container_env(env).items()):
        cmd += ["-e", f"{key}={value}"]
    # R17: the entry point is the image's. It runs from /app with -P (no
    # working directory or script directory on sys.path), so a patch that adds
    # its own agent/gate_entry.py to the clone cannot replace it; the checks
    # themselves run in /workspace (check_workspace's cwd is --repo).
    cmd += ["-i", image(), "python", "-P", "-m", "agent.gate_entry", "--repo", "/workspace",
            "--base", base, "--verify-cmd", verify_cmd]  # fmt: skip
    if beside:  # lane D: the wait for them, all in all, is within the limit
        cmd += ["--services-wait", str(timeout_s() // 2)]
    if after[2]:
        cmd += ["--tests-must-collect"]
    if after[0]:
        cmd += ["--pass-to-pass"]
    if after[1] != "off":
        cmd += ["--fail-to-pass", after[1]]
    return cmd + (["--accept"] if accept else [])  # lane B: B3


async def ready(run) -> str | None:
    """None when container mode can run; otherwise why not. `run` is
    agent.sandbox._run (passed in: no import cycle)."""
    if os.getuid() == 0:
        return "the lane runs as root; the sealed gate runs as the lane's (non-root) user"
    rt = runtime()
    if rt is None:
        return "no container runtime (podman or docker, or RUNTIME) on this host"
    try:
        code, _ = await run(
            [rt, "image", "inspect", image()], "/", dict(os.environ), 60, check=False
        )
    except (OSError, TimeoutError) as err:
        return f"{rt} does not answer: {err}"
    if code:
        if not os.environ.get("ESCALATION_GATE_IMAGE") and os.environ.get("AGENT_IMAGE"):
            return (  # Q16 (C17): a target image is never built from Containerfile.agent
                f"the gate image {image()} (AGENT_IMAGE) is not built "
                "(make target-image TARGET=<checkout> builds it)"
            )
        return (
            f"the gate image {image()} is not built "
            "(make escalation builds it from deploy/Containerfile.agent)"
        )
    return None


def parse(out: str, nonce: str, accept: dict | None = None) -> tuple[bool, str, dict]:
    """(green, output, timings) from the container's output. Only the line
    carrying this run's nonce counts; anything else is red — with `accept` (lane B,
    B3) also a green one that does not say what became of each name."""
    prefix = f"{MARKER} {nonce} "
    lines = [line[len(prefix) :] for line in out.splitlines() if line.startswith(prefix)]
    red = {"stage1_ms": None, "stage2_ms": None}
    if not lines:
        return False, f"the sealed gate returned no result; not green.\n{out[-3000:]}", red
    try:
        result = json.loads(lines[-1])
        green, output = result["green"], result["output"]
        if result.get("unavailable"):  # lane D: a service beside the checks was not there
            raise services.ServicesUnavailable(str(output))
        timings = {k: result.get(k) for k in ("stage1_ms", "stage2_ms")}
        if result.get("types_ms") is not None:  # Q5
            timings["types_ms"] = result["types_ms"]
        if not isinstance(green, bool) or not isinstance(output, str):
            raise TypeError("green must be a boolean and output a string")
        if any(v is not None and not isinstance(v, int) for v in timings.values()):
            raise TypeError("timings must be integers")
        if result.get("new_tests_fail_on_base") is not None:  # Q16 (C11)
            if not isinstance(result["new_tests_fail_on_base"], bool):
                raise TypeError("new_tests_fail_on_base must be a boolean")
            timings["new_tests_fail_on_base"] = result["new_tests_fail_on_base"]
        if result.get("uncounted_tests"):  # P3
            timings["uncounted_tests"] = [str(p) for p in result["uncounted_tests"]]
        if accept and (green or result.get("acceptance")):  # lane B: B3
            timings["acceptance"] = acceptance.checked(result.get("acceptance"), accept)
    except (ValueError, KeyError, TypeError) as err:
        return (
            False,
            f"the sealed gate's result is unreadable ({err}); not green.\n{out[-3000:]}",
            red,
        )
    return green, output, timings


async def run_gate(run, repo: str, base: str, verify_cmd: str, env: dict,
                   after: tuple[bool, str, bool] = (False, "off", False),
                   accept: dict | None = None) -> tuple[bool, str, dict]:  # fmt: skip
    """Run the gate over `repo` in a sealed container. -> (green, output,
    timings; with `after`, new_tests_fail_on_base among them when known; with
    `accept`, the tests and gates the change is held to: acceptance, their results)"""
    rt = runtime()
    if rt is None:
        raise GateUnavailable("no container runtime (podman or docker, or RUNTIME) on this host")
    nonce = secrets.token_hex(16)
    name = f"swarm-gate-{secrets.token_hex(6)}"
    cmd = command(rt, name, repo, base, verify_cmd, env, after, accept)
    names = f"{json.dumps(accept)}\n" if accept else ""  # lane B: B3
    try:
        _, out = await run(cmd, repo, dict(os.environ), timeout_s(), check=False,
                           stdin_data=f"{nonce}\n{names}".encode())  # fmt: skip
    except TimeoutError:
        await run([rt, "rm", "-f", name], "/", dict(os.environ), 60, check=False)
        raise
    except asyncio.CancelledError:
        # R20: the lane lost its claim — the container must not outlive the step
        await asyncio.shield(run([rt, "rm", "-f", name], "/", dict(os.environ), 60, check=False))
        raise
    except FileNotFoundError as err:
        raise GateUnavailable(f"{rt} is not runnable: {err}") from err
    return parse(out, nonce, accept)
