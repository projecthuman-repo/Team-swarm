"""A second git server that stands in for GitHub (lane C): bare repositories over smart
HTTP, private ones behind a login, as github.com serves them. The tests run it in a
thread; the proofs on a running swarm run it by hand:

    python tests/git_host.py <folder> <port>      LOGIN=<user>:<password> in the environment

`<folder>/<owner>/<name>.git` is a repository; one with a file `public` in it is read
without a login. Every request goes to `git http-backend`, git's own server side.

Below `/api/v3` it answers for issues and their comments as GitHub's REST API does, with the
text as the page shows it (`html` of an issue, else its words) where that is asked for
(github/rest-api-description; an Enterprise Server has it at that path): Host.issues and
Host.comments hold them, a request needs `Authorization: Bearer <Host.token>`. Run by
hand it has issue 1 of every repository, with the labels of LABELS, and TOKEN.
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

PROTOCOL = True  # is it told which protocol the client speaks? Not every server is


class Handler(BaseHTTPRequestHandler):
    server: Host
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        self.answer()

    do_POST = do_PATCH = do_GET  # noqa: N815

    def answer(self) -> None:
        path, _, query = self.path.partition("?")
        if path.startswith("/api/v3/"):
            self.api(path.removeprefix("/api/v3"), parse_qs(query))
            return
        folder = os.path.join(self.server.root, *path.split("/")[1:3])
        body = self.body()
        given = self.headers.get("Authorization", "")
        self.server.seen.append((self.command, path, bool(given)))
        writes = "git-receive-pack" in self.path
        known = given == "Basic " + base64.b64encode(self.server.login.encode()).decode()
        if not known and (writes or given or not os.path.exists(os.path.join(folder, "public"))):
            self.reply(401, {"WWW-Authenticate": 'Basic realm="host"'}, b"who are you?")
            return
        if not os.path.isdir(folder):
            self.reply(404, {}, b"Repository not found.")
            return
        env = {
            "PATH": os.environ["PATH"], "GIT_PROJECT_ROOT": self.server.root,
            "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path, "QUERY_STRING": query,
            "REQUEST_METHOD": self.command, "REMOTE_USER": "dev", "REMOTE_ADDR": "127.0.0.1",
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
            "GIT_PROTOCOL": self.headers.get("Git-Protocol", "") if PROTOCOL else "",
            "GIT_CONFIG_GLOBAL": "/dev/null",
        }  # fmt: skip
        out = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True)
        head, _, rest = out.stdout.partition(b"\r\n\r\n")
        headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n") if ": " in line)
        self.reply(int(headers.pop("Status", "200").split()[0]), headers, rest)

    def api(self, path: str, query: dict[str, list[str]]) -> None:
        host, body = self.server, self.body()
        host.asked.append((self.command, path))
        if self.headers.get("Authorization") != f"Bearer {host.token}":
            return self.say(401, {"message": "Bad credentials"})
        if host.refuses:
            status, headers, message = host.refuses
            return self.say(status, {"message": message}, headers)
        if (whole := re.fullmatch(r"/repos/([^/]+/[^/]+)", path)) and whole[
            1
        ].lower() in host.issues:
            return self.say(200, {"has_issues": host.has_issues})
        at = re.fullmatch(r"/repos/([^/]+/[^/]+)/issues(?:/(comments/)?(\d+)(/comments)?)?", path)
        if not at:
            return self.say(404, {"message": "Not Found"})
        home, number, own = at[1].lower(), int(at[3] or 0), at[2] or at[4]
        if home in host.renamed:
            new = path.replace(at[1], host.renamed[home], 1)
            return self.say(301, {"message": "Moved Permanently"},
                            {"Location": f"{host.api_url}{new}"})  # fmt: skip
        if home not in host.issues:
            return self.say(404, {"message": "Not Found"})
        if not host.has_issues:
            return self.say(410, {"message": "Issues are disabled for this repo"})
        issue = next((it for it in host.issues[home] if it["number"] == number), None)
        if self.command == "GET" and not number:
            wanted = {x.lower() for x in query.get("labels", [""])[0].split(",") if x}
            state = query.get("state", ["open"])[0]
            full = self.headers.get("Accept") == "application/vnd.github.full+json"
            found = [it for it in host.issues[home] if it.get("state", "open") == state
                     and wanted <= {x["name"].lower() for x in it["labels"]}]  # fmt: skip
            if full:
                found = [it | {"body_html": rendered(it)} for it in found]
            return self.listing(query, path, found)
        if at[2] and self.command == "PATCH":
            found = next((c for c in host.comments if c["id"] == number), None)
            if found:
                found["body"] = json.loads(body)["body"]
            return self.say(200 if found else 404, found or {"message": "Not Found"})
        if issue is None:
            return self.say(410, {"message": "This issue was deleted"})
        if self.command == "GET" and not own:
            return self.say(200, issue)
        if own and self.command == "GET":
            found = [c for c in host.comments if (c["home"], c["number"]) == (home, number)]
            return self.listing(query, path, found)
        if own and self.command == "POST" and issue.get("locked"):
            return self.say(403, {"message": "Unable to create comment because issue is locked."})
        if own and self.command == "POST":
            made = {"id": 1000 + len(host.comments), "home": home, "number": number,
                    "body": json.loads(body)["body"]}  # fmt: skip
            host.comments.append(made)
            return self.say(201, made)
        return self.say(404, {"message": "Not Found"})

    def listing(self, query: dict[str, list[str]], path: str, found: list[dict]) -> None:
        size = min(int(query.get("per_page", ["30"])[0]), self.server.page_most)
        page = int(query.get("page", ["1"])[0])
        rest = "&".join(f"{k}={v[0]}" for k, v in query.items() if k != "page")
        more = f'<{self.server.api_url}{path}?{rest}&page={page + 1}>; rel="next"'
        self.say(200, found[(page - 1) * size : page * size],
                 {"Link": more} if len(found) > page * size else {})  # fmt: skip

    def say(self, status: int, what, headers: dict[str, str] | None = None) -> None:
        self.reply(status, {"Content-Type": "application/json", **(headers or {})},
                   json.dumps(what).encode())  # fmt: skip

    def body(self) -> bytes:
        if self.headers.get("Transfer-Encoding") != "chunked":
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))
        parts = []
        while size := int(self.rfile.readline().split(b";")[0], 16):
            parts.append(self.rfile.read(size))
            self.rfile.readline()
        self.rfile.readline()
        return b"".join(parts)

    def reply(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:
        if self.server.loud:
            super().log_message(fmt, *args)


def rendered(it: dict) -> str | None:
    if "html" in it or it["body"] is None:
        return it.get("html")
    words = html.escape(it["body"]).split("\n")
    return f'<p dir="auto">{"<br>\n".join(words)}</p>'


class Host(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: str, port: int = 0, login: str = "dev:the-login", loud: bool = False):
        super().__init__(("127.0.0.1", port), Handler)
        self.root, self.login, self.loud = str(root), login, loud
        self.seen: list[tuple[str, str, bool]] = []
        # the API
        self.token, self.page_most = "ghp_the-token", 100
        self.issues: dict[str, list[dict]] = {}  # by the repository's name in lower case
        self.comments: list[dict] = []
        self.renamed: dict[str, str] = {}
        self.has_issues = True
        self.refuses: tuple[int, dict[str, str], str] | None = None
        self.asked: list[tuple[str, str]] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    @property
    def api_url(self) -> str:
        return f"{self.url}/api/v3"

    def issue(
        self, home: str, title: str, *labels: str, body: str | None = "Do it.", **more
    ) -> dict:
        kept = self.issues.setdefault(home.lower(), [])
        it = {"number": len(kept) + 1, "id": 7000 + len(kept), "title": title, "body": body,
              "state": "open", "labels": [{"name": x} for x in labels], **more}  # fmt: skip
        kept.append(it)
        return it

    def __enter__(self) -> Host:
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self.shutdown()
        self.server_close()


def make(root: str, name: str, public: bool = False) -> str:
    """An empty bare repository <root>/<name>.git that takes pushes."""
    path = os.path.join(root, f"{name}.git")
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", path], check=True, env=env)
    subprocess.run(["git", "-C", path, "config", "http.receivepack", "true"], check=True, env=env)
    if public:
        open(os.path.join(path, "public"), "w").close()
    return path


if __name__ == "__main__":
    folder, port = sys.argv[1:]
    host = Host(os.path.abspath(folder), int(port), os.environ["LOGIN"], loud=True)
    host.token = os.environ.get("TOKEN", host.token)
    for owner in sorted(os.listdir(folder)):
        for repository in sorted(os.listdir(os.path.join(folder, owner))):
            host.issue(f"{owner}/{repository.removesuffix('.git')}",
                       os.environ.get("TITLE", "Say hello"),
                       *os.environ.get("LABELS", "").split())  # fmt: skip
    print(f"a git server on {folder}, port {port}", flush=True)
    host.serve_forever()
