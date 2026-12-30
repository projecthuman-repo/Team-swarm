"""scripts/k8s_task.sh: a SCRIPTED model server. It thinks nothing: whatever it is asked,
it gives one fixed edit of deploy/forgejo/sandbox-repo, in the form in which vLLM answers
for the agents' configured model (OpenAI's /v1/chat/completions, whole or as a stream; an
opening <think> block; a plan for aider's architect, whole files for its editor in the fence
the prompt asks for, one line for a commit message). So a run with it proves the path of a
task and no model's work.

    python scripted_model.py                 serves on port 8000
    python scripted_model.py show <file>     prints that file as the edit leaves it
Standard library only."""

from __future__ import annotations

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EDIT = {
    "tracker/pages.py": '''"""Paging over a list."""


def paginate(items: list, page: int, per_page: int = 10) -> list:
    """The items of a page; pages count from 1."""
    start = (page - 1) * per_page
    return items[start : start + per_page]


def page_count(total: int, per_page: int = 10) -> int:
    """How many pages `total` items fill."""
    return (total + per_page - 1) // per_page
''',
    "tests/test_pages_full_page.py": """from tracker.pages import paginate


def test_a_full_page_holds_no_item_of_the_next():
    assert paginate(list(range(25)), 1) == list(range(10))
    assert paginate(list(range(25)), 3) == [20, 21, 22, 23, 24]
""",
}
PLAN = (
    "In tracker/pages.py, `paginate` ends its slice one item too far: end it at "
    "`start + per_page`. Add tests/test_pages_full_page.py, which asserts that the first "
    "page of 25 items holds ten and the third the last five."
)
COMMIT = "fix: end a page after its own items"


def fence(asked: str) -> tuple[str, str]:
    """aider asks for another fence as soon as a file it reads has three backticks in it,
    which the swarm's own guidance has; it takes no edit in a fence it did not ask for."""
    first = re.findall(r"^- Second line: opening (\S+)$", asked, re.M)
    last = re.findall(r"^- Final line: closing (\S+)$", asked, re.M)
    return (first[-1], last[-1]) if first and last else ("```", "```")


def answer(messages: list[dict]) -> tuple[str, str]:
    """What kind of answer it is, and the answer."""
    system = "\n".join(str(m.get("content")) for m in messages if m.get("role") == "system")
    if "Git commit messages" in system:
        kind, text = "commit message", COMMIT
    elif "expert architect engineer" in system:
        kind, text = "plan", PLAN
    else:
        first, last = fence("\n".join(str(m.get("content")) for m in messages))
        blocks = [f"{path}\n{first}\n{body}{last}" for path, body in EDIT.items()]
        kind, text = "edit", "\n\n".join(blocks)
    return kind, f"<think>\nA scripted answer.\n</think>\n\n{text}\n"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, body: bytes, kind: str = "application/json", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path not in ("/health", "/v1/models"):
            return self.reply(b"{}", status=404)
        self.reply(b'{"object": "list", "data": [{"id": "scripted", "object": "model"}]}')

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if self.path != "/v1/chat/completions":
            return self.reply(b"{}", status=404)
        kind, text = answer(asked["messages"])
        print("scripted-model: answered with its", kind, flush=True)
        head = {"id": "scripted", "created": int(time.time()), "model": asked.get("model")}
        sent = len(json.dumps(asked["messages"])) // 4
        got = len(text) // 4
        usage = {"prompt_tokens": sent, "completion_tokens": got, "total_tokens": sent + got}
        if not asked.get("stream"):
            choice = {"index": 0, "finish_reason": "stop"}
            choice["message"] = {"role": "assistant", "content": text}
            whole = head | {"object": "chat.completion", "choices": [choice], "usage": usage}
            return self.reply(json.dumps(whole).encode())
        head["object"] = "chat.completion.chunk"
        parts = [{"role": "assistant", "content": ""}]
        parts += [{"content": line} for line in text.splitlines(keepends=True)]
        chunks = [{"choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in parts]
        chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        if (asked.get("stream_options") or {}).get("include_usage"):
            chunks.append({"choices": [], "usage": usage})
        lines = [f"data: {json.dumps(head | c)}\n\n" for c in chunks] + ["data: [DONE]\n\n"]
        self.reply("".join(lines).encode(), "text/event-stream")

    def log_message(self, fmt: str, *args: object) -> None:
        pass  # do_POST says what matters


if __name__ == "__main__":
    if sys.argv[1:2] == ["show"]:
        sys.stdout.write(EDIT[sys.argv[2]])
    else:
        ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
