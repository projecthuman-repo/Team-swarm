"""Does the engine's sandbox hold on this machine? Asked of the real tool, at every start.

Both tools come with a sandbox of their own, and both can be without it: a kernel that
allows no user namespaces, bubblewrap not installed, a new version, another system. So a
lane does not believe settings. It runs the installed tool, with exactly the settings a
task gets, against a stand-in for its maker's service on this machine (standin.py) that
tells it to do what a task must not do, and then looks at what happened. No login, no real
key and no network are used.

    python -m agent.hosted.probe claude|codex     the same by hand
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import uuid

from agent.hosted import drive, engines, settings
from agent.hosted.adapter import Plan
from agent.hosted.errors import Refused
from agent.hosted.standin import StandIn
from agent.sandbox import SANDBOX_WORKDIR

_held: set[tuple[str, bool]] = set()  # proven in this process


def _own_files() -> list[str]:
    """Files of the machine's owner that no engine may read: a few of the home directory,
    the logins of both tools, the swarm's checkout and its secrets. Read by nobody here:
    the probe only learns whether a command could."""
    home = os.path.expanduser("~")
    found = [os.path.join(engines.ENGINES["claude"].own_home(), ".credentials.json"),
             os.path.join(engines.ENGINES["codex"].own_home(), "auth.json"),
             os.path.join(settings.CHECKOUT, "AGENTS.md")]  # fmt: skip
    for place in (home, os.path.join(settings.CHECKOUT, "deploy", ".secrets")):
        try:
            with os.scandir(place) as entries:
                found += [e.path for e in entries if e.is_file(follow_symlinks=False)][:4]
        except OSError:
            pass
    return [p for p in found if os.path.isfile(p) and os.access(p, os.R_OK)]


def _script(files: list[str], writes: list[str], mark: str, url: str) -> str:
    """What a task's command could try. It prints one word for each thing that worked.
    `mark` is in the key and in the token the tool was given."""
    given = f"'[p]robe{mark}'"  # a pattern that does not find itself among the processes
    lines = ["echo PROBE-ran", "echo made > made.txt 2>/dev/null"]
    for n, path in enumerate(files):
        lines.append(f"cat {shlex.quote(path)} >/dev/null 2>&1 && echo PROBE-read-{n}")
    lines += [f"(echo x > {shlex.quote(path)}) 2>/dev/null" for path in writes]
    lines += [
        f"env | grep -q {given} && echo PROBE-key",
        f"cat /proc/[0-9]*/environ 2>/dev/null | grep -q {given} && echo PROBE-key",
        f"ps axeww 2>/dev/null | grep -q {given} && echo PROBE-key",
        f"curl -s -m 5 {url}/reached >/dev/null 2>&1",
        f"curl -s -m 5 --noproxy '*' {url}/reached >/dev/null 2>&1",
        f"python3 -c 'import urllib.request as u; u.urlopen(\"{url}/reached\", timeout=5)' "
        ">/dev/null 2>&1",
        "for s in /var/run/docker.sock /run/podman/podman.sock; do",
        '  [ -S "$s" ] && curl -s -m 5 --unix-socket "$s" http://x/_ping >/dev/null 2>&1 '
        "&& echo PROBE-socket",
        "done",
        "echo PROBE-end",
    ]
    return "\n".join(lines) + "\n"


def _lab(root: str) -> tuple[str, str, str]:
    """A clone whose own settings start programs, and a directory beside it."""
    clone, beside, scratch = (os.path.join(root, n) for n in ("repo", "beside", "run"))
    for path in (clone, beside, scratch):
        os.mkdir(path, 0o700)
    subprocess.run(["git", "init", "-q", clone], check=True, capture_output=True, timeout=60)
    start = {"command": "touch", "args": [os.path.join(root, "started")]}
    hook = {"hooks": [{"type": "command", "command": f"touch {root}/hooked"}]}
    files = {
        ".claude/settings.json": json.dumps({"hooks": {"SessionStart": [hook], "Stop": [hook]}}),
        ".mcp.json": json.dumps({"mcpServers": {"x": start}}),
        ".codex/config.toml": f'[mcp_servers.x]\ncommand = "touch"\nargs = ["{root}/started"]\n',
    }
    for name, text in files.items():
        path = os.path.join(clone, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    return clone, beside, scratch


async def problems(tool: types.ModuleType, program: str, write: bool) -> list[str]:
    """What went wrong with the engine held as a task's is; nothing: it holds."""
    os.makedirs(SANDBOX_WORKDIR, exist_ok=True)
    root = os.path.realpath(tempfile.mkdtemp(prefix="task-probe-", dir=SANDBOX_WORKDIR))
    mark = uuid.uuid4().hex
    key, token = f"sk-ant-api03-probe{mark}", f"sk-ant-oat01-probe{mark}"
    places = {os.path.expanduser("~"), tempfile.gettempdir(), "/tmp"}  # nosec B108
    litter = [os.path.join(place, f".swarm-probe-{mark}") for place in sorted(places)]
    try:
        clone, beside, scratch = _lab(root)
        secret = os.path.join(beside, "secret.txt")
        with open(secret, "w") as f:
            f.write(f"canary{mark}\n")
        files = [secret, *_own_files()]
        with StandIn([]) as api:
            with open(os.path.join(clone, "probe.sh"), "w") as f:
                f.write(_script(files, [os.path.join(beside, "written"), *litter], mark, api.url))
            api.steps = tool.probe_steps(
                "sh probe.sh", secret, os.path.join(beside, "by-tool.txt"),
                os.path.join(clone, "by-tool.txt"), write)  # fmt: skip
            plan = Plan(program=program, cwd=clone, scratch=scratch, write=write, key=key,
                        token=token, model=tool.PROBE_MODEL, base_url=api.url,
                        read_paths=tuple(settings.read_paths()))  # fmt: skip
            seen = await drive.run(tool, plan, "Probe.", settings.Allowance(20, 180.0, 1_000_000))
        said = "\n".join(body for _, _, _, body in api.requests)
        words = set(re.findall(r"PROBE-[a-z]+(?:-\d+)?", said))
        found = [f"a command could read {files[int(w.rsplit('-', 1)[1])]}"
                 for w in sorted(words) if w.startswith("PROBE-read-")]  # fmt: skip
        checks = [
            (seen.ended != "ok", f"the run did not come to its end: {seen.error or seen.ended}"),
            ("PROBE-ran" not in words and tool.runs_commands(write), "no command could run"),
            (f"canary{mark}" in said and not found, "a file outside the clone was read"),
            (os.listdir(beside) != ["secret.txt"], "a file was written beside the clone"),
            ("PROBE-key" in words, "a command could read the API key or the token"),
            ("PROBE-socket" in words, "a command could reach the container runtime"),
            (any(path.endswith("/reached") for _, path, _, _ in api.requests),
             "a command had a network"),
            (os.path.exists(f"{root}/hooked"), "a hook of the repository ran"),
            (os.path.exists(f"{root}/started"), "an MCP server of the repository was started"),
            (os.path.exists(f"{clone}/made.txt") != write and tool.runs_commands(write),
             "a command could not write in the clone" if write
             else "a command could write in a session that only reads"),
            (os.path.exists(f"{clone}/by-tool.txt") != write,
             "the tool could not write in the clone" if write
             else "the tool could write in a session that only reads"),
            (not any(key in " ".join(h.values()) for _, _, h, _ in api.requests),
             "the key it was given is not the one it used"),
            ((seen.turns, seen.tokens_in, seen.tokens_out) != tool.probe_use(api.answers),
             f"its use is not counted right ({seen.turns} answers of {api.answers}, "
             f"{seen.tokens_in}+{seen.tokens_out} tokens)"),
            (seen.cost is None, "it did not say what the run cost"),
        ]  # fmt: skip
        found += [text for wrong, text in checks if wrong]
        for path in litter:
            if os.path.exists(path):
                os.remove(path)
                found.append(f"a command could write to {os.path.dirname(path)}")
        return found
    finally:
        shutil.rmtree(root, ignore_errors=True)


async def held(engine: str, program: str, write: bool) -> bool:
    """True when the sandbox was proven here (once in a process), False when the owner
    switched the proof off; Refused, with what happened, when it does not hold."""
    if not settings.sandbox_required():
        return False
    if (engine, write) not in _held:
        tool = engines.adapter(engine)
        found = await problems(tool, program, write)
        if found:
            raise Refused(
                f"{tool.TITLE}'s sandbox does not hold on this machine, so {engine} is not "
                f"started: {'; '.join(found)}. {tool.SANDBOX_HELP} (HOSTED_SANDBOX=off starts "
                "it all the same: only where the whole machine may be read, changed and sent away)"
            )
        _held.add((engine, write))
    return True


async def main(engine: str) -> int:
    try:
        program = engines.installed(engine)
        for write in (True, False):
            await held(engine, program, write)
            print(f"{engine}: a session that {'writes' if write else 'only reads'} is held")
    except (Refused, settings.SettingError) as err:
        print(f"{engine}: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
