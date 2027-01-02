"""Text helpers."""

import re


def slug(text: str) -> str:
    """Lower-case words joined by dashes: "Fix the Login!" -> "fix-the-login"."""
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))


def shorten(text: str, limit: int = 40) -> str:
    """At most `limit` characters, cut at a word, with an ellipsis when cut."""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"
