"""For scripts/lane_d_proofs.sh carried and eleven: what a user of the swarm's Forgejo
sees, made on one version and read on another. Standard library only.

    state.py make|read|push <branch>|same <before> <after>   <url> <secrets directory>"""

import json
import os
import subprocess
import sys
import urllib.request

*said, URL, SECRETS = sys.argv[1:]
REPO = "/repos/swarm/sandbox-repo"
READ = [
    ("admin", "/admin/users"), ("admin", "/orgs/swarm"), ("bot", "/user"), ("admin", REPO),
    ("admin", f"{REPO}/collaborators"), ("admin", f"{REPO}/collaborators/swarm-bot/permission"),
    ("admin", f"{REPO}/labels"), ("admin", f"{REPO}/branches"),
    ("admin", f"{REPO}/branch_protections"), ("bot", f"{REPO}/pulls?state=all"),
    ("bot", f"{REPO}/pulls/1/reviews"), ("bot", f"{REPO}/pulls/1/files"),
    ("bot", f"{REPO}/issues?state=all&type=issues"), ("bot", f"{REPO}/issues/2/comments"),
    ("checker", "/user"),
]  # fmt: skip
# what changes by itself or is worked out later, and one count 11 always gave as 0
MOVES = {"last_login", "updated_at", "comments", "size", "mergeable", "language"}


def token(who):
    with open(os.path.join(SECRETS, f"swarm-{who}.token")) as f:
        return f"token {f.read().strip()}"


def call(who, path, data=None, method=None):
    request = urllib.request.Request(  # noqa: S310 - the proof's own server
        f"{URL}/api/v1{path}", json.dumps(data).encode() if data else None,
        {"Authorization": token(who), "Content-Type": "application/json"}, method=method,
    )  # fmt: skip
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=30) as answer:
        return json.load(answer)


def push(branch):
    """A new branch of the bot's, over git, as the agents push."""
    env = {**os.environ, "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "http.extraHeader",
           "GIT_CONFIG_VALUE_0": "Authorization: " + token("bot"),
           "GIT_CONFIG_KEY_1": "http.proxy", "GIT_CONFIG_VALUE_1": ""}  # fmt: skip
    work = os.path.join(os.path.dirname(SECRETS), f"clone-{branch}")
    run = lambda *a: subprocess.run(["git", *a], env=env, check=True)  # noqa: E731
    run("clone", "-q", f"{URL}/swarm/sandbox-repo.git", work)
    with open(os.path.join(work, f"{branch}.txt"), "w") as f:
        f.write(branch + "\n")
    run("-C", work, "add", "-A")
    run("-C", work, "-c", "user.name=bot", "-c", "user.email=bot@example.invalid",
        "commit", "-qm", branch)  # fmt: skip
    run("-C", work, "push", "-q", "origin", f"HEAD:feature/{branch}")


def lacks(old, new, at=""):
    """What `old` says and `new` does not; a newer version may say more."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [x for k, v in old.items() if k not in MOVES
                for x in lacks(v, new.get(k, "nothing"), f"{at}/{k}")]  # fmt: skip
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [x for i, v in enumerate(old) for x in lacks(v, new[i], f"{at}/{i}")]
    return [] if old == new or (not old and not new) else [f"{at}: {old!r} is {new!r}"]


if said[0] == "make":
    push("made-on-11")
    pull = {"title": "a change", "head": "feature/made-on-11", "base": "integration", "body": "x"}
    assert call("bot", f"{REPO}/pulls", pull)["number"] == 1
    call("checker", f"{REPO}/pulls/1/reviews", {"event": "APPROVED", "body": "green"})
    assert call("bot", f"{REPO}/issues", {"title": "an issue", "body": "y"})["number"] == 2
    call("bot", f"{REPO}/issues/2/comments", {"body": "a comment"})
elif said[0] == "read":
    print(json.dumps({f"{who} {path}": call(who, path) for who, path in READ}, indent=1))
elif said[0] == "push":
    push(said[1])
elif said[0] == "same":
    with open(said[1]) as f, open(said[2]) as g:
        old, new = json.load(f), json.load(g)
    lost = lacks(old, new)
    size = len(json.dumps(old))
    print("\n".join(lost) or f"{len(old)} answers with {size} characters: all there")
    sys.exit(bool(lost))
