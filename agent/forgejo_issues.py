"""The one place that opens a `needs-human` Forgejo issue (review R13).

Used by morning triage (scripts/dlq_triage.py), the morning verifier audit
(scripts/morning_audit.py) and the Strix findings (scripts/strix_findings.py).

Forgejo's API takes issue labels as ids: `CreateIssueOption.labels` is a
list of int64 (read from the client generated from Forgejo's own swagger
spec, pyforgejo 2.0.7). A label name there is refused with 422. So the id is
resolved by name from `GET /repos/{owner}/{repo}/labels` (paged), and the
label is created (`POST /repos/{owner}/{repo}/labels`, name and colour —
what scripts/forgejo_setup.sh creates) when the repository lacks it.

Blocking HTTP: for the morning scripts, never called from a task consumer.
"""

from __future__ import annotations

import os

import requests

NEEDS_HUMAN = "needs-human"
_LABEL_SPECS = {NEEDS_HUMAN: {"color": "#b60205", "description": "DLQ triage"}}
_PAGE = 50
_cache: dict[tuple[str, str, str, str], int] = {}


def _repo(repo: str | None = None) -> tuple[str, str, str]:
    """(address, owner, name) of `repo`, "owner/name" (lane C), or of this process's."""
    owner, _, name = (repo or "").partition("/")
    return (
        os.environ.get("FORGEJO_URL", "http://localhost:3000").rstrip("/"),
        owner if name else os.environ.get("FORGEJO_OWNER", "swarm"),
        name or os.environ.get("FORGEJO_REPO", "sandbox-repo"),
    )


def _headers(token: str) -> dict:
    return {"Authorization": f"token {token}"}


def label_id(token: str, name: str = NEEDS_HUMAN, of: str | None = None) -> int:
    """The id of label `name` in the repository, created if it is missing."""
    base, owner, repo = _repo(of)
    key = (base, owner, repo, name)
    if key in _cache:
        return _cache[key]
    url = f"{base}/api/v1/repos/{owner}/{repo}/labels"
    page = 1
    while True:
        resp = requests.get(
            url, headers=_headers(token), params={"page": page, "limit": _PAGE}, timeout=30
        )
        resp.raise_for_status()
        labels = resp.json()
        for label in labels:
            if label.get("name") == name:
                _cache[key] = int(label["id"])
                return _cache[key]
        if len(labels) < _PAGE:
            break
        page += 1
    spec = {"name": name, **_LABEL_SPECS.get(name, {"color": "#b60205"})}
    resp = requests.post(url, headers=_headers(token), json=spec, timeout=30)
    resp.raise_for_status()
    _cache[key] = int(resp.json()["id"])
    return _cache[key]


def open_needs_human_issue(token: str, title: str, body: str, of: str | None = None) -> int:
    """Open an issue labelled `needs-human`, in the repository `of` ("owner/name") when
    one is named (lane C); returns its number."""
    base, owner, repo = _repo(of)
    resp = requests.post(
        f"{base}/api/v1/repos/{owner}/{repo}/issues",
        headers=_headers(token),
        json={"title": title, "body": body, "labels": [label_id(token, of=of)]},
        timeout=30,
    )
    resp.raise_for_status()
    return int(resp.json()["number"])
