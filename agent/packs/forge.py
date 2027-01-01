"""What running packs asks of Forgejo: issues, pull requests, and files of `integration`.

Blocking HTTP with the bot's token (agent.pull_requests: bounded retries, the token in
the header). The active repository is FORGEJO_OWNER/FORGEJO_REPO.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable
from urllib.parse import quote

import requests

from agent import pull_requests as pulls
from agent.forgejo_issues import NEEDS_HUMAN, label_id

from .registry import Repository

log = logging.getLogger("packs")

LABEL = "pack"  # on every issue a pack made
CHECKER = "swarm-checker"  # agent/ci_checker.py reviews as this user
PAGE = 50


class Unreachable(Exception):
    """Forgejo did not answer, or not with what was asked for."""


def active() -> str:
    owner = os.environ.get("FORGEJO_OWNER") or "swarm"
    return f"{owner}/{os.environ.get('FORGEJO_REPO') or 'sandbox-repo'}"


def work_on(repo: str) -> None:
    """Every call after this one is about `repo`, "owner/name": this process does nothing else."""
    os.environ["FORGEJO_OWNER"], _, os.environ["FORGEJO_REPO"] = repo.partition("/")


class Forge:
    def __init__(self, token: str) -> None:
        self.token = token
        self.repo = active()
        self.base = pulls.base_branch()

    def call(self, method: str, path: str, missing_ok: bool = False, **kw):
        """The answer's JSON; None for a 404 that is an answer too."""
        try:
            resp = pulls._call(method, path, self.token, ok=(200, 201, 204, 205), **kw)
        except pulls.PullRequestNotOpened as err:
            raise Unreachable(f"Forgejo: {err}") from err
        if resp.status_code == 404 and missing_ok:
            return None
        if resp.status_code >= 400:
            raise Unreachable(f"Forgejo: {method} {path}: HTTP {resp.status_code} "
                              f"{resp.text[:200]}")  # fmt: skip
        return resp.json() if resp.content else {}

    # --- the branch ---------------------------------------------------------------------

    def tip(self) -> str:
        return self.call("GET", f"/branches/{quote(self.base, safe='')}")["commit"]["id"]

    def snapshot(self) -> Repository:
        """`integration` as it is now, for its registries."""
        url = os.environ.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/")
        try:
            return Repository.cloned(f"{url}/{self.repo}.git", self.base, self.repo, self.token)
        except OSError as err:
            raise Unreachable(str(err)) from err

    def text(self, path: str) -> str | None:
        """A file at the tip of `integration`; None: there is none."""
        try:
            resp = pulls._call("GET", f"/raw/{quote(path)}", self.token, params={"ref": self.base})
        except pulls.PullRequestNotOpened as err:
            raise Unreachable(f"Forgejo: {err}") from err
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise Unreachable(f"Forgejo: {path}: HTTP {resp.status_code}")
        return resp.text

    def there(self, path: str) -> bool:
        """A file or a directory at the tip of `integration`."""
        found = self.call("GET", f"/contents/{quote(path.strip('/'))}", missing_ok=True,
                          params={"ref": self.base})  # fmt: skip
        return found is not None

    # --- issues ---------------------------------------------------------------------------

    def _ours(self) -> list[tuple[int, str]]:
        """(number, text) of every open issue about a pack."""
        ours: list[tuple[int, str]] = []
        while True:
            found = self.call("GET", "/issues", params={
                "labels": LABEL, "state": "open", "type": "issues", "limit": PAGE,
                "page": len(ours) // PAGE + 1})  # fmt: skip
            ours += [(int(issue["number"]), issue.get("body") or "") for issue in found]
            if len(found) < PAGE:
                return ours

    def issue(self, mark: str, title: str, body: str, labels: list[str]) -> int:
        """The open issue for `mark`, saying this and no more; made if there is none."""
        ids = [label_id(self.token, name) for name in labels]
        says = {"title": title[:255], "body": f"{body}\n\n{mark}"}
        number = next((n for n, text in self._ours() if mark in text), None)
        if number:  # from a run that was cut short
            self.call("PATCH", f"/issues/{number}", json=says)
            self.call("PUT", f"/issues/{number}/labels", json={"labels": ids})
            return number
        # once: an answer that was lost may stand for an issue that was made. The next look
        # finds it by its mark
        try:
            resp = requests.post(f"{pulls._api()}/issues", json={**says, "labels": ids}, timeout=30,
                                 headers={"Authorization": f"token {self.token}"})  # fmt: skip
        except requests.RequestException as err:
            raise Unreachable(f"Forgejo: {type(err).__name__} for a new issue") from err
        if resp.status_code != 201:
            raise Unreachable(f"Forgejo: a new issue: HTTP {resp.status_code} {resp.text[:200]}")
        return int(resp.json()["number"])

    def needs_human(self, mark: str, title: str, body: str) -> int:
        return self.issue(mark, title, body, [NEEDS_HUMAN, LABEL])

    def close_issue(self, number: int | None, comment: str) -> None:
        """Closes it, with a word; one that is closed or gone stays as it is. So does one
        Forgejo does not let go (it depends on another): no pack waits for that."""
        issue = self.call("GET", f"/issues/{number}", missing_ok=True) if number else None
        if issue and issue["state"] == "open":
            self._close("issues", issue["number"], comment)

    def _close(self, kind: str, number: int, comment: str) -> None:
        # the word last: what stays open gets none, however often this is tried
        try:
            self.call("PATCH", f"/{kind}/{number}", json={"state": "closed"})
            self.call("POST", f"/issues/{number}/comments", json={"body": comment})
        except Unreachable as err:
            if "HTTP 4" not in str(err):
                raise
            log.warning("#%s stays open: %s", number, err)

    def sweep(self, pack: str, keep: Iterable[int | None], comment: str) -> None:
        """Closes every issue about this pack but `keep`: an issue whose answer was lost, or
        that a run made just before it was cut short, is in no table."""
        about = re.compile(rf"^<!-- pack(?:-red|-gate|-held)?:{re.escape(pack)}/", re.M)
        for number, text in self._ours():
            if about.search(text) and number not in keep:
                self._close("issues", number, comment)

    # --- pull requests -----------------------------------------------------------------------

    def pull(self, number: int | None, head: str) -> dict | None:
        """The pull request by its number, else by its branch."""
        path = f"/pulls/{number}" if number else f"/pulls/{self.base}/{quote(head, safe='/')}"
        return self.call("GET", path, missing_ok=True)

    def verdict(self, pull: dict) -> tuple[str, str]:
        """("red"|"green"|"open", in words) of the checks of an open pull request, for the
        commit it holds now."""
        number, head = pull["number"], pull["head"]["sha"]
        given = self.call("GET", f"/pulls/{number}/reviews", params={"limit": PAGE}) or []
        judged = [r for r in given
                  if (r.get("user") or {}).get("login") == CHECKER
                  and r.get("commit_id") == head]  # fmt: skip
        if judged and judged[-1]["state"] == "REQUEST_CHANGES":
            return "red", (judged[-1].get("body") or "the checks are red").splitlines()[0]
        branch = self.call("GET", f"/branches/{quote(self.base, safe='')}")
        required = branch.get("status_check_contexts") or []
        if not required:
            return "open", "no check is required: a person merges it"
        found = self.call("GET", f"/commits/{head}/statuses", params={"limit": PAGE}) or []
        found.sort(key=lambda s: -s["id"])  # their times are whole seconds: no order
        words = []
        for context in required:
            # an Actions job's context names its event, a pattern may stand for it
            fits = re.compile(re.escape(context).replace(r"\*", ".*"))
            latest = next((s for s in found if fits.fullmatch(s["context"])), None)
            if latest and latest["status"] in ("failure", "error"):
                return "red", f"the check `{latest['context']}` ended without a verdict"
            words.append(latest["status"] if latest else "")
        if all(w == "success" for w in words):
            return "green", "its checks are green: a person merges it, or it is about to be"
        return "open", "its checks run" if any(words) else "waits for its checks"

    def withdraw(self, pull: dict | None, comment: str) -> dict | None:
        """Closes a pull request of an earlier try. -> it, when it is merged into
        `integration` all the same: somebody was faster."""
        if pull and pull["state"] == "open":
            self._close("pulls", pull["number"], comment)
            pull = self.pull(pull["number"], "")
        return pull if pull and pull.get("merged") and pull["base"]["ref"] == self.base else None
