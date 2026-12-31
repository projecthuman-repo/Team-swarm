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
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from ingest.engine_route import engine_named

from .headings import digits_of, grouped, title_of
from .markdown import cells, fenced, fences, heading, headings, plain, words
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
    "dependencies": "depends", "dependency": "depends", "requires": "depends",
    "previous": "depends",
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
    "dependency", "requires", "previous", "prerequisites", "after", "paths", "touches",
    "invariants",
    "constraints", "decisions", "adr", "adrs", "gates", "engine", "model", "role", "form",
    "migrations", "prompts",
}  # fmt: skip
_BOXES = {
    "pack", "metadata", "pack_metadata", "header", "pack_header", "meta", "fixed_metadata",
    "fixed_metadata_header", "swarm_pack", "prompt_pack", "build_pack", "frontmatter",
}  # fmt: skip
_LANGUAGES = {"", "yaml", "yml", "json", "jsonc", "json5", "toml", "ini", "text", "txt", "md",
"markdown",
              "conf", "properties", "plaintext"}  # fmt: skip
_GENERAL_BOXES = {"metadata", "header", "meta"}  # a manifest has these as well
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
              (r"stack|close|cumulative|^all$|active|total|list|names|existing|inherit|previous",
               "gates")),
    "scope": ((r"retire|remov|supersed|drop|\bnot|exclud|reject|^out", None),
              (r"introduc|new|activ|scope|enforc|existing|inherit|ids|list|keep|kept", "scope")),
    "decisions": ((r"retire|remov|supersed|drop|\bnot|exclud|reject|^out", None),
                  (r"referenc|existing|honou?r|use|rel(?:y|ied)|scope|respect|kept|keep|inherit",
                   "scope"), (r"introduc|new|deliver|assign|ids|list|accept", "decisions")),
    "paths": ((r"\bnot|never|exclud|forbid|deny|read|^out", None),
              (r"creat|new|modif|edit|touch|allow|writ|chang|add|updat|delet|paths|files|list|exist",
               "paths")),
    "depends": ((r"^(?:title|reason|why|note|notes|status|description|summary)$|block", None),
                (r"pack|^id$|number|intern|extern|hard|soft|on$|list|merged|name", "depends")),
}  # fmt: skip
# keys that say it in other words: gate-stack-after-this-pack, inScopeInvariants, adrs-authored
_WAYS = tuple((re.compile(way), fact) for way, fact in (
    (r"\b(?:retired?|superseded|not|never|out|outside|forbidden|removed|excluded|deferred|later|"
     r"future|dropped)\b", ""),
    (r"\bgates?\b.*\b(?:introduced|new|added)\b|\b(?:new|introduced|added)\b.*\bgates?\b",
     "new_gates"),
    (r"\bgates?\b.*\b(?:stack|close)\b|\bstack\b.*\bgates?\b", "gates"),
    (r"\b(?:adrs?|decisions?)\b.*\b(?:scope|referenced|honou?red|existing|respected|inherited)\b",
     "scope"),
    (r"\b(?:adrs?|decisions?)\b.*\b(?:introduced|new|delivered|assigned|authored|written|write|"
     r"created|accepted|added)\b|\b(?:new|introduced|assigned)\b.*\b(?:adrs?|decisions?)\b",
     "decisions"),
    (r"\binvariants?\b.*\b(?:scope|introduced|new|active|activated|enforced|added|inherited|kept)\b|"
     r"\b(?:scope|introduced|new|active)\b.*\binvariants?\b", "scope"),
    (r"\b(?:files|paths)\b.*\b(?:touched|allowed|scope)\b", "paths"),
))  # fmt: skip
_ABOVE = re.compile(r"\b(?:header|metadata|front ?matter|manifest)\b")
_DIGITS = re.compile(
    r"^\W*(?:(?:[\w-]+\s+){0,4}?packs?[\s_#:-]*|packs?[\s_#-]*|p-?|no\.?\s*)?0*(?P<n>\d{1,4})"
    r"(?P<part>(?:[-.]?[A-Za-z]|\.\d{1,2})(?!\w))?(?=$|\W)", re.I)  # fmt: skip
_TAIL = re.compile(r"^[A-Za-z][\w.]*(?:[-_][A-Za-z][\w.]*)*[-_/](?:p|pack)?0*(?P<n>\d{1,3})"
                   r"(?P<part>-?[A-Za-z])?$", re.I)  # fmt: skip
_ID = (r"(?:[A-Z][A-Z0-9]{0,15}-){1,4}(?:(?:19|20)\d\d-)?\d{1,5}(?:\.\d{1,3}){0,3}"
       r"(?:-?(?:[A-Z]|[a-z]|bis|ter)(?![\w-])|\.[a-z](?!\w))?(?!\w)")  # fmt: skip
_RANGE = r"\s*(?:\.\.+|…|–|—|-|\bto\b|\bthrough\b|\bthru\b|\buntil\b|\bup\s+to\b|\bbis\b|~|→|->)\s*"
_ALSO = r"\s*(?:/|&|\+|\band\b)\s*"
MAX_RANGE = 100
MAX_VALUE = 4000  # characters of one text over several lines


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
    listed: bool = False  # - Pack: 04, a list of keys
    over: bool = False  # longer than MAX_VALUE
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
    entry: bool = True  # of a list; else the whole text behind the key


def _name(key: str) -> str:
    key = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", "_", key.strip())  # dependsOn
    return re.sub(r"[\s./&-]+", "_", key.lower()).strip("_")


def fact_of(key: str) -> tuple[str, bool]:
    """(the fact a key holds or ``, whether only a pack's header has such a key)"""
    name = _name(key)
    if name in FACTS:
        return FACTS[name], name not in _COMMON
    said = name.replace("_", " ")
    fact = next((fact for way, fact in _WAYS if way.search(said)), "")
    return fact, bool(fact)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:64]


# --- a line ------------------------------------------------------------------------------------

_KEY = re.compile(
    r"^(?:[*_]{2})?([\"'`]?)(?P<key>[A-Za-z][\w ./&-]{0,60})\1[ \t]*"
    r"(?:\((?P<count>[^()]{0,80})\)|\[(?P<many>\d{1,3})\]|,\s*(?P<more>\d{1,3}))?[ \t]*"
    r"(?:[*_]{2})?(?P<by>:|=)(?:[*_]{2})?(?:\s+(?P<rest>.*)|(?P<close>[^\s/:=].*)|)$")  # fmt: skip


def _pair(text: str) -> tuple[str, str, str] | None:
    """(key, count, value) of `key (6): value`, `**Key:** value`, `key = value`."""
    if ":" not in text and "=" not in text:
        return None
    lead = re.match(r"[^:=]{0,160}[:=]", text)  # the key alone: its spaces are read once
    if not lead:
        return None
    m = _KEY.match(re.sub(r"[ \t]{2,}", " ", lead[0]) + text[lead.end() :])
    if not m or m["close"] and not (m["close"][0] in "[{\"'0123456789" or fact_of(m["key"])[0]):
        return None
    count = m["count"] or m["many"] or m["more"] or ""
    return m["key"].strip(), count.strip(), (m["rest"] or m["close"] or "").strip()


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
        last = path[-1]
        if last.key and indent > last.indent and fact_of(last.key)[0] == "title" and (
                len(last.raw) < MAX_VALUE):  # fmt: skip
            last.raw = f"{last.raw} {text}".strip()  # a title over two lines, a colon in it or not
            last.text = _bare(last.raw)
            continue
        said = marked[1] if marked else text
        pair = _pair(said)
        under = next((x for x in reversed(path[1:]) if x.indent < indent or (
            x.indent == indent and x.key and not (x.item or x.listed or x.text))),
            None)  # fmt: skip
        if marked and pair and under is None and fact_of(pair[0])[0]:  # a list of keys
            marked = None
        elif marked and pair and _name(pair[0]) not in _FIELDS:
            pair = None
        listed = said is not text and marked is None
        if not marked and not pair and last.key and not last.raw and text[0] in "[{" and (
                indent > last.indent):  # fmt: skip
            value, comment, n = _whole(lines, span, n, *_without_comment(text), indent)
            last.raw, last.said = value, comment  # a list in brackets below its key
            _flow(last, value)
            continue
        if not marked and not pair:
            _goes_on(path, i, indent, text, say)
            continue
        while len(path) > 1 and (path[-1].indent > indent or path[-1].indent == indent and not (
                marked and path[-1].key and not path[-1].item)):  # fmt: skip
            path.pop()
        key, count, value = pair or ("", "", said)
        if fact_of(key)[0] == "title" and value[:1] not in ("'", '"'):
            value, comment = re.split(r"\s{2,}#|\s#\s+(?!\d)|^#", value)[0].rstrip(), ""
        else:
            value, comment = _without_comment(value)
        value, comment, n = _whole(lines, span, n, value, comment, indent)
        node = Node(i + 1, indent, key, count=count, said=comment, raw=value, item=bool(marked),
                    listed=listed)  # fmt: skip
        if marked and pair:  # - id: ADR-0007, and its title in the line below
            node.key = ""
            node.below.append(Node(i + 1, indent + 2, key, _bare(value), comment, value, count))
        elif value in (">", "|") or re.fullmatch(r"[>|][+-]?\d?[+-]?", value):
            node.block, node.raw = True, ""
        elif value[:1] in ("[", "{") and value != "{" and not re.match(r"\[[^\]]*\]\(", value):
            _flow(node, value)
        elif value != "{":
            node.text = _bare(value).rstrip(",")
        path[-1].below.append(node)
        path.append(node)
    return root.below


def _whole(lines: list[str], span: list[int], n: int, value: str, comment: str,
           indent: int) -> tuple[str, str, int]:  # fmt: skip
    """A list in brackets that goes on over some lines. -> (it, its comment, the next line)"""
    if value[:1] not in ("[", "{") or value == "{":
        return value, comment, n
    parts, depth = [value], _depth(value)
    while depth > 0 and n < len(span) and _more(lines[span[n]], indent):
        further, _ = _without_comment(lines[span[n]].strip())
        parts.append(further)
        depth, n = depth + _depth(further), n + 1
    return " ".join(parts), comment, n


def _more(line: str, indent: int) -> bool:
    """Whether a list in brackets goes on in this line: no new key at the margin."""
    pair = _pair(line.strip())
    at = len(line) - len(line.lstrip())
    return not (pair and at <= indent and fact_of(pair[0])[0])


def _goes_on(path: list[Node], i: int, indent: int, text: str,
             say: Callable[[int, str], None]) -> None:  # fmt: skip
    """A line that is no key and no item: more of the value above, or not understood."""
    node = path[-1]
    if len(path) > 1 and node.raw.endswith((",", "→", "+", "|", "&")) and node.indent == indent:
        indent += 1  # a list whose second line stands at the margin
    while len(path) > 1 and path[-1].indent >= indent:
        path.pop()
    node = path[-1]
    if len(path) == 1:
        say(i + 1, f"this line of the header is not understood: “{text[:80]}”")
    elif len(node.raw) > MAX_VALUE:
        if not node.over:
            say(i + 1, f"`{node.key}` goes on for too long: from this line on it is not read")
        node.over = True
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
        if c in "[{":
            lead = text[begin:i].strip()
            before = _pair(lead + " x") if lead else None
            if not round_ and (before or not lead):
                inside = Node(node.line, node.indent + 2, before[0] if before else "",
                              item=not before)  # fmt: skip
                i = _filled(inside, text, i)
                continue
            round_ += 1  # services/{reading,lending}/, app/[id]/page.tsx
        elif c == "(":
            round_ += 1
        elif c in ")]}" and round_:
            round_ -= 1
        elif c in ",;" and not round_:
            put(text[begin:i])
            begin = i + 1
        elif c in "]}":
            put(text[begin:i])
            return i + 1
        i += 1
    if (cut := text.rfind("]", begin)) > 0:  # a bracket ( that nobody closed
        put(text[begin:cut])
        return cut + 1
    put(text[begin:].rstrip("]} "))
    return len(text)


# --- which lines are the header -----------------------------------------------------------------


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
    heads = [h.at for h in headings(shown)]
    found: list[Block] = []
    for a, b, is_fence in sorted([*fenced_, *pairs]):
        lang = re.sub(r"^\s*[`~]{3,}\s*", "", shown[a]).strip("{}. ").split(" ")[0].lower()
        body = range(a + 1, b)
        if is_fence and lang not in _LANGUAGES or not is_fence and any(
                i in inside or re.match(r"\s{0,3}#{2,6}\s", shown[i]) for i in body):  # fmt: skip
            continue
        nodes = parse(shown, body, lambda line, why: None)
        facts, sure = _facts_in(nodes)
        first, under = _heading_over(shown, a, heads)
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
    more = [x for x in found if x is not best and not x.facts & (best.facts - {"name", "title"})
            and (x.whole.start == top or not any(
                min(best.whole.stop, x.whole.stop) <= h < max(best.whole.start, x.whole.start)
                for h in heads))]  # fmt: skip
    return sorted([best, *more], key=lambda x: x is not best)


def _heading_over(lines: list[str], a: int, heads: list[int]) -> tuple[int, bool]:
    above = next((i for i in range(a - 1, -1, -1) if lines[i].strip()
                  and not re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", lines[i])),
                  None)  # fmt: skip
    if above is not None and (h := heading(lines[above])) and _ABOVE.search(words(h[1])):
        return above, True
    near = heading(lines[heads[n - 1]]) if (n := bisect_left(heads, a)) else None
    return a, bool(near and _ABOVE.search(words(near[1])))


def _all_keys(lines: list[str], span: range, nodes: list[Node]) -> bool:
    """Two rules with keys between them, and no chapter that has a label or two."""
    said = [lines[i] for i in span if lines[i].strip()]
    keys = sum(bool(_pair(re.sub(r"^\s*[-*•]\s+", "", x).strip())) for x in said)
    items = sum(bool(re.match(r"\s+[-*•]\s|\s{2,}\S|[-*•]\s", x)) for x in said)
    return sum(1 + len(n.below) for n in nodes) > 1 and (keys + items) >= len(said) * 0.9


# lines that say one thing each, in no block: **Pack:** 04, - Pack: 04, | Pack | 04 |
def _loose(lines: list[str], span: range) -> tuple[list[Node], list[int]]:
    """(the keys, the lines that are none of them)"""
    inside = fenced(lines)
    nodes: list[Node] = []
    left: list[int] = []
    last: Node | None = None
    shown = {i: re.sub(r"^\s*>\s?", "", lines[i].expandtabs(4)) for i in span if i not in inside}
    margin = min((len(x) - len(x.lstrip()) for x in shown.values() if x.strip()), default=0)
    for i in span:
        line = shown.get(i, "")[margin:]
        text = line.strip()
        if i in inside:
            left.append(i)
            last = None
            continue
        if not text or re.fullmatch(r"[|\s:-]+", text):
            continue
        row = cells(text) if text.startswith("|") else []
        bare = re.sub(r"^(?:[-*•+]|\d{1,2}[.)])\s+", "", text)
        pair = (plain(row[0]).rstrip(":"), "", row[1].strip()) if len(row) > 1 else _pair(bare)
        indented = len(line) - len(line.lstrip()) > 1
        if pair and fact_of(pair[0])[0] and not (indented and last and not last.text):
            last = Node(i + 1, 0, pair[0], count=pair[1], raw=pair[2])
            value, last.said = _without_comment(pair[2])
            if value[:1] in ("[", "{") and not re.match(r"\[[^\]]*\]\(", value):
                _flow(last, value)
            else:
                last.text = _bare(value)
            nodes.append(last)
        elif last and not last.text and bare != text:  # the list below a key
            last.below.append(Node(i + 1, 2, text=_bare(bare), raw=bare, item=True))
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
    shown = _unquoted(pack.lines)
    found = blocks(pack.lines, end)
    for block in found:
        nodes = parse(shown, block.inner, pack.note)
        _walk(pack, nodes, facts, other)
        _taken(pack, block.whole)
    first = found[0].whole.start + 1 if found else 0
    if top := _front(pack.lines[:end]):  # author, date, status: none of the pack's facts
        _taken(pack, top)
    if other:
        pack.note(first, "header keys that are not used here: " + ", ".join(dict.fromkeys(other)))
    _in_the_open(pack, end, facts)
    _take(pack, facts, end)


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
    for h, after in zip(heads, [*[g.at for g in heads[1:]], end], strict=False):
        if _ABOVE.search(words(h.title)) and not pack.header:
            span = range(h.at + 1, after)
            nodes, left = parse(pack.lines, span, lambda line, why: None), []
            if not _all_keys(pack.lines, span, nodes) or not _facts_in(nodes)[0]:
                nodes, left = _loose(pack.lines, span)
            if sum(1 + len(n.below) for n in nodes) > 1:
                _walk(pack, nodes, facts, [])
                if not left:
                    _taken(pack, range(h.at, after))
                return
    title = title_of(headings(pack.lines))
    begin = title.at + 1 if title and title.at < end else 0
    stop = next((h.at for h in heads if h.at >= begin), end)
    nodes, left = _loose(pack.lines, range(begin, stop))
    said = {fact_of(node.key)[0] for node in nodes}
    if len(said) > 3 and said & {"pack", "number"} and not pack.header:  # a header without marks
        _walk(pack, nodes, facts, [])
        last = max([n.line for n in nodes] + [x.line for n in nodes for x in n.below])
        first = min(n.line for n in nodes)
        _taken(pack, [i for i in range(first - 1, last) if i not in left])
        return
    for node in nodes:
        fact = fact_of(node.key)[0]
        if fact in facts or fact in ("title", "name", "role", "model", "prompts", "form", "order"):
            continue
        if fact == "depends" and not re.search(r"\d", node.text) and not node.below:
            continue
        node.count = "open"  # what it does not say clearly is text, and no note
        facts.setdefault(fact, []).append(node)


def _walk(pack: Pack, nodes: list[Node], facts: dict[str, list[Node]], other: list[str]) -> None:
    for node in nodes:
        name = _name(node.key)
        fact = fact_of(node.key)[0]
        if name in _BOXES and node.keyed():
            _walk(pack, node.keyed(), facts, other)
        elif not fact:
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
        into.setdefault(fact, []).append(Value(node.text, node.line, node.said, entry=False))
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
    r"^(?:none|nothing|nil|null|n/?a|tbd|empty|—|–|-|~|\?|\(none\))(?=$|\s|[,;:(—–-]|\.(?:\s|$))"
    r"|^no(?=$|\s*[—–(,;:.]|\s+(?:new|further|other|more|additional)\b)", re.I)  # fmt: skip


def _nothing(text: str) -> bool:
    return bool(_NOTHING.match(plain(text).strip() or text.strip()))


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


def _from_title(pack: Pack, end: int) -> str:
    """Number, title and series as `# LUMEN — Swarm Pack 04: Reading room` gives them. -> what
    stands behind a number it gives, the `a` of 04a, when the header has none"""
    heading_ = title_of(headings(pack.lines))
    if not heading_ or heading_.at >= end:
        return ""
    text = plain(heading_.title)
    every = [m for m in _TITLE.finditer(text) if not _ANOTHER.search(text[: m.start()])]
    m = next((m for m in every if m["kind"]), every[0] if every else None) or _SHORT.match(text)
    if not m:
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
    number = int(m["n"])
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


def _words_of(facts: dict[str, list[Node]], key: str) -> str:
    """What stands behind a key, as one text."""
    node = facts[key][0] if key in facts else None
    if not node:
        return ""
    if node.block or (node.below and not node.text and not node.raw):
        return " ".join(n.text for n in node.below).strip()
    return _bare(node.raw) if node.below else node.text


def _named(pack: Pack, facts: dict[str, list[Node]], end: int) -> None:
    """Number, title, series and name of the pack."""

    def text(key: str) -> str:
        value = _words_of(facts, key)
        return "" if _nothing(value) else value

    pack.title = plain(text("title")).strip()
    pack.program = slug(_CUT.split(plain(text("program")))[0])
    part = ""
    for key in ("number", "pack", "order"):
        value = plain(text(key))
        if not value:
            continue
        counted = _number(value)
        if counted and pack.number is None:
            pack.number, part = counted
            pack.part = part.strip("-.")
        if key == "pack":
            m = _DIGITS.match(value)
            if m and not pack.title:  # Pack 04: Reading room
                rest = re.sub(r"^\s*(?:of|/)\s*\d+(?!\w)", "", value[m.end() :])
                pack.title = re.sub(rf"^{_BETWEEN}", "", rest).strip().strip("()").strip()
            elif not m and (len(value.split()) == 1 or counted):
                pack.name = slug(value)
            elif not m:
                pack.title = pack.title or value
        if key == "number" and not counted:
            pack.note(facts[key][0].line, f"the pack's number is not understood: “{value}”")
    if name := text("name"):
        pack.name = slug(name)
    if "repository" in facts:
        _repository(pack, facts["repository"][0])
    named = bool(pack.name)
    part = _from_title(pack, end) or part
    if not pack.program and pack.repository:
        pack.program = slug(pack.repository.rsplit("/", 1)[-1])
    if not named and pack.number is not None and pack.program:
        pack.name = _called(pack.program, str(pack.number), part)
    pack.name = pack.name or slug(_stem(pack))


def _take(pack: Pack, facts: dict[str, list[Node]], end: int) -> None:
    in_open = {n.line for nodes in facts.values() for n in nodes if n.count == "open"}

    def say(line: int, why: str) -> None:
        if line not in in_open:
            pack.note(line, why)

    _named(pack, facts, end)
    nodes = facts.get("decisions", [])
    if any(_WAYS_NEW.search(_name(n.key)) for n in nodes):  # beside those introduced: they exist
        facts["scope"] = facts.get("scope", []) + [n for n in nodes if not _WAYS_NEW.search(
            _name(n.key))]  # fmt: skip
        facts["decisions"] = [n for n in nodes if _WAYS_NEW.search(_name(n.key))]
    found: dict[str, list[Value]] = {}
    for fact in ("depends", "paths", "scope", "decisions", "gates", "new_gates", "missing_gates",
                 "migrations"):  # fmt: skip
        for node in facts.get(fact, ()):
            _values(node, fact, found)
    pack.depends_at = facts["depends"][0].line if "depends" in facts else 0
    _depends(pack, found.get("depends", []), say)
    for value in found.get("paths", ()):
        _paths(pack, value, say)
    _ids(found.get("scope", []), pack.scope, "", say)
    _ids(found.get("decisions", []), pack.adrs, "ADR-", say)
    _gates_of(pack, facts, found, say)
    if "prompts" in facts:
        _told(pack, facts["prompts"][0], say)
    for value in found.get("migrations", ()):
        pack.migrations += _migrations(value, say)
    if "engine" in facts:
        node, asked = facts["engine"][0], plain(_words_of(facts, "engine"))
        if engine := engine_named(_CUT.split(asked)[0].strip()):
            pack.engine = engine
        elif not _nothing(asked):
            say(node.line, f"no engine `{asked}`: the swarm's own runs it")
    if "model" in facts and not _nothing(model := plain(_words_of(facts, "model"))):
        if pack.engine:
            pack.model = _CUT.split(model)[0].strip()
        else:
            say(facts["model"][0].line, f"the model `{model}` goes with an engine, and the header "
                                        "names none: the swarm's own runs it")  # fmt: skip


_WAYS_NEW = re.compile(r"introduc|new|deliver|assign|author|writ|creat|accept|add")
_WORDS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}  # fmt: skip
_ONE_NUMBER = re.compile(r"^(?:prompts?\s*)?((?:[A-Za-z]{1,10}\d{0,3}[-_.])?[A-Za-z]{0,3}\d{0,5}"
                         r"(?:[-_.]?[A-Za-z]|[-_.]\d{1,3})?)$", re.I)  # fmt: skip


def _told(pack: Pack, node: Node, say: Callable[[int, str], None]) -> None:
    """How many prompts the header says there are: `3 (P04-A..P04-C)`, `two`, `P04-A..P04-C`,
    or a list of them. A range of numbers, 3-5, counts nothing."""
    items = [n for n in node.below if n.item]
    keyed = {_name(n.key): n for n in node.below if n.key and not n.item}
    for key in ("count", "total", "number"):
        if key in keyed:
            return _told(pack, keyed[key], say)
    if len(items) == 1 and not items[0].below:
        node = Node(node.line, text=items[0].text)
        items = []
    count = _counted(plain(node.text) or node.count.replace("open", "")) if not items else 0
    if len(items) > 1 and not any(re.search(_RANGE, n.text) and _counted(n.text) for n in items):
        count = len(items)
    elif not items and not count and len(node.below) > 1 and not node.text:
        count = len(node.below)  # {A: Shelves, B: Lending}
    if count:
        pack.told = Named(str(count), node.line)
    elif node.text and not _nothing(node.text):
        say(node.line, f"no number of prompts is understood in “{node.text[:80]}”")


def _counted(text: str) -> int:
    if m := re.match(r"\(?(\d{1,4})\)?(?![\w.-]|\s*(?:\.\.|–|—|-|to\b)\s*\w*\d)", text):
        return int(m[1])
    if m := re.match(r"([a-z]+)\b", text, re.I):
        if n := _WORDS.get(m[1].lower()):
            return n
    whole = _CUT.split(text)[0].strip()
    ends = re.split(_RANGE, whole)
    if len(ends) > 2 and len(ends) % 2 == 0:  # P04-A - P04-C holds hyphens of its own
        half = re.match(r"^(.*?\w)(?:\s+-\s+|\.\.+|…|–|—|\s+(?:to|through)\s+)(\w.*)$", whole)
        ends = [half[1], half[2]] if half else ends
    if len(ends) == 2 and (a := digits_of(ends[0])) and (b := digits_of(ends[1])):
        if a[2] == b[2] and a[1] < b[1] and (a[0] == b[0] or not b[0]):
            return b[1] - a[1] + 1
    each = [x.strip() for x in re.split(r"[,;]|\band\b|&", whole) if x.strip()]
    if len(each) > 1 and all(_ONE_NUMBER.match(x) and (re.search(r"\d", x) or len(x) == 1)
                             for x in each):  # fmt: skip
        return len(each)
    return 0


def _migrations(value: Value, say: Callable[[int, str], None]) -> list[Named]:
    found = []
    for part in _split_at(value.text, r"[,;]|\band\b"):
        name = _CUT.split(plain(part))[0].strip()
        if re.search(r"\d", name) and " " not in name:
            found.append(Named(name, value.line))
    if not found:
        say(value.line, f"no migration is understood in “{value.text[:80]}”")
    return found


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
    clear = (
        m and not _nothing(text) and (inside or not re.match(r"/?\s*[\w&+]|,\s*[\w./-]+$", rest))
    )
    if clear and re.search(r"\w", name):
        pack.repository = name
    elif node.count != "open" and (text or items):
        said = text or ", ".join(items)
        pack.note(node.line, f"the header names no one repository: “{said[:80]}”")


def _split_at(text: str, by: str) -> list[str]:
    """At what matches `by`, but not in brackets or quotes."""
    way = re.compile(by, re.I)
    parts, depth, last = [], 0, 0
    for i, c in _marks(text):
        if i < last:
            continue
        depth += (c in "([{") - (c in ")]}")
        if depth <= 0 and (m := way.match(text, i)):
            parts.append(text[last:i])
            last = max(m.end(), i + 1)
    return [p.strip() for p in [*parts, text[last:]] if p.strip()]


_CUT = re.compile(r"\s+\(|\s*—\s*|\s+–\s+|\s+-\s+|:\s|:$")
_PACK_NUMBER = re.compile(
    r"^(?:the\s+)?(?:[\w-]+\s+){0,3}?(?:packs?|p|#|no\.?)?[\s_#-]{0,2}(?P<n>\d{1,4})(?P<part>-?[a-z]|\.\d{1,2})?"
    r"(?:\s+(?:is\s+|are\s+)?(?:merged|done|complete\w*|closed|passed|first|on|in|at)\b.*)?\.?$",
    re.I,
)


def _called(program: str, number: str, part: str = "") -> str:
    """lumen-04, whether the packs of a series are written 4 or 04."""
    name = f"{int(number):02d}{part}"
    return slug(f"{program}-{name}") if program else name


def _depends(pack: Pack, values: list[Value], say: Callable[[int, str], None]) -> None:
    """`03`, `Pack 03`, `lumen-03 (shelves)`: by the names their packs have here."""

    def add(number: str, part: str = "") -> None:
        pack.depends_on.append(_called(pack.program, number, part))

    for value in values:
        titled = False  # what stands behind a title is more of it
        for part in _split_at(value.text, r"[,;&+]|\band\b|/(?=\s*(?:pack\s*)?\d)"):
            lead = _CUT.split(plain(part))[0].strip().rstrip(".")
            spread = re.fullmatch(rf"\D{{0,24}}?(\d{{1,3}}){_RANGE}\D{{0,24}}?(\d{{1,3}})",
                                  re.split(r"\s+\(|:\s",
                                  plain(part))[0].strip().rstrip("."))  # fmt: skip
            m = _PACK_NUMBER.match(lead)
            if _nothing(lead):
                break
            if spread and int(spread[1]) < int(spread[2]) < int(spread[1]) + MAX_RANGE:
                for n in range(int(spread[1]), int(spread[2]) + 1):
                    add(str(n))
            elif m and (" " not in lead or re.search(r"(?i)pack|^\d", lead)):
                add(m["n"], m["part"] or "")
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


_LIKE_A_PATH = re.compile(r"/|\.\w{1,8}$|\*")


def _paths(pack: Pack, value: Value, say: Callable[[int, str], None]) -> None:
    """`services/reading/ (new)`, `docs/adr/0007-….md`: the path, not the words beside it."""
    text = value.text.strip()
    if re.fullmatch(r"[\w@.()/ -]+\.\w{1,8}", text) and " " in text and "/" in text and not (
            re.search(r"\s(?:and|or|-|–)\s|/\s", text)):  # fmt: skip
        pack.paths.append(Named(text, value.line))  # "docs/Reading Room.md"
        return
    found = 0
    for part in _split_at(text, r"[,;]|\band\b|\s\+\s"):
        part = re.sub(r"^(?:new|create[sd]?|add(?:s|ed)?|edit(?:s|ed)?|modif(?:y|ies|ied)|"
                      r"update[sd]?|"
                      r"touch(?:es)?|extend[sed]*)\b:?\s+(?=\S*[/.*])", "", part,
                      flags=re.I)  # fmt: skip
        tokens = re.findall(r"`([^`]+)`", part) if part.startswith("`") else part.split()
        if not all(_LIKE_A_PATH.search(t) for t in tokens):
            tokens = tokens[:1]  # and words about it
        for token in tokens:
            token = token.rstrip(":")
            if token.startswith("**") and token.endswith("**") and not token.startswith("**/"):
                token = token[2:-2]
            token = token.strip("`\"'")
            alone = " " not in part.strip() or part.strip().startswith("`")
            if _LIKE_A_PATH.search(token) or (alone and re.fullmatch(r"[\w.@-]+", token)):
                pack.paths.append(Named(token, value.line))
                found += 1
    if not found:
        say(value.line, f"no path is understood in “{text[:80]}”")


_ID_AT = re.compile(_ID)
_BARE = re.compile(r"-?(?P<d>(?:(?:19|20)\d\d-(?=\d{3,4}(?!\d)))?\d{1,5}[a-z]?)(?![\w])", re.I)
_ENDS = re.compile(
    r"\s*(?:$|[(\[:;,/&+—–~→-]|\.\.|…|\.(?:\s|$)|(?:to|and|through|thru|bis|except)\b)", re.I
)


def _names(text: str, prefix: str, stem: str = "") -> tuple[list[str], str]:
    """(the IDs a text begins with, ranges written out; what stands behind them). A number
    alone goes with the ID before it (`stem`), or with the prefix of a decision."""
    names: list[str] = []
    text = re.sub(r"^\W*(?=[A-Za-z0-9])", "", text)
    if m := re.match(r"^([a-z]{2,8}-)(\d{1,5})(?![\w-])", text):  # lum-004
        text = m[1].upper() + text[m.end(1) :]
    if m := re.match(r"^((?:[A-Z][A-Z0-9]{0,15}-)+)\{([\d,\s]+)\}", text):  # LUM-{001,002}
        return [f"{m[1]}{n.strip()}" for n in m[2].split(",") if n.strip()], text[m.end() :]
    at, by = 0, ""
    if prefix:
        text = re.sub(r"^(?:adr|decision)s?[\s_#-]*(?=\d)", "", text, flags=re.I)

    def bare(at: int) -> tuple[str, int] | None:
        d = _BARE.match(text, at)
        if not d:
            return None
        digits, over = d["d"], names[-1] if names else stem
        if over:
            head, last = re.match(r"^(.*-)([\d.]+\w*)$", over).groups()  # type: ignore[union-attr]
            if len(digits) == len(last) and (_ENDS.match(text, d.end())):
                return f"{head}{digits}", d.end()
            if names:
                return None
        padded = len(digits) > 2 and not re.fullmatch(r"(?:19|20)\d\d", digits)
        if prefix and (_ENDS.match(text, d.end()) or padded and text[d.end() : d.end() + 1] == " "):
            return f"{prefix}{digits}", d.end()
        return None

    while True:
        m = _ID_AT.match(text, at)
        got = (m[0], m.end()) if m else bare(at)
        if not got:
            break
        name, end = got
        if by == "range":
            between = _between(names[-1], name)
            if not between and re.match(r"-\d", text[at - 1 : at + 1]):
                break  # LUM-12-3: no range, and no ID of ours
            names += between or [name]
        else:
            names.append(name)
        at, by = end, ""
        for kind, way in (("range", _RANGE), ("also", _ALSO)):
            j = re.compile(way, re.I).match(text, at)
            if j and (_ID_AT.match(text, j.end()) or bare(j.end())):
                by, at = kind, j.end()
                break
        if not by:
            break
    return names, text[at:]


def _between(low: str, high: str) -> list[str]:
    """LUM-002 to LUM-005 behind LUM-001."""
    a, b = re.match(r"^(.*?)(\d+)$", low), re.match(r"^(.*?)(\d+)$", high)
    if not a or not b or a[1] != b[1] or not int(a[2]) < int(b[2]) < int(a[2]) + MAX_RANGE:
        return []
    return [f"{a[1]}{n:0{len(a[2])}d}" for n in range(int(a[2]) + 1, int(b[2]) + 1)]


def _in_a_path(text: str, prefix: str) -> list[tuple[str, str]]:
    """docs/adr/0007-lending.md: the ID its name gives, with the zeros it has there."""
    name, title = own_of(text)
    digits = re.match(r"(?:adr[-_]?)?(\d+)(?=\D)", text.rsplit("/", 1)[-1], re.I)
    if digits and (name.startswith("ADR-") or not name and prefix):
        return [(f"ADR-{digits[1]}", title)]
    return [(name, title)] if name else []


def _ids(values: list[Value], into: dict[str, tuple[str, int]], prefix: str,
         say: Callable[[int, str], None]) -> None:  # fmt: skip
    """`ADR-0007 (lending)`, `LUM-001..LUM-005 except LUM-003`: what an entry begins with, not
    what its words speak of."""
    there = {id_key(n) for n in into}
    stem = ""
    for value in values:
        text = re.sub(r"^\"([^\"]*)\"(?=\s*:)", r"\1", value.text.strip())
        found: list[tuple[str, str]] = _in_a_path(text, prefix) if text.endswith(".md") else []
        noted: list[str] = []
        bracketed = False
        for part in _split_at(plain(text), r"[,;]") if not found else ():
            part = re.sub(r"^(?:and|plus)\s+", "", part, flags=re.I)
            names, rest = _names(part, prefix, found[-1][0] if found else stem)
            if not names:
                if found and not bracketed:  # a comma in the title
                    name, title = found[-1]
                    found[-1] = (name, f"{title}, {part}" if title else title)
                elif not found:
                    noted.append(part)
                continue
            while names:
                m = re.match(r"^\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)", rest)
                title, bracketed = (m[1] if m else ""), bool(m)
                after = rest[m.end() :] if m else rest
                more, further = _names(re.sub(r"^\s*(?:and|&|\+|/)\s*", "", after), "",
                names[-1]) if (
                    re.match(r"\s*(?:and\b|&|\+|/)", after)) else ([], "")  # fmt: skip
                if not m and (d := re.match(r"^\s*[:—–-]+\s*(\S.*)$", rest)):
                    title = d[1]
                if out := re.match(r"^\W*(?:except|but not|without)\b(.*)$", rest, re.I):
                    left = {id_key(n) for n in _names(out[1].strip(), "", names[-1])[0]}
                    names, title = [n for n in names if id_key(n) not in left], ""
                elif re.match(r"[^\s,;:.()\[\]—–\"'*_`/&+-]|\((?=\w\))|/(?=\w$)", rest):
                    say(value.line, f"of “{part[:60]}” the ID {names[-1]} is taken")
                found += [(n, title if len(names) == 1 else "") for n in names]
                names, rest = more, further
        if not found or noted:
            say(value.line, f"no ID is understood in “{(', '.join(noted) or text)[:80]}”")
        for name, title in found:
            if id_key(name) not in there:
                there.add(id_key(name))
                title = title or value.fields.get("title", "")
                title = title or (value.said if len(found) == 1 else "")
                into[name] = (_bare(plain(title)).strip(" ."), value.line)
        stem = found[-1][0] if found and re.search(r"-\d+$", found[-1][0]) else stem


_NO_GATE = re.compile(r"\b(?:all|every|each|blocking|must|stays?|same|before|see|from|"
                      r"packs?|gates?|"
                      r"unchanged|existing|inherited|as|is|are|never|the|green)\b|^\d+$",
                      re.I)  # fmt: skip
_GATES_BY = r"[,;+→|·•&>]|->|\b(?:and|then|plus)\b"


def _gates_of(pack: Pack, facts: dict[str, list[Node]], found: dict[str, list[Value]],
              say: Callable[[int, str], None]) -> None:  # fmt: skip
    pack.gates = _gates(found.get("gates", []), say)
    pack.new_gates = _gates(found.get("new_gates", []), say)
    pack.allow_missing_gates = [g.name for g in _gates(found.get("missing_gates", []), say)]
    for node in facts.get("gates", ())[:1]:
        if any(re.search(r"exist|inherit|previous", n.key.lower()) for n in node.below):
            have = {g.name for g in pack.gates}  # the existing ones and the new ones: all
            pack.gates += [g for g in pack.new_gates if g.name not in have]
        many = re.fullmatch(r"([0-9]{1,3})", node.count) or re.match(
            r"([0-9]{1,3})\s*[(:]", node.text
        )
        if many and pack.gates and int(many[1]) != len(pack.gates):
            pack.note(node.line, f"`{node.key}` says {many[1]} gates and names {len(pack.gates)}")


def _gates(values: list[Value], say: Callable[[int, str], None]) -> list[Named]:
    found: dict[str, Named] = {}
    for value in values:
        text = re.sub(r"^\(?\d{1,3}\)?\s*(?:→|->|to)\s*\d{1,3}\s*:\s*", "", value.text.strip())
        if m := re.match(r"^\(?\d{1,3}\)?\s*(?:gates?)?\s*(?:\((.*)\)\s*$|:\s*(.*)$)", text):
            text = m[1] or m[2] or ""
        if m := re.match(r"^\[(.*?)\](.*)$", text):
            text = m[1]
        ticked = re.findall(r"`([^`]+)`", text)
        whole = _CUT.split(plain(text))[0]
        if len(ticked) > 1 and not re.search(r"\w", re.sub(r"`[^`]+`|\band\b|\bthen\b", "", text)):
            parts = ticked
        elif value.entry and not re.search(_GATES_BY, whole):
            parts = [text]
        else:
            parts = _split_at(text, _GATES_BY)
        for part in parts:
            pieces = _CUT.split(plain(part), maxsplit=1)
            name = pieces[0].strip().strip("`*\"'").rstrip(".:").strip()
            if re.fullmatch(r"[\w./@:-]+(?: [\w./@-]+){0,3}", name) and not (
                        _NO_GATE.search(name)
                        and (" " in name or _NO_GATE.fullmatch(name))):  # fmt: skip
                found.setdefault(name, Named(name, value.line))
                if not value.entry and len(parts) > 1 and re.search(r"\)\s*:\s*\w", part):
                    say(value.line, f"of “{part[:80]}” only the gate {name} is taken")
            elif name:
                say(value.line, f"no gate is understood in “{part[:80]}”")
    return list(found.values())
