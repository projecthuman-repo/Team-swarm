"""Programs a command left running (PHC-fit round, lane D, D2; agent/strays.py): each case in
a process of its own, because what it asks of the kernel holds for the whole process."""

import os
import subprocess
import sys
import textwrap

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux only")

HEAD = """
import asyncio, os, sys, textwrap, time
sys.path.insert(0, {root!r})
from agent import sandbox, services, strays
services.DIRECTORY = {folder!r}
ENV = {{"PATH": os.environ["PATH"]}}
STAYS = '''
import os, sys, time
if os.fork(): sys.exit()
os.setsid()
if os.fork(): sys.exit()
nothing = os.open('/dev/null', os.O_RDWR)  # or _run would wait for its output to end
for i in 0, 1, 2: os.dup2(nothing, i)
open(sys.argv[1], 'w').write(str(os.getpid()))
time.sleep(60)
'''
def alive(path):
    pid = int(open(path).read())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return open(f"/proc/{{pid}}/stat").read().rpartition(")")[2].split()[0] != "Z"
async def left(path, **kw):
    out = await sandbox._run([sys.executable, "-c", STAYS, path], "/", ENV, 30, **kw)
    while not os.path.exists(path) or not open(path).read():
        await asyncio.sleep(0.01)
    return out
async def main():
{body}
asyncio.run(main())
"""


def case(tmp_path, body, folder=None):
    script = tmp_path / "case.py"
    lines = textwrap.indent(body.strip("\n"), "    ")
    script.write_text(HEAD.format(root=ROOT, folder=str(folder or tmp_path), body=lines))
    done = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True,
                          text=True, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def test_what_left_its_group_ends_with_its_command_or_before_the_next_run(tmp_path):
    case(
        tmp_path,
        f"""
with sandbox.own_process_groups():
    await left({str(tmp_path / "a")!r})
await asyncio.sleep(0.2)
assert not alive({str(tmp_path / "a")!r})  # with its command
assert await strays.sweep()
assert not alive({str(tmp_path / "a")!r})
assert not strays._strays()
""",
    )


def test_where_there_are_no_services_nothing_changes(tmp_path):
    out = case(
        tmp_path,
        f"""
with sandbox.own_process_groups():
    await left({str(tmp_path / "a")!r})
assert await strays.sweep()
assert alive({str(tmp_path / "a")!r})
os.kill(int(open({str(tmp_path / "a")!r}).read()), 9)
""",
        tmp_path / "none",
    )
    assert out == ""


def test_a_command_under_way_is_no_stray(tmp_path):
    case(
        tmp_path,
        """
with sandbox.own_process_groups():
    long = asyncio.create_task(sandbox._run(["sh", "-c", "sleep 1.5; echo whole"], "/", ENV, 30))
    for _ in range(20):
        assert (await sandbox._run(["sh", "-c", "exit 3"], "/", ENV, 30, check=False))[0] == 3
        assert await strays.sweep()
    assert await long == (0, "whole\\n")
    assert not strays._COMMANDS
""",
    )


def test_what_ends_meanwhile_does_not_fill_the_containers_limit(tmp_path):
    case(
        tmp_path,
        """
code = textwrap.dedent('''
import os, time
for _ in range(50):
    if not os.fork():
        os.setsid()
        os.fork()
        os._exit(0)
    os.wait()
time.sleep(3)
''')
def over():
    return sum(o and c for c, o in strays._strays().values())
with sandbox.own_process_groups():
    run = asyncio.create_task(sandbox._run([sys.executable, "-c", code], "/", ENV, 30))
    most = 0
    for _ in range(24):
        await asyncio.sleep(0.1)
        most = max(most, over())
    assert most > 0 and over() == 0, (most, over())
    await run
""",
    )


def test_what_goes_on_starting_others_is_said(tmp_path):
    """A program that is always one step ahead: no run begins beside it."""
    case(
        tmp_path,
        """
services.want(type("P", (), {"services": {"echo": {}}}))
async def never():
    return False
strays.sweep = never
try:
    async with services.beside({}):
        raise SystemExit("it began")
except services.ServicesUnavailable as err:
    assert "do not end" in str(err)
""",
    )
