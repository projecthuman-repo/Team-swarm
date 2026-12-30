"""GitHub issues -> tasks, and each task's result back on its issue (lane C, C4).

A second source of tasks beside ingest/forgejo_issue_sync.py. It runs where ingest
runs (deploy/compose.github.yaml: the ingest image, with a way out), never in an agent.
A pass, every GITHUB_POLL_S seconds (default 60):

1. Every open issue labelled `swarm-ready` in the home of each repository served becomes
   a task by the rules of a Forgejo one: `role:<name>`, `swarm-hard`; its row and its
   outbox row in one transaction, once for each issue. No other label is looked at: a
   team has labels of its own. Its text is what the page shows, by GitHub's own word
   (ingest/as_shown.py): whoever set the label has read nothing else.
2. Every task that came from such an issue and has ended gets one comment there: the
   pull request's address, or why it is red. The comment is changed when the outcome is.
   It holds the swarm's own words and nothing that a check or the model has said: the
   tests that the model writes run where secrets can be asked for, and here others read.

The token is a lease from OpenBao, `secret/data/swarm/github`, taken anew for each pass.
Without one GitHub is not asked for anything.

Set by scripts/github_issues.sh:
  GITHUB_HOMES     "<owner/name in the swarm>=<owner/name on the server> …"
  GITHUB_API_URL   the server's API: https://api.github.com, or https://<host>/api/v3

Usage:  python -m ingest.github_issues [once]
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import ssl
import sys
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin

import asyncpg
import requests
from requests.adapters import HTTPAdapter

from ingest import as_shown
from ingest import forgejo_issue_sync as sync
from scripts import swarm_status as status

log = logging.getLogger("github-issues")

API = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
READY, PLACE = "swarm-ready", "github"
ONE_READER = 0x73776172  # the advisory lock: two readers would comment twice
# GitHub: "wait for at least one minute" where a refusal does not say how long
WAIT_LEAST_S, WAIT_MOST_S = 60, 3600
WRITE_GAP_S = 1.0  # "wait at least one second between each request" that writes
REOPENED_DAYS = 7  # a pull request that was closed is looked at again for so long
# who else signs certificates, beside the public ones: FETCH_CA, for a server of one's own
EXTRA_CA = "/etc/ssl/certs/fetch_ca.pem"
TOKEN = re.compile(r"[A-Za-z0-9_.-]+")
# the issue's text as the page shows it comes with it
RENDERED = "application/vnd.github.full+json"


class Limited(Exception):
    """GitHub wants no more requests for `wait` seconds."""

    def __init__(self, wait: float) -> None:
        self.wait = min(max(wait, WAIT_LEAST_S), WAIT_MOST_S)
        super().__init__(f"GitHub wants no more requests for {self.wait:.0f} s")


class Trusting(HTTPAdapter):
    """The public certificates, which `requests` adds, and those of a file."""

    def __init__(self, path: str) -> None:
        self.trusted = ssl.create_default_context()
        self.trusted.load_verify_locations(path)
        super().__init__()

    def init_poolmanager(self, *a, **kw):
        return super().init_poolmanager(*a, ssl_context=self.trusted, **kw)

    def proxy_manager_for(self, proxy, **kw):
        return super().proxy_manager_for(proxy, ssl_context=self.trusted, **kw)


class GitHub:
    def __init__(self, token: str) -> None:
        self.token, self.wrote = token, 0.0
        self.session = requests.Session()
        if os.path.isfile(EXTRA_CA) and os.path.getsize(EXTRA_CA):
            self.session.mount("https://", Trusting(EXTRA_CA))
        self.session.headers.update({
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "team-swarm"})  # fmt: skip

    def call(self, method: str, url: str, **kw) -> requests.Response:
        """One request. A renamed repository answers with where it is now: that is followed
        here, because `requests` makes a GET of a POST then, and only on this server,
        because the token goes along."""
        url = url if url.startswith("http") else API + url
        if method != "GET":
            time.sleep(max(0.0, self.wrote + WRITE_GAP_S - time.monotonic()))
            self.wrote = time.monotonic()
        for _ in range(5):
            if not url.startswith(f"{API}/"):
                raise requests.RequestException(f"{API} leads away from itself")
            resp = self.session.request(method, url, timeout=30, allow_redirects=False, **kw)
            if resp.status_code not in (301, 302, 307, 308) or "Location" not in resp.headers:
                break
            url = urljoin(url, resp.headers["Location"])
            kw.pop("params", None)  # the new address has them
        # it goes into the log with an error, and a server may repeat there what it was sent
        resp.reason = (resp.reason or "").replace(self.token, "…")
        if resp.status_code in (403, 429):
            wait = resp.headers.get("Retry-After", "")
            if wait.isdigit():
                raise Limited(int(wait))
            if resp.headers.get("X-RateLimit-Remaining") == "0":
                raise Limited(int(resp.headers.get("X-RateLimit-Reset", 0)) - time.time())
            if resp.status_code == 429 or "rate limit" in resp.text.lower():
                raise Limited(0)
        return resp

    def ready(self, home: str) -> list[dict]:
        """Every open issue of `home` labelled `swarm-ready`, the oldest first."""
        found, url = [], f"/repos/{home}/issues"
        params = {"labels": READY, "state": "open", "sort": "created", "direction": "asc",
                  "per_page": 100}  # fmt: skip
        while url:
            resp = self.call("GET", url, params=params, headers={"Accept": RENDERED})
            resp.raise_for_status()
            found += [it for it in resp.json() if "pull_request" not in it]
            url, params = resp.links.get("next", {}).get("url"), None
        return found

    def comment(self, home: str, number: str, marker: str, ref: str | None, text: str) -> str:
        """Write `text` on the issue: in the comment that is there, or a new one. A pass that
        ended between the comment and its note left one that begins with `marker`."""
        ref = ref or self.find(home, number, marker)
        if ref:
            resp = self.call("PATCH", f"/repos/{home}/issues/comments/{ref}", json={"body": text})
            if resp.status_code != 404:  # 404: somebody deleted it
                resp.raise_for_status()
                return ref
        resp = self.call("POST", f"/repos/{home}/issues/{number}/comments", json={"body": text})
        resp.raise_for_status()
        return str(resp.json()["id"])

    def find(self, home: str, number: str, marker: str) -> str | None:
        url, params = f"/repos/{home}/issues/{number}/comments", {"per_page": 100}
        while url:
            resp = self.call("GET", url, params=params)
            resp.raise_for_status()
            for it in resp.json():
                if (it.get("body") or "").startswith(marker):
                    return str(it["id"])
            url, params = resp.links.get("next", {}).get("url"), None
        return None

    def gone(self, home: str, number: str) -> bool:
        """Is it the issue that is not there any more? A 404 is also what a token gets that
        does not see the repository, and a 410 what one gets whose issues are off."""
        there = self.call("GET", f"/repos/{home}")
        if there.status_code != 200 or there.json().get("has_issues") is False:
            return False
        return self.call("GET", f"/repos/{home}/issues/{number}").status_code in (404, 410)


LABELS = {"swarm-ready", "swarm-hard", *(f"role:{role}" for role in sync.ROLES)}


def as_issue(home: str, it: dict) -> dict:
    """As forgejo_issue_sync.ingest takes it. GitHub's labels do not differ by case, and may
    be bare names."""
    names = [x if isinstance(x, str) else x.get("name") or "" for x in it.get("labels", [])]
    if it.get("body") and "body_html" not in it:
        raise ValueError("the server does not say what its pages show of an issue")
    return {
        "number": it["number"], "title": as_shown.shown(it["title"]),
        "body": as_shown.markdown(it.get("body_html")),
        # what others mean something else by there: `bug` wants a test that fails first,
        # `swarm-tests-change` lets existing tests be changed, `tier:` says what it may cost
        "labels": [{"name": name.lower()} for name in names if name.lower() in LABELS],
        "ext_id": f"{PLACE}:{home.lower()}#{it['number']}",
    }  # fmt: skip


def homes() -> dict[str, str]:
    """The swarm's repository -> its home, both owner/name."""
    words = (word.partition("=") for word in os.environ.get("GITHUB_HOMES", "").split())
    return {repo: home for repo, _, home in words if home}


def lease() -> str | None:
    """The token, or None where OpenBao has none (or bootstrap's placeholder)."""
    from agent.openbao import lease_secret

    try:
        token = lease_secret(PLACE)
    except requests.HTTPError as err:
        if err.response is not None and err.response.status_code == 404:
            return None
        raise
    token = (token or "").strip()  # by hand it may come with the end of its line
    if not token or token.startswith("REPLACE_WITH"):
        return None
    if not TOKEN.fullmatch(token):
        raise ValueError(f"what stands at secret/data/swarm/{PLACE} in OpenBao is no token")
    HIDDEN.add(token)
    return token


HIDDEN: set[str] = set()  # the tokens this process has had


def hides(record: logging.LogRecord) -> bool:
    """A filter of the log: an error of some library may quote what was sent."""
    said = record.getMessage()
    for token in HIDDEN:
        said = said.replace(token, "…")
    record.msg, record.args = said, ()
    return True


# how a failure's reason begins (agent/sandbox.py, agent/agent_worker.py,
# scripts/dlq_triage.py), and what is said of it: nothing of what follows there
REASONS = (
    (r"red after (\d+) repair cycle", "Its checks stayed red after {} repair(s)."),
    (r"no change produced", "The agent left the repository as it was."),
    (r"reason=snowball", "It was stopped: it had used up what a task may use."),
    (r"(?:gave up|max-deliveries) after (\d+)", "It was given up after {} tries."),
    (r"reason=escalation-failed", "The hosted model, which it was handed to, did not get it "
     "green either."),
    (r"decomposed: ", "It was taken apart, and a part of it did not get done."),
)  # fmt: skip
STAGE = re.compile(r"red in (setup|merge|fast|types|full)\b")


def why(row) -> str:
    if row["blocked"]:
        return "The agent says that it cannot be done as it is written."
    for begins, words in REASONS:
        if m := re.match(begins, row["failure_reason"] or ""):
            return words.format(*m.groups())
    return "It ended with an error."


async def parts_of(conn, task_id) -> list:
    """The tasks that this one was taken apart into (agent/planner.py), which name it."""
    return await conn.fetch(
        "SELECT repo, pr_number FROM tasks WHERE task_id <> $1 AND pr_number IS NOT NULL "
        "AND position(convert_to($1::text, 'UTF8') in payload) > 0 ORDER BY created_at",
        task_id)  # fmt: skip


def outcome(row, forgejo, parts=()) -> tuple[str, bool]:
    """(what the comment says, whether it can still change without the task's row)."""
    short = str(row["task_id"])[:8]
    where = "on the machine that runs the swarm"
    more = f"`make status TASK={short}` {where} shows what was said."
    status.REPO = row["repo"]
    if row["status"] == "failed":
        word = "declined this" if row["blocked"] else "did not get this green"
        said = f"**The swarm {word}.** Nothing was merged. {why(row)} {more}"
        issue = forgejo.get(f"/issues/{row['triage_issue']}") if row["triage_issue"] else None
        if issue:
            said += f"\n\nIt waits for a human: {issue['html_url']} ({where})."
        # `make dlq` opens that issue later, and leaves the row's time as it is
        return f"{said}\n\nTask `{short}`.", bool(row["triage_issue"])
    number, settled = row["pr_number"], True
    pull = forgejo.get(f"/pulls/{number}") if number else None
    if pull is None and parts:
        said = f"**The swarm is done with this.** It was taken apart, and each part has a pull request ({where}):"  # noqa: E501
        for part in parts:
            if one := forgejo.get(f"/pulls/{part['pr_number']}"):
                state = "merged" if one["merged"] else one["state"]
                said += f"\n- {one['html_url']}, {state}"
                settled = settled and state != "open"
    elif pull is None:
        said = "**The swarm is done with this**, without a pull request."
    elif pull["merged"]:
        said = (f"**Merged** into the swarm's `{pull['base']['ref']}`: {pull['html_url']} "
                f"({where}). `make publish REPO={row['repo'].rpartition('/')[2]}` there "
                "brings it here.")  # fmt: skip
    elif pull["state"] != "open":
        closed = datetime.fromisoformat(pull.get("closed_at") or datetime.now(UTC).isoformat())
        settled = datetime.now(UTC) - closed > timedelta(days=REOPENED_DAYS)
        said = f"**Closed without a merge**: {pull['html_url']} ({where})."
    else:
        settled, words = False, status.pull_state(forgejo, pull)
        said = f"**A pull request is open** for this: {pull['html_url']} ({where})."
        if words.startswith("red"):
            stage = STAGE.match(words)
            said += f"\n\nIts check is red{f', in the stage `{stage[1]}`' if stage else ''}. {more}"
    return f"{said}\n\nTask `{short}`.", settled


async def tell(conn, github: GitHub) -> list[str]:
    """Step 2: what could not be written, and why."""
    rows = await conn.fetch(
        "SELECT t.task_id, t.ext_id, t.status, t.repo, t.pr_number, t.failure_reason, t.blocked, "
        "t.triage_issue, t.updated_at, r.ref, r.said, r.seen, r.settled, r.tries FROM tasks t "
        "LEFT JOIN task_reports r ON r.task_id = t.task_id AND r.place = $1 "
        "WHERE t.ext_id LIKE $1 || ':%' AND t.status IN ('done', 'failed') "
        "AND (r.task_id IS NULL OR r.seen IS DISTINCT FROM t.updated_at "
        "OR (NOT r.settled AND (r.again IS NULL OR r.again <= now()))) "
        "ORDER BY t.updated_at", PLACE)  # fmt: skip
    # by the repository here: the home may have another name since, and GitHub leads there
    mine = {repo.lower() for repo in homes()}
    rows = [r for r in rows if (r["repo"] or "").lower() in mine]
    forgejo, trouble = status.Forgejo(), []
    # what was refused and waits for its next try is not written, whatever this pass does
    waiting = [r for r in await conn.fetch(
        "SELECT t.ext_id, t.repo, r.again FROM task_reports r JOIN tasks t USING (task_id) "
        "WHERE r.place = $1 AND r.tries > 0 AND r.again > now() "
        "AND r.seen IS NOT DISTINCT FROM t.updated_at ORDER BY r.again", PLACE)
        if (r["repo"] or "").lower() in mine]  # fmt: skip
    if waiting:
        trouble.append(f"{len(waiting)} result(s) not written, GitHub refused them: "
                       f"{', '.join(r['ext_id'] for r in waiting[:3])}; the next try is at "
                       f"{waiting[0]['again'].astimezone(UTC):%H:%M} UTC")  # fmt: skip

    async def note(row, ref, said: str, settled: bool, tries: int = 0) -> None:
        wait = timedelta(minutes=min(2**tries, 24 * 60)) if tries else None
        await conn.execute(
            "INSERT INTO task_reports(task_id, place, ref, said, seen, settled, tries, again) "
            "VALUES($1, $2, $3, $4, $5, $6, $7, now() + $8::interval) "
            "ON CONFLICT (task_id, place) DO UPDATE SET ref = excluded.ref, "
            "said = excluded.said, seen = excluded.seen, settled = excluded.settled, "
            "tries = excluded.tries, again = excluded.again",
            row["task_id"], PLACE, ref, said, row["updated_at"], settled, tries, wait)  # fmt: skip

    for row in rows:
        home, number = split(row["ext_id"])
        marker, ref = f"<!-- swarm-task:{row['task_id']} -->", row["ref"]
        try:
            apart = row["status"] == "done" and not row["pr_number"]
            parts = await parts_of(conn, row["task_id"]) if apart else ()
            words, settled = outcome(row, forgejo, parts)
        except requests.RequestException as err:  # the Forgejo here
            trouble.append(f"{row['ext_id']} got no comment: {err}")
            continue
        text = f"{marker}\n{words}"
        try:
            if text != row["said"]:
                ref = github.comment(home, number, marker, ref, text)
                log.info("wrote on %s: %s", row["ext_id"], words.split("\n")[0])
        except requests.RequestException as err:
            code = getattr(err.response, "status_code", None)
            if code in (404, 410) and github.gone(home, number):
                text, settled = "", True
            else:  # again later, and later each time: a locked issue stays one
                trouble.append(f"{row['ext_id']} got no comment: {err}")
                if code is not None:
                    await note(row, ref, row["said"] or "", False, (row["tries"] or 0) + 1)
                continue
        if (text, settled, row["updated_at"]) != (row["said"], row["settled"], row["seen"]):
            await note(row, ref, text, settled)
    return trouble


def split(ext_id: str) -> tuple[str, str]:
    home, _, number = ext_id.removeprefix(f"{PLACE}:").rpartition("#")
    return home, number


async def read(github: GitHub) -> list[str]:
    """Step 1: what could not be read or stored, and why."""
    trouble = []
    for repo, home in homes().items():
        try:
            found, issues = github.ready(home), []
        except (requests.RequestException, ValueError) as err:
            trouble.append(f"the issues of {home} could not be read: {err}")
            continue
        for it in found:
            try:
                issue = as_issue(home, it)
                issues += [issue] if READY in sync.labels_of(issue) else []
            except Exception as err:  # noqa: BLE001 - one issue holds up no other
                trouble.append(f"{home}#{it.get('number')} is no task: {type(err).__name__}: {err}")
        try:
            if issues:
                await sync.ingest(issues, repo)
        except Exception:  # noqa: BLE001 - which one it is, the next lines find out
            for it in issues:
                try:
                    await sync.ingest([it], repo)
                except Exception as err:  # noqa: BLE001 - one issue holds up no other
                    trouble.append(f"{it['ext_id']} is no task: {type(err).__name__}: {err}")
    return trouble


_before: str | None = None  # the token of the pass before


async def one_pass() -> list[str]:
    """What did not work; nothing when all of it was read and written."""
    global _before
    token = lease()
    if token is None:
        return [f"no token at secret/data/swarm/{PLACE} in OpenBao: GitHub is not read"]
    github = GitHub(token)
    conn = await asyncpg.connect(sync.DATABASE_URL)
    try:
        if not await conn.fetchval("SELECT pg_try_advisory_lock($1)", ONE_READER):
            return ["another reader is at work: this one waits"]
        if token != _before:  # another one may do what the last one was refused
            await conn.execute("UPDATE task_reports SET again = NULL WHERE place = $1", PLACE)
            _before = token
        return await read(github) + await tell(conn, github)
    finally:
        await conn.close()  # and with it the lock


def every() -> int:
    seconds = os.environ.get("GITHUB_POLL_S") or "60"
    if not seconds.isdigit() or int(seconds) < 10:
        raise SystemExit(f"GITHUB_POLL_S={seconds}: a number of seconds, 10 at least")
    return int(seconds)


def main(argv: list[str]) -> None:
    logging.basicConfig(level="INFO", format="%(name)s %(levelname)s %(message)s")
    for handler in logging.getLogger().handlers:
        handler.addFilter(hides)
    if argv not in ([], ["once"]):
        raise SystemExit(__doc__)
    if os.environ.get("AGENT_ROLE"):
        raise SystemExit("github-issues: this is an agent's container; it has no way out, and "
                         "GitHub's token is not for it")  # fmt: skip
    if argv:
        try:
            trouble = asyncio.run(one_pass())
        except Limited as err:
            trouble = [str(err)]
        for one in trouble:
            log.error("%s", one)
        raise SystemExit(1 if trouble else 0)
    wait, limits, before = every(), 0, None
    log.info("reading %s every %d s", ", ".join(homes().values()) or "nothing", wait)
    while True:
        pause, trouble = float(wait), []
        try:
            trouble = asyncio.run(one_pass())
            limits = 0
        except Limited as err:  # refused again and again: twice as long each time
            trouble = [str(err)]
            pause = max(pause, min(err.wait * 2**limits, WAIT_MOST_S))
            limits += 1
        except (Exception, SystemExit) as err:  # noqa: BLE001
            # the spine restarts under it, a token is replaced: the next pass tries again
            trouble = [f"this pass ended early: {type(err).__name__}: {err}"]
        # the last line of the log is what `make status` shows (scripts/github_issues.sh)
        for one in trouble:
            log.warning("%s", one)
        if before and not trouble:
            log.info("all of it was read and written again")
        before = trouble
        time.sleep(pause)


if __name__ == "__main__":
    main(sys.argv[1:])
