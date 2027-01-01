"""The entries of a header into facts (lane B, row B9): packs, paths, IDs, gates and counts out
of what a person wrote behind a key. What an entry says of something else, that it is retired,
comes later or is only read, takes nothing: that is a note with its line."""

from __future__ import annotations

import re
from collections.abc import Callable

from .keys import Node, Value, _bare, _name, _split_at, slug
from .markdown import plain
from .model import Named, Pack, id_key
from .outline import digits_of
from .registry import own_of

MAX_RANGE = 100
Say = Callable[[int, str], None]
_ALSO = r"\s*(?:/|&|\+|\band\b)\s*"
_ID = (r"(?:[A-Z][A-Z0-9]{0,15}-){1,4}(?:(?:19|20)\d\d-)?\d{1,5}(?:\.\d{1,3}){0,3}"
       r"(?:-?(?:[A-Z]|[a-z]|bis|ter)(?![\w-])|\.[a-z](?!\w))?(?!\w)")  # fmt: skip
_RANGE = r"\s*(?:\.\.+|…|–|—|-|\bto\b|\bthrough\b|\bthru\b|\buntil\b|\bup\s+to\b|\bbis\b|~|→|->)\s*"
_ID_AT = re.compile(_ID)
_LIKE_A_PATH = re.compile(r"/|\.\w{1,8}$|\*")
_TITLES = ("title", "text", "statement", "rule", "summary", "description")
_CUT = re.compile(r"\s+\(|\s*—\s*|\s+–\s+|\s+-\s+|:\s|:$|\s*←")

# below a fact's key: what the words of a key further in make of it. None: nothing
_AWAY_KEYS = (r"retire|remov|supersed|drop|\bnot|exclud|reject|^out|inactive|defer|withdr|later|"
              r"future|forbid|deny|never")  # fmt: skip
_BELOW: dict[str, tuple[tuple[str, str | None], ...]] = {
    "gates": ((r"advis|option|informat|manual|night|non.?block|" + _AWAY_KEYS, None),
              (r"^(?:count|total|number)$", None),
              (r"introduc|new|added", "new_gates"), (r"open|before|start", "old_gates"),
              (r"stack|close|cumulative|^all$|active|gates|list|names|existing|inherit|previous|"
               r"block|requir", "gates")),
    "new_gates": ((r"^(?:count|total|number)$|" + _AWAY_KEYS, None),),
    "missing_gates": (),
    "scope": ((_AWAY_KEYS + r"|^(?:count|total|number)$", None),
              (r"introduc|new|activ|scope|enforc|existing|inherit|ids|list|keep|kept", "scope")),
    "decisions": ((_AWAY_KEYS + r"|^(?:count|total|number)$", None),
                  (r"referenc|existing|honou?r|use|rel(?:y|ied)|scope|respect|kept|keep|inherit",
                   "scope"), (r"introduc|new|deliver|assign|ids|list|accept", "decisions")),
    "paths": ((r"\bread|^(?:count|total|number|max.*)$|" + _AWAY_KEYS, None),
              (r"creat|new|modif|edit|touch|allow|writ|chang|add|updat|delet|paths|files|list|"
               r"exist|includ", "paths")),
    "depends": ((r"^(?:title|reason|why|note|notes|status|description|summary)$|block|servic|infra|"
                 r"librar|tool|packag|system|runtime|" + _AWAY_KEYS, None),
                (r"extern", "others"),  # of another series, or no pack at all
                (r"pack|^id$|number|intern|hard|soft|on$|list|merged|name|requir|option",
                 "depends")),
}  # fmt: skip


def _is_one(fact: str, key: str, below: bool) -> bool:
    """Whether a key below a fact's is itself an entry: `ADR-0007: Lending`, `services/x/: the
    API`, `lint: make lint`; else it names a group of them."""
    if fact in ("scope", "decisions"):
        return bool(_ID_AT.match(key) or fact == "decisions" and re.match(r"\d", key))
    if fact == "paths":
        return bool(_LIKE_A_PATH.search(key))
    if fact == "depends":
        return bool(re.search(r"\d", key))
    return not below  # a gate


def values(node: Node, fact: str, into: dict[str, list[Value]]) -> None:
    """The values of a fact, those below a word like `introduced:` with the fact it means."""
    if node.text and not nothing(node.text):
        into.setdefault(fact, []).append(Value(node.text, node.line, node.said, entry=False,
                                                last=node.until()))  # fmt: skip
    for one in node.below:
        if one.item:
            if one.key:  # {pack: 03} in a list
                into.setdefault(fact, []).append(_with_fields(one, [one]))
            elif one.keyed() or any(x.key for x in one.below):
                into.setdefault(fact, []).append(_with_fields(one, one.below))
            elif one.below and not one.text:
                values(one, fact, into)
            elif one.text and not nothing(one.text):
                into.setdefault(fact, []).append(Value(one.text, one.line, one.said,
                                                       last=one.until()))  # fmt: skip
            continue
        name = one.key.strip().lower()
        means = next(((f,) for way, f in _BELOW.get(fact, ()) if re.search(way, name)), None)
        if _is_one(fact, one.key, bool(one.below)) and not (
                means and not means[0] and "gate" in fact):  # fmt: skip
            about = _with_fields(one, one.below) if one.below and not one.text else None
            said = one.text or about and about.said or one.said  # LUM-004: and below it title: …
            into.setdefault(fact, []).append(Value(one.key, one.line, said, {"title": one.text}))
            continue
        if means is None or means[0]:
            values(one, means[0] or fact if means else fact, into)  # a group: backend, lending
        else:
            into.setdefault("away", []).append(
                Value(f"{one.key}: {one.raw or ', '.join(n.text for n in one.below)}", one.line)
            )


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


def nothing(text: str) -> bool:
    if _WORDS_FIRST.match(text.strip()):  # no book is lent twice (LUM-004)
        return False
    return bool(_NOTHING.match(plain(text).strip() or text.strip()))


# --- what an entry says against itself ----------------------------------------------------------

_END = r"(?=$|[\s]*[,;.)]|\s+(?:by|in|with|since|as|on|from|here|now|until|to)\b)"
_AWAY = re.compile(
    r"^\W*(?:now\s+|since\s+\S+\s+|already\s+|is\s+|are\s+)?"
    rf"((?:retired|superseded|withdrawn|removed|dropped|obsolete|deprecated|inactive){_END}|"
    r"no longer in force\b|out of scope\b|not (?:in|part of|for) (?:this|scope)\b|"
    r"not (?:in scope|yet|enforced|active)\b|"
    r"(?:deferred|postponed|moved|left)(?= (?:to|for|until)\b)|"
    r"deferred$|excluded\b)", re.I)  # fmt: skip
_AWAY_PATH = re.compile(
    r"^\W*((?:do not|don't|never|not to be) (?:touch|change|edit|modify)\w*|not touched|untouched|"
    r"read[- ]?only|only read|for reading|reference only|out of scope|excluded|forbidden|"
    r"off limits|deferred)\b", re.I)  # fmt: skip
_AWAY_STATE = re.compile(r"^(?:retired|superseded|withdrawn|removed|dropped|obsolete|deprecated|"
                         r"inactive|deferred|excluded|rejected|read[-_ ]?only|read|ro|none|no|off|"
                         r"disabled|forbidden|not[-_ ].*)$", re.I)  # fmt: skip


def _state_away(value: Value) -> str:
    for key in ("status", "state", "mode", "access", "blocking", "required"):
        said = value.fields.get(key, "")
        if said and _AWAY_STATE.match(said) and key not in ("blocking", "required"):
            return said
    return ""


# --- packs --------------------------------------------------------------------------------------

_PACK_NUMBER = re.compile(
    r"^(?:the\s+)?(?:[\w-]+\s+){0,3}?(?:packs?|p|#|no\.?)?[\s_#-]{0,2}(?P<n>\d{1,4})(?P<part>-?[a-z]|\.\d{1,2})?"
    r"(?:\s+(?:is\s+|are\s+)?(?:merged|done|complete\w*|closed|passed|first|on|in|at)\b.*)?\.?$",
    re.I,
)
_A_PACK = re.compile(r"\bpacks?[\s_#-]{0,2}(?P<n>\d{1,4})(?P<part>-?[A-Za-z]|\.\d{1,2})?(?=$|\W)"
                     r"(?P<rest>.*)$", re.I)  # fmt: skip
_OPPOSITE = re.compile(
    r"\b(?:unlocks?|unblocks?|blocks?|before|enables?|precedes?|next|followed by|feeds?|parallel|"
    r"independent(?:ly)?|no dependenc\w+|not?|without|except|leads? to|prepares?|"
    r"(?:used|needed|required|consumed|continued) by|supersedes?|replaces?)\b", re.I)  # fmt: skip
_AFTER = re.compile(r"\b(?:not before|after|needs?|requires?|depends? on|builds? on|follows?|"
                    r"continues)\b", re.I)  # fmt: skip


def called(program: str, number: str, part: str = "") -> str:
    """lumen-04, whether the packs of a series are written 4 or 04."""
    name = f"{int(number):02d}{part}"
    return slug(f"{program}-{name}") if program else name


def depends(pack: Pack, values: list[Value], say: Say, sure: bool = True) -> list[str]:
    """`03`, `Pack 03`, `lumen-03 (shelves)`: by the names their packs have here. `sure`: the
    key speaks of packs alone, so a word without a number is the name of one."""
    found: list[str] = []

    def add(number: str, part: str = "") -> None:
        found.append(called(pack.program, number, part))

    for value in values:
        text = re.sub(r"^\[[ xX]\]\s+", "", value.text.strip())
        text = re.sub(r",?\s+(?:which|that|whose|who)\b.*$", "", text)  # which itself needs Pack 01
        if gone := _state_away(value):
            say(value.line, f"“{value.text[:60]}” is {gone}: not taken")
            continue
        titled = False  # what stands behind a title is more of it
        away = False  # unlocks Pack 05 and 06
        for part in _split_at(text, r"[,;&+]|\band\b|\bor\b|/(?=\s*(?:pack\s*)?\d)"):
            shown = plain(_bare(part))
            shown = re.sub(r"(?i)^\d+ packs?:\s*(?=\d)", "", shown)  # 3 packs: 01, 02
            shown = re.sub(r"(?i)(\d[a-z]?)\s+of\s+(?:the\s+)?\d+\b", r"\1", shown)  # 03 of 12
            before = re.split(r"\d|\(", shown)[0]
            if _AFTER.search(before):
                away = False
            elif m := _OPPOSITE.search(before):
                away = True
            if away:
                say(value.line, f"“{shown[:60]}” is no pack to wait for")
                continue
            shown = re.sub(r"^.{0,40}?\bnot before\s+", "", shown, flags=re.I)
            lead = _CUT.split(shown)[0].strip().rstrip(".")
            spread = re.fullmatch(rf"\D{{0,24}}?(\d{{1,3}}){_RANGE}\D{{0,24}}?(\d{{1,3}})",
                                  re.split(r"\s+\(|:\s", shown)[0].strip().rstrip("."))  # fmt: skip
            m = _PACK_NUMBER.match(lead)
            named = _A_PACK.search(lead)
            whose = re.match(rf"^({_ID})(?!\w)", lead)
            if nothing(lead):
                break
            if every := re.match(r"(?i)^(?:all|every)\b.*?(?:(?:up )?to|through|until)\s+"
                                 r"(?:pack\s+)?0*(\d{1,3})$", lead):  # fmt: skip
                for n in range(1, int(every[1]) + 1):
                    add(str(n))
            elif pack.number and re.match(r"(?i)^(?:all|every)\b.*\b(?:previous|earlier|before|"
                                          r"prior)\b", lead):  # fmt: skip
                for n in range(1, pack.number):
                    add(str(n))
            elif spread and int(spread[1]) < int(spread[2]) < int(spread[1]) + MAX_RANGE:
                for n in range(int(spread[1]), int(spread[2]) + 1):
                    add(str(n))
            elif p := re.fullmatch(r"P0*(\d{1,3})-[A-Za-z]\d?", lead):  # a prompt of that pack
                add(p[1])
            elif whose and slug(whose[1].split("-")[0]) != pack.program and (
                    re.search(r"-0*\d{3,}|^(?:ADR|INV)-", whose[1])):  # fmt: skip
                say(value.line, f"{whose[1]} is no pack: it says nothing about the order")
            elif (
                m
                and pack.number
                and int(m["n"]) > pack.number
                and re.search(rf"(?i)pack\s*\d+\s*/\s*0*{m['n']}\b", text)
            ):  # Pack 03/12
                continue
            elif m and (" " not in lead or re.search(r"(?i)pack|^\d", lead)):
                add(m["n"], m["part"] or "")
            elif named:
                add(named["n"], named["part"] or "")
                titled = True
            elif not titled and re.fullmatch(r"[A-Za-z][\w.-]*(?:/[\w.-]+)*" if sure
                                             else r"[a-z]+(?:-[a-z]+)*-\d\d", lead):  # fmt: skip
                name = slug(re.sub(r"\.(?:md|markdown)$", "", lead.rsplit("/", 1)[-1]))
                found.append(name)
            elif not titled:
                say(value.line, f"no pack is understood in “{part[:80]}”")
            titled = titled or bool(_CUT.search(shown))
            titled = titled or bool(m) and not re.fullmatch(r"[\W\d]*|.*pack\W*\d+\w?", lead, re.I)
    return list(dict.fromkeys(found))


# --- paths --------------------------------------------------------------------------------------

_DOES = re.compile(r"^(?:new|create[sd]?|add(?:s|ed)?|edit(?:s|ed)?|modif(?:y|ies|ied)|update[sd]?|"
                   r"touch(?:es)?|extend[sed]*|plus|only|also)\b:?\s+(?=\S)", re.I)  # fmt: skip
_WITHIN = re.compile(r"(?:^|\s)(?:in|under|below|within|inside|at|of)\s+(?=\S*/)", re.I)
_BUT = re.compile(r"\s*[,(]?\s*\b(?:except(?: for)?|excluding|but not|without|minus|not)\b[:\s]+"
                  r"(?=\S*[/.*])", re.I)  # fmt: skip


def paths(pack: Pack, value: Value, say: Say) -> None:
    """`services/reading/ (new)`, `docs/adr/0007-….md`: the path, not the words beside it."""
    text = value.text.strip()
    if text.startswith("!"):
        say(value.line, f"{text[1:]} is left out")
        return
    if re.fullmatch(r"[\w@.()/ -]+\.\w{1,8}", text) and " " in text and "/" in text and not (
            re.search(r"\s(?:and|or|-|–)\s|/\s", text)):  # fmt: skip
        pack.paths.append(Named(text, value.line))  # "docs/Reading Room.md"
        return
    if but := _BUT.search(text):
        say(value.line, f"{text[but.end() :].strip(' )').split(') ')[0]} is left out")
        text = text[: but.start()]
    if gone := _state_away(value):
        say(value.line, f"{text} is {gone}: not taken")
        return
    text = re.sub(r"\{[^{}]*\}", lambda m: re.sub(r"\s+", "", m[0]), text)  # {api.py, store.py}
    found = 0
    words = False  # behind a dash stand words about it, and maybe another path
    for part in _split_at(text, r"[,;]|\b(?:and(?:/or)?|plus)\b|\s\+\s|\s(?:→|->|=>)\s"):
        if re.match(r"(?i)\s*(?:but\s+)?(?:no|not|nothing|never|without|none)\b", part):
            say(value.line, f"“{part.strip()[:80]}” names no path that is touched")
            found += 1
            continue
        part = _DOES.sub("", part)
        if inside := _WITHIN.search(part):
            before = part[: inside.start()].split()
            if not before or not _LIKE_A_PATH.search(before[0]):
                part = part[inside.end() :]
        tokens = re.findall(r"`([^`]+)`", part) if part.startswith("`") else part.split()
        if not all(_LIKE_A_PATH.search(t) for t in tokens):
            tokens = tokens[:1]  # and words about it
        what = plain(part)
        after = re.search(r"\s\(|\s*—\s*|\s+[–-]\s+", what)
        for token in tokens:
            token = token.rstrip(":")
            if token.startswith("**") and token.endswith("**") and not token.startswith("**/"):
                token = token[2:-2]
            token = token.strip("`\"'“”")
            alone = " " not in part.strip() or part.strip().startswith("`")
            if "/" in token if words else _LIKE_A_PATH.search(token) or (
                    alone and re.fullmatch(r"[\w.@-]+", token)):  # fmt: skip
                if re.fullmatch(r"new|gone|deleted|renamed|updated", token):
                    continue
                if after and (gone := _AWAY_PATH.match(what[after.start() :])):
                    say(value.line, f"{token} is not taken: “{gone[1].lower()}”")
                else:
                    pack.paths.append(Named(token, value.line))
                found += 1
        words = words or bool(after and not what.rstrip().endswith(")"))
    if not found:
        say(value.line, f"no path is understood in “{text[:80]}”")


# --- IDs ----------------------------------------------------------------------------------------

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
        if not d or re.match(r"\d{4}-\d\d-\d\d(?!\d)", text[at:]):  # a date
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


# at least two words, and then the ID in brackets
_WORDS_FIRST = re.compile(rf"^\W*([^\W\d][^()\[\]:]*\s[^()\[\]:]*?)\s*[(\[]\s*{_ID}\s*[)\]]\W*$")
_EXCEPT = r"(?:except(?:ing|\s+for)?|excluding|excl\.|minus|without|but\s+not|not|other\s+than|" \
          r"apart\s+from)"  # fmt: skip
_BUT_FOR = re.compile(rf"^\W*(?:and\s+|but\s+)?{_EXCEPT}\b\s*:?\s*(.*)$", re.I)
_LEFT_OUT = re.compile(rf"^\W*((?:{_ID}|[\d\s,&]|and\b)+?)\s+(?:is\s+|are\s+)?(?:excluded|"
                       r"left out|omitted|out of scope|not in scope)\W*$", re.I)  # fmt: skip
# 2 (ADR-0007, ADR-0008), 1 — ADR-0007
_COUNTED = re.compile(rf"^\(?\d{{1,3}}\)?\s*(?:new\s+)?(?:[A-Za-z]+\s*)?(?:[(:—–=-]|->|→)\s*"
                      rf"(?={_ID}|\d{{4}}(?!-\d\d))")  # fmt: skip


def _begun(text: str) -> str:
    """Without a count or the name of a group before the first ID: `Lending: LUM-004`, `all
    inherited (LUM-001..LUM-003) + LUM-004`, `3 (LUM-001, LUM-002)`."""
    if m := _COUNTED.match(text):
        rest = text[m.end() :]
        return rest.replace(")", "", 1) if rest.count(")") > rest.count("(") else rest
    if _ID_AT.match(re.sub(r"^\W+", "", text)):
        return text
    m = re.match(rf"^[\w*`][^,;()\d]{{1,60}}?(?P<by>\s*[:—–]|\s\()\s*(?={_ID})", text)
    if not m:
        return text
    rest = text[m.end() :]
    return rest.replace(")", "", 1) if m["by"].strip() == "(" else rest


# what a header says of an ID's state is no word of its meaning
_STATE = re.compile(
    r"was|is|are|as|already|still|now|here|all|the|a|an|this|and|with|first|fully|partly|partially|"
    r"newly|introduced|defined|carried|inherited|forward|over|activ(?:e|ated|ates)|new|existing|"
    r"unchanged|extended|amended|updated|enforced|re-?enforced|enforcement|kept|binding|binds?|"
    r"bound|"
    r"appl(?:y|ies)|force|scope|accepted|proposed|draft|pending|tb[ad]|todo|to|be|written|assigned|"
    r"n/?a|none|unknown|placeholder|reserved|above|below|mandatory|critical|required|earlier|"
    r"previous|later|since|missing|open|blocking|blocks|must|holds?|re-?affirmed|affirmed|"
    r"confirmed|locked|frozen|non-?negotiable|negotiable|non|stays?|remains?|green|red|full|own|"
    r"in|from|by|of|see|per|at|until|for|v?\d[\w.]*|p\d|owner|status|state", re.I)  # fmt: skip
# where it is written or done: "full text in the registry", "see docs/PLAN.md"
_PLACE = re.compile(
    r"(?:in|from|by|of|see|per|at|since|until|for|as of|with)\s+(?:(?:the|this|our|its|global|"
    r"earlier|previous|later|own|[A-Z]{2,8})\s+){0,2}(?:(?:packs?|prompts?|phase|series|"
    r"repo(?:sitory)?|registry|"
    r"header|adrs?|invariants?|decisions?|rules?|catalog(?:ue)?|text|title|file|list|ci|"
    r"[a-z]{1,12}-?\d+[a-z]?)(?:\s+#?[\dA-Z][\w.-]{0,9})?(?![\w-])|"
    r"\S{1,100}[/.]\w{1,60})", re.I)  # fmt: skip


_NO_WORDS_YET = re.compile(
    r"\W*(?:and|or|to|through|introduc\w*|defin\w*|activ\w*|enforc\w*|carried|inherit\w*|exten\w*|"
    r"amend\w*|updat\w*|re-?affirm\w*|new|existing|holds?|appl\w*|binds?|from|in|by|of|see|per|at|"
    r"until|for|as|is|are|was|were|with|added|stays?|remains?)\b", re.I)  # fmt: skip


def is_state(said: str) -> bool:
    """Whether a remark is made of words about the state of an ID and of places alone."""
    at, said = 0, said[:400]
    while at < len(said):
        if not (said[at].isalnum()):
            at += 1
        elif m := _PLACE.match(said, at) or re.compile(r"[\w/-]+(?:\.\d+)*").match(said, at):
            if m.re is not _PLACE and not _STATE.fullmatch(m[0]):
                if re.fullmatch(r"(?:full|own)\s+", said[max(at - 5, 0) : at], re.I) and (
                        m[0].lower() in ("text", "title")):  # fmt: skip
                    at = m.end()
                    continue
                return False
            at = m.end()
        else:
            at += 1
    return True


def ids(values: list[Value], into: dict[str, tuple[str, int]], prefix: str, say: Say
        ) -> list[Value]:  # fmt: skip
    """`ADR-0007 (lending)`, `LUM-001..LUM-005 except LUM-003`: what an entry begins with, not
    what its words speak of. -> the entries that name none"""
    there = {id_key(n) for n in into}
    stem = ""
    without: list[Value] = []
    for value in values:
        text = re.sub(r"^\"([^\"]*)\"(?=\s*:)", r"\1", value.text.strip())
        found: list[tuple[str, str]] = _in_a_path(text, prefix) if text.endswith(".md") else []
        noted: list[str] = []
        out: set[str] = set()
        behind = _WORDS_FIRST.match(plain(text))  # a book is lent once (LUM-004)
        text = _begun(plain(text))
        if prefix and not value.entry and re.fullmatch(r"\(?\d{1,2}\)?", text):
            say(value.line, f"“{value.text}” says how many, and not which")
            continue
        open_title = False  # behind LUM-003 — a lost book answers 404, 410
        grows = False  # and what follows a comma is more of it
        for part in _split_at(text, r"[,;]") if not found else ():
            part = re.sub(r"^(?:and|plus)\s+", "", part, flags=re.I)
            if found and not open_title and (m := _BUT_FOR.match(part)) and (
                    gone := _names(m[1], "", found[-1][0])[0]):  # fmt: skip
                out |= {id_key(n) for n in gone}
                continue
            padded = re.match(r"0\d{3}(?!\d)", part)
            names, rest = _names(part, prefix if not open_title or padded else "",
                                 "" if open_title else found[-1][0] if found else stem)  # fmt: skip
            if not names:
                if found and grows:  # a comma in the title
                    name, title = found[-1]
                    found[-1] = (name, f"{title}, {part}" if title else title)
                elif not found:
                    noted.append(part)
                continue
            while names:
                m = re.match(r"^\s*[(\[]([^()\[\]]*(?:\([^()]*\)[^()]*)*)[)\]]", rest)
                title = m[1] if m else ""
                after = rest[m.end() :] if m else rest
                inside = re.match(r"^\s*[\])]\s*(\w.*)$", rest)  # [LUM-004] a book is lent once
                more, further = [], ""
                if m2 := re.match(r"\s*(?:and\b|&|\+|/)\s*", after):
                    more, further = _names(after[m2.end() :], "", names[-1])
                if not m and (d := re.match(r"^\s*[\])]?\s*[:—–=|-]+\s*(\S.*)$", rest) or inside):
                    title, open_title, grows = d[1], True, True
                elif d := re.match(r"^\s*[:—–=|-]+\s*(\S.*)$", after):
                    open_title, grows = True, is_state(title)  # LUM-004 (active): a book …
                    if _AWAY.match(d[1]) or grows and not _AWAY.match(title):
                        title = d[1]
                elif value.entry and not m and not more and re.match(  # - LUM-004 a book is …
                        r"\s+[^\W\d_]\S*\s+\S", rest) and not (
                        is_state(rest) or _AWAY.match(rest.strip()) or _BUT_FOR.match(rest)
                        or _NO_WORDS_YET.match(rest)):  # fmt: skip
                    title, open_title, grows = rest.strip(), True, True
                but = _BUT_FOR.match(title or rest)
                left = _names(but[1], "", names[-1])[0] if but else []
                if not left and title and (lo := _LEFT_OUT.match(title)):
                    left = [n for x in re.split(r"[,&\s]|and", lo[1]) if x.strip()
                            for n in _names(x.strip(), "", names[-1])[0]]  # fmt: skip
                if left:
                    out |= {id_key(n) for n in left}
                    title = ""
                elif re.match(r"[^\s,;:.()\[\]—–\"'*_`/&+-]|\((?=\w\))|/(?=\w$)", rest):
                    say(value.line, f"of “{part[:60]}” the ID {names[-1]} is taken")
                found += [(n, title if len(names) == 1 else "") for n in names]
                names, rest = more, further
        if not found:
            without.append(value)
        if found and noted:
            say(value.line, f"no ID is understood in “{(', '.join(noted) or text)[:80]}”")
        if out:
            shown = ", ".join(n for n, _ in found if id_key(n) in out)
            say(value.line, f"left out: {shown}" if shown else "what is left out is not there")
        away = _state_away(value)
        if behind and len(found) == 1 and not found[0][1] and not is_state(behind[1]):
            found = [(found[0][0], behind[1])]
        for name, title in found:
            said = title or (value.said if len(found) == 1 else "")
            if id_key(name) in out:
                continue
            if gone := (_AWAY.match(title) or _AWAY.match(said)):
                say(value.line, f"{name} is not taken: “{gone[1].lower()}”")
            elif away:
                say(value.line, f"{name} is not taken: “{away.lower()}”")
            elif id_key(name) not in there:
                there.add(id_key(name))
                title = title or value.fields.get("title", "") or said
                into[name] = (_bare(plain(title)).strip(" ."), value.line)
        stem = found[-1][0] if found and re.search(r"-\d+$", found[-1][0]) else stem
    return without


# --- gates --------------------------------------------------------------------------------------

_NO_GATE = re.compile(r"\b(?:all|every|each|blocking|must|stays?|same|before|see|from|"
                      r"packs?|gates?|"
                      r"unchanged|existing|inherited|as|is|are|never|the|green)\b|^\d+$",
                      re.I)  # fmt: skip
_A_SENTENCE = re.compile(r"\b(?:pass(?:es|ed|ing)?|required?|errors?|no|not|should|manual(?:ly)?|"
                         r"humans?|approv\w+|by|with|without|at least|need(?:s|ed)?|only)\b",
                         re.I)  # fmt: skip
_GATES_BY = r"[,;+→|·•&>]|->|\s/\s|\b(?:and|then|plus)\b"
_IS_NEW = re.compile(r"^(?:\(?new\)?|\[new\]|\+)\s*:?\s+(?=\S)", re.I)


def gates(values: list[Value], say: Say) -> tuple[list[Named], list[Value]]:
    """(the gates, the texts that are sentences and name none)"""
    found: dict[str, Named] = {}
    without: list[Value] = []
    for value in values:
        text = re.sub(r"^\(?\d{1,3}\)?\s*(?:→|->|to)\s*\d{1,3}\s*:\s*", "", value.text.strip())
        text = re.sub(r"^\(\d{1,3}\)\s*:?\s*(?=\w)", "", text)
        if m := re.match(r"^\(?\d{1,3}\)?\s*(?:gates?)?\s*(?:\((.*)\)\s*$|(?::|\s[—–-])\s*(.*)$)",
                         text):  # fmt: skip
            text = m[1] or m[2] or ""
        if m := re.match(r"^\[(.*?)\](.*)$", text):
            text = m[1]
        if gone := _state_away(value):
            say(value.line, f"the gate {text} is not taken: “{gone.lower()}”")
            continue
        ticked = re.findall(r"`([^`]+)`", text)
        whole = _CUT.split(_IS_NEW.sub("", plain(text)))[0]
        if len(ticked) > 1 and not re.search(r"\w", re.sub(r"`[^`]+`|\band\b|\bthen\b", "", text)):
            parts = ticked
        elif re.fullmatch(r"[a-z][a-z-]*(?:\s*/\s*[a-z][a-z-]*)+", text):  # lint/typecheck/unit
            parts = text.split("/")
        elif value.entry and not re.search(_GATES_BY, whole):
            parts = [text]
        else:
            parts = _split_at(text, _GATES_BY)
        taken = 0
        for part in parts:
            shown = re.sub(r"\s*[\[(]new[\])]\s*$", "", _IS_NEW.sub("", plain(part)), flags=re.I)
            pieces = _CUT.split(shown, maxsplit=1)
            name = pieces[0].strip().strip("`*\"'“”").rstrip(".:").strip()
            about = pieces[1] if len(pieces) > 1 else value.said
            gone = _AWAY.match(about)
            if re.fullmatch(r"[\w./@:-]+(?: [\w./@-]+){0,3}", name) and not (
                        _NO_GATE.search(name)
                        and (" " in name or _NO_GATE.fullmatch(name))) and not (
                        " " in name and _A_SENTENCE.search(name)):  # fmt: skip
                taken += 1
                if gone:
                    say(value.line, f"the gate {name} is not taken: “{gone[1].lower()}”")
                    continue
                found.setdefault(name, Named(name, value.line))
                if not value.entry and len(parts) > 1 and re.search(r"\)\s*:\s*\w", part):
                    say(value.line, f"of “{part[:80]}” only the gate {name} is taken")
            elif name and (len(parts) > 1 or " " not in name):
                say(value.line, f"no gate is understood in “{part[:80]}”")
        if not taken and " " in plain(text).strip():
            without.append(value)
    return list(found.values()), without


# --- how many prompts, which migrations ----------------------------------------------------------

_WORDS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}  # fmt: skip
_ONE_NUMBER = re.compile(r"^(?:prompts?\s*)?((?:[A-Za-z]{1,10}\d{0,3}[-_.])?[A-Za-z]{0,3}\d{0,5}"
                         r"(?:[-_.]?[A-Za-z]|[-_.]\d{1,3})?)$", re.I)  # fmt: skip
# one prompt = one PR, 1 per PR: that counts nothing
_EACH = re.compile(r"^\(?(?:\d+|[a-z]+)\)?\s*(?:prompts?\s*)?(?:=|→|->|per\b|each\b|a (?:pr|day|"
                   r"session|branch)\b|(?:pr|pull request|branch|session|task|commit)\b)",
                   re.I)  # fmt: skip


def told(pack: Pack, node: Node, say: Say) -> None:
    """How many prompts the header says there are: `3 (P04-A..P04-C)`, `two`, `P04-A..P04-C`,
    or a list of them. A range of numbers, 3-5, counts nothing."""
    items = [n for n in node.below if n.item]
    keyed = {_name(n.key): n for n in node.below if n.key and not n.item}
    for key in ("count", "total", "number"):
        if key in keyed:
            return told(pack, keyed[key], say)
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
    elif node.text and not nothing(node.text):
        say(node.line, f"no number of prompts is understood in “{node.text[:80]}”")


def _counted(text: str) -> int:
    if _EACH.match(text):
        m = re.search(r"\b(\d{1,3})\s+(?:in (?:all|total)|total|prompts\b)", text, re.I)
        return int(m[1]) if m else 0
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
        if re.fullmatch(r"0*[2-9]|[1-9]\d+", ends[0].strip()):  # 2-3 prompts: somebody's guess
            return 0
        if a[2] == b[2] and a[1] < b[1] and (a[0] == b[0] or not b[0]):
            return b[1] - a[1] + 1
    each = [x.strip() for x in re.split(r"[,;]|\band\b|&", whole) if x.strip()]
    if len(each) > 1 and all(_ONE_NUMBER.match(x) and (re.search(r"\d", x) or len(x) == 1)
                             for x in each):  # fmt: skip
        return len(each)
    return 0


def migrations(value: Value, say: Say) -> list[Named]:
    found = []
    for part in _split_at(value.text, r"[,;]|\band\b"):
        name = _CUT.split(plain(part))[0].strip()
        if re.search(r"\d", name) and " " not in name:
            found.append(Named(name, value.line))
    if not found:
        say(value.line, f"no migration is understood in “{value.text[:80]}”")
    return found
