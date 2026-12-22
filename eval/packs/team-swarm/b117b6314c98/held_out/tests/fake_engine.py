#!/usr/bin/env python3
"""The scripted engine (code-quality round Q0): a stand-in for aider, Codex or
any AGENT_ENGINE_CMD, so the whole sandbox flow runs in tests without a model.

    AGENT_ENGINE_CMD="python tests/fake_engine.py {message}"
    FAKE_ENGINE_SCRIPT=<script.json>        the script (required)
    FAKE_ENGINE_STATE=<file>                invocation counter (default: <script>.state)

The script is a JSON list; invocation N plays entry N (the last entry repeats
once the list is exhausted). It may instead be an object mapping a substring
of the prompt to such a list (Q10: one script per task of a pack); the first
key found in the prompt is played, with a counter of its own. An entry is an
object with any of:

    write     {"path": "content", ...}     files written (directories created)
    append    {"path": "text", ...}        text appended to a file
    delete    ["path", ...]                files removed
    rename    {"old": "new", ...}          files moved
    commit    false | true | "message"     git add -A && git commit (default false:
                                           the work stays uncommitted)
    print     "text"                       printed to stdout (token lines in
                                           aider's or Codex's shape go here)
    tokens    "aider" | "codex" | "mini" | "openhands" | null
                                           a token count in that engine's shape
                                           (default "aider": "Tokens: 1.2k sent, 300 received.";
                                           Q12 "mini": a trajectory at the `-o` path with
                                           1500 tokens; "openhands": the runner's last line)
    exit      0                            the exit code
    sleep     0                            seconds to sleep first

Every invocation appends one JSON line {"n": N, "argv": [...], "cwd": ...}
to <script>.log, so a test can read the prompts the engine was given.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time


def _state_path(script: str, key: str = "") -> str:
    base = os.environ.get("FAKE_ENGINE_STATE") or script + ".state"
    # a stable digest: str hash() differs from one process to the next
    return base + (f".{hashlib.sha256(key.encode()).hexdigest()[:12]}" if key else "")


def _next_index(script: str, key: str = "") -> int:
    path = _state_path(script, key)
    try:
        with open(path) as f:
            n = int(f.read().strip() or 0)
    except FileNotFoundError:
        n = 0
    with open(path, "w") as f:
        f.write(str(n + 1))
    return n


def play(entry: dict, cwd: str, argv: list[str] | None = None) -> int:
    time.sleep(float(entry.get("sleep", 0)))
    for path, content in (entry.get("write") or {}).items():
        target = os.path.join(cwd, path)
        os.makedirs(os.path.dirname(target) or cwd, exist_ok=True)
        with open(target, "w") as f:
            f.write(content)
    for path, content in (entry.get("append") or {}).items():
        with open(os.path.join(cwd, path), "a") as f:
            f.write(content)
    for path in entry.get("delete") or []:
        os.remove(os.path.join(cwd, path))
    for old, new in (entry.get("rename") or {}).items():
        target = os.path.join(cwd, new)
        os.makedirs(os.path.dirname(target) or cwd, exist_ok=True)
        os.replace(os.path.join(cwd, old), target)
    commit = entry.get("commit", False)
    if commit:
        message = commit if isinstance(commit, str) else "scripted engine change"
        subprocess.run(["git", "add", "-A"], cwd=cwd, check=True)
        subprocess.run(["git", "commit", "-qm", message], cwd=cwd, check=True)
    if entry.get("print"):
        print(entry["print"])
    shape = entry.get("tokens", "aider")
    if shape == "aider":
        print("Tokens: 1.2k sent, 300 received.")
    elif shape == "codex":
        print("tokens used\n1,500")
    elif shape == "mini" and "-o" in (argv or []):  # mini-swe-agent's trajectory (Q12)
        usage = {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500}
        trajectory = {
            "info": {"exit_status": "Submitted"},
            "messages": [{"role": "assistant", "extra": {"response": {"usage": usage}}}],
        }
        with open(argv[argv.index("-o") + 1], "w") as f:
            json.dump(trajectory, f)
    elif shape == "openhands":
        print("openhands tokens: prompt=1200 completion=300")
    return int(entry.get("exit", 0))


def main(argv: list[str]) -> int:
    script = os.environ.get("FAKE_ENGINE_SCRIPT")
    if not script:
        print("fake_engine: FAKE_ENGINE_SCRIPT is not set", file=sys.stderr)
        return 2
    with open(script) as f:
        entries = json.load(f)
    key = ""
    if isinstance(entries, dict):  # keyed by a substring of the prompt
        message = argv[-1] if argv else ""
        key = next((k for k in entries if k in message), "")
        entries = entries.get(key, [])
    n = _next_index(script, key)
    with open(script + ".log", "a") as f:
        f.write(json.dumps({"n": n, "argv": argv, "cwd": os.getcwd()}) + "\n")
    entry = entries[min(n, len(entries) - 1)] if entries else {}
    return play(entry, os.getcwd(), argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
