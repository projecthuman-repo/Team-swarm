"""A stand-in for Forgejo, as much of it as running packs asks for, over HTTP (lane B)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

TIP = "0" * 39 + "1"


class PackForge:
    def __init__(self, owner="swarm", repo="sandbox-repo"):
        self.prefix = f"/api/v1/repos/{owner}/{repo}"
        self.labels = [{"id": 7, "name": "needs-human"}]
        self.issues: dict[int, dict] = {}
        self.pulls: dict[int, dict] = {}
        self.reviews: dict[int, list] = {}
        self.statuses: dict[str, list] = {}
        self.required = ["gates / full"]
        self.files: dict[str, str] = {}  # of integration
        self.number = 0
        self.down = False
        self.loses = 0  # so many issues are made and their answer is a 502
        self.keeps_open: set[int] = set()  # what depends on another: closing is a 412
        self.calls: list[str] = []
        forge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                url = urlparse(self.path)
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}")
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                forge.calls.append(f"{self.command} {url.path.removeprefix(forge.prefix)}")
                if forge.down:
                    code, out = 503, {"message": "down"}
                else:
                    path = unquote(url.path.removeprefix(forge.prefix)).strip("/")
                    code, out = forge.handle(self.command, path.split("/"), query, body)
                data = out.encode() if isinstance(out, str) else json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = do_PUT = answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def handle(self, method, path, query, body):
        lost = 404, {"message": "not found"}
        match method, path:
            case "GET", ["labels"]:
                return 200, self.labels if query.get("page", "1") == "1" else []
            case "POST", ["labels"]:
                self.labels.append({"id": 100 + len(self.labels), **body})
                return 201, self.labels[-1]
            case "GET", ["branches", name]:
                return 200, {"name": name, "commit": {"id": TIP}, "protected": True,
                             "status_check_contexts": self.required}  # fmt: skip
            case "GET", ["raw", *file]:
                text = self.files.get("/".join(file))
                return lost if text is None else (200, text)
            case "GET", ["contents", *file]:
                name = "/".join(file)
                there = any(f == name or f.startswith(name + "/") for f in self.files)
                return (200, {}) if there else lost
            case "GET", ["commits", sha, "statuses"]:
                return 200, self.statuses.get(sha, [])
            case "GET", ["issues"]:
                state, label = query.get("state", "open"), query.get("labels")
                found = [i for i in self.issues.values() if state in ("all", i["state"])
                         and (not label or label in i["labels"])]  # fmt: skip
                page, limit = int(query.get("page", 1)), int(query.get("limit", 50))
                return 200, found[::-1][(page - 1) * limit : page * limit]
            case "POST", ["issues"]:
                known = {label["id"]: label["name"] for label in self.labels}
                if not all(x in known for x in body["labels"]):
                    return 422, {"message": "labels: must be a list of label ids"}
                self.number += 1
                self.issues[self.number] = {
                    "number": self.number, "state": "open", "title": body["title"],
                    "body": body["body"], "labels": [known[x] for x in body["labels"]],
                    "comments": []}  # fmt: skip
                if self.loses:
                    self.loses -= 1
                    return 502, {"message": "bad gateway"}
                return 201, self.issues[self.number]
            case "PUT", ["issues", n, "labels"]:
                known = {label["id"]: label["name"] for label in self.labels}
                self.issues[int(n)]["labels"] = [known[x] for x in body["labels"]]
                return 200, []
            case "PATCH", ["issues" | "pulls", n] if int(n) in self.keeps_open and "state" in body:
                return 412, {"message": "cannot close this issue because it has open dependencies"}
            case "POST", ["issues", n, "comments"]:
                item = self.issues.get(int(n)) or self.pulls.get(int(n))
                if not item:
                    return lost
                item["comments"].append(body["body"])
                return 201, {}
            case (("GET" | "PATCH"), ["issues" | "pulls" as kind, n]):
                item = getattr(self, kind).get(int(n))
                if not item:
                    return lost
                item.update(body)
                return 200, item
            case "GET", ["pulls", n, "reviews"]:
                return 200, self.reviews.get(int(n), [])
            case "GET", ["pulls", base, *head]:
                found = [p for p in self.pulls.values() if p["head"]["ref"] == "/".join(head)
                         and p["base"]["ref"] == base]  # fmt: skip
                return (200, found[-1]) if found else lost
        return lost

    # --- what the swarm, the checker and people do -----------------------------------------

    def open_pull(self, head, base="integration") -> int:
        self.number += 1
        self.pulls[self.number] = {
            "number": self.number, "state": "open", "merged": False, "merge_commit_sha": None,
            "head": {"ref": head, "sha": f"{self.number:040x}"}, "base": {"ref": base},
            "comments": []}  # fmt: skip
        return self.number

    def merge(self, n, into=None):
        self.pulls[n].update(state="closed", merged=True, merge_commit_sha=f"{n:040d}")
        if into:
            self.pulls[n]["base"]["ref"] = into

    def review(self, n, event, body="", user="swarm-checker"):
        self.reviews.setdefault(n, []).append({
            "user": {"login": user}, "state": event, "body": body,
            "commit_id": self.pulls[n]["head"]["sha"]})  # fmt: skip

    def status(self, n, state, context="gates / full"):
        found = self.statuses.setdefault(self.pulls[n]["head"]["sha"], [])
        found.insert(0, {"id": len(found) + 1, "status": state, "context": context})

    def open_issues(self, label) -> list[dict]:
        return [i for i in self.issues.values() if i["state"] == "open" and label in i["labels"]]
