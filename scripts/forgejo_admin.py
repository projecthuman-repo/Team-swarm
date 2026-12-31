#!/usr/bin/env python3
"""What the bring-up asks of the local Forgejo as its administrator (product
round P1/P2): run in the agent image, the admin's token on standard input.

    forgejo_admin.py repo             is $FORGEJO_REPO there? prints "missing" or
                                      "exists <sha of main or ->"
    forgejo_admin.py create           makes it, private, without a commit
    forgejo_admin.py delete           deletes it, with its issues and pull requests (lane C)
    forgejo_admin.py access           the bot and the checker may write; the labels that
                                      change what a task may do exist
    forgejo_admin.py label <name> <what it does>
                                      one more label (`make api-tier`)
    forgejo_admin.py bounds <1 | 0> [all]
                                      1: only the administrator makes and deletes tags, over
                                      the API too, which asks no hook (lane A, A5a); 0: as 4.4;
                                      all: in every repository of the owner
    forgejo_admin.py on               only the checker and a human merge into
                                      `integration`, and only with the status of the
                                      local check and an approval; the workflow,
                                      made from the checks profile there, is committed
                                      first when it is missing. A repository with a
                                      `gates` job of its own keeps that one instead;
                                      prints "own <status> on <runner label>"
    forgejo_admin.py off [<context>]  as scripts/forgejo_setup.sh makes it: one
                                      required status (default `gates`)

Idempotent; prints one `changed: …` line for each thing it changed.
"""

from __future__ import annotations

import base64
import os
import sys

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from agent.checks_profile import PATH as PROFILE  # noqa: E402
from ingest.engine_route import HOSTED  # noqa: E402
from scripts.render_gates import CONTEXT, PATH, own_gates, render  # noqa: E402

URL = os.environ.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/") + "/api/v1"
OWNER = os.environ.get("FORGEJO_OWNER", "swarm")
NAME = os.environ.get("FORGEJO_REPO", "sandbox-repo")
BOT = os.environ.get("FORGEJO_BOT_USER", "swarm-bot")
CHECKER = "swarm-checker"
REPO = f"/repos/{OWNER}/{NAME}"
RULE = f"{REPO}/branch_protections/integration"
# a pull request that changes one of these waits for a human
LABELS = {"bug": "the change's new test must fail before it", "swarm-tests-change":
          "existing tests may be changed"}  # fmt: skip
# lane B: a task with one of these goes to an engine lane; for the engines turned on here
_LANES = os.environ.get("HOSTED_ENGINES", "").replace(" ", "").lower().split(",")
LABELS |= {f"engine:{n}": f"written by {n}, in an engine lane" for n in HOSTED if n in _LANES}
DEFINES = ".forgejo/**;.github/**;.gitea/**;.swarm/**"


class Api:
    def __init__(self, token: str) -> None:
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"token {token}"

    def __call__(self, method: str, path: str, missing_ok: bool = False, **kw):
        resp = self.session.request(method, URL + path, timeout=30, **kw)
        if missing_ok and resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            sys.exit(f"forgejo-admin: {method} {path}: HTTP {resp.status_code} {resp.text[:300]}")
        return resp.json() if resp.text.strip() else {}


def changed(what: str) -> None:
    print(f"changed: {what}")


def repo(api: Api) -> None:
    if api("GET", REPO, missing_ok=True) is None:
        print("missing")
        return
    main = api("GET", f"{REPO}/branches/main", missing_ok=True)
    print("exists", main["commit"]["id"] if main else "-")


def create(api: Api) -> None:
    # an organisation, or the ordinary account of a Forgejo set up by hand
    organisation = api("GET", f"/orgs/{OWNER}", missing_ok=True) is not None
    owns = f"/orgs/{OWNER}" if organisation else f"/admin/users/{OWNER}"
    api("POST", f"{owns}/repos",
        json={"name": NAME, "private": True, "default_branch": "main"})  # fmt: skip


def delete(api: Api) -> None:
    if api("DELETE", REPO, missing_ok=True) is not None:
        changed(f"deleted {OWNER}/{NAME}")


def access(api: Api) -> None:
    # who merges must be allowed to write; the checker's token never leaves its container
    for user, wanted in ((BOT, "write"), (CHECKER, "write")):
        if api("GET", f"/users/{user}", missing_ok=True) is None:
            continue  # no local check: no checker
        path = f"{REPO}/collaborators/{user}"
        there = api("GET", f"{path}/permission", missing_ok=True) or {}
        listed = [u["login"] for u in api("GET", f"{REPO}/collaborators?limit=50")]
        if user not in listed or there.get("permission") != wanted:
            api("PUT", path, json={"permission": wanted})
            changed(f"{user} may {wanted} {OWNER}/{NAME}")
    there = {x["name"] for x in api("GET", f"{REPO}/labels?limit=50")}
    for name, what in LABELS.items():
        if name not in there:
            label = {"name": name, "color": "#cccccc", "description": what}
            api("POST", f"{REPO}/labels", json=label)
            changed(f"the label {name}")


def label(api: Api, name: str, what: str) -> None:  # lane B: `make api-tier`'s own
    page, there = 1, True
    while there:  # Forgejo would make a second label of the same name
        there = api("GET", f"{REPO}/labels?limit=50&page={page}")
        if name in {x["name"] for x in there}:
            return
        page += 1
    api("POST", f"{REPO}/labels", json={"name": name, "color": "#cccccc", "description": what})
    changed(f"the label {name}")


def bounds(api: Api, wanted: str, everywhere: bool = False) -> None:
    """The bot's token makes and deletes no tag. Branches are the hooks' (deploy/forgejo/)."""
    me, places = api("GET", "/user")["login"], [REPO]
    if everywhere:
        places, page = [], 1
        while found := api("GET", f"/repos/search?limit=50&page={page}&private=true")["data"]:
            # nobody writes to an archived one, and its rules cannot be set
            ours = [r for r in found if r["owner"]["login"].lower() == OWNER.lower()]
            places += [f"/repos/{r['full_name']}" for r in ours if not r.get("archived")]
            page += 1
    for place in places:
        path = f"{place}/tag_protections"
        ours = [r["id"] for r in api("GET", path) or []
                if r["name_pattern"] == "*" and r["whitelist_usernames"] == [me]]  # fmt: skip
        if wanted != "0" and not ours:
            api("POST", path, json={"name_pattern": "*", "whitelist_usernames": [me]})
            changed(f"only {me} makes and deletes tags in {place.removeprefix('/repos/')}")
        for one in ours if wanted == "0" else []:
            api("DELETE", f"{path}/{one}")
            changed(f"whoever may write makes and deletes tags in {place.removeprefix('/repos/')}")


def rule(api: Api, wanted: dict, what: str) -> None:
    now = api("GET", RULE)

    def same(have, want) -> bool:  # Forgejo returns names in an order of its own
        return sorted(have or []) == sorted(want) if isinstance(want, list) else (
            (have or type(want)()) == want)  # fmt: skip

    if not all(same(now.get(k), v) for k, v in wanted.items()):
        api("PATCH", RULE, json=wanted)
        changed(what)


def put_workflow(api: Api, text: str, old: str | None = None) -> None:
    """Commit the workflow, over the blob `old` where there is one, to the protected
    branch, which only the rule's own administrator can open, for as long as the
    commit takes."""
    now = api("GET", RULE)
    keys = ("enable_push", "enable_push_whitelist", "push_whitelist_usernames",
            "protected_file_patterns")  # fmt: skip
    before = {k: now.get(k) for k in keys}
    before["push_whitelist_usernames"] = before["push_whitelist_usernames"] or []
    me = api("GET", "/user")["login"]
    try:
        api("PATCH", RULE, json={"enable_push": True, "enable_push_whitelist": True,
                                 "push_whitelist_usernames": [me],
                                 "protected_file_patterns": ""})  # fmt: skip
        api("PUT" if old else "POST", f"{REPO}/contents/{PATH}", json={
            "branch": "integration", "message": "The swarm's local check of pull requests",
            "content": base64.b64encode(text.encode()).decode(),
            **({"sha": old} if old else {})})  # fmt: skip
    finally:
        api("PATCH", RULE, json=before)
    changed(f"put {PATH} on integration")


def text_of(api: Api, path: str) -> str | None:
    found = api("GET", f"{REPO}/contents/{path}?ref=integration", missing_ok=True)
    return None if found is None else base64.b64decode(found["content"]).decode()


def on(api: Api) -> None:
    for f in api("GET", f"{REPO}/contents/{os.path.dirname(PATH)}?ref=integration",
                 missing_ok=True) or []:  # fmt: skip
        if f["type"] == "file" and f["name"].endswith((".yaml", ".yml")):
            own = own_gates(f["name"], text_of(api, f["path"]) or "")
            if own:
                off(api, own[0])
                print(f"own {own[0]} on {own[1]}")
                return
    there = text_of(api, PATH)
    if there is None:
        put_workflow(api, render(text_of(api, PROFILE)))
    elif os.environ.get("SWARM_REPO_KEY") and "GATE_CHECKER" not in there:
        # lane C: written before a repository could have a checker of its own
        put_workflow(api, render(text_of(api, PROFILE)),
                     api("GET", f"{REPO}/contents/{PATH}?ref=integration")["sha"])  # fmt: skip
    # the bot can make no repository of its own, a fork neither: a workflow from there
    # would reach the runner without passing the hook
    user = api("GET", f"/users/{BOT}")
    if user.get("max_repo_creation", 1) != 0:
        api("PATCH", f"/admin/users/{BOT}",
            json={"login_name": BOT, "source_id": 0, "max_repo_creation": 0,
                  "allow_create_organization": False})  # fmt: skip
    rule(api, {
        "enable_status_check": True, "status_check_contexts": [CONTEXT],
        "required_approvals": 1, "enable_approvals_whitelist": True,
        "approvals_whitelist_username": [CHECKER], "dismiss_stale_approvals": True,
        "ignore_stale_approvals": True, "block_on_rejected_reviews": True,
        "protected_file_patterns": DEFINES,
        "enable_merge_whitelist": True,
        "merge_whitelist_usernames": [CHECKER, api("GET", "/user")["login"]],
    }, "the checker merges into integration what the local check found green")  # fmt: skip


def off(api: Api, context: str) -> None:
    rule(api, {
        "enable_status_check": True, "status_check_contexts": [context],
        "required_approvals": 0, "enable_approvals_whitelist": False,
        "approvals_whitelist_username": [], "protected_file_patterns": "",
        "enable_merge_whitelist": False, "merge_whitelist_usernames": [],
    }, f"integration waits for the status {context} of a runner elsewhere")  # fmt: skip


def main(argv: list[str]) -> int:
    api = Api(sys.stdin.readline().strip())
    match argv:
        case ["repo"]:
            repo(api)
        case ["create"]:
            create(api)
        case ["delete"]:
            delete(api)
        case ["access"]:
            access(api)
        case ["label", name, what]:
            label(api, name, what)
        case ["bounds", wanted, *rest]:
            bounds(api, wanted, rest == ["all"])
        case ["on"]:
            on(api)
        case ["off", *rest]:
            off(api, rest[0] if rest else "gates")
        case _:
            sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
