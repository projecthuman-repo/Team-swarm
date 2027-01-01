"""The header of a pack as people have written it (lane B, row B9).

It stands below the title or at the top, in a fenced block, between two `---`, or under a
heading of its own; its keys are flat or under `pack:`. Much of it is no valid YAML: a colon
in a title, words behind a list's items, a count in a key. So it is read line by line into a
tree of keys and values, valid or not, and every way of writing gives the same facts. A line or
a value that says nothing the reader understands is a note with its line, never a refusal.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from ingest.engine_route import engine_named

from .entries import (
    _CUT,
    called,
    depends,
    gates,
    ids,
    migrations,
    nothing,
    paths,
    told,
    values,
)
from .keys import (
    _FIELDS,
    FACTS,
    PREFER,
    Node,
    Value,
    _bare,
    _flow,
    _name,
    _pair,
    _whole,
    _without_comment,
    fact_of,
    parse,
    slug,
)
from .markdown import cells, fenced, fences, heading, headings, plain, words
from .model import Pack
from .outline import grouped, title_of

_BOXES = {
    "pack", "metadata", "pack_metadata", "header", "pack_header", "meta", "fixed_metadata",
    "fixed_metadata_header", "swarm_pack", "prompt_pack", "build_pack", "frontmatter",
}  # fmt: skip
_DIGITS = re.compile(
    r"^\W*(?:(?:[\w-]+\s+){0,4}?packs?[\s_#:-]*|packs?[\s_#-]*|p-?|no\.?\s*)?0*(?P<n>\d{1,4})"
    r"(?P<part>(?:[-.]?[A-Za-z]|\.\d{1,2})(?!\w))?(?=$|\W)", re.I)  # fmt: skip
_GENERAL_BOXES = {"metadata", "header", "meta"}  # a manifest has these as well
_LANGUAGES = {
    "", "yaml", "yml", "json", "jsonc", "json5", "toml", "ini", "text", "txt", "md", "markdown",
    "properties", "conf", "plaintext", "plain", "none", "metadata", "header", "pack",
    "frontmatter", "front-matter", "manifest", "swarm",
}  # fmt: skip
_TAIL = re.compile(r"^[A-Za-z][\w.]*(?:[-_][A-Za-z][\w.]*)*[-_/](?:p|pack)?0*(?P<n>\d{1,3})"
                   r"(?P<part>-?[A-Za-z])?$", re.I)  # fmt: skip

# a heading that names the header itself: Pack metadata, 0. Fixed header (read first)
_HEADER = {"header", "metadata", "frontmatter", "manifest"}
_AROUND = set("the this a fixed swarm prompt build pack packs program programme series yaml json "
              "toml short machine readable required standard general block table fields section "
              "lines read first do not edit change for of all agents in and".split())  # fmt: skip
_ABOUT = re.compile(r"^(?:\d+ )*(?:the |this |swarm |prompt |build |key |quick )*(?:pack )?(?:"
                    r"info(?:rmation)?|facts|identity|summary|details|data|card|profile|overview|"
                    r"at a glance|identification)$")  # fmt: skip
# what stands above a block that is no header of this pack
_EXAMPLE = re.compile(r"\b(?:examples?|templates?|samples?|for instance|formats?|looks? like|"
                      r"(?:next|later|following|new|future|every|each) (?:pack|adr|decision|"
                      r"service)|copy (?:this|it)|e g)\b")  # fmt: skip

# --- which lines are the header -----------------------------------------------------------------


def _names_it(title: str, own: str = "") -> bool:
    """Whether a heading names the pack's header, and not the metadata of a book. `own`: the
    title of the file, whose LUMEN-04 may stand in it."""
    said = words(title).replace("front matter", "frontmatter").replace("meta data", "metadata")
    mine = {w for x in re.findall(r"[A-Z][A-Z0-9-]+", own) for w in words(x).split()}
    left = [w for w in said.split() if w not in _AROUND and w not in mine
            and not re.fullmatch(r"p?\d+[a-z]?", w)]  # fmt: skip
    return bool(left) and set(left) <= _HEADER


def _facts_in(nodes: list[Node]) -> tuple[set[str], bool]:
    """(the facts keys of these name, whether one is a pack's alone)"""
    found, sure, counted = set(), False, False
    for node in nodes:
        name = _name(node.key)
        fact, alone = fact_of(node.key)
        if name in _BOXES and node.keyed():
            more, theirs = _facts_in(node.keyed())
            found |= more
            sure = sure or theirs or bool(more) and name not in _GENERAL_BOXES
        elif fact:
            if fact == "rules":  # ground rules stand in many files
                continue
            found.add(fact)
            sure = sure or alone
            counted = counted or name in ("number", "pack") and bool(_number(plain(node.text)))
        elif node.keyed():
            more, theirs = _facts_in(node.keyed())
            if theirs:
                found |= more
                sure = True
    return found, sure or counted and len(found) > 2


@dataclass
class Block:
    inner: range  # the lines with its keys
    whole: range  # with its marks, and the heading over it
    facts: set[str]
    nodes: list[Node]
    under: bool  # below a heading that calls it the header


def _unquoted(lines: list[str]) -> list[str]:
    """A header in a quote: without the `>` before its lines."""
    return [re.sub(r"^\s{0,3}>\s?", "", line) for line in lines]


def blocks(lines: list[str], end: int) -> tuple[list[Block], list[int]]:
    """(the header above the line `end`, and what else of it stands in a block of its own; where
    other blocks with a pack's keys begin, which are text)"""
    shown = _unquoted(lines[:end])
    all_ = fences(shown)
    fenced_ = [(a, b, True) for a, b in all_ if b < end]
    inside = {i for a, b in all_ for i in range(a, b + 1)}
    top = next((i for i, line in enumerate(shown) if line.strip()), 0)
    rules = [i for i, line in enumerate(shown) if i not in inside
             and re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})\s*", line)]  # fmt: skip
    pairs = [(a, b, False) for a, b in zip(rules, rules[1:], strict=False)]
    if rules and rules[0] == top:
        close = next((i for i in range(top + 1, len(shown)) if shown[i].strip() in ("---", "...")),
                     None)  # fmt: skip
        if close:
            pairs = [(top, close, False), *[p for p in pairs if p[0] >= close]]
    heads = [h.at for h in headings(shown)]
    title = title_of(headings(shown))
    own = _pack_of(plain(title.title))[0] if title else None
    found: list[Block] = []
    beside: list[Block] = []  # a second block right below the header, of keys alone
    left: list[int] = []
    for a, b, is_fence in sorted([*fenced_, *pairs]):
        lang = re.sub(r"^\s*[`~]{3,}\s*", "", shown[a]).strip("{}. ").split(" ")[0].lower()
        body = range(a + 1, b)
        if is_fence and lang not in _LANGUAGES or not is_fence and any(
                i in inside or re.match(r"\s{0,3}#{2,6}\s", shown[i]) for i in body):  # fmt: skip
            continue
        nodes = parse(shown, body, lambda line, why: None)
        facts, sure = _facts_in(nodes)
        first, under = _heading_over(shown, a, heads, title.title if title else "")
        near = next((h for h in reversed(heads) if h < a), None)
        in_chapter = near is not None and not under and not (title and near == title.at)
        matter = not is_fence and a == top and bool(nodes)  # the front matter of a file
        if not under and a != top and _an_example(shown, a, near, facts):
            left += [a] if sure else []
            continue
        if in_chapter and not _facts_alone(nodes):
            sure = False  # name, number and title of a room
        if not (sure or matter or (under and facts) or (a == top and len(facts) > 1)):
            if is_fence and facts and _all_keys(shown, body, nodes):
                beside.append(Block(body, range(a, b + 1), facts, nodes, under))
            continue
        if not is_fence and not matter and not _all_keys(shown, body, nodes):
            continue
        found.append(Block(body, range(first, b + 1), facts, nodes, under))
    if not found:
        return [], left
    best = min(found, key=lambda x: (_another(x.nodes, own), not x.under,
                                     "pack" not in x.facts and "number" not in x.facts,
                                     len(x.facts) < 2, x.whole.start))  # fmt: skip
    more: list[Block] = []
    for x in sorted((x for x in found if x is not best), key=lambda x: x.whole.start):
        if not x.facts & (best.facts - {"name", "title"}) and (
                x.whole.start == top or best.whole.start == top
                or _together(shown, [best, *more], x)):  # fmt: skip
            more.append(x)
        else:
            left.append(x.whole.start)
    for x in beside:
        last = max(y.whole.stop for y in (best, *more))
        if x.whole.start >= last and not any(line.strip() for line in shown[last : x.whole.start]):
            more += [x] if not x.facts & best.facts else []
    return [best, *more], left


def _facts_alone(nodes: list[Node]) -> bool:
    """Whether a key stands there that only the header of a pack has."""
    return any(fact_of(n.key)[1] or _facts_alone(n.keyed()) for n in nodes)


def _another(nodes: list[Node], own: int | None) -> bool:
    """Whether a block gives another pack's number than the title."""
    for node in nodes:
        name = _name(node.key)
        if name in _BOXES and node.keyed():
            return _another(node.keyed(), own)
        if own is not None and name in ("pack", "number", "pack_number") and (
                n := _number(plain(node.text))):  # fmt: skip
            return n[0] != own
    return False


def _an_example(lines: list[str], a: int, near: int | None, facts: set[str]) -> bool:
    """`Copy this into the next pack:` above a block, or a chapter that is called so."""
    above = next((lines[i] for i in range(a - 1, -1, -1) if lines[i].strip()), "")
    if not heading(above) and above.rstrip().endswith(":") and len(above.split()) > 3 and not (
            facts & {"pack", "number", "title", "name"}):  # fmt: skip
        return True  # a prompt that decides something writes this:
    title = heading(lines[near])[1] if near is not None and heading(lines[near]) else ""
    return any(_EXAMPLE.search(words(x)) for x in (title, "" if heading(above) else above))


def _together(lines: list[str], blocks: list[Block], x: Block) -> bool:
    """Whether nothing but headings stands between a block and those of the header."""
    of_it = {i for b in blocks for i in b.whole}
    first, last = min(b.whole.start for b in blocks), max(b.whole.stop for b in blocks)
    between = range(last, x.whole.start) if x.whole.start >= last else range(x.whole.stop, first)
    return all(i in of_it or not lines[i].strip() or heading(lines[i])
               or re.fullmatch(r"\s*[-*_]{3,}\s*|\W*(?:and|plus|also)\W*", lines[i])
               for i in between)  # fmt: skip


def _heading_over(lines: list[str], a: int, heads: list[int], own: str) -> tuple[int, bool]:
    above = next((i for i in range(a - 1, -1, -1) if lines[i].strip()
                  and not re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", lines[i])),
                  None)  # fmt: skip
    if above is not None and (h := heading(lines[above])) and _names_it(h[1], own):
        return above, True
    near = heading(lines[heads[n - 1]]) if (n := bisect_left(heads, a)) else None
    return a, bool(near and _names_it(near[1], own))


def _all_keys(lines: list[str], span: range, nodes: list[Node]) -> bool:
    """Two rules with keys between them, and no chapter that has a label or two."""
    said = [lines[i] for i in span if lines[i].strip()]
    keys = sum(bool(_pair(re.sub(r"^\s*[-*•]\s+", "", x).strip())) for x in said)
    items = sum(bool(re.match(r"\s+[-*•]\s|\s{2,}\S|[-*•]\s", x)) for x in said)
    return sum(1 + len(n.below) for n in nodes) > 1 and (keys + items) >= len(said) * 0.9


# lines that say one thing each, in no block: **Pack:** 04, - Pack: 04, | Pack | 04 |
_LABEL = re.compile(r"^(?P<m>\*\*|__|[*_`])(?P<key>[A-Za-z][\w ./&-]{0,60}?)(?P<in>[.:]?)(?P=m)"
                    r"\s*(?P<by>[:=]|[—–-](?=\s)|)\s*(?P<rest>.*)$")  # fmt: skip


def _labelled(text: str) -> tuple[str, str, str] | None:
    """(key, count, value) of `**Pack** — 04`, `**Depends on.** Pack 03.`, `*Repo:* lumen`."""
    if pair := _pair(text):
        return pair
    m = _LABEL.match(text)
    if not m or not (m["in"] or m["by"]):
        return None
    return m["key"].strip(), "", m["rest"].strip().removesuffix(".")


def _several(text: str) -> list[str]:
    """**Pack:** 04 | **Repo:** lumen · **Depends on:** Pack 03: a line for each."""
    parts = [x for x in re.split(r"\s+[|·•]\s+", text) if x.strip()]
    pairs = [_labelled(x.strip()) for x in parts]
    known = sum(bool(p and fact_of(p[0])[0]) for p in pairs)
    return [x.strip() for x in parts] if len(parts) > 1 and all(pairs) and known > 1 else [text]


def _across(lines: list[str], i: int, span: range) -> list[Node]:
    """A table whose first row holds the keys, and its one other row what they say."""
    rows = [cells(lines[n]) if n in span and lines[n].strip().startswith("|") else []
            for n in range(i, i + 4)]  # fmt: skip
    if rows[3] or not rows[2] or not re.fullmatch(r"[|\s:-]+", lines[i + 1].strip()):
        return []
    keys = [plain(one).rstrip(":") for one in rows[0]]
    if len(keys) != len(rows[2]) or sum(bool(fact_of(key)[0]) for key in keys) < 2:
        return []
    found = []
    for key, value in zip(keys, rows[2], strict=True):
        if fact_of(key)[0]:
            node = Node(i + 3, 0, key, raw=value)
            if value[:1] in ("[", "{"):
                _flow(node, value)
            else:
                node.text = _bare(re.sub(r"<br\s*/?>", "; ", value))
            found.append(node)
    return found


def _loose(lines: list[str], span: range) -> tuple[list[Node], list[int]]:
    """(the keys, the lines that are none of them)"""
    inside = fenced(lines)
    nodes: list[Node] = []
    left: list[int] = []
    last: Node | None = None
    at = 0  # where the key `last` stands in its line
    shown = {i: re.sub(r"^\s*>\s?", "", lines[i].expandtabs(4).replace("\u00a0", " "))
             for i in span if i not in inside}  # fmt: skip
    margin = min((len(x) - len(x.lstrip()) for x in shown.values() if x.strip()), default=0)
    done = 0  # a list in brackets went on up to here
    for i in span:
        line = shown.get(i, "")[margin:]
        text = line.strip()
        if i < done:
            continue
        if i in inside:
            left.append(i)
            last = None
            continue
        if not text or re.fullmatch(r"[|\s:-]+", text):
            continue
        row = cells(text) if text.startswith("|") else []
        if row and (across := _across(lines, i, span)):
            nodes += across
            last, done = None, i + 3
            continue
        bare = re.sub(r"^(?:[-*•+]|\d{1,2}[.)])\s+", "", text)
        for one in [bare] if row else _several(bare):
            pair = (plain(row[0]).rstrip(":"), "", re.sub(r"<br\s*/?>", "; ", row[1]).strip()) if (
                len(row) > 1) else _labelled(one)  # fmt: skip
            stands = len(line) - len(line.lstrip())
            indented = stands > 1 and not (last and last.below and stands <= at)
            if (
                pair
                and indented
                and last
                and _name(last.key) == "pack"
                and not (last.text or last.below)
                and _name(pair[0]) in ("number", "no", "nr")
            ):
                last.text, last.raw, last.last = _bare(pair[2]), pair[2], i + 1
                at = stands
                continue
            if pair and fact_of(pair[0])[0] and not (indented and last and not last.text):
                last, at = Node(i + 1, 0, pair[0], count=pair[1], raw=pair[2]), stands
                value, last.said = _without_comment(pair[2])
                if value[:1] == "[" and not row:
                    value, _, done = _whole(lines, list(range(len(lines))), i + 1, value, "", 0)
                    last.last = done
                if value[:1] in ("[", "{") and not re.match(r"\[[^\]]*\]\(", value):
                    _flow(last, value)
                else:
                    last.text = _bare(value)
                nodes.append(last)
            elif last and not last.text and (bare != text or last.line == i and not pair):
                if bare != text:  # the list below a key
                    value, said = _without_comment(bare)
                    one = Node(i + 1, 2, text=_bare(value), raw=value, said=said, item=True)
                    if pair and _name(pair[0]) in _FIELDS:  # - id: ADR-0007
                        one.text = ""
                        one.below.append(Node(i + 1, 4, pair[0], _bare(pair[2]), raw=pair[2]))
                    last.below.append(one)
                else:  # its value in the next line
                    last.text, last.raw, last.last = _bare(bare), bare, i + 1
            else:
                last = None
                if not row or _name(row[0]) not in ("field", "key", ""):
                    left.append(i)
    return nodes, left


# --- the pack -----------------------------------------------------------------------------------


def read(pack: Pack, end: int) -> None:
    """The header above the line `end`, into the pack; its lines are blank afterwards."""
    facts: dict[str, list[Node]] = {}
    other: list[str] = []
    said: set[int] = set()  # the lines, from 1, that every prompt gets as they stand
    shown = _unquoted(pack.lines)
    found, left = blocks(pack.lines, end)

    def odd(line: int, why: str) -> None:
        pack.note(line, why)
        said.add(line)

    for block in found:
        nodes = parse(shown, block.inner, odd)
        _walk(pack, nodes, facts, other)
        _taken(pack, block.whole)
    for i in left:
        pack.note(i + 1, "this block has a header's keys and is not this pack's header: it is read "
                         "as text")  # fmt: skip
    first = found[0].whole.start + 1 if found else 0
    if top := _front(pack.lines[:end]):  # author, date, status: none of the pack's facts
        _taken(pack, top)
    if other:
        pack.note(first, "header keys that are not used here: " + ", ".join(dict.fromkeys(other)))
    _in_the_open(pack, end, facts)
    _take(pack, facts, end, said)
    if said := {n for n in said if n - 1 in pack.header}:
        pack.says = [_dedented([shown[n - 1] for n in sorted(said)])]


def _dedented(lines: list[str]) -> str:
    margin = min((len(x) - len(x.lstrip()) for x in lines if x.strip()), default=0)
    return "\n".join(x[margin:].rstrip() for x in lines)


def _front(lines: list[str]) -> range | None:
    """Keys between two rules at the very top of the file, whatever they are."""
    top = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    if lines[top : top + 1] != ["---"]:
        return None
    end = next((i for i in range(top + 1, min(len(lines), top + 200)) if re.fullmatch(
        r"(?:---|\.\.\.)\s*", lines[i])), 0)  # fmt: skip
    said = [line for line in lines[top + 1 : end] if line.strip()]
    keys = [line for line in said if re.match(r"[A-Za-z][\w .-]{0,40}:(?:\s|$)", line)]
    if keys and all(line in keys or re.match(r"\s|- |#", line) for line in said):
        return range(top, end + 1)
    return None


def _taken(pack: Pack, whole: Iterable[int]) -> None:
    for i in whole:
        pack.lines[i] = ""
    pack.header |= set(whole)
    pack.headed = True


def _in_the_open(pack: Pack, end: int, facts: dict[str, list[Node]]) -> None:
    """What stands in no block: below a heading that calls it the header, or between the title
    and the first chapter. The latter stays in the text that every prompt gets."""
    heads = [h for h in headings(pack.lines) if h.at < end]
    title = title_of(headings(pack.lines))
    own = title.title if title else ""
    for h, after in zip(heads, [*[g.at for g in heads[1:]], end], strict=False):
        about = h is not title and _ABOUT.match(words(h.title))
        if (about or _names_it(h.title, own)) and not pack.header:
            span = range(h.at + 1, after)
            nodes, left = parse(pack.lines, span, lambda line, why: None), []
            if not _all_keys(pack.lines, span, nodes) or not _facts_in(nodes)[0]:
                nodes, left = _loose(pack.lines, span)
            facts_, sure = _facts_in(nodes)
            if sum(1 + len(n.below) for n in nodes) > 1 and (
                    not about or sure and len(facts_) > 1):  # fmt: skip
                _walk(pack, nodes, facts, [])
                if not left:
                    _taken(pack, range(h.at, after))
                return
    begin = title.at + 1 if title and title.at < end else 0
    stop = next((h.at for h in heads if h.at >= begin), end)
    nodes, left = _loose(pack.lines, range(begin, stop))
    said = {fact_of(node.key)[0] for node in nodes} - {"rules"}
    if len(said) > 3 and said & {"pack", "number"} and not pack.header:  # a header without marks
        _walk(pack, nodes, facts, [])
        last = max(n.until() for n in nodes)
        first = min(n.line for n in nodes)
        _taken(pack, [i for i in range(first - 1, last) if i not in left])
        return
    for node in nodes:
        fact = fact_of(node.key)[0]
        if fact in facts or fact in ("title", "name", "role", "model", "prompts", "form", "order",
                                     "rules"):  # fmt: skip
            continue
        if fact == "depends" and not re.search(r"\d", node.text) and not node.below:
            continue
        node.count = "open"  # what it does not say clearly is text, and no note
        facts.setdefault(fact, []).append(node)


# what may stand in a box of its own: scope: {paths, invariants}, quality: {gates}
_INNER = {"depends", "paths", "scope", "decisions", "gates", "new_gates", "old_gates",
          "missing_gates", "rules", "prompts", "migrations"}  # fmt: skip


def _walk(pack: Pack, nodes: list[Node], facts: dict[str, list[Node]], other: list[str]) -> None:
    for node in nodes:
        name = _name(node.key)
        fact = fact_of(node.key)[0]
        inner = [n for n in node.keyed() if fact_of(n.key)[0] in _INNER]
        if name in _BOXES and node.keyed():
            _walk(pack, node.keyed(), facts, other)
            continue
        if fact == "order" and re.match(r"\D*\bafter\b", node.text, re.I):
            fact = "depends"
        if not fact or fact in ("order", "repository") or node.text:  # or its neighbours stand
            if inner and not _EXAMPLE.search(words(node.key)):  # a step in, below it
                _walk(pack, inner, facts, other)
            elif not fact and node.keyed() and _facts_in(node.keyed())[1]:
                _walk(pack, node.keyed(), facts, other)
            elif not fact and node.key:
                other.append(node.key)
        if fact and (node.raw or node.below or node.text):
            facts.setdefault(fact, []).append(node)


def _best(pack: Pack, facts: dict[str, list[Node]], fact: str) -> Node | None:
    """Of the keys that give one fact the one that says it best, and then the first."""

    def rank(node: Node) -> int:
        name, order = _name(node.key), PREFER.get(fact, ())
        return order.index(name) if name in order else len(order) + (name in FACTS)

    nodes = facts.get(fact, [])
    best = min(nodes, key=rank, default=None)
    for node in nodes:
        if best and node is not best and node.raw != best.raw and fact not in ("pack", "name"):
            pack.note(node.line, f"header key `{node.key}` says once more what line "
                                 f"{best.line} says: that one counts")  # fmt: skip
    return best


# --- entries into facts -------------------------------------------------------------------------

_TITLE = re.compile(
    r"\b(?P<kind>(?:swarm|prompt|claude\s+code|build|dev|code|agent)\s+)?packs?\s*(?:#|no\.?|:|-)?\s*"
    r"[Pp]?0*(?P<n>\d{1,4})(?P<part>-?[A-Za-z](?!\w)|\.\d{1,2}(?!\w))?(?![\w])", re.I)  # fmt: skip
_ANOTHER = re.compile(r"\b(?:replaces?|after|supersedes?|follows?|depends? on|before|from|of|needs|"
                      r"continues|builds on)\s*$", re.I)  # fmt: skip
_BETWEEN = r"[\s—–:|/·•.-]+"
_KIND = r"(?:claude\s+code|swarm|prompt|build|dev|code|agent(?:ic)?)"
# no word `pack`: LUMEN-04 — …, LUMEN — P04: …
_SHORT = re.compile(r"^(?:(?P<named>[A-Za-z][\w .]{0,40}?)(?:[-_]|\s*[—–:/|"
                    r"]\s*))?P?-?0*(?P<n>\d{1,3})"
                    r"(?P<part>-?[A-Za-z](?!\w)|\.\d{1,2}(?!\w))?\s*(?:[—–:|]|\s-\s|"
                    r"$)")  # fmt: skip


def _pack_of(text: str) -> tuple[int | None, re.Match | None]:
    """(the number a title gives its pack, where it stands)"""
    every = [m for m in _TITLE.finditer(text) if not _ANOTHER.search(text[: m.start()])
             and not re.fullmatch(r"(?:19|20)\d\d", m["n"])]  # fmt: skip
    m = next((m for m in every if m["kind"]), every[0] if every else None) or _SHORT.match(text)
    return (int(m["n"]), m) if m else (None, None)


def _from_title(pack: Pack, end: int) -> str:
    """Number, title and series as `# LUMEN — Swarm Pack 04: Reading room` gives them. -> what
    stands behind a number it gives, the `a` of 04a, when the header has none"""
    heading_ = title_of(headings(pack.lines))
    if not heading_ or heading_.at >= end:
        return ""
    text = plain(heading_.title)
    number, m = _pack_of(text)
    if not m or number is None:
        return ""
    before = m["named"] or "" if m.re is _SHORT else text[: m.start()].strip()
    rest = re.sub(r"^\s*(?:of|/)\s*\d+(?!\w)", "", text[m.end() :])
    rest = re.sub(r"^\s*\((?:v\d[\w.]*|draft|final|\d+\s*/\s*\d+)\)", "", rest, flags=re.I)
    if before.endswith("("):  # Reading room (Pack 04)
        before, rest, title = "", "", before.rstrip("( ")
    else:
        title = ""
    before = re.sub(rf"(?i)(?:\b{_KIND}\b\s*)+$", "", before).strip(" —–:|/·•-")
    parts = [x for x in re.split(r"\s*[—–:|/·•]\s*|\s+-\s+", before) if x]
    if not parts and (series := re.match(r"^\s*\(([\w .-]{2,40})\)", rest)):
        parts, rest = [series[1]], rest[series.end() :]
    rest = title or re.sub(rf"^{_BETWEEN}", "", rest).strip()
    named = parts[0] if parts else ""
    if not rest and len(parts) > 1:  # Reading room — LUMEN Swarm Pack 04
        named, rest = parts[-1], " — ".join(parts[:-1])
    part = ""
    if pack.number is None:
        pack.number, part = number, m["part"] or ""
        pack.part = part.strip("-.")
    if number != pack.number:
        pack.note(heading_.at + 1, f"the title says pack {number} and the header {pack.number}: "
                                   "the header counts")  # fmt: skip
    pack.title = pack.title or rest
    if not pack.program and named and not grouped(named):
        pack.program = slug(named)
    return part


def _stem(pack: Pack) -> str:
    return re.sub(r"\.[^.]*$", "", pack.path.replace("\\", "/").rsplit("/", 1)[-1])


_IN_NAME = re.compile(
    r"(?:^|[-_/\s])packs?[-_\s]?0*(?P<n>\d{1,3})(?P<part>[A-Za-z])?(?=[-_/]|$)", re.I
)


def _number(text: str) -> tuple[int, str] | None:
    """(4, ``) of `04`, `Pack 04`, `4 of 12`, `lumen-04`; (4, `a`) of `04a`."""
    m = _DIGITS.match(text)
    if m and re.fullmatch(r"(?:19|20)\d\d", m["n"]):
        m = None
    m = m or _TAIL.match(text) or _IN_NAME.search(text)
    return (int(m["n"]), m["part"] or "") if m else None


def _words_of(node: Node | None) -> str:
    """What stands behind a key, as one text."""
    if not node:
        return ""
    if node.block or (node.below and not node.text and not node.raw):
        return " ".join(n.text for n in node.below).strip()
    return _bare(node.raw) if node.below else node.text


def _named(pack: Pack, facts: dict[str, list[Node]], end: int) -> None:
    """Number, title, series and name of the pack."""

    def text(node: Node | None) -> str:
        value = _words_of(node)
        return "" if nothing(value) else value

    pack.title = plain(text(_best(pack, facts, "title"))).strip()
    pack.program = slug(_CUT.split(plain(text(_best(pack, facts, "program"))))[0])
    part, ident = "", ""
    order = _best(pack, facts, "order")
    packs = sorted(facts.get("pack", []), key=lambda n: _name(n.key) not in PREFER["pack"])
    for key, node in [("number", _best(pack, facts, "number")), *[("pack", n) for n in packs],
                      ("order", order)]:  # fmt: skip
        value = plain(text(node))
        if not node or not value:
            continue
        counted = _number(value) if key != "order" or re.match(r"\W*\d", value) else None
        if counted and pack.number is None:
            pack.number, part = counted
            pack.part = part.strip("-.")
        if key == "pack":
            m = _DIGITS.match(value)
            if m and not pack.title:  # Pack 04: Reading room
                rest = re.sub(r"^\s*(?:of|/)\s*\d+(?!\w)", "", value[m.end() :])
                pack.title = re.sub(rf"^{_BETWEEN}", "", rest).strip().strip("()").strip()
            elif not m and (len(value.split()) == 1 or counted):
                ident = ident or slug(value)
            elif not m:
                pack.title = pack.title or value
        if key == "number" and not counted:
            pack.note(node.line, f"the pack's number is not understood: “{value}”")
    pack.name = ident
    if name := text(_best(pack, facts, "name")):
        pack.name = slug(name)
    if node := _best(pack, facts, "repository"):
        _repository(pack, node)
    named = bool(pack.name)
    part = _from_title(pack, end) or part
    if not pack.program and pack.repository:
        pack.program = slug(pack.repository.rsplit("/", 1)[-1])
    if not named and pack.number is not None and pack.program:
        pack.name = called(pack.program, str(pack.number), part)
    pack.name = pack.name or slug(_stem(pack))


def _take(pack: Pack, facts: dict[str, list[Node]], end: int, said: set[int]) -> None:
    """`said`: gets the lines that hold for every prompt and that no fact holds."""
    in_open = {n.line for nodes in facts.values() for n in nodes if n.count == "open"}

    def say(line: int, why: str) -> None:
        if line not in in_open:
            pack.note(line, why)

    def as_text(values: Iterable[Value], what: str) -> None:
        for value in values:
            if len(plain(value.text).split()) > 2:
                said.update(range(value.line, max(value.line, value.last) + 1))
                say(value.line, f"“{value.text[:60]}” names no {what}: it goes to every prompt as "
                                "it stands")  # fmt: skip
            else:
                say(value.line, f"no {what} is understood in “{value.text[:80]}”")

    _named(pack, facts, end)
    nodes = facts.get("decisions", [])
    if any(_WAYS_NEW.search(_name(n.key)) for n in nodes):  # beside those introduced: they exist
        facts["scope"] = facts.get("scope", []) + [n for n in nodes if not _WAYS_NEW.search(
            _name(n.key))]  # fmt: skip
        facts["decisions"] = [n for n in nodes if _WAYS_NEW.search(_name(n.key))]
    if gates_ := _best(pack, facts, "gates"):
        facts["gates"] = [gates_]
    found: dict[str, list[Value]] = {}
    for fact in ("paths", "scope", "decisions", "gates", "old_gates", "new_gates", "missing_gates",
                 "migrations"):  # fmt: skip
        for node in facts.get(fact, ()):
            values(node, fact, found)
    _in_order(pack, facts.get("depends", []), say, found)
    for value in found.get("paths", ()):
        paths(pack, value, say)
    as_text(ids(found.get("scope", []), pack.scope, "", say), "ID")
    as_text(ids(found.get("decisions", []), pack.adrs, "ADR-", say), "ID")
    as_text(_gates_of(pack, facts, found, say), "gate")
    for value in found.get("away", ()):
        say(value.line, f"not taken: “{value.text[:80]}”")
    for node in facts.get("rules", ()):
        said.update(range(node.line, node.until() + 1))
        say(node.line, f"`{node.key}` goes to every prompt as it stands")
    if node := _best(pack, facts, "prompts"):
        told(pack, node, say)
    for value in found.get("migrations", ()):
        pack.migrations += migrations(value, say)
    if node := _best(pack, facts, "engine"):
        asked = plain(_words_of(node))
        if engine := engine_named(_CUT.split(asked)[0].strip()):
            pack.engine = engine
        elif not nothing(asked):
            say(node.line, f"no engine `{asked}`: the swarm's own runs it")
    node = _best(pack, facts, "model")
    if node and not nothing(model := plain(_words_of(node))):
        name = _CUT.split(model)[0].strip()
        if len(name.split()) > 3:
            as_text([Value(model, node.line, last=node.until())], "model")
        elif pack.engine:
            pack.model = name
        else:
            say(node.line, f"the model `{model}` goes with an engine, and the header "
                           "names none: the swarm's own runs it")  # fmt: skip


# these are the names of libraries and services as well, and what came before is no condition
_OF_ALL_KINDS = {"dependencies", "dependency", "requires"}
_ONLY_BEFORE = {"previous", "previous_pack", "after", "order"}


def _in_order(pack: Pack, nodes: list[Node], say: Callable[[int, str], None],
              found: dict[str, list[Value]]) -> None:  # fmt: skip
    """The packs that are to be done before this one."""
    for those in (False, True):
        for node in nodes:
            name = _name(node.key)
            if (name in _ONLY_BEFORE) != those:
                continue
            into: dict[str, list[Value]] = {}
            values(node, "depends", into)
            found.setdefault("away", []).extend(into.get("away", ()))
            packs = depends(pack, into.get("depends", []), say, name not in _OF_ALL_KINDS)
            packs += depends(pack, into.get("others", []), say, False)
            if packs and not pack.depends_at:
                pack.depends_at = node.line
            pack.depends_on = list(dict.fromkeys([*pack.depends_on, *packs]))
        if pack.depends_on:
            return


_WAYS_NEW = re.compile(r"introduc|new|deliver|assign|author|writ|creat|accept|add")


def _gates_of(pack: Pack, facts: dict[str, list[Node]], found: dict[str, list[Value]],
              say: Callable[[int, str], None]) -> list[Value]:  # fmt: skip
    """-> what stands behind these keys and names no gate"""
    pack.gates, left = gates(found.get("gates", []), say)
    pack.new_gates, more = gates(found.get("new_gates", []), say)
    pack.allow_missing_gates = [g.name for g in gates(found.get("missing_gates", []), say)[0]]
    before, _ = gates(found.get("old_gates", []), say)
    if before and not pack.gates:
        pack.gates = before
    for node in [*facts.get("gates", ())[:1], *(facts.get("old_gates", ()) if before else ())]:
        if any(re.search(r"exist|inherit|previous", n.key.lower()) for n in node.below) or (
                pack.gates is before):  # fmt: skip
            have = {g.name for g in pack.gates}  # the existing ones and the new ones: all
            pack.gates = pack.gates + [g for g in pack.new_gates if g.name not in have]
        many = re.fullmatch(r"([0-9]{1,3})", node.count) or re.match(
            r"([0-9]{1,3})\s*[(:]", node.text
        )
        if many and pack.gates and int(many[1]) != len(pack.gates) and node.key not in [
                n.key for n in facts.get("old_gates", ())]:  # fmt: skip
            pack.note(node.line, f"`{node.key}` says {many[1]} gates and names {len(pack.gates)}")
    return left + more


def _repository(pack: Pack, node: Node) -> None:
    """`lumen`, `harbour/lumen`, its address; two of them, or a sentence, name none."""
    below = {_name(n.key): n.text for n in node.below if n.key}
    items = [n.text for n in node.below if n.item and n.text]
    text = node.text or next((below[k] for k in ("url", "slug", "repo", "repository", "name")
                              if below.get(k)), "")  # fmt: skip
    if not text and len(items) == 1:
        text = items[0]
    if link := re.match(r"\[([^\]]*)\]\(([^)]*)\)", text):
        text = link[2] if "/" in link[2] else link[1]
    text = plain(text).strip()
    m = re.match(r"^(?:(?:https?|ssh)://(?:[^/\s@]+@)?[^/\s]+/|git@[^:\s]+:|(?:[\w-]+\.)+[a-z]{2,6}/)?"
                 r"([\w.-]+(?:/[\w.-]+)?)(?P<rest>.*)$", text)  # fmt: skip
    rest = m["rest"].strip() if m else ""
    name = re.sub(r"\.git$", "", m[1]) if m else ""
    inside = re.match(r"(?:https?|ssh)://", text) and re.match(r"/(?:-/)?(?:tree|blob)/", rest)
    unnamed = re.match(r"(?i)(?:new|this|the|same|current|existing|active)\b(?![-/.])", name)
    clear = m and not nothing(text) and not unnamed and (
        inside or not re.match(r"/?\s*[\w&+]|,\s*[\w./-]+$", rest))  # fmt: skip
    if clear and re.search(r"\w", name):
        pack.repository = name
    elif node.count != "open" and (text or items):
        said = text or ", ".join(items)
        pack.makes_repository = bool(re.match(r"\W*(?:a\s+)?(?:new|to be (?:created|made)|none yet|"
                                              r"created by this pack)\b", said, re.I))  # fmt: skip
        pack.note(node.line, f"the header names no one repository: “{said[:80]}”")
