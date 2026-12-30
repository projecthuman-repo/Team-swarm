"""The text of a GitHub issue as its page shows it (lane C, C4).

Whoever sets the label `swarm-ready` has read the page. What the author typed can hold more
than that: HTML comments, link definitions that nothing uses, tags that are taken out. Which
of it is shown only GitHub knows for certain, and its API says it: `body_html`. Markdown is
made of that here, so that an agent reads what was read, and in the way it knows.
"""

from __future__ import annotations

import re
import unicodedata
from html.parser import HTMLParser

# a paragraph of its own, or a line of its own
APART = {"p", "ul", "ol", "blockquote", "table", "details", "dl", "section"}
LINES = APART | {"div", "li", "tr", "summary", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6"}
MARKS = {"strong": "**", "b": "**", "em": "*", "i": "*", "del": "~~", "s": "~~", "strike": "~~",
         "q": '"'}  # fmt: skip
# the name of a language, which no page shows, and not a sentence in its place
LANGUAGE = re.compile(r"[A-Za-z0-9+#.-]{1,20}")
NUMBER = re.compile(r"-?[0-9]{1,9}")
FILLERS = "\u115f\u1160\u2800\u3164\uffa0"  # letters and signs that are an empty space
IMAGE = "[image]"  # neither its address nor its words are on the page, and no agent can fetch it


def shown(text: str) -> str:
    """Without the characters that are not shown: controls, formats, variation selectors."""

    def seen(c: str) -> bool:
        if c in "\n\t":
            return True
        chooses = "\ufe00" <= c <= "\ufe0f" or "\U000e0100" <= c <= "\U000e01ef"
        return not chooses and unicodedata.category(c) not in ("Cc", "Cf")

    return "".join(c for c in text.encode("utf-8", "replace").decode() if seen(c))


def nothing(text: str) -> bool:
    """Is there nothing to see?"""
    return not shown(text).translate(dict.fromkeys(map(ord, FILLERS))).strip()


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.line = ""
        self.gap: str | None = None  # an empty line comes first, with this margin
        self.margin: list[str] = []  # what each line begins with: of a list, of a quotation
        self.bullet = ""  # and of a list's item the first one
        self.counts: list[int | None] = []  # of each list the next number, or None
        self.links: list[tuple[int, str]] = []  # where one began in the line, and to where
        self.code: list[str] | None = None  # the text of a block of code
        self.words: list[str] | None = None  # and of code within a line
        self.language, self.cells = "", 0

    def put(self, text: str) -> None:
        margin = "".join(self.margin)
        if self.bullet:
            margin = margin[: len(margin) - len(self.bullet)] + self.bullet
        if self.gap is not None and self.lines:
            self.lines.append(self.gap)
        self.lines.append((margin + text).rstrip())
        self.bullet, self.gap = "", None

    def end_line(self, apart: bool = False) -> None:
        if self.line.strip():
            self.put(self.line.strip())
        self.line, self.links = "", []
        if apart and self.gap is None:
            self.apart()

    def apart(self) -> None:
        self.gap = "".join(self.margin).rstrip()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {name: value or "" for name, value in attrs}
        if self.code is not None:
            self.code.append("\n" if tag == "br" else "")
            return
        if self.words is not None and tag in LINES | {"pre", "hr"}:
            self.end_words()
        if self.words is not None:
            self.words.append({"br": "\n", "img": IMAGE}.get(tag, ""))
            return
        if found := re.search(r"highlight-(?:source|text)-([\w-]+)", a.get("class", "")):
            self.language = found[1]
        if tag in LINES:
            self.end_line(tag in APART and not self.counts or tag[0] == "h")
        match tag:
            case "pre":
                self.end_line(True)
                self.code, self.language = [], a.get("lang") or self.language
            case "code":
                self.words = []
            case "br":
                self.end_line()
            case "hr":
                self.end_line(True)
                self.put("---")
                self.apart()
            case "h1" | "h2" | "h3" | "h4" | "h5" | "h6":
                self.line = "#" * int(tag[1]) + " "
            case "ul" | "ol":
                self.counts.append(number(a.get("start"), 1) if tag == "ol" else None)
            case "li":
                if self.bullet:  # the item before had nothing
                    self.put("")
                n = self.counts[-1] if self.counts else None
                n = n if n is None else number(a.get("value"), n)
                self.bullet = "- " if n is None else f"{n}. "
                if n is not None:
                    self.counts[-1] = n + 1
                self.margin.append(" " * len(self.bullet))
            case "blockquote":
                self.margin.append("> ")
            case "input" if a.get("type") == "checkbox":
                self.line += "[x] " if "checked" in a else "[ ] "
            case "tr":
                self.line, self.cells = "|", 0
            case "td" | "th":
                self.line, self.cells = self.line.rstrip() + " ", self.cells + 1
            case "a":
                mention = "mention" in a.get("class", "")
                self.links.append((len(self.line), "" if mention else a.get("href", "")))
            case "img":
                self.line += IMAGE
            case "sup" | "sub":  # 10 to the 6th is not 106; Markdown has no sign of its own
                self.line += f"<{tag}>"
            case _:
                self.line += MARKS.get(tag, "")

    def handle_endtag(self, tag: str) -> None:
        if self.code is not None:
            if tag == "pre":
                self.end_code()
            return
        if self.words is not None:
            if tag != "code" and tag not in LINES:
                return
            self.end_words()
        match tag:
            case "sup" | "sub":
                self.line += f"</{tag}>"
            case "li" | "blockquote":
                self.end_line()
                if tag == "li" and self.bullet:
                    self.put("")
                if self.margin:
                    self.margin.pop()
                self.gap = None
                if tag == "blockquote":
                    self.apart()
            case "ul" | "ol":
                self.end_line()
                if self.counts:
                    self.counts.pop()
                self.gap = None
                if not self.counts:
                    self.apart()
            case "thead":
                self.put("|" + " --- |" * self.cells)
            case "td" | "th":
                self.line = self.line.rstrip() + " |"
            case "a" if self.links:
                at, to = self.links.pop()
                text = self.line[at:]
                # GitHub links each image to itself
                if to and text.strip() != to and not nothing(text.replace(IMAGE, "")):
                    self.line = f"{self.line[:at]}[{text}]({to})"
            case "div" | "details" | "p" | "table" | "section":
                self.language = "" if tag == "div" else self.language
                self.end_line(tag != "div")
            case _ if tag in LINES:
                self.end_line(tag[0] == "h")
            case _:
                self.line += MARKS.get(tag, "")

    def end_words(self) -> None:
        """The spaces in it are part of it, and are shown."""
        text = shown(re.sub(r"[\r\n]+", " ", "".join(self.words or [])))
        self.words = None
        if not text:
            return
        longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
        fence, pad = "`" * (longest + 1), " " if "`" in (text[0], text[-1]) else ""
        self.line += f"{fence}{pad}{text}{pad}{fence}"

    def end_code(self) -> None:
        text = shown("".join(self.code or [])).strip("\n")
        self.code = None
        if not LANGUAGE.fullmatch(self.language):
            self.language = ""
        if self.language.lower() == "mermaid":  # the page has the picture, and not its comments
            text = "\n".join(x for x in text.split("\n") if not x.lstrip().startswith("%%"))
        longest = max((len(run) for run in re.findall(r"`{3,}", text)), default=2)
        fence = "`" * (longest + 1)
        for line in (fence + self.language, *text.split("\n"), fence):
            self.put(line)
        self.language = ""
        self.apart()

    def handle_data(self, data: str) -> None:
        if self.code is not None:
            self.code.append(data)
            return
        if self.words is not None:
            self.words.append(data)
            return
        data = re.sub(r"[ \t\r\n]+", " ", data)
        self.line += data.lstrip() if not self.line or self.line.endswith(" ") else data


def number(said: str | None, otherwise: int) -> int:
    return int(said) if NUMBER.fullmatch(said or "") else otherwise


def markdown(html: str | None) -> str:
    page = Page()
    page.feed(html or "")
    page.close()
    if page.words is not None:
        page.end_words()
    page.end_line()
    if page.code is not None:
        page.end_code()
    return shown("\n".join(page.lines)).strip("\n")
