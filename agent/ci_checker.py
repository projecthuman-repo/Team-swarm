"""The judge of a pull request on this machine (product round P2).

    python -P -m agent.ci_checker        the service `gate-checker`

Nobody but `swarm-checker`, whose token only this process has, and a human may merge
into `integration`; Forgejo wants the status of the job `gates` and this account's
approval besides. Neither would do alone: whoever may push, the bot too, can post any
status, and Forgejo 11 keeps an approval when the branch is force-pushed. So the merge
is asked for here, for the one commit that was checked (`head_commit_id`): Forgejo
refuses it when the branch has moved.

`GET /check/<number>` — asked by the job `gates` (.forgejo/workflows/swarm-gates.yaml),
answered line by line, the last one `verdict: green` or `verdict: red`:
  1. the pull request, read from Forgejo: open, into `integration`. What the caller
     says besides the number does not matter
  2. the merge result of its head and the base's tip, made with git's own plumbing;
     nothing of it is checked out or run here
  3. the gate over that tree in the service `gate-sandbox` (agent/ci_sandbox.py):
     another container, without network or secrets, new for every check. The
     profile is the base's
  4. a head or a base that moved meanwhile: again, from 1
  5. green approves exactly the commit that was checked; red requests changes, with
     the failing stage in the first line (`make status` shows it)
  6. when the job has reported green, a pull request of the bot is merged
     (SWARM_AUTO_MERGE=0: not; anybody else's waits for them)
One check, and its merge, at a time: the next one sees the new `integration`.

What the prompt of a pack names is looked at as well, and `POST /accept` asks the same of
the tip of `integration`: agent/ci_acceptance.py.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from agent import ci_acceptance

log = logging.getLogger("ci-checker")

FORGEJO = os.environ.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/")
REPO = (
    f"{os.environ.get('FORGEJO_OWNER', 'swarm')}/{os.environ.get('FORGEJO_REPO', 'sandbox-repo')}"
)
BASE = "integration"  # Hard Rule 5: nothing else is merged without a human
SOCKET = "/run/gates/sandbox.sock"
TOKEN_FILE = "/run/secrets/checker/token"  # nosec B105 - a path
GATE_TIMEOUT_S = int(os.environ.get("GATE_TIMEOUT_S") or 7200)
ALIVE_S = 30  # a line for the waiting job at least this often
BOT = os.environ.get("FORGEJO_BOT_USER") or "swarm-bot"
MERGE_WAIT_S = 120  # for the job to end and its status to arrive
ROUNDS = 5  # a head or base that keeps moving
_one_at_a_time = threading.Lock()


class NotChecked(Exception):
    """No verdict about the code: red, and nothing is said on the pull request."""


def token() -> str:
    with open(TOKEN_FILE) as f:
        return f.read().strip()


def api(method: str, path: str, **kw):
    resp = requests.request(method, f"{FORGEJO}/api/v1/repos/{REPO}{path}", timeout=30,
                            headers={"Authorization": f"token {token()}"}, **kw)  # fmt: skip
    if resp.status_code >= 400:
        raise NotChecked(f"{method} {path}: HTTP {resp.status_code} {resp.text[:200]}")
    return resp.json()


def git(repo: str, *args: str, ok=(0,), stdin: bytes | None = None) -> str:
    env = {
        "PATH": "/usr/bin:/bin", "HOME": repo, "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_AUTHOR_NAME": "swarm-checker", "GIT_AUTHOR_EMAIL": "swarm-checker@swarm.local",
        "GIT_COMMITTER_NAME": "swarm-checker", "GIT_COMMITTER_EMAIL": "swarm-checker@swarm.local",
        # the token: for git's requests to Forgejo, in no command line
        "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": f"http.{FORGEJO}/.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: token {token()}",
        "GIT_CONFIG_KEY_1": "fetch.fsckObjects", "GIT_CONFIG_VALUE_1": "true",
    }  # fmt: skip
    done = subprocess.run(["git", "-C", repo, *args], env=env, input=stdin, timeout=600,
                          capture_output=True)  # fmt: skip
    if done.returncode not in ok:
        raise NotChecked(f"git {args[0]}: {done.stderr.decode(errors='replace').strip()[-300:]}")
    return "" if done.returncode else done.stdout.decode(errors="replace").strip()


def merged_bundle(work: str, number: int, head: str) -> tuple[str, dict | None]:
    """(the base's tip, {"base", "head", "path"}) — two commits without history,
    as the agents' own shallow clone has none: the base's tree, and the tree of
    the merge on top. None when the two do not merge."""
    git(work, "init", "-q", "--bare")
    git(work, "fetch", "-q", "--no-tags", f"{FORGEJO}/{REPO}.git",
        f"refs/heads/{BASE}:refs/ci/base", f"refs/pull/{number}/head:refs/ci/head")  # fmt: skip
    tip = git(work, "rev-parse", "refs/ci/base")
    if git(work, "rev-parse", "refs/ci/head") != head:
        return tip, {}  # moved between the two reads
    tree = git(work, "merge-tree", "--write-tree", "--no-messages", tip, head, ok=(0, 1))
    if not tree:
        return tip, None
    base = git(work, "commit-tree", "-m", "the base", f"{tip}^{{tree}}")
    merge = git(work, "commit-tree", "-m", f"pull request {number} merged", "-p", base, tree)
    git(work, "update-ref", "refs/heads/merge", merge)
    path = os.path.join(work, "bundle")
    git(work, "bundle", "create", "-q", path, "refs/heads/merge")
    return tip, {"base": base, "head": merge, "path": path}


def in_the_sandbox(bundle: dict, say) -> dict:
    """The gate's result from the sandbox; waits for a new one to be ready."""
    deadline = time.monotonic() + 180
    while True:
        conn = socket.socket(socket.AF_UNIX)
        try:
            conn.connect(SOCKET)
            break
        except OSError as err:
            conn.close()
            if time.monotonic() > deadline:
                raise NotChecked(f"the sandbox is not there ({err}): make start") from err
            say("waiting for the sandbox")
            time.sleep(2)
    with conn, open(bundle["path"], "rb") as f:
        request = {"base": bundle["base"], "head": bundle["head"],
                   "size": os.path.getsize(bundle["path"])}  # fmt: skip
        if "accept" in bundle:  # lane B: B3
            request["accept"] = bundle["accept"]
        conn.settimeout(600)
        conn.sendall(json.dumps(request).encode() + b"\n")
        conn.sendfile(f)
        conn.settimeout(ALIVE_S)
        answer, started = b"", time.monotonic()
        # to the end: the connection closes when process 1 of the sandbox, and with
        # it everything the checks started, is gone — only then may the next check run
        while True:
            try:
                data = conn.recv(1 << 16)
            except TimeoutError:
                spent = int(time.monotonic() - started)
                if spent > GATE_TIMEOUT_S:
                    # not ended by us: the container is another's. It stays busy, and
                    # so does this checker's next connection attempt
                    raise NotChecked(f"no result after {spent} s") from None
                try:
                    say(f"the checks run ({spent} s)")
                except OSError:
                    pass  # lane B: B3, whoever asked is gone: the sandbox works on, so wait
                continue
            if not data:
                break
            answer += data
    try:
        result = json.loads(answer)
        if not isinstance(result["green"], bool):
            raise TypeError("green")
        return result
    except (ValueError, KeyError, TypeError):
        return {"green": False, "stage": "setup", "failed": [], "stages": {},
                "output": "the sandbox ended without a result"}  # fmt: skip


def summary(result: dict, seconds: float) -> str:
    """One line: what `make status` shows."""
    if result["green"]:
        ran = ", ".join(
            f"{k} {v / 1000:.0f} s" for k, v in result["stages"].items() if v is not None
        )
        return f"gates green ({ran or 'nothing to run'}; {seconds:.0f} s in all)"
    failed = "; ".join(str(x) for x in result.get("failed") or [])
    return f"gates red in {result.get('stage') or 'setup'}" + (
        f": {failed[:300]}" if failed else ""
    )


def merge(number: int, head: str) -> bool:
    """Merge the commit that was checked, once Forgejo has the job's status."""
    deadline = time.monotonic() + MERGE_WAIT_S
    while True:
        resp = requests.post(
            f"{FORGEJO}/api/v1/repos/{REPO}/pulls/{number}/merge", timeout=60,
            headers={"Authorization": f"token {token()}"},
            json={"Do": "merge", "head_commit_id": head})  # fmt: skip
        if resp.status_code == 200:
            log.info("pull request %s merged at %s", number, head)
            return True
        # 405: the status is not there yet, or Forgejo still works out the merge — or
        # it never will: files that define the checks are changed
        if resp.status_code != 405 or time.monotonic() > deadline:
            log.warning("pull request %s not merged: HTTP %s %s", number, resp.status_code,
                        resp.text[:200])  # fmt: skip
            return False
        time.sleep(2)


def check(number: int, say) -> str | None:
    """The commit to merge — "" when it is green and not ours to merge —, or None: red."""
    for _ in range(ROUNDS):
        started = time.monotonic()
        pull = api("GET", f"/pulls/{number}")
        if pull["state"] != "open" or pull["base"]["ref"] != BASE:
            raise NotChecked(
                f"pull request {number} is {pull['state']}, into {pull['base']['ref']}"
            )
        head = pull["head"]["sha"]
        say(f"pull request {number}: {head} into {BASE}")
        names = ci_acceptance.held_to(pull, sys.modules[__name__], say)  # lane B: B3
        with tempfile.TemporaryDirectory(prefix="check-") as work:
            tip, bundle = merged_bundle(work, number, head)
            if bundle == {}:
                continue
            if bundle is None:
                result = {"green": False, "stage": "merge", "failed": [f"conflicts with {BASE}"],
                          "stages": {}, "output": ""}  # fmt: skip
            else:
                say(f"on the merge with {BASE} at {tip}")
                # lane B: B3, in_the_sandbox() with the names
                result = ci_acceptance.judged(sys.modules[__name__], bundle, names, say)
        for line in str(result["output"]).splitlines():
            say(line)
        said = summary(result, time.monotonic() - started)
        say(said)
        now = api("GET", f"/pulls/{number}")
        moved = api("GET", f"/branches/{BASE}")["commit"]["id"]
        if now["state"] != "open" or now["head"]["sha"] != head or moved != tip:
            say(f"the pull request or {BASE} moved meanwhile: again")
            continue
        body = said + ci_acceptance.listed(result)  # lane B: B3
        if not result["green"]:
            body += "\n\n```\n" + str(result["output"])[-3000:].replace("```", "'''") + "\n```"
        api("POST", f"/pulls/{number}/reviews", json={
            "event": "APPROVED" if result["green"] else "REQUEST_CHANGES",
            "commit_id": head, "body": body})  # fmt: skip
        if not result["green"]:
            return None
        ours = pull["user"]["login"] == BOT and os.environ.get("SWARM_AUTO_MERGE") != "0"
        return head if ours else ""
    raise NotChecked(f"the pull request or {BASE} moved {ROUNDS} times")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        wanted = re.fullmatch(r"/check/([1-9][0-9]{0,8})", self.path)
        if not wanted:
            self.send_error(200 if self.path == "/health" else 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()

        def say(line: str) -> None:
            # never at the start of a line: `::set-env` and `##[…]` there are orders
            # to the runner
            self.wfile.write(f"| {line}\n".encode())
            self.wfile.flush()

        number, head = int(wanted[1]), None
        while not _one_at_a_time.acquire(timeout=ALIVE_S):
            say("another check runs")
        try:
            try:
                head = check(number, say)
            except (NotChecked, requests.RequestException, subprocess.TimeoutExpired) as err:
                log.warning("pull request %s: %s", number, err)
                say(f"not checked: {err}")
            self.wfile.write(f"verdict: {'red' if head is None else 'green'}\n".encode())
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)  # the job ends, and reports
            if head:
                merge(number, head)
        finally:
            _one_at_a_time.release()

    def do_POST(self) -> None:  # noqa: N802 - lane B: B3
        ci_acceptance.answer(self, sys.modules[__name__])

    def log_message(self, fmt: str, *args) -> None:
        log.info(fmt, *args)


def main() -> int:
    logging.basicConfig(level="INFO", format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if not shutil.which("git"):
        sys.exit("ci-checker: no git here")
    token()  # fails now, not at the first pull request
    log.info("judging %s", REPO)
    ThreadingHTTPServer(("", 8300), Handler).serve_forever()  # nosec B104 - swarm-internal only
    return 0


if __name__ == "__main__":
    sys.exit(main())
