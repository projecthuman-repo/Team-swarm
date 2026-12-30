#!/usr/bin/env python3
"""What `make sync` asks of the local Forgejo (lane C, C2): run in the agent image as
Forgejo's administrator, whose token is the first line of standard input; the rest of it
is the text of a pull request or an issue, or paths.

    main <branch> <sha> [<issue>…]     `main` goes on to <sha>, which <branch> points to: a
                                       pull request of its own, fast-forward or nothing.
                                       <issue>: numbers in the source's messages; an issue
                                       of the copy that such a message closed, or opened
                                       again, is put back
    offer <branch> <title>             the open pull request of <branch> into `integration`,
                                       or a new one: its number
    wait <number> <sha> <tip> <seconds>  until its check has ended; green, it is merged.
                                       <tip>: where `integration` was. Prints the end:
        merged | red …                 what the check, or a human, says of the code
        broken …                       the job ended, and nobody has judged the code
        moved …                        `integration` or the pull request did
        refused …                      by Forgejo, though it is green, or somebody closed it
        waiting …                      still, after <seconds>
    verdict <branch> <sha>             green | red | broken | waiting | none, as it is now
    quiet <seconds>                    until no pull request into `integration` is checked
    human <key> <title>                one needs-human issue for <key>, its text the latest
    settled <key>                      closes those whose key begins so
    images                             of the paths, those that a target image is made from

`integration` takes nothing here that it would not take from the swarm: the status its
rule asks for, as Forgejo itself or somebody else than the bot has set it, and the
checker's approval, both for exactly <sha>. It is merged as a fast-forward or not at all,
so what lands is what was checked, and nothing that came in between. The one thing the
administrator adds is what the rule leaves to a human, a change of the files that define
the checks: whoever typed `make sync` is that human.
"""

from __future__ import annotations

import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from scripts.forgejo_admin import BOT, CHECKER, REPO, RULE, URL, Api  # noqa: E402
from scripts.plain_text import plain  # noqa: E402

MARK = "<!-- swarm-{} -->"  # in an issue's text: which one it is
MERGE_WAIT_S = 120  # Forgejo works out in the background whether a branch merges
CLOSES_WAIT_S = 15  # and closes what a commit's message names a moment after it arrived
POLL_S = 5
CODE = re.compile(r"^- (?!`)(.*)$", re.MULTILINE)


def pages(api: Api, path: str) -> list[dict]:
    found, page = [], 1
    while more := api("GET", f"{path}{'&' if '?' in path else '?'}limit=50&page={page}"):
        found += more
        if len(more) < 50:
            break
        page += 1
    return found


def login(of: dict) -> str:
    return (of.get("user") or {}).get("login") or ""


def shown(text: str) -> str:
    """A text of scripts/sync.sh: a line of a list that is not `a path` is somebody's title."""
    return CODE.sub(lambda m: "- " + plain(m[1], 200), text)


def put(api: Api, branch: str, base: str, title: str, text: str) -> dict:
    """The open pull request of <branch>, this account's own; another's is closed, and
    one that somebody has turned to another base."""
    text, me = shown(text), api("GET", "/user")["login"]
    for there in pages(api, f"{REPO}/pulls?state=open"):
        if there["head"]["ref"] != branch:
            continue
        path = f"{REPO}/pulls/{there['number']}"
        if login(there) != me or there["base"]["ref"] != base:
            api("PATCH", path, json={"state": "closed"})
            continue
        # its branch has gone on: so has what it says
        if (there["title"], there.get("body") or "") != (title, text):
            api("PATCH", path, json={"title": title, "body": text})
        return api("GET", path)
    return api("POST", f"{REPO}/pulls",
               json={"head": branch, "base": base, "title": title, "body": text})  # fmt: skip


def merge(api: Api, number: int, sha: str, still=lambda: True, force: bool = False) -> str:
    """ "" when merged, else what Forgejo said for as long as it was asked. `still`: is
    everything as it was, asked before each try."""
    if api("GET", REPO).get("allow_fast_forward_only_merge") is False:
        api("PATCH", REPO, json={"allow_fast_forward_only_merge": True})
    wanted = {"Do": "fast-forward-only", "head_commit_id": sha, "delete_branch_after_merge": True}
    if force:
        wanted["force_merge"] = True
    deadline = time.monotonic() + MERGE_WAIT_S
    while True:
        if not still():
            return "something changed meanwhile"
        # not through Api: a refusal is an answer here
        resp = api.session.post(f"{URL}{REPO}/pulls/{number}/merge", json=wanted, timeout=60)
        if resp.status_code == 200:
            return ""
        later = resp.status_code == 405 and "try again later" in resp.text.lower()
        if not later or time.monotonic() > deadline:
            return f"HTTP {resp.status_code} {resp.text[:300]}"
        time.sleep(2)


def tip_of(api: Api, branch: str) -> str:
    return api("GET", f"{REPO}/branches/{branch}")["commit"]["id"]


def follow(api: Api, branch: str, sha: str, issues: list[str]) -> None:
    def state(number: str) -> str:
        there = api("GET", f"{REPO}/issues/{number}", missing_ok=True) or {}
        return "" if there.get("pull_request") else there.get("state", "")

    before = {n: was for n in issues if (was := state(n))}
    title = f"main follows its source, at {sha[:9]}"
    pull = put(api, branch, "main", title, sys.stdin.read())
    if pull["head"]["sha"] != sha:
        sys.exit(f"forgejo-sync: {branch} is at {pull['head']['sha']}, not at {sha}")
    path = f"{REPO}/pulls/{pull['number']}"
    said = merge(api, pull["number"], sha, lambda: api("GET", path)["base"]["ref"] == "main")
    if (now := tip_of(api, "main")) != sha:
        sys.exit(f"forgejo-sync: main did not follow, it is at {now}: {said}")
    print(f"main {sha}")
    deadline = time.monotonic() + CLOSES_WAIT_S
    while before and time.monotonic() < deadline:
        time.sleep(1)
        for number, was in [(n, was) for n, was in before.items() if state(n) not in ("", was)]:
            path = f"{REPO}/issues/{number}"
            api("PATCH", path, json={"state": was})
            api("POST", f"{path}/comments", json={
                "body": f"{'Closed' if was == 'open' else 'Opened again'} by the message of a "
                "commit that came from the source, where this number is another issue. `make "
                "sync` put it back."})  # fmt: skip
            del before[number]


def protected(api: Api, rule: dict, number: int) -> list[str]:
    """The files it changes that the rule leaves to a human (`protected_file_patterns`:
    `*` ends at a `.` and a `/`, `**` does not; upper case is lower case)."""
    globs = {"**": ".*", "*": "[^./]*", "?": "[^./]"}
    wanted = [p.strip().lower() for p in (rule.get("protected_file_patterns") or "").split(";")]
    rules = [re.compile("".join(globs.get(x, re.escape(x)) for x in re.split(r"(\*\*|\*|\?)", p)))
             for p in wanted if p]  # fmt: skip
    names = [n for f in pages(api, f"{REPO}/pulls/{number}/files")
             for n in (f["filename"], f.get("previous_filename")) if n]  # fmt: skip
    return [n for n in names if any(r.fullmatch(n.lower()) for r in rules)]


def _fits(want: str, context: str) -> bool:
    """A rule's context may hold `*` for the event (scripts/render_gates.py own_gates)."""
    return re.fullmatch(re.escape(want).replace(r"\*", ".*"), context) is not None


def contexts(rule: dict) -> list[str]:
    return (rule.get("status_check_contexts") or []) if rule.get("enable_status_check") else []


def statuses(api: Api, sha: str, bots_too: bool = False) -> dict[str, str]:
    """The latest status of each context. One that the bot has set, whose token may do so
    for any commit, says nothing about a check."""
    latest: dict[str, dict] = {}
    for one in pages(api, f"{REPO}/commits/{sha}/statuses"):
        mine = (one.get("creator") or {}).get("login") == BOT
        if (bots_too or not mine) and one["id"] > latest.get(one["context"], {"id": 0})["id"]:
            latest[one["context"]] = one
    return {context: one["status"] for context, one in latest.items()}


def judged(api: Api, number: int, sha: str, rule: dict) -> tuple[str, str]:
    """(green | red | broken | waiting | moved | refused | merged, why), for <sha> alone."""
    pull = api("GET", f"{REPO}/pulls/{number}")
    if pull.get("merged"):
        return "merged", ""
    if pull["state"] != "open":
        return "refused", "somebody closed the pull request"
    if pull["base"]["ref"] != "integration":  # whoever may write can change that
        return "refused", f"somebody has turned the pull request to {pull['base']['ref']}"
    if pull["head"]["sha"] != sha:
        return "moved", "somebody pushed to the pull request"
    reviews: dict[str, dict] = {}  # each one's latest word; the checker's is of one commit
    every = sorted(pages(api, f"{REPO}/pulls/{number}/reviews"), key=lambda r: r["id"])
    for one in every:
        if one["state"] in ("APPROVED", "REQUEST_CHANGES") and not one.get("dismissed") \
                and (login(one) != CHECKER or one.get("commit_id") == sha):  # fmt: skip
            reviews[login(one)] = one
    for who, one in reviews.items():
        if one["state"] == "REQUEST_CHANGES":
            first = (one.get("body") or "").strip().split("\n")[0]
            return "red", first if who == CHECKER else f"{who} asks for changes: {first}"
    approved = {who for who, one in reviews.items()
                if one.get("commit_id") == sha and one.get("official") is not False
                and who != BOT}  # fmt: skip
    wants, needed = contexts(rule), rule.get("required_approvals") or 0
    said = statuses(api, sha) if wants else {}
    for want in wants:
        states = [state for context, state in said.items() if _fits(want, context)]
        if any(s in ("failure", "error") for s in states):
            if needed:  # the checker says what is wrong with the code before its job ends
                return (
                    "broken",
                    f"the job {want} failed, and {CHECKER} has said nothing of the code",
                )
            return "red", f"the job {want} failed"
        if not states or any(s != "success" for s in states):
            return "waiting", f"for {want}"
    if needed and CHECKER not in approved:
        return "waiting", f"for the approval of {CHECKER}"
    if len(approved) < needed:
        return "waiting", f"for {needed - len(approved)} more approval(s), which the rule asks for"
    asked = [login(one) or (one.get("team") or {}).get("name") or "a team" for one in every
             if one["state"] == "REQUEST_REVIEW" and one.get("official") is not False]  # fmt: skip
    if asked and rule.get("block_on_official_review_requests"):
        return "waiting", f"for the review of {', '.join(asked)}, which the rule asks for"
    if not wants and CHECKER not in approved:
        return "waiting", "for a check: integration has no rule that asks for one"
    return "green", ""


def wait(api: Api, number: int, sha: str, tip: str, seconds: float) -> str:
    deadline, told = time.monotonic() + seconds, ""
    while True:
        rule = api("GET", RULE)
        verdict, why = judged(api, number, sha, rule)
        # a red one too: the checker calls it a conflict when integration has moved
        if (
            verdict not in ("merged", "refused", "moved")
            and (now := tip_of(api, "integration")) != tip
        ):
            return f"moved integration is at {now[:9]}"
        if verdict != "waiting":
            break
        if why != told:
            print(f"  waiting {why}", file=sys.stderr, flush=True)
            told = why
        if time.monotonic() >= deadline:
            return f"waiting {why}"
        time.sleep(POLL_S)
    if verdict != "green":
        return f"{verdict} {why}".strip()
    defines = protected(api, rule, number)
    if defines:
        print(f"  it changes what defines the checks: {' '.join(defines[:5])}", file=sys.stderr)

    def still() -> bool:  # force goes past every rule: nothing may have changed since
        green = judged(api, number, sha, api("GET", RULE))[0] == "green"
        return green and tip_of(api, "integration") == tip

    said = merge(api, number, sha, still, force=bool(defines))
    if not said:
        return "merged"
    verdict, why = judged(api, number, sha, api("GET", RULE))
    if verdict == "merged":  # by somebody else, or an answer that got lost
        return "merged"
    if tip_of(api, "integration") != tip:
        return "moved integration went on"
    return (
        f"refused Forgejo does not take it, though it is green: {said}"
        if verdict == "green"
        else f"{verdict} {why}".strip()
    )


def verdict(api: Api, branch: str, sha: str) -> str:
    me = api("GET", "/user")["login"]
    for pull in pages(api, f"{REPO}/pulls?state=open"):
        if (pull["head"]["ref"], pull["head"]["sha"], pull["base"]["ref"], login(pull)) \
                == (branch, sha, "integration", me):  # fmt: skip
            return " ".join(judged(api, pull["number"], sha, api("GET", RULE))).strip()
    return "none"


def quiet(api: Api, seconds: float) -> bool:
    deadline, told = time.monotonic() + seconds, None
    while True:
        wants = contexts(api("GET", RULE))
        busy = [p["number"] for p in pages(api, f"{REPO}/pulls?state=open")
                if p["base"]["ref"] == "integration"
                and any(state == "pending" and any(_fits(w, context) for w in wants)
                        for context, state in statuses(api, p["head"]["sha"], True).items())
                ]  # fmt: skip
        if not busy:
            return True
        if busy != told:
            which = " ".join(f"#{n}" for n in busy)
            print(f"  waiting for the check of pull request {which}", file=sys.stderr, flush=True)
            told = busy
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_S)


def marked(api: Api, mark: str) -> list[dict]:
    """This account's open issues with that mark: a comment anybody could have typed."""
    me = api("GET", "/user")["login"]
    return [x for x in pages(api, f"{REPO}/issues?state=open&type=issues")
            if mark in (x.get("body") or "") and login(x) == me]  # fmt: skip


def human(api: Api, key: str, title: str) -> int:
    mark = MARK.format(key)
    text = f"{shown(sys.stdin.read())}\n\n{mark}"
    for issue in marked(api, mark):
        if (issue["title"], issue["body"]) != (title, text):
            json = {"title": title, "body": text}
            api("PATCH", f"{REPO}/issues/{issue['number']}", json=json)
        return issue["number"]
    labels = [x["id"] for x in pages(api, f"{REPO}/labels") if x["name"] == "needs-human"]
    issue = {"title": title, "body": text, "labels": labels}
    return api("POST", f"{REPO}/issues", json=issue)["number"]


def settled(api: Api, key: str) -> None:
    for issue in marked(api, MARK.format(key).removesuffix(" -->")):
        path = f"{REPO}/issues/{issue['number']}"
        api("POST", f"{path}/comments", json={"body": "`make sync` found it settled."})
        api("PATCH", path, json={"state": "closed"})
        print(f"closed #{issue['number']}")


def images(paths: list[str]) -> list[str]:
    from agent.checks_profile import PATH
    from agent.sandbox import LOCKFILES

    return [p for p in paths if p == PATH or os.path.basename(p) in LOCKFILES]


def main(argv: list[str]) -> int:
    api = Api(sys.stdin.readline().strip())
    match argv:
        case ["main", branch, sha, *issues]:
            follow(api, branch, sha, issues)
        case ["offer", branch, title]:
            print(put(api, branch, "integration", title, sys.stdin.read())["number"])
        case ["wait", number, sha, tip, seconds]:
            print(wait(api, int(number), sha, tip, float(seconds)))
        case ["verdict", branch, sha]:
            print(verdict(api, branch, sha))
        case ["quiet", seconds]:
            return 0 if quiet(api, float(seconds)) else 1
        case ["human", key, title]:
            print(human(api, key, title))
        case ["settled", key]:
            settled(api, key)
        case ["images"]:
            print("\n".join(images(sys.stdin.read().splitlines())))
        case _:
            sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except requests.RequestException as err:
        sys.exit(f"forgejo-sync: Forgejo does not answer: {err}")
