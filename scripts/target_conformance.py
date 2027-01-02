"""What scripts/target_base.sh asks about an image a repository's own Containerfile made
(PHC-fit round, D1). It runs in the agent image, whose Python is known, and reads the
other image's settings and files as data: nothing of that image runs before this is
satisfied.

    … config <names of the agents' settings>   standard input: the two images' .Config as
                                                JSON, one a line, the agent's first
    … files                                     standard input: tar streams, one after the
                                                other; prints a line for each file
    … compare                                   standard input: two such lists with an
                                                empty line between them, the agent's first
    … folders                                   standard input: where the folders on its PATH
                                                lead, one a line

Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tarfile
from collections import Counter
from typing import BinaryIO

# variables that change what Python, git, a shell or the loader run, before the gate does
STEERS = re.compile(
    r"(LD|DYLD|GIT|BASH|SWARM|QUALITY|PYTEST|RUFF|MYPY|SSH|GCONV|GLIBC|MALLOC|OPENSSL|XDG"
    r"|AIDER)(_.*)?\Z|(PYTHON|PERL).*"
    r"|(ENV|HOME|IFS|SHELLOPTS|NODE_OPTIONS|LOCPATH|TMPDIR|USER)\Z"
)
# where the code under test can write while the gate runs
WRITABLE = re.compile(r"/+(tmp|var/tmp|home|run|var/run|dev|proc|workspace)(/|\Z)")


def variables(config: dict) -> dict[str, str]:
    return dict(v.partition("=")[::2] for v in config.get("Env") or [])


def judge(agent: dict, image: dict, settings: set[str]) -> list[str]:
    """Why the image is not one of the agents: its settings are the agent's, but for
    labels, more folders on PATH and variables that steer nothing the gate stands on."""
    out = []
    for key in sorted(set(agent) | set(image)):
        if key in ("Env", "Labels", "Image", "ArgsEscaped", "Hostname", "Annotations"):
            continue
        if (agent.get(key) or None) != (image.get(key) or None):
            hint = " (does it end with USER swarm?)" if key == "User" else ""
            out.append(f"{key} is {json.dumps(image.get(key))}, the agent's is "
                       f"{json.dumps(agent.get(key))}{hint}")  # fmt: skip
    was, now = variables(agent), variables(image)
    for name, value in was.items():
        if name == "PATH":
            if f":{value}:" not in f":{now.get(name, '')}:":
                out.append(f"PATH has lost {value}")
            for folder in now.get(name, "").split(":"):
                if folder not in value.split(":") and (
                    not folder.startswith("/") or WRITABLE.match(os.path.normpath(folder))
                ):
                    out.append(
                        f"PATH has '{folder}', where the code under test could put a program"
                    )
        elif now.get(name) != value:
            out.append(f"the agent's {name}={value} is gone or another")
    for name in sorted(set(now) - set(was)):
        if STEERS.match(name) or name in settings:
            out.append(f"it sets {name}, which changes how the gate itself runs")
    return out


def listing(stream: BinaryIO) -> list[str]:
    """name, kind, owner, mode and content of everything in the tar streams, not the time;
    of /etc/passwd and /etc/group each account by itself"""
    out = []
    with tarfile.open(fileobj=stream, mode="r|", ignore_zeros=True) as tar:
        for member in tar:
            what, data = member.linkname, tar.extractfile(member) if member.isfile() else None
            if data and member.name in ("passwd", "group"):
                lines = data.read().decode(errors="replace").splitlines()
                out += [json.dumps([f"{member.name}/{x.split(':')[0]}", x]) for x in lines]
                what = "its accounts"
            elif data:
                digest = hashlib.sha256()
                while chunk := data.read(1 << 20):
                    digest.update(chunk)
                what = digest.hexdigest()
            out.append(json.dumps([member.name, member.type.decode(), f"{member.uid}:{member.gid}",
                                   oct(member.mode), what]))  # fmt: skip
    return out


# pip's own, and what it installs for the whole system: the agent's environment reads none
IGNORED = re.compile(r"python3\.12/site-packages(/|\Z)|bin/pip[^/]*\Z")
# what an image may have more of; a program there must not take the name of one of these
MORE = re.compile(r"(passwd|group)/|bin/(?!(python[^/]*|git|sh|bash|dash|env)\Z)")


def compare(agent: list[str], image: list[str]) -> list[str]:
    was, now = ([x for x in lines if not IGNORED.match(json.loads(x)[0])]
                for lines in (agent, image))  # fmt: skip
    there, known = set(now), set(was)
    out = [f"{json.loads(x)[0]} is gone or another" for x in was if x not in there]
    names = {json.loads(x)[0] for x in was}
    added = [json.loads(x)[0] for x in now if x not in known]
    # the first of two accounts of one name counts
    twice = Counter(json.loads(x)[0] for x in now) - Counter(json.loads(x)[0] for x in was)
    out += [f"{n} is there twice" for n in twice if n in names]
    out += [f"{n} was added" for n in added if n not in names and not MORE.match(n)]
    return out


def main(argv: list[str]) -> int:
    if argv[1] == "files":
        print("\n".join(listing(sys.stdin.buffer)))
        return 0
    if argv[1] == "folders":  # where each folder on PATH leads, one a line
        open_ = [x for x in sys.stdin.read().splitlines() if WRITABLE.match(os.path.normpath(x))]
        print(", ".join(open_))
        return 1 if open_ else 0
    if argv[1] == "compare":
        agent, _, image = sys.stdin.read().partition("\n\n")
        if not agent.strip() or not image.strip():
            print("the files of an image could not be read")
            return 1
        wrong = compare(agent.splitlines(), image.splitlines())
    else:
        was, now = (json.loads(x) for x in sys.stdin.read().splitlines() if x.strip())
        wrong = judge(was, now, set(argv[2:]))
    print("\n".join(wrong[:5] + [f"and {len(wrong) - 5} more"] * (len(wrong) > 5)))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
