"""The files a prompt says may be touched (lane B, row B11): the paths at the head of each
item or sentence, and none that is only an example, a model to follow, or forbidden."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from .blocks import Line
from .markdown import CODE, ITEM
from .model import Named

_EXTENSIONS = (
    "py|pyi|js|jsx|ts|tsx|mjs|cjs|json|jsonc|json5|toml|yaml|yml|md|mdx|rst|txt|html|css|scss|sass|"
    "less|svg|png|jpg|jpeg|gif|ico|webp|woff2?|sql|sh|bash|ps1|bat|go|mod|sum|rs|java|kt|kts|swift|"
    "c|h|cc|cpp|hpp|rb|php|ex|exs|erl|clj|scala|cs|fs|vue|svelte|astro|proto|graphql|gql|tf|tfvars|"
    "hcl|rego|ini|cfg|conf|env|lock|xml|csv|tsv|ipynb|dart|lua|r|jl|zig|nix|gradle|properties|plist|"
    "j2|jinja|tmpl|tpl|example|sample|service|timer|snap|prisma|mk|map|pdf"
)
_FILE = re.compile(
    rf"(?:.*[\w)\]*}}>-])?\.(?:{_EXTENSIONS})|(?:Docker|Container|Make|Proc|Just|Tilt|Caddy|"
    rf"Vagrant|"
    r"Jenkins|Gem|Rake|Pip|Brew|Earth)file(?:\.[\w-]+)?|\.[a-z][\w-]*(?:\.[\w-]+)*|"
    r"(?:LICENSE|LICENCE|NOTICE|README|CHANGELOG|CODEOWNERS|VERSION|CONTRIBUTING|AUTHORS)", re.I
)  # fmt: skip
_ROOTS = re.compile(
    r"^(?:src|app|apps|lib|libs|packages?|tests?|docs?|scripts?|deploy|infra|services?|api|web|db|"
    r"migrations|agent|conventions|config|public|cmd|internal|pkg|server|client|components|tools)/"
)
# not before it: nothing that is touched
_FORBIDS = re.compile(
    r"\b(?:do(?:es)? not|don[’']?t|must not|may not|can ?not|never|not|no other|forbidden|"
    r"off[ -]limits|out of (?:scope|bounds)|except(?: for)?|under no circumstances|hands off|"
    r"nothing (?:else|in|under|outside|from)|"
    r"(?:leave|keep)s?\b.{0,80}\b(?:alone|as (?:it is|they are)|unchanged|"
    r"untouched))\b"
    r"|^\W*(?:leave|read|see|look (?:at|into)|open|study|for reference|reference|context)\b"
    r"(?!\s*(?:and|/)\s*(?:write|change|edit))", re.I)  # fmt: skip
# behind it in the same item: it is read, and not touched
_ONLY_READ = re.compile(
    r"\bread[ -]only\b|\bfor reference\b|\breference only\b|\b(?:do|must|may) not (?:be )?"
    r"(?:touch|chang|edit|modif)\w*|\b(?:unchanged|untouched|not (?:to be )?(?:touched|changed|"
    r"edited|modified))\b|^\W*(?:read|reference)\W*$|\bdon[’']?t (?:touch|change|edit)\b",
    re.I,
)
# right behind the paths: `harbour/` is off limits
_SHUT = re.compile(
    r"^\W{0,3}\s*(?:(?:is|are|stays?|remains?)\s+|[—–:(-]+\s*)(?:strictly\s+|completely\s+)?"
    r"(?:off[ -]limits|out of (?:bounds|scope)|hands off|forbidden|not allowed|no[ -]go|frozen|"
    r"protected|as (?:it is|they are)|(?:left )?alone|unchanged|untouched)\b|^\W*(?:❌|🚫|⛔|✗)",
    re.I)  # fmt: skip
# what follows a path and names another one
_REMARK = re.compile(
    r"\s(?:—|–|-|→|->|#)\s|:\s|\s\(|,?\s(?:like|see|as in|modell?ed on|similar to|follow(?:ing|s)?|"
    r"uses?|using|imports?|calls?|based on|mirrors?|where|which|that|because|so that|from)\s", re.I
)  # fmt: skip
_ASKED = re.compile(r"\b(?:allowed|may|touch|edit|change|modify|writ\w+)\b", re.I)
_NO = re.compile(r"\W*(?:no|never|n|not allowed|forbidden|read|read[ -]only)\W*|\s*[❌🚫⛔✗✘]\s*",
                 re.I)  # fmt: skip
_OUTSIDE = re.compile(r"\b(?:not|never|nothing|no files?|don[’']?t|"
                      r"anything)\b.*?\boutside(?: of)?\b",
                      re.I)  # fmt: skip
_SENTENCE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z*\"“`\ue000])|;\s+")
_HELD = re.compile("\ue000(\\d+)\ue001")
_BARE = re.compile(r"[\w.@*{}\[\]<>()/…+$~-]*[/.][\w.@*{}\[\]<>()/…+$~-]*|\b[A-Z]\w+\b")


@dataclass
class _Unit:
    at: int
    text: str
    kind: str  # item, row, text, code


def _units(lines: Iterable[Line]) -> Iterator[_Unit]:
    """Paragraphs, and items of a list with what goes on below them."""
    unit: _Unit | None = None
    for line in lines:
        text = line.text
        if not text.strip():
            if unit:
                yield unit
            unit = None
            continue
        kind = ("code" if line.code is not None else "row" if text.lstrip()[0] == "|"
                else "item" if ITEM.match(text) else "")  # fmt: skip
        if unit and not kind and unit.kind in ("item", "text"):
            # - lock/api.py, and below it, not indented: Do not touch harbour/.
            new = re.match(r"[A-Z][a-z]", text) and re.search(r"[`/)]$|\.\w{1,5}$", unit.text)
            unit.text += ("; " if new else " ") + text.strip()
            continue
        if unit:
            yield unit
        m = ITEM.match(text)
        unit = _Unit(line.at, m[1] if m and kind == "item" else text.strip(), kind or "text")
    if unit:
        yield unit


def files(lines: list[Line], heading: bool) -> Iterator[Named]:
    """The paths that may be touched. `heading`: the part has one, and goes on below its list."""
    shut = False  # below "Do not touch:"
    column = -1
    away: set[int] = set()
    asked: list[int] = []  # Allowed? yes, no
    listed = False
    for unit in _units(lines):
        if unit.kind == "row":
            cells = [c.strip() for c in unit.text.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            if column < 0:
                column, away = _columns(cells)
                asked = [i for i, c in enumerate(cells) if i != column and _ASKED.search(c)]
                if column >= 0:
                    continue
                column = 0
            others = [c for i, c in enumerate(cells) if i != column and i not in away]
            no = any(_NO.fullmatch(cells[i]) for i in asked if i < len(cells))
            if column < len(cells) and not no and not any(
                    _ONLY_READ.search(c) or _SHUT.match(f": {c}") for c in others):  # fmt: skip
                yield from (Named(n, unit.at) for n in _paths(cells[column]))
            continue
        column = -1
        label = bool(re.search(r":[*_]*$", unit.text))
        forbidden = _FORBIDS.search(unit.text)
        if label and unit.kind != "code":
            shut, listed = bool(forbidden) or bool(_ONLY_READ.search(unit.text)), False
            continue
        if unit.kind == "text":
            shut = False
            if listed and not re.match(r"\W*(?:you may|also|and|plus)\b", unit.text, re.I):
                if not heading:
                    return  # below a label only its list, not the text after it
                continue
        listed = listed or unit.kind == "item"
        if not shut:
            yield from (Named(n, unit.at) for n in _of(unit.text))


def _columns(cells: list[str]) -> tuple[int, set[int]]:
    """(the column of the paths, those of files that stay as they are); -1: this is no head."""
    plain = [re.sub(r"[*_`]", "", c).strip().lower() for c in cells]
    shut = {i for i, c in enumerate(plain) if re.search(r"\b(?:not|read|forbidden|never)\b", c)}
    found = [i for i, c in enumerate(plain) if i not in shut and re.search(
        r"\b(?:files?|paths?|modules?|where|location|allowed|touch|create|modify)\b", c)
        and not _paths(c)]  # fmt: skip
    return (found[0] if found else -1), shut


def _of(text: str) -> Iterator[str]:
    """The paths that one item or paragraph lets a prompt touch."""
    names: list[str] = []

    def take(m: re.Match) -> str:
        names.append(m[2].strip())
        return f"\ue000{len(names) - 1}\ue001"

    text = CODE.sub(take, re.sub("[\ue000\ue001]", "", text))
    for said in _SENTENCE.split(text):
        if re.match(r"\W*[❌🚫⛔✗✘]", said):
            continue
        if m := _OUTSIDE.search(said):
            yield from _named(said[m.end() :], names)
            continue
        first = _first(said, names)
        m = _FORBIDS.search(said)
        if m and (first < 0 or m.start() < first):
            only = re.search(r"\b(?:only|but)\b", said[m.end() :], re.I)
            if only:
                yield from _named(said[m.end() + only.end() :], names)
            continue
        if first >= 0 and (_ONLY_READ.search(said[first:])
                           or _SHUT.match(said[_end(said, first, names) :])):  # fmt: skip
            continue
        if m:
            said = said[: m.start()]
        if first >= 0 and (r := _REMARK.search(said, _end(said, first, names))):
            rest = said[r.end() :] if re.fullmatch(r"\s\(", r[0]) else ""
            behind = rest.split(")", 1)[1] if ")" in rest else ""  # `a.py` (new), `b.py`
            said = said[: r.start()] + (behind if re.match(r"\s*(?:,|and\b|&)", behind) else "")
        yield from _named(said, names)


def _first(said: str, names: list[str]) -> int:
    """Where the first path of a sentence stands; -1: there is none."""
    found = [m.start() for m in _HELD.finditer(said) if is_path(names[int(m[1])], True)]
    found += [m.start() for m in _BARE.finditer(said) if is_path(m[0].strip(".,;:"), False)]
    return min(found, default=-1)


def _end(said: str, first: int, names: list[str]) -> int:
    """Behind the run of paths that begins there: `a.py`, `b.py` and `c.py`."""
    at = first
    while m := re.compile("(?:\ue000\\d+\ue001|[^\\s,:;]+)").match(said, at):
        at = m.end()
        gap = re.compile(r"\s*(?:,\s*(?:and|or)?|and|or|&|\+|/)\s*(?=\S)").match(said, at)
        if not gap or _first(said[gap.end() : gap.end() + 200], names) != 0:
            break
        at = gap.end()
    return at


def _named(said: str, names: list[str]) -> Iterator[str]:
    for m in re.finditer(f"{_HELD.pattern}|{_BARE.pattern}", said):
        name = names[int(m[1])] if m[1] else m[0].strip(".,;:") if m[0][0] != "." \
            else m[0].rstrip(".,;:")  # fmt: skip
        if is_path(name, bool(m[1])):
            yield name


def _paths(cell: str) -> list[str]:
    return list(_of(cell))


def is_path(name: str, marked: bool) -> bool:
    """Whether a word is a path of a repository. `marked`: it stands between back ticks."""
    last = name.rstrip("/").rsplit("/", 1)[-1]
    if not name or "::" in name or re.match(r"https?:|www\.|[-~$]|\.\.?$", name) or " /" in name:
        return False
    if " " in name and not (marked and re.fullmatch(r"[\w][\w ./()@-]*\.\w{1,8}", name)):
        return False
    if not re.fullmatch(r"[\w .@*{}\[\]<>()/…+$~,-]+", name) or name.endswith("()"):
        return False
    if "/" not in name:
        return bool(_FILE.fullmatch(name)) and (marked or not re.fullmatch(r"(?:README|VERSION|"
                                                r"NOTICE|AUTHORS|LICEN[SC]E)", name))  # fmt: skip
    if name.startswith("/") and not _FILE.fullmatch(last):
        return False  # /api/berths
    if name.endswith("/") or _FILE.fullmatch(last) or "*" in name:
        return bool(re.search(r"\w|\*", name))
    return marked or bool(_ROOTS.match(name)) or name.count("/") > 1
