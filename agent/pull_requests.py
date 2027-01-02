"""The pushed branch becomes a pull request (code-quality round Q4).

One helper for the worker and the escalation lane. After the push of
`feature/<task_id>`:

  1. an open pull request for the same head into the same base is reused
     (`GET /repos/{o}/{r}/pulls/{base}/{head}`); otherwise one is created
     (`POST /repos/{o}/{r}/pulls`: head, base, title, body);
  2. merge-when-checks-succeed is armed (`POST …/pulls/{n}/merge` with
     `{"Do": "merge", "merge_when_checks_succeed": true}`, the call of RUNBOOK
     §8) only when the base is `integration` AND that branch's protection
     requires at least one status check (`GET …/branch_protections/{base}`:
     `enable_status_check` with a non-empty `status_check_contexts`; where
     the bot may not read the rule, 403, the same fields of
     `GET …/branches/{base}`) —
     otherwise the pull request stays open and its body says why.

Field names as in the API description of Forgejo 11 and 15 (read from the client
generated from Forgejo's swagger spec, pyforgejo 2.0.7: CreatePullRequestOption,
MergePullRequestOption, BranchProtection, PullRequest). The token travels in
the Authorization header only. Calls are retried a bounded number of times;
when the POST is refused (409: one exists) or its response is lost, the open
pull request for the head is read again and reused (Q16 C05); a pull request
that still cannot be opened is `PullRequestNotOpened` — the caller fails the
task with `pr-not-opened` and the branch name.

Switches: SWARM_OPEN_PR=0 restores push-only; SWARM_AUTO_MERGE=0 opens
without arming; FORGEJO_BASE_BRANCH (default integration) is the base.
Blocking HTTP: callers run it off the event loop.
"""

from __future__ import annotations

import logging
import os
import time

import requests

log = logging.getLogger("pull-requests")

AUTO_MERGE_BASE = "integration"  # Hard Rule 5: auto-merge targets integration only
RETRIES = 3
BACKOFF_S = 1.0
ARM_WAITS_S = (1, 2, 4, 8, 15, 30)


class PullRequestNotOpened(Exception):
    """Creating (or finding) the pull request failed after the retries."""


def enabled() -> bool:
    return os.environ.get("SWARM_OPEN_PR", "1") != "0"


def auto_merge_enabled() -> bool:
    return os.environ.get("SWARM_AUTO_MERGE", "1") != "0"


def base_branch() -> str:
    return os.environ.get("FORGEJO_BASE_BRANCH") or AUTO_MERGE_BASE


def _api() -> str:
    url = os.environ.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/")
    owner = os.environ.get("FORGEJO_OWNER", "swarm")
    repo = os.environ.get("FORGEJO_REPO", "sandbox-repo")
    return f"{url}/api/v1/repos/{owner}/{repo}"


def _call(method: str, path: str, token: str, ok=(200, 201), **kw) -> requests.Response:
    """One API call with bounded retries on a connection error or a 5xx.
    Returns the response for any status in `ok` or a 4xx; raises otherwise."""
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            resp = requests.request(method, f"{_api()}{path}", timeout=30,
                                    headers={"Authorization": f"token {token}"}, **kw)  # fmt: skip
        except requests.RequestException as err:
            last = err
        else:
            if resp.status_code in ok or 400 <= resp.status_code < 500:
                return resp
            last = RuntimeError(f"{method} {path}: HTTP {resp.status_code}")
        if attempt + 1 < RETRIES:
            time.sleep(BACKOFF_S * (attempt + 1))
    raise PullRequestNotOpened(str(last))


def merge_eligibility(token: str, base: str) -> tuple[bool, str]:
    """(arm, why not). Arm only for `integration` with a required status check."""
    if not auto_merge_enabled():
        return False, "Auto-merge is switched off (SWARM_AUTO_MERGE=0)."
    if base != AUTO_MERGE_BASE:
        return False, (
            f"Not armed for auto-merge: the base is `{base}`; the swarm auto-merges "
            f"into `{AUTO_MERGE_BASE}` only."
        )
    try:
        resp = _call("GET", f"/branch_protections/{base}", token)
        if resp.status_code == 403:
            # Forgejo shows the rule itself to the repository's admins only; the
            # branch carries the two fields read here, and `protected`
            resp = _call("GET", f"/branches/{base}", token)
            if resp.status_code == 200 and not resp.json().get("protected"):
                return False, (
                    f"Not armed for auto-merge: `{base}` has no branch protection, so nothing "
                    "would wait for checks."
                )
    except PullRequestNotOpened as err:
        return False, f"Not armed for auto-merge: the branch protection could not be read ({err})."
    if resp.status_code != 200:
        return False, (
            f"Not armed for auto-merge: `{base}` has no branch protection (HTTP "
            f"{resp.status_code}), so nothing would wait for checks."
        )
    rule = resp.json()
    if not rule.get("enable_status_check") or not rule.get("status_check_contexts"):
        return False, (
            f"Not armed for auto-merge: `{base}`'s protection requires no status check, so a "
            "merge would not wait for one."
        )
    return True, ""


def body_text(task, result, *, issue: str | None, why_not_armed: str, sections=None) -> str:
    lines = [f"Task `{task.task_id}` (role `{task.role or 'backend'}`)."]
    if issue:
        lines.append(f"Source issue: {issue}.")
    gate = "green"
    if result.gate_stage1_ms is not None or result.gate_stage2_ms is not None:
        gate += (
            f" (fast {result.gate_stage1_ms} ms, full {result.gate_stage2_ms} ms on the first pass)"
        )
    lines += [
        "",
        f"- Gate: {gate}; first pass {'green' if result.first_pass_green else 'red'}",
        f"- Repair cycles: {result.repair_cycles}",
    ]
    if result.changed_files is not None:
        lines.append(f"- Change: {result.changed_files} file(s), {result.changed_lines} line(s)")
    lines.append(f"- Tokens: {result.tokens_spent}")
    for title, items in (sections or {}).items():
        if items:
            lines += ["", f"### {title}", *[f"- {item}" for item in items]]
    if why_not_armed:
        lines += ["", why_not_armed]
    return "\n".join(lines)


def source_issue(ext_id: str | None) -> str | None:
    """`forgejo:<owner>/<repo>#123` (ingest/forgejo_issue_sync.py), or `forgejo#123`
    as it was before P1 -> `#123`."""
    if ext_id and ext_id.startswith(("forgejo#", "forgejo:")):
        return "#" + ext_id.split("#", 1)[1]
    return None


def _open_for(token: str, base: str, head: str) -> dict | None:
    """The open pull request for head into base, or None."""
    found = _call("GET", f"/pulls/{base}/{head}", token)
    existing = found.json() if found.status_code == 200 else None
    return existing if existing and existing.get("state") == "open" else None


def open_pull_request(token: str, task, result, *, ext_id: str | None = None,
                      sections: dict | None = None) -> dict:  # fmt: skip
    """Create (or reuse) the pull request for `result.branch`; arm it when
    eligible. -> {number, url, reused, armed}. Raises PullRequestNotOpened."""
    base, head = base_branch(), result.branch
    arm, why = merge_eligibility(token, base)
    existing = _open_for(token, base, head)
    if existing:
        pr, reused = existing, True
    else:
        title = (task.title or f"task {task.task_id}").splitlines()[0].strip()[:200]
        body = body_text(task, result, issue=source_issue(ext_id), why_not_armed=why,
                         sections=sections)  # fmt: skip
        option = {"head": head, "base": base, "title": title, "body": body}
        try:
            created = _call("POST", "/pulls", token, json=option)
        except PullRequestNotOpened as err:
            created, lost = None, str(err)
        else:
            lost = f"POST /pulls: HTTP {created.status_code}: {created.text[:300]}"
        if created is not None and created.status_code in (200, 201):
            pr, reused = created.json(), False
        else:
            # Q16 (C05): a POST whose response was lost may have created it (the
            # retry then gets 409), or another run of the task did: read it again
            again = _open_for(token, base, head)
            if not again:
                raise PullRequestNotOpened(lost)
            pr, reused = again, True
    number = int(pr["number"])
    armed = False
    if arm:
        for wait in ARM_WAITS_S:
            resp = _call("POST", f"/pulls/{number}/merge", token,
                         json={"Do": "merge", "merge_when_checks_succeed": True})  # fmt: skip
            # P2: a pull request a moment old answers 405 "Please try again later"
            # while Forgejo works out whether it merges
            if resp.status_code != 405 or "try again later" not in resp.text:
                break
            time.sleep(wait)
        # 409: armed already, by an earlier delivery of this task that reused it
        armed = resp.status_code in (200, 201) or (
            resp.status_code == 409 and "already scheduled" in resp.text
        )
        if not armed and "not allowed to merge" in resp.text.lower():
            log.info("pull request #%s: the local check merges it (P2)", number)
        elif not armed:
            log.warning("pull request #%s not armed: HTTP %s", number, resp.status_code)
    return {"number": number, "url": pr.get("html_url", ""), "reused": reused, "armed": armed}
