"""Words of a commit, an issue or a model, for a page where they are nobody's orders (lane C).

On Forgejo and on GitHub `@name` calls somebody, `#7`, `GH-7` or an issue's address names an
issue there, and `Fixes` before one closes it. `harmless` breaks these with a character that
is not seen; `plain` makes one line of a title besides; `outside` takes away what only means
something on this machine, for a text that leaves it.
"""

from __future__ import annotations

import re
import unicodedata

INVISIBLE = "\u200b"
# an address can be a link right after an underscore or a letter of another script, where no
# word begins for `\b`; `HIGH-5` names no issue
CALLS = re.compile(
    r"[@#!](?=[\w-])|(?<![^\W_])GH-(?=\d)|(?:https?|ftp)(?=:)|www(?=\.)", re.IGNORECASE
)
MARKS = re.compile(r"[`<>|\[\]\\*]|~~+")
# within a word an underscore marks nothing in Markdown; at its ends it is written as itself
EDGES = re.compile(r"(?<!\w)_+|_+(?!\w)")
# addresses that mean something, or somebody, on this machine and in its network alone
HERE = re.compile(
    # a service of the swarm's by its name; `postgres:17` is an image, `src/nats/x` a folder,
    # and nats.io a site that everybody reads
    r"\S*(?:(?://(?:{0})(?:(?![\w.-])|[\w.-]*(?::\d{{4,5}}|\.(?:svc|local|internal))\b)"
    r"|\b(?:{0}):\d{{4,5}}\b)|\b(?:localhost|host\.docker\.internal)(?::\d+|/)"
    r"|\b(?:(?:127|10)(?:\.\d{{1,3}}){{3}}|(?:192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{{1,3}}){{2}})"
    r"\b)\S*".format("forgejo|openbao|postgres|nats|valkey|ollama|gate-checker|gate-sandbox"),
    re.IGNORECASE,
)
LOGIN = re.compile(r"(\w+://)[^/\s@]+@")
TOKEN = re.compile(
    r"\b(?:(?:gh[a-z]_|github_pat_|glpat-|hvs\.|sk-)[\w-]{8,}|(?:AKIA|ASIA)[A-Z0-9]{16})"
)


def seen(text: str) -> str:
    """Without what is not seen: it could stand in the middle of any word below."""
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf"))


def harmless(text: str) -> str:
    return CALLS.sub(lambda m: m[0] + INVISIBLE, seen(text).replace("&", "&amp;"))


def plain(text: str, most: int = 100) -> str:
    line = " ".join(MARKS.sub(" ", str(text or "")).split())
    said = harmless(line if len(line) <= most else line[: most - 1] + "…")
    return EDGES.sub(lambda m: "\\_" * len(m[0]), said)


def outside(text: str) -> str:
    text = LOGIN.sub(r"\1", seen(text))
    return TOKEN.sub("(a token)", HERE.sub("(an address here)", text))
