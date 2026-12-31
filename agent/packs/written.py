"""The header of a pack as people have written it (lane B, row B9).

It stands below the title or at the top, in a fenced block, between two `---`, or under a
heading of its own; its keys are flat or under `pack:`. Much of it is no valid YAML: a colon
in a title, words behind a list's items, a count in a key. So it is read line by line into a
tree of keys and values, valid or not, and every way of writing gives the same facts. A line or
a value that says nothing the reader understands is a note with its line, never a refusal.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from ingest.engine_route import engine_named

from .headings import grouped, title_of
from .markdown import cells, fences, heading, headings, plain, words
from .model import Named, Pack, id_key
from .registry import own_of

# how the keys are written -> the fact they hold
FACTS = {
    "pack": "pack", "pack_id": "pack", "id": "pack", "pack_name": "name", "name": "name",
    "slug": "name", "number": "number", "pack_number": "number", "pack_no": "number",
    "no": "number", "order": "order", "sequence": "order", "title": "title",
    "pack_title": "title",
    "program": "program", "programme": "program", "product": "program", "series": "program",
    "project": "program",
    "repo": "repository", "repository": "repository", "target_repo": "repository",
    "target_repository": "repository",
    "depends_on": "depends", "depends_on_packs": "depends", "depends": "depends",
    "dependencies": "depends", "requires": "depends", "previous": "depends",
    "prerequisites": "depends", "after": "depends", "previous_pack": "depends",
    "repo_paths_touched": "paths", "repo_paths": "paths", "paths_touched": "paths",
    "paths": "paths", "files_touched": "paths", "touches": "paths", "path_scope": "paths",
    "allowed_paths": "paths",
    "invariants_in_scope": "scope", "invariants": "scope", "invariants_introduced": "scope",
    "new_invariants": "scope", "invariants_activated": "scope", "invariants_active": "scope",
    "invariants_enforced": "scope", "constraints": "scope", "constraints_in_scope": "scope",
    "ids_in_scope": "scope", "adrs_in_scope": "scope", "adrs_referenced": "scope",
    "requirements_in_scope": "scope",
    "adrs_introduced": "decisions", "adrs_delivered": "decisions", "adrs": "decisions",
    "adr": "decisions", "adr_numbers": "decisions", "adr_assignments": "decisions",
    "new_adrs": "decisions", "decisions_introduced": "decisions", "decisions": "decisions",
    "gates_introduced": "new_gates", "new_gates": "new_gates", "gates_added": "new_gates",
    "gate_stack_at_close": "gates", "gate_stack": "gates", "gates_at_close": "gates",
    "gates": "gates", "ci_gates": "gates", "cumulative_gates": "gates", "gates_active": "gates",
    "allow_missing_gates": "missing_gates", "gates_allowed_missing": "missing_gates",
    "prompts": "prompts", "prompt_count": "prompts", "number_of_prompts": "prompts",
    "engine": "engine", "model": "model", "role": "role", "form": "form",
    "migrations": "migrations",
}  # fmt: skip
# these other files have as well: a compose file, a package, an ADR. Alone they make no header
_COMMON = {
    "id", "name", "slug", "number", "no", "order", "sequence", "title", "program", "programme",
    "product", "series", "project", "repo", "repository", "depends_on", "depends", "dependencies",
    "requires", "previous", "prerequisites", "after", "paths", "touches", "invariants",
    "constraints", "decisions", "adr", "adrs", "gates", "engine", "model", "role", "form",
    "migrations", "prompts",
}  # fmt: skip
_BOXES = {
    "pack", "metadata", "pack_metadata", "header", "pack_header", "meta", "fixed_metadata",
    "fixed_metadata_header", "swarm_pack", "prompt_pack", "build_pack", "frontmatter",
}  # fmt: skip
_LANGUAGES = {"", "yaml", "yml", "json", "jsonc", "toml", "ini", "text", "txt", "md", "markdown",
              "conf", "properties", "plaintext"}  # fmt: skip
# the keys an entry of a list has; `ADR-0007: Lending` has none
_FIELDS = {
    "id", "name", "number", "title", "text", "statement", "pack", "path", "file", "gate", "command",
    "cmd", "status", "reason", "description", "supersedes", "superseded_by", "replaces", "depends",
    "depends_on", "why", "note", "notes", "slug", "code", "summary", "owner", "key", "rule", "run",
    "dir", "directory", "blocking", "required", "introduced", "introduced_by", "relates_to",
    "invariants", "adr", "invariant", "severity", "scope",
}  # fmt: skip
_TITLES = ("title", "text", "statement", "rule", "summary", "description")
# below a fact's key: what the words of a key further in make of it. None: nothing
_BELOW: dict[str, tuple[tuple[str, str | None], ...]] = {
    "gates": ((r"introduc|new|added", "new_gates"),
              (r"stack|close|cumulative|^all$|active|total|list|names|existing|inherit", "gates")),
    "scope": ((r"retire|remov|supersed|drop|not|exclud|reject", None),
              (r"introduc|new|activ|scope|enforc|existing|inherit|ids|list|keep|kept", "scope")),
    "decisions": ((r"retire|remov|supersed|drop|not|exclud|reject", None),
                  (r"referenc|existing|honou?r|use|rel(?:y|ied)|scope|respect|kept|keep|inherit",
                   "scope"), (r"introduc|new|deliver|assign|ids|list|accept", "decisions")),
    "paths": ((r"not|never|exclud|forbid|deny|read", None),
              (r"creat|new|modif|edit|touch|allow|writ|chang|add|updat|delet|paths|files|list",
               "paths")),
    "depends": ((r"^(?:title|reason|why|note|notes|status|description|summary)$|block", None),
                (r"pack|^id$|number|intern|extern|hard|soft|on$|list|merged|name", "depends")),
}  # fmt: skip
_ABOVE = re.compile(r"\b(?:header|metadata|front ?matter|manifest)\b")
_DIGITS = re.compile(
    r"^\W*(?:(?:[\w-]+\s+){0,4}?packs?[\s_#:-]*|packs?[\s_#-]*|p-?|no\.?\s*)?0*(?P<n>\d{1,4})"
    r"(?P<part>(?:[-.]?[A-Za-z]|\.\d{1,2})(?!\w))?(?=$|\W)", re.I)  # fmt: skip
_TAIL = re.compile(r"^[A-Za-z][\w.]*(?:[-_][A-Za-z][\w.]*)*[-_](?:p|pack)?0*(?P<n>\d{1,3})"
                   r"(?P<part>-?[A-Za-z])?$", re.I)  # fmt: skip
_ID = (r"(?:[A-Z][A-Z0-9]{0,15}-){1,4}(?:(?:19|20)\d\d-)?\d{1,5}(?:\.\d{1,3}){0,3}"
       r"(?:-?(?:[A-Z]|[a-z]|bis|ter)(?![\w-])|\.[a-z](?!\w))?(?!\w)")  # fmt: skip
_RANGE = r"\s*(?:\.\.+|…|–|—|-|\bto\b|\bthrough\b|\bthru\b|\buntil\b|\bup\s+to\b)\s*"
_ALSO = r"\s*(?:/|&|\+|\band\b)\s*"
MAX_RANGE = 100


@dataclass
class Node:
    """A key or an item of a list, what stands behind it, and what stands below it."""

    line: int  # from 1
    indent: int = 0
    key: str = ""  # as it is written
    text: str = ""  # its value, without the quotes around it
    said: str = ""  # its comment, or the words behind a list in brackets
    raw: str = ""  # the value as it is written, without the comment
    count: str = ""  # gate-stack-at-close (6)
    item: bool = False
    block: bool = False  # title: > and |
    below: list[Node] = field(default_factory=list)

    def keyed(self) -> list[Node]:
        return [n for n in self.below if n.key and not n.item]


@dataclass
class Value:
    """One value of a fact: an entry of a list, or the text behind the key."""

    text: str
    line: int
    said: str = ""
    fields: dict[str, str] = field(default_factory=dict)


def _name(key: str) -> str:
    return re.sub(r"[\s./&-]+", "_", key.strip().lower()).strip("_")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:64]


# --- a line ------------------------------------------------------------------------------------

_KEY = re.compile(
    r"^(?:[*_]{2})?([\"'`]?)(?P<key>[A-Za-z][\w ./&-]{0,60})\1[ \t]*"
    r"(?:\((?P<count>[^()]{0,80})\))?[ \t]*(?:[*_]{2})?(?P<by>:|=)(?:[*_]{2})?"
    r"(?:\s+(?P<rest>.*)|(?P<close>[\[{\"'0-9].*)|)$")  # fmt: skip


def _pair(text: str) -> tuple[str, str, str] | None:
    """(key, count, value) of `key (6): value`, `**Key:** value`, `key = value`."""
    if ":" not in text and "=" not in text:
        return None
    m = _KEY.match(re.sub(r"[ \t]{2,}", " ", text) if len(text) < 2000 else text[:2000])
    if not m or m["key"].endswith((" ", "  ")) and m["by"] == ":" and not m["key"].strip():
        return None
    return m["key"].strip(), (m["count"] or "").strip(), (m["rest"] or m["close"] or "").strip()


def _closing(text: str, at: int) -> int:
    """Where the quote that opens at `at` is closed; -1: it is an apostrophe, or never."""
    quote = text[at]
    if at and (text[at - 1].isalnum() or text[at - 1] in "\"'"):
        return -1
    i = at + 1
    while i < len(text):
        if text[i] == "\\" and quote == '"':
            i += 2
            continue
        if text[i] == quote:
            if quote == "'" and text[i + 1 : i + 2] == "'":
                i += 2
                continue
            if not text[i + 1 : i + 2].isalnum():
                return i
        i += 1
    return -1


def _marks(text: str) -> Iterator[tuple[int, str]]:
    """(index, character) of what stands outside quotes."""
    i = 0
    while i < len(text):
        if text[i] in "\"'" and (end := _closing(text, i)) > 0:
            i = end + 1
            continue
        yield i, text[i]
        i += 1


def _without_comment(text: str) -> tuple[str, str]:
    """(the text, its comment); a # in quotes or in a word begins none."""
    for i, c in _marks(text):
        if c == "#" and (i == 0 or text[i - 1].isspace()) and not re.match(r"#\d", text[i:]):
            return text[:i].rstrip(), text[i + 1 :].strip()
    return text.rstrip(), ""


def _bare(text: str) -> str:
    """Without the quotes around the whole of it; with a comma behind them, as JSON has it."""
    text = text.strip()
    cut = text[:-1].rstrip() if text.endswith(",") else text
    if cut[:1] in ("'", '"') and _closing(cut, 0) == len(cut) - 1 and len(cut) > 1:
        inner = cut[1:-1]
        return (inner.replace("''", "'") if cut[0] == "'" else inner.replace('\\"', '"')).strip()
    if text[:1] in ("'", '"') and _closing(text, 0) < 0 and text.count(text[0]) == 1 and (
            text[0] == '"'):  # fmt: skip
        return text[1:].strip()  # opened and never closed
    return text


def _depth(text: str) -> int:
    return sum((c in "[{") - (c in "]}") for _, c in _marks(text))


# --- the lines into a tree -----------------------------------------------------------------------


def parse(lines: list[str], span: Iterable[int], say: Callable[[int, str], None]) -> list[Node]:
    root = Node(0, -1)
    path = [root]  # the nodes that are open, each below the one before
    span = list(span)
    n = 0
    while n < len(span):
        i = span[n]
        n += 1
        line = lines[i].expandtabs(4).replace("\u00a0", " ")
        text = line.strip()
        if not text or text.startswith("#") or re.fullmatch(r"[\]\[{}(),;]+|---|\.\.\.", text):
            continue
        if re.fullmatch(r"\[[\w. -]+\]", text) and root.below and len(line) == len(text) and not (
                path[-1].block or not path[-1].text and path[-1].key):  # fmt: skip
            continue  # [pack] of TOML
        if re.fullmatch(r"\[[A-Za-z][\w. -]*\]", text) and not root.below:
            continue
        indent = len(line) - len(line.lstrip())
        marked = re.match(r"^(?:[-*•+]|\d{1,2}[.)])\s+(?=\S)(.*)$", text)
        while len(path) > 1 and path[-1].block and indent <= path[-1].indent:
            path.pop()
        if path[-1].block:
            path[-1].below.append(Node(i + 1, indent, text=text, raw=text, item=True))
            continue
        said = marked[1] if marked else text
        pair = _pair(said)
        if marked and pair and _name(pair[0]) not in _FIELDS and not (
                len(path) == 1 and _name(pair[0]) in FACTS):  # fmt: skip
            pair = None
        if marked and len(path) == 1 and pair:  # a list of keys
            marked = None
        if not marked and not pair:
            _goes_on(path, i, indent, text, say)
            continue
        while len(path) > 1 and (path[-1].indent > indent or path[-1].indent == indent and not (
                marked and path[-1].key and not path[-1].item)):  # fmt: skip
            path.pop()
        key, count, value = pair or ("", "", said)
        value, comment = _without_comment(value)
        while value[:1] in ("[", "{") and _depth(value) > 0 and n < len(span):  # over some lines
            if value == "{" or not _more(lines[span[n]], indent):
                break
            further, _ = _without_comment(lines[span[n]].strip())
            value, n = f"{value} {further}", n + 1
        node = Node(i + 1, indent, key, count=count, said=comment, raw=value, item=bool(marked))
        if marked and pair:  # - id: ADR-0007, and its title in the line below
            node.key = ""
            node.below.append(Node(i + 1, indent + 2, key, _bare(value), comment, value, count))
        elif value in (">", "|") or re.fullmatch(r"[>|][+-]?\d?[+-]?", value):
            node.block, node.raw = True, ""
        elif value[:1] in ("[", "{") and value != "{":
            _flow(node, value)
        elif value != "{":
            node.text = _bare(value)
        path[-1].below.append(node)
        path.append(node)
    return root.below


def _more(line: str, indent: int) -> bool:
    """Whether a list in brackets goes on in this line: no new key at the margin."""
    pair = _pair(line.strip())
    at = len(line) - len(line.lstrip())
    return not (pair and at <= indent and _name(pair[0]) in FACTS)


def _goes_on(path: list[Node], i: int, indent: int, text: str,
             say: Callable[[int, str], None]) -> None:  # fmt: skip
    """A line that is no key and no item: more of the value above, or not understood."""
    while len(path) > 1 and path[-1].indent >= indent:
        path.pop()
    node = path[-1]
    if len(path) == 1:
        say(i + 1, f"this line of the header is not understood: “{text[:80]}”")
    elif node.text and not node.below:
        more, comment = _without_comment(text)
        node.raw = f"{node.raw} {more}".strip()
        node.text, node.said = _bare(node.raw), node.said or comment
    else:
        more, comment = _without_comment(text)
        node.below.append(Node(i + 1, indent, text=_bare(more), raw=more, said=comment, item=True))


def _flow(node: Node, text: str) -> None:
    """`[a, "b", {id: ADR-0007, title: Lending}]`, `{a: 1}`, and what stands behind it."""
    end = _filled(node, text, 0)
    rest = text[end:].strip().lstrip(",;. ").strip()
    node.said = node.said or rest


def _filled(node: Node, text: str, at: int) -> int:
    """Reads the bracket at `at` into what is below `node`. -> the index behind it"""
    is_map = text[at] == "{"
    begin, round_ = at + 1, 0
    inside: Node | None = None  # an entry that is a bracket itself
    i = at + 1

    def put(piece: str) -> None:
        nonlocal inside
        piece = piece.strip()
        if inside is not None:
            node.below.append(inside)
            inside = None
            return
        if not piece:
            return
        pair = _pair(piece)
        if pair and (is_map or _name(pair[0]) in _FIELDS):
            node.below.append(Node(node.line, node.indent + 2, pair[0], _bare(pair[2]),
                                   raw=pair[2], item=not is_map))  # fmt: skip
        else:
            node.below.append(Node(node.line, node.indent + 2, text=_bare(piece), raw=piece,
                                   item=True))  # fmt: skip

    while i < len(text):
        c = text[i]
        if c in "\"'" and (end := _closing(text, i)) > 0:
            i = end + 1
            continue
        if c in "[{" and not round_:
            before = _pair(text[begin:i].strip() + " x") if text[begin:i].strip() else None
            if before or not text[begin:i].strip():
                inside = Node(node.line, node.indent + 2, before[0] if before else "",
                              item=not before)  # fmt: skip
                i = _filled(inside, text, i)
                continue
        elif c == "(":
            round_ += 1
        elif c == ")":
            round_ = max(round_ - 1, 0)
        elif c in ",;" and not round_:
            put(text[begin:i])
            begin = i + 1
        elif c in "]}" and not round_:
            put(text[begin:i])
            return i + 1
        i += 1
    if round_ and (cut := text.rfind("]", begin)) > 0:  # a bracket ( that nobody closed
        put(text[begin:cut])
        return cut + 1
    put(text[begin:].rstrip("]} "))
    return len(text)


# --- which lines are the header ---------------------------------------------------------------------


def _facts_in(nodes: list[Node]) -> tuple[set[str], bool]:
    """(the facts keys of these name, whether one is a pack's alone)"""
    found, sure = set(), False
    for node in nodes:
        name = _name(node.key)
        fact = FACTS.get(name)
        if name in _BOXES and node.keyed():
            more, _ = _facts_in(node.keyed())
            found |= more
            sure = sure or bool(more)
        elif fact:
            found.add(fact)
            sure = sure or name not in _COMMON
        elif node.keyed():
            more, theirs = _facts_in(node.keyed())
            if theirs:
                found |= more
                sure = True
    return found, sure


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


def blocks(lines: list[str], end: int) -> list[Block]:
    """The header above the line `end`, and what else of it stands in a block of its own."""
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
    found: list[Block] = []
    for a, b, is_fence in sorted([*fenced_, *pairs]):
        lang = re.sub(r"^\s*[`~]{3,}\s*", "", shown[a]).strip("{}. ").split(" ")[0].lower()
        body = range(a + 1, b)
        if is_fence and lang not in _LANGUAGES or not is_fence and any(
                i in inside or re.match(r"\s{0,3}#{2,6}\s", shown[i]) for i in body):  # fmt: skip
            continue
        nodes = parse(shown, body, lambda line, why: None)
        facts, sure = _facts_in(nodes)
        first, under = _heading_over(shown, a)
        matter = not is_fence and a == top and bool(nodes)  # the front matter of a file
        if not (sure or matter or (under and facts) or (a == top and len(facts) > 1)):
            continue
        if not is_fence and not matter and not _all_keys(shown, body, nodes):
            continue
        found.append(Block(body, range(first, b + 1), facts, nodes, under))
    if not found:
        return []
    best = min(found, key=lambda x: (not x.under, "pack" not in x.facts and "number" not in x.facts,
                                     len(x.facts) < 2, x.whole.start))  # fmt: skip
    heads = [h.at for h in headings(shown)]
    more = [x for x in found if x is not best and not x.facts & (best.facts - {"name", "title"})
            and (x.whole.start == top or not any(
                min(best.whole.stop, x.whole.stop) <= h < max(best.whole.start, x.whole.start)
                for h in heads))]  # fmt: skip
    return sorted([best, *more], key=lambda x: x is not best)


def _heading_over(lines: list[str], a: int) -> tuple[int, bool]:
    above = next((i for i in range(a - 1, -1, -1) if lines[i].strip()
                  and not re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", lines[i])), None)  # fmt: skip
    if above is not None and (h := heading(lines[above])) and _ABOVE.search(words(h[1])):
        return above, True
    near = next((h for i in range(a - 1, -1, -1) if (h := heading(lines[i]))), None)
    return a, bool(near and _ABOVE.search(words(near[1])))


def _all_keys(lines: list[str], span: range, nodes: list[Node]) -> bool:
    """Two rules with keys between them, and no chapter that has a label or two."""
    said = [lines[i] for i in span if lines[i].strip()]
    keys = sum(bool(_pair(re.sub(r"^\s*[-*•]\s+", "", x).strip())) for x in said)
    items = sum(bool(re.match(r"\s+[-*•]\s|\s{2,}\S|[-*•]\s", x)) for x in said)
    return len(nodes) > 1 and (keys + items) >= len(said) * 0.9


# lines that say one thing each, in no block: **Pack:** 04, - Pack: 04, | Pack | 04 |
def _loose(lines: list[str], span: Iterable[int]) -> tuple[list[Node], list[int]]:
    """(the keys, the lines that are none of them)"""
    nodes: list[Node] = []
    left, last = [], None
    for i in span:
        line = lines[i].expandtabs(4)
        text = re.sub(r"^\s*>\s?", "", line).strip()
        if not text or re.fullmatch(r"[|\s:-]+", text):
            continue
        row = cells(text) if text.startswith("|") else []
        bare = re.sub(r"^(?:[-*•+]|\d{1,2}[.)])\s+", "", text)
        pair = (plain(row[0]).rstrip(":"), "", row[1].strip()) if len(row) > 1 else _pair(bare)
        indented = len(line) - len(line.lstrip()) > 1
        if pair and FACTS.get(_name(pair[0])) and not (indented and last and not last.text):
            value, comment = pair[2], ""
            last = Node(i + 1, 0, pair[0], count=pair[1], said=comment, raw=value)
            if value[:1] in "[{" and value:
                _flow(last, value)
            else:
                last.text = _bare(value)
            nodes.append(last)
        elif last and not last.text and bare != text:  # the list below a key
            last.below.append(Node(i + 1, 2, text=_bare(bare), raw=bare, item=True))
        else:
            last = None
            if not (row and _name(row[0]) in ("field", "key", "")) and not (pair and row):
                left.append(i)
    return nodes, left


# --- the pack ---------------------------------------------------------------------------------------


def read(pack: Pack, end: int) -> None:
    """The header above the line `end`, into the pack; its lines are blank afterwards."""
    facts: dict[str, list[Node]] = {}
    other: list[str] = []
    shown = _unquoted(pack.lines)
    found = blocks(pack.lines, end)
    for block in found:
        nodes = parse(shown, block.inner, pack.note)
        _walk(pack, nodes, facts, other)
        _taken(pack, block.whole)
    first = found[0].whole.start + 1 if found else 0
    if other:
        pack.note(first, "header keys that are not used here: " + ", ".join(dict.fromkeys(other)))
    _in_the_open(pack, end, facts)
    _take(pack, facts, end)


def _taken(pack: Pack, whole: Iterable[int]) -> None:
    for i in whole:
        pack.lines[i] = ""
    pack.header |= set(whole)
    pack.headed = True


def _in_the_open(pack: Pack, end: int, facts: dict[str, list[Node]]) -> None:
    """What stands in no block: below a heading that calls it the header, or between the title
    and the first chapter. The latter stays in the text that every prompt gets."""
    heads = [h for h in headings(pack.lines) if h.at < end]
    for h, after in zip(heads, [*[g.at for g in heads[1:]], end], strict=True):
        if _ABOVE.search(words(h.title)) and not pack.header:
            nodes, left = _loose(pack.lines, range(h.at + 1, after))
            if len(nodes) > 1:
                _walk(pack, nodes, facts, [])
                if not left:
                    _taken(pack, range(h.at, after))
                return
    title = title_of(headings(pack.lines))
    begin = title.at + 1 if title and title.at < end else 0
    stop = next((h.at for h in heads if h.at >= begin), end)
    nodes, _ = _loose(pack.lines, range(begin, stop))
    for node in nodes:
        fact = FACTS[_name(node.key)]
        if fact in facts or fact in ("title", "name", "role", "model", "prompts", "form", "order"):
            continue
        if fact == "depends" and not re.search(r"\d", node.text) and not node.below:
            continue
        node.count = "open"  # what it does not say clearly is text, and no note
        facts.setdefault(fact, []).append(node)


def _walk(pack: Pack, nodes: list[Node], facts: dict[str, list[Node]], other: list[str]) -> None:
    for node in nodes:
        name = _name(node.key)
        fact = FACTS.get(name)
        if name in _BOXES and node.keyed():
            _walk(pack, node.keyed(), facts, other)
        elif fact is None:
            if node.keyed() and _facts_in(node.keyed())[1]:
                _walk(pack, node.keyed(), facts, other)
            elif node.key:
                other.append(node.key)
        elif fact in facts and fact not in ("scope", "decisions", "new_gates", "paths"):
            was = facts[fact][0]
            if (node.raw or node.below) and node.raw != was.raw:
                pack.note(node.line, f"header key `{node.key}` says once more what line "
                                     f"{was.line} says: that one counts")  # fmt: skip
        elif node.raw or node.below or node.text:
            facts.setdefault(fact, []).append(node)
        # a key at the margin whose neighbours stand a step in: read what is below it too
        if fact and node.text and node.keyed() and _facts_in(node.keyed())[1]:
            _walk(pack, node.keyed(), facts, other)


def _values(node: Node, fact: str, into: dict[str, list[Value]]) -> None:
    """The values of a fact, those below a word like `introduced:` with the fact it means."""
    if node.text and not _nothing(node.text):
        into.setdefault(fact, []).append(Value(node.text, node.line, node.said))
    for one in node.below:
        if one.item:
            if one.key:  # {pack: 03} in a list
                into.setdefault(fact, []).append(_with_fields(one, [one]))
            elif one.keyed() or any(x.key for x in one.below):
                into.setdefault(fact, []).append(_with_fields(one, one.below))
            elif one.below and not one.text:
                _values(one, fact, into)
            elif one.text and not _nothing(one.text):
                into.setdefault(fact, []).append(Value(one.text, one.line, one.said))
            continue
        name = one.key.strip().lower()
        means = next(((f,) for way, f in _BELOW.get(fact, ()) if re.search(way, name)), None)
        if means and not re.search(r"\d", name):
            if means[0]:
                _values(one, means[0], into)
        elif fact in _BELOW:  # ADR-0007: Lending, lint: make lint
            into.setdefault(fact, []).append(Value(one.key, one.line, one.text or one.said,
                                                   {"title": one.text}))  # fmt: skip


def _with_fields(node: Node, below: list[Node]) -> Value:
    fields = {_name(n.key): n.text for n in below if n.key and n.text}
    first = next((fields[k] for k in ("id", "pack", "number", "path", "file", "gate", "adr", "name",
                                      "invariant", "key", "slug", "dir", "directory")
                  if k in fields), node.text)  # fmt: skip
    said = next((fields[k] for k in _TITLES if k in fields), "") or node.said
    said = said or next((n.said for n in below if n.said), "")
    return Value(first or node.text, node.line, said, fields)


_NOTHING = re.compile(
    r"^(?:none|nothing|nil|null|n/?a|tbd|empty|—|–|-|~|\?|\(none\))(?=$|\s|[,;:.(—–-])"
    r"|^no(?=$|\s*[—–(,;:.]|\s+(?:new|further|other|more|additional)\b)", re.I)  # fmt: skip


def _nothing(text: str) -> bool:
    return bool(_NOTHING.match(plain(text).strip() or text.strip()))


# --- entries into facts ----------------------------------------------------------------------------

_TITLE = re.compile(
    r"\b(?P<kind>(?:swarm|prompt|claude\s+code|build|dev|code|agent)\s+)?packs?\s*(?:#|no\.?|:|-)?\s*"
    r"[Pp]?0*(?P<n>\d{1,4})(?P<part>-?[A-Za-z](?!\w)|\.\d{1,2}(?!\w))?(?![\w])", re.I)  # fmt: skip
_ANOTHER = re.compile(r"\b(?:replaces?|after|supersedes?|follows?|depends? on|before|from|of|needs|"
                      r"continues|builds on)\s*$", re.I)  # fmt: skip
_BETWEEN = r"[\s—–:|/·•-]+"


def _from_title(pack: Pack, end: int) -> str:
    """Number, title and series as `# LUMEN — Swarm Pack 04: Reading room` gives them. -> the
    number as it is written"""
    title = title_of(headings(pack.lines))
    if not title or title.at >= end:
        return ""
    text = plain(title.title)
    every = [m for m in _TITLE.finditer(text) if not _ANOTHER.search(text[: m.start()])]
    m = next((m for m in every if m["kind"]), every[0] if every else None)
    if not m:
        return ""
    shown = re.search(r"\d+$", text[: m.end("n")])  # with its zeros
    number, part = int(m["n"]), (m["part"] or "").strip("-")
    rest = re.sub(r"^\s*(?:of|/)\s*\d+(?!\w)", "", text[m.end() :])
    rest = re.sub(r"^\s*\((?:v\d[\w.]*|draft|final|\d+\s*/\s*\d+)\)", "", rest, flags=re.I)
    named = re.sub(r"(?i)(?:\b(?:claude\s+code|swarm|prompt|build|dev|code|agent(?:ic)?)\b\s*)+$",
                   "", text[: m.start()].strip()).strip(" —–:|/·•-")  # fmt: skip
    if _ANOTHER.search(named) or re.search(_BETWEEN, named) and _TITLE.search(named):
        named = re.split(r"\s*[—–:|/·•]\s*|\s+-\s+", named)[0]
    if not named and (series := re.match(r"^\s*\(([\w .-]{2,40})\)", rest)):
        named, rest = series[1], rest[series.end() :]
    if pack.number is None:
        pack.number = number
        pack.part = part
    if number != pack.number:
        pack.note(title.at + 1, f"the title says pack {number} and the header {pack.number}: the "
                                "header counts")  # fmt: skip
    pack.title = pack.title or re.sub(rf"^{_BETWEEN}", "", rest).strip()
    if not pack.program and named and not grouped(named):
        pack.program = slug(named)
    return f"{shown[0] if shown else number}{m['part'] or ''}"


def _stem(pack: Pack) -> str:
    return re.sub(r"\.[^.]*$", "", pack.path.replace("\\", "/").rsplit("/", 1)[-1])


def _number(text: str) -> tuple[int, str, str] | None:
    """(4, `04`, ``) of `04`, `Pack 04`, `4 of 12`; (4, `04`, `a`) of `04a`."""
    m = _DIGITS.match(text)
    if m and not re.fullmatch(r"(?:19|20)\d\d", m["n"]):
        return int(m["n"]), re.findall(r"\d+", text[: m.end("n")])[-1], (m["part"] or "").strip("-")
    m = _TAIL.match(text)
    if m:
        return int(m["n"]), re.findall(r"\d+", text[: m.end("n")])[-1], (m["part"] or "").strip("-")
    return None


def _take(pack: Pack, facts: dict[str, list[Node]], end: int) -> None:
    def text(key: str) -> str:
        node = facts[key][0] if key in facts else None
        if not node:
            return ""
        if node.block or (node.below and not node.text and not node.raw):
            return " ".join(n.text for n in node.below).strip()
        return _bare(node.raw) if node.raw else node.text

    pack.title = "" if _nothing(text("title")) else text("title")
    pack.program = "" if _nothing(text("program")) else slug(text("program"))
    shown = ""  # the pack's number as it is written: 04
    for key in ("number", "pack", "order"):
        value = plain(text(key))
        if not value or _nothing(value):
            continue
        counted = _number(value)
        if counted and pack.number is None:
            pack.number, shown, pack.part = counted
            shown += pack.part and re.search(r"[-.]?\w+$", f"{'.' if pack.part[0] == '.' else ''}"
                                             f"{pack.part}")[0]  # type: ignore[index] # fmt: skip
        if key == "pack" and not _DIGITS.match(value):
            if len(value.split()) == 1 or counted:
                pack.name = slug(value)
            else:
                pack.title = pack.title or value
        if key == "number" and not counted:
            pack.note(facts[key][0].line, f"the pack's number is not understood: “{value}”")
    if name := text("name"):
        pack.name = slug(name)
    if "repository" in facts:
        _repository(pack, facts["repository"][0])
    named = bool(pack.name)
    told = _from_title(pack, end)
    shown = shown or told
    if not pack.program and pack.repository:
        pack.program = slug(pack.repository.rsplit("/", 1)[-1])
    if not named and shown and pack.program:
        pack.name = slug(f"{pack.program}-{shown}")
    pack.name = pack.name or slug(_stem(pack))
    found: dict[str, list[Value]] = {}
    for fact in ("depends", "paths", "scope", "decisions", "gates", "new_gates", "missing_gates",
                 "migrations"):  # fmt: skip
        for node in facts.get(fact, ()):
            _values(node, fact, found)
    in_open = {n.line for nodes in facts.values() for n in nodes if n.count == "open"}

    def say(line: int, why: str) -> None:
        if line not in in_open:
            pack.note(line, why)

    pack.depends_at = facts["depends"][0].line if "depends" in facts else 0
    _depends(pack, found.get("depends", []), re.match(r"\d*", shown)[0], say)  # type: ignore[index]
    for value in found.get("paths", ()):
        _paths(pack, value, say)
    for value in found.get("scope", ()):
        _ids(value, pack.scope, "", say)
    for value in found.get("decisions", ()):
        _ids(value, pack.adrs, "ADR-", say)
    pack.gates = _gates(found.get("gates", []), say)
    pack.new_gates = _gates(found.get("new_gates", []), say)
    pack.allow_missing_gates = [g.name for g in _gates(found.get("missing_gates", []), say)]
    for node in facts.get("gates", ())[:1]:
        many = re.fullmatch(r"[0-9]{1,3}", node.count) or re.match(r"([0-9]{1,3})\s*[(:]", node.text)
        if many and pack.gates and int(re.match(r"\d+", many[0])[0]) != len(pack.gates):  # type: ignore[index]
            pack.note(node.line, f"`{node.key}` says {many[0].strip(' (:')} gates and names "
                                 f"{len(pack.gates)}")  # fmt: skip
    if "prompts" in facts:
        _told(pack, facts["prompts"][0])
    pack.migrations = [Named(v.text, v.line) for v in found.get("migrations", ())
                       if re.search(r"\d", v.text)]  # fmt: skip
    if "engine" in facts:
        node, asked = facts["engine"][0], plain(text("engine"))
        if engine := engine_named(asked):
            pack.engine = engine
        else:
            say(node.line, f"no engine `{asked}`: the swarm's own runs it")
    if "model" in facts:
        if pack.engine:
            pack.model = text("model")
        else:
            say(facts["model"][0].line, f"the model `{text('model')}` goes with an engine, and the "
                                        "header names none: the swarm's own runs it")  # fmt: skip


def _told(pack: Pack, node: Node) -> None:
    """`prompts: 3 (P04-A..P04-C)`, or a list of them. A range of numbers counts nothing."""
    items = [n for n in node.below if n.item]
    if m := re.match(r"(\d{1,4})(?![\w.-]|\s*(?:\.\.|–|—|-|to\b)\s*\w*\d)", plain(node.text)):
        pack.told = Named(str(int(m[1])), node.line)
    elif len(items) > 1 and not any(".." in n.text for n in items):
        pack.told = Named(str(len(items)), node.line)


def _repository(pack: Pack, node: Node) -> None:
    text = plain(node.text or node.raw).split(" (")[0].strip().rstrip("/")
    if _nothing(text) or not text:
        return
    m = re.match(r"(?:(?:https?|ssh)://(?:[^/\s@]+@)?[^/\s]+/|git@[^:\s]+:)?"
                 r"([\w.-]+(?:/[\w.-]+)?)(?=$|[\s,;/])", text)  # fmt: skip
    name = re.sub(r"\.git$", "", m[1]) if m else ""
    if name and re.search(r"\w", name):
        pack.repository = name
        if " " in text and node.count != "open":
            pack.note(node.line, f"of “{text}” the repository {name} is taken")
    elif node.count != "open":
        pack.note(node.line, f"no repository is understood in “{text}”")


def _split_at(text: str, by: str) -> list[str]:
    """At what matches `by`, but not in brackets or quotes."""
    parts, depth, last = [], 0, 0
    marks = dict(_marks(text))
    skip = 0
    for i, c in marks.items():
        if i < skip:
            continue
        depth += (c in "([{") - (c in ")]}")
        if depth <= 0 and (m := re.compile(by, re.I).match(text, i)):
            parts.append(text[last:i])
            last = skip = max(m.end(), i + 1)
    return [p.strip() for p in [*parts, text[last:]] if p.strip()]


_CUT = re.compile(r"\s+\(|\s*—\s*|\s+–\s+|\s+-\s+|:\s|:$")
_PACK_NUMBER = re.compile(
    r"^(?:the\s+)?(?:[\w-]+\s+){0,3}?(?:packs?|p|#|no\.?)?[\s_#-]{0,2}(?P<n>\d{1,4})(?P<part>-?[a-z])?"
    r"(?:\s+(?:is\s+|are\s+)?(?:merged|done|complete\w*|closed|passed|first|on|in|at)\b.*)?\.?$", re.I)


def _depends(pack: Pack, values: list[Value], shown: str, say: Callable[[int, str], None]) -> None:
    """`03`, `Pack 03`, `lumen-03 (shelves)`: by the names their packs have here."""

    def add(number: str) -> None:
        number = number.zfill(len(shown)) if shown else number
        pack.depends_on.append(slug(f"{pack.program}-{number}") if pack.program else number)

    for value in values:
        titled = False  # what stands behind a title is more of it
        for part in _split_at(value.text, r"[,;&+]|\band\b|/(?=\s*(?:pack\s*)?\d)"):
            lead = _CUT.split(plain(part))[0].strip().rstrip(".")
            spread = re.fullmatch(rf"\D{{0,24}}?(\d{{1,3}}){_RANGE}\D{{0,24}}?(\d{{1,3}})",
                                  re.split(r"\s+\(|:\s", plain(part))[0].strip().rstrip("."))  # fmt: skip
            m = _PACK_NUMBER.match(lead)
            if _nothing(lead):
                break
            if spread and int(spread[1]) < int(spread[2]) < int(spread[1]) + MAX_RANGE:
                for n in range(int(spread[1]), int(spread[2]) + 1):
                    add(str(n).zfill(len(spread[1])))
            elif m and (" " not in lead or re.search(r"(?i)pack|^\d", lead)):
                add(m["n"] + (m["part"] or ""))
            elif re.fullmatch(r"[A-Za-z][\w.-]*(?:/[\w.-]+)*", lead) and not titled:
                name = slug(re.sub(r"\.(?:md|markdown)$", "", lead.rsplit("/", 1)[-1]))
                bare = re.fullmatch(r"pack[-_]?(\d{1,4})", name)
                if bare:
                    add(bare[1])
                else:
                    pack.depends_on.append(name)
            elif not titled:
                say(value.line, f"no pack is understood in “{part[:80]}”")
            titled = titled or bool(_CUT.search(plain(part)))
            titled = titled or bool(m) and not re.fullmatch(r"[\W\d]*|.*pack\W*\d+\w?", lead, re.I)
    pack.depends_on = list(dict.fromkeys(pack.depends_on))


def _paths(pack: Pack, value: Value, say: Callable[[int, str], None]) -> None:
    """`services/reading/ (new)`, `docs/adr/0007-….md`: the path, not the words beside it."""
    text = value.text.strip()
    if re.fullmatch(r"[\w@.()/ -]+\.\w{1,8}", text) and " " in text and "/" in text and not (
            re.search(r"\s(?:and|or|-|–)\s", text)):  # fmt: skip
        pack.paths.append(Named(text, value.line))  # "docs/Reading Room.md"
        return
    found = 0
    for part in _split_at(text, r"[,;]|\band\b|\s\+\s"):
        token = (re.match(r"`([^`]+)`", part) or re.match(r"(\S+)", part))[1].rstrip(":")  # type: ignore[index]
        if token.startswith("**") and token.endswith("**") and not token.startswith("**/"):
            token = token[2:-2]
        token = token.strip("`\"'")
        alone = " " not in part.strip() or part.strip().startswith("`")
        if re.search(r"/|\.\w{1,8}$|\*", token) or (alone and re.fullmatch(r"[\w.@-]+", token)):
            pack.paths.append(Named(token, value.line))
            found += 1
    if not found:
        say(value.line, f"no path is understood in “{text[:80]}”")


def _names(text: str, prefix: str) -> tuple[list[str], str]:
    """(the IDs a text begins with, ranges written out; what stands behind them)"""
    bare = rf"(?:adr[\s_-]?)?(?P<d>\d{{1,5}})(?=$|\s*(?:[(:;,/&+—–-]|\.\.|…|\.$|to\b|and\b|through\b))"
    one = re.compile(_ID)
    names: list[str] = []
    at, by = 0, ""
    text = re.sub(r"^\W*(?=[A-Za-z0-9])", "", text)
    while True:
        m, name = one.match(text, at), ""
        if m:
            name, end = m[0], m.end()
        elif prefix or names:
            d = re.compile(bare, re.I).match(text, at)
            if d and (names or prefix):
                stem = names[-1][: len(names[-1]) - len(re.split(r"-", names[-1])[-1])] if names \
                    else prefix  # fmt: skip
                name, end = f"{stem}{d['d']}", d.end()
        if not name:
            break
        if by == "range":
            names += _between(names[-1], name) or [name]
        else:
            names.append(name)
        at = end
        for kind, way in (("range", _RANGE), ("also", _ALSO)):
            j = re.compile(way, re.I).match(text, at)
            if j and (one.match(text, j.end()) or re.compile(bare, re.I).match(text, j.end())):
                if kind == "range" and re.match(r"\s+[—-]\s+", j[0]) and not one.match(text, j.end()):
                    j = None  # 0007 — 14 days
                    continue
                by, at = kind, j.end()
                break
        else:
            break
    return names, text[at:]


def _between(low: str, high: str) -> list[str]:
    """LUM-002 to LUM-005 behind LUM-001."""
    a, b = re.match(r"^(.*?)(\d+)$", low), re.match(r"^(.*?)(\d+)$", high)
    if not a or not b or a[1] != b[1] or not int(a[2]) < int(b[2]) < int(a[2]) + MAX_RANGE:
        return []
    return [f"{a[1]}{n:0{len(a[2])}d}" for n in range(int(a[2]) + 1, int(b[2]) + 1)]


def _ids(value: Value, into: dict[str, tuple[str, int]], prefix: str,
         say: Callable[[int, str], None]) -> None:  # fmt: skip
    """`ADR-0007 (lending)`, `LUM-001..LUM-005 except LUM-003`: what an entry begins with, not
    what its words speak of."""
    text = value.text.strip()
    own = own_of(text) if re.search(r"\.md$", text) else ("", "")
    if own[0]:
        found = [(own[0], own[1])]
    else:
        found = []
        for part in _split_at(plain(text), r"[,;]"):
            names, rest = _names(part, prefix)
            while names:
                m = re.match(r"^\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)", rest)
                title = m[1] if m else ""
                after = rest[m.end() :] if m else rest
                more, further = _names(re.sub(r"^\s*(?:and|&|\+|/)\s*", "", after), "") if re.match(
                    r"\s*(?:and\b|&|\+|/)", after) else ([], "")  # fmt: skip
                if not m and (d := re.match(r"^\s*[:—–-]+\s*(\S.*)$", rest)):
                    title = d[1]
                if out := re.match(r"^\W*(?:except|but not|without)\b(.*)$", rest, re.I):
                    left = {id_key(n) for n in _names(out[1].strip(), "")[0]}
                    names, title = [n for n in names if id_key(n) not in left], ""
                found += [(n, title if len(names) == 1 else "") for n in names]
                names, rest = more, further
            if not found:
                break
            if not _names(part, prefix)[0]:  # a comma in the title
                name, title = found[-1]
                found[-1] = (name, f"{title}, {part}" if title else title)
    if not found:
        say(value.line, f"no ID is understood in “{text[:80]}”")
        return
    there = {id_key(n) for n in into}
    for name, title in found:
        if id_key(name) not in there:
            title = title or value.fields.get("title", "") or (value.said if len(found) == 1 else "")
            into[name] = (plain(title).strip(" ."), value.line)


_NO_GATE = re.compile(r"\b(?:all|every|each|blocking|must|stays?|same|before|see|from|packs?|gates?|"
                      r"unchanged|existing|inherited|as|is|are|never|the|green)\b", re.I)  # fmt: skip


def _gates(values: list[Value], say: Callable[[int, str], None]) -> list[Named]:
    found: dict[str, Named] = {}
    for value in values:
        text = value.text.strip()
        if m := re.match(r"^\(?\d{1,3}\)?\s*(?:gates?)?\s*(?:\((.*)\)\s*$|:\s*(.*)$)", text):
            text = m[1] or m[2] or ""
        if m := re.match(r"^\[(.*?)\](.*)$", text):
            text = m[1]
        whole = _CUT.split(plain(text))[0]
        parts = [text] if not re.search(r"[,;+→|·•&]|->|\b(?:and|then|plus)\b", whole) else (
            _split_at(text, r"[,;+→|·•&]|->|\b(?:and|then|plus)\b"))  # fmt: skip
        for part in parts:
            name = _CUT.split(plain(part))[0].strip().strip("`*\"'").rstrip(".:").strip()
            if re.fullmatch(r"[\w./@:-]+(?: [\w./@-]+){0,3}", name) and not (
                    _NO_GATE.search(name) and (" " in name or _NO_GATE.fullmatch(name))):  # fmt: skip
                found.setdefault(name, Named(name, value.line))
            elif name:
                say(value.line, f"no gate is understood in “{part[:80]}”")
    return list(found.values())
