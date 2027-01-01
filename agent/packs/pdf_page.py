"""What stands on the pages of a PDF: each letter with its place, its size and its font, the
boxes that are drawn, and the tags a program left there (lane B, row B13)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import count
from typing import Any

from .pdf_file import _END, MAX_DEEP, File, Name, NoPdf, Page, Ref, Stream, Word, parse

Matrix = tuple[float, float, float, float, float, float]
ONE: Matrix = (1, 0, 0, 1, 0, 0)
UNREAD = "\ufffd"  # a letter whose font does not say what it is
MAX_LETTERS = 3_000_000

# the widths of the letters 32 to 126 in the two fonts that a file may name and not describe
_SANS = (
    "278278355556556889667191333333389584278333278278556556556556556556556556556556278278"
    "584584584556999667667722722667611778722278500667556833722778667778722667611722667944"
    "667667611278278278469556333556556500556556278556556222222500222833556556556556333500"
    "278556500722500500500334260334584"
)
_SERIF = (
    "250333408500500833778180333333500564250333250278500500500500500500500500500500278278"
    "564564564444921722667667722611556722722333389722611889722722556722667556611722722944"
    "722722611333278333469500333444500444500444333500500278278500278778500500500500333389"
    "278500500722500500444480200480541"
)
_ACCENTS = {
    "acute": "\u0301", "grave": "\u0300", "circumflex": "\u0302", "dieresis": "\u0308",
    "tilde": "\u0303", "ring": "\u030a", "cedilla": "\u0327", "caron": "\u030c",
    "ogonek": "\u0328", "breve": "\u0306", "macron": "\u0304", "dotaccent": "\u0307",
    "hungarumlaut": "\u030b",
}  # fmt: skip
# names of letters that Unicode calls otherwise
_LETTERS = dict(zip(
    "zero one two three four five six seven eight nine space exclam quotedbl numbersign dollar "
    "percent ampersand quotesingle parenleft parenright asterisk plus comma hyphen period slash "
    "colon semicolon less equal greater question at bracketleft backslash bracketright asciicircum "
    "underscore grave braceleft bar braceright asciitilde quoteleft quoteright quotedblleft "
    "quotedblright quotesinglbase quotedblbase guilsinglleft guilsinglright guillemotleft "
    "guillemotright endash emdash bullet ellipsis periodcentered section paragraph dagger "
    "daggerdbl degree copyright registered trademark Euro sterling yen cent mu multiply divide "
    "plusminus minus notequal lessequal greaterequal approxequal infinity arrowleft arrowup "
    "arrowright arrowdown arrowboth arrowdblright arrowdblleft arrowdblboth openbullet circle "
    "filledbox ae AE oe OE oslash Oslash germandbls dotlessi lslash Lslash eth Eth thorn Thorn "
    "fi fl ff ffi ffl nbspace sfthyphen onehalf onequarter threequarters logicalnot "
    "exclamdown questiondown perthousand fraction checkmark".split(),
    [*"0123456789 !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~‘’“”‚„‹›«»–—•…·§¶†‡°©®™€£¥¢µ×÷±−≠≤≥≈∞"
     "←↑→↓↔⇒⇐⇔◦○■æÆœŒøØßıłŁðÐþÞ", "fi", "fl", "ff", "ffi", "ffl", " ", "\u00ad", *"½¼¾¬¡¿‰⁄✓"],
    strict=True))  # fmt: skip


@dataclass(slots=True)
class Letter:
    """One letter, or what one sign of the font stands for. The page's top is y 0."""

    text: str
    x0: float
    x1: float
    y: float  # of the line it stands on
    size: float
    font: Font
    mark: int = -1  # the number of its tag on this page
    slant: bool = False  # drawn aslant, where the font has no italics


@dataclass(slots=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float
    filled: bool
    straight: bool


@dataclass
class Seen:
    """What stands on one page."""

    wide: float
    high: float
    letters: list[Letter] = field(default_factory=list)
    boxes: list[Box] = field(default_factory=list)
    images: int = 0
    turned: int = 0  # letters that do not stand upright
    tags: dict[int, tuple[tuple[str, int], ...]] = field(default_factory=dict)


# --- fonts ------------------------------------------------------------------------------------


def _by_name(name: str) -> str:
    """The letter of a glyph's name: `Aacute`, `uni20AC`, `f_i`."""
    base = name.split(".")[0] or name
    if len(base) == 1 or base in _LETTERS:
        return _LETTERS.get(base, base)
    if m := re.fullmatch(r"uni((?:[0-9A-F]{4})+)", base):
        return "".join(chr(int(m[1][i : i + 4], 16)) for i in range(0, len(m[1]), 4))
    if (m := re.fullmatch(r"u([0-9A-F]{4,6})", base)) and int(m[1], 16) < 0x110000:
        return chr(int(m[1], 16))
    if "_" in base:
        return "".join(map(_by_name, base.split("_")))
    if base[1:] in _ACCENTS:
        return unicodedata.normalize("NFC", base[0] + _ACCENTS[base[1:]])
    return UNREAD


def _utf16(data: bytes) -> str:
    return data.decode("utf-16-be", "replace") if len(data) > 1 else data.decode("latin-1")


def _unicode_of(data: bytes) -> tuple[dict[int, str], set[int]]:
    """A font's own table from its codes to letters, and how many bytes its codes have."""
    found: dict[int, str] = {}
    sizes: set[int] = set()
    held: list[Any] = []
    at = 0
    while True:
        one, at = parse(data, at, refs=False)
        if one is _END:
            return found, sizes
        if not isinstance(one, Word):
            held.append(one)
            continue
        if one == b"endcodespacerange":
            sizes |= {len(x) for x in held if isinstance(x, bytes) and x}
        elif one == b"endbfchar":
            for code, to in zip(held[::2], held[1::2], strict=False):
                if isinstance(code, bytes) and isinstance(to, bytes):
                    found[int.from_bytes(code)] = _utf16(to)
        elif one == b"endbfrange":
            for low, high, to in zip(held[::3], held[1::3], held[2::3], strict=False):
                if not isinstance(low, bytes) or not isinstance(high, bytes):
                    continue
                first, last = int.from_bytes(low), int.from_bytes(high)
                for i in range(min(last - first + 1, 65536)):
                    if isinstance(to, list):
                        if i < len(to) and isinstance(to[i], bytes):
                            found[first + i] = _utf16(to[i])
                    elif isinstance(to, bytes) and to:
                        text = _utf16(to)
                        if text and ord(text[-1]) + i < 0x110000:
                            found[first + i] = text[:-1] + chr(ord(text[-1]) + i)
        held = []


class Font:
    """What is needed of a font: its letters, their widths and how it looks."""

    def __init__(self, file: File, head: dict[str, Any]) -> None:
        self.file = file
        kind = file.get(head.get("Subtype"))
        self.long = kind == "Type0"
        under = (
            file.dict((file.list(head.get("DescendantFonts")) or [None])[0]) if self.long else head
        )
        about = file.dict(under.get("FontDescriptor"))
        name = file.get(head.get("BaseFont")) or file.get(about.get("FontName")) or ""
        self.name = re.sub(r"^[A-Z]{6}\+", "", str(name))
        flags = file.get(about.get("Flags"))
        flags = flags if isinstance(flags, int) else 0
        weight = file.get(about.get("FontWeight"))
        angle = file.get(about.get("ItalicAngle"))
        self.bold = bool(re.search(r"(?i)bold|black|heavy|demi|extrabd|[-,]bd\b|CMBX", self.name)
                         or flags & 1 << 18
                         or isinstance(weight, int | float) and weight >= 600)  # fmt: skip
        self.italic = bool(re.search(r"(?i)italic|oblique|slanted|CMTI|CMSL", self.name)
                           or isinstance(angle, int | float) and angle != 0)  # fmt: skip
        matrix = file.list(head.get("FontMatrix")) if kind == "Type3" else []
        self.scale = abs(matrix[0]) if matrix and isinstance(matrix[0], int | float) else 0.001
        self.widths: dict[int, float] = {}
        self.usual = 1000.0 if self.long else 0.0
        self._read_widths(head, under, about)
        table = file.get(head.get("ToUnicode"))
        self.letters, sizes = (
            _unicode_of(file.read(table)) if isinstance(table, Stream) else ({}, set())
        )
        self.wide = 2 if self.long else 1
        if self.long and sizes and max(sizes) == 1:
            self.wide = 1
        self.direct = self.long and "UTF16" in str(file.get(head.get("Encoding")))
        if not self.long:
            self._encoding(file.get(head.get("Encoding")))
        self.mono = bool(re.search(r"(?i)mono|courier|consol|menlo|inconsolata|source ?code|"
                                   r"fira ?code|typewriter|cmtt|lucida ?console|hack\b|monaco",
                                   self.name)
                         or flags & 1 or self._one_width())  # fmt: skip

    def _one_width(self) -> bool:
        """Whether an i is as wide as an m."""
        narrow = {
            round(self.widths.get(c, self.usual)) for c, t in self.letters.items() if t in "il.,"
        }
        broad = {
            round(self.widths.get(c, self.usual)) for c, t in self.letters.items() if t in "mwMW"
        }
        return len(narrow) == 1 and narrow == broad and narrow != {0}

    def _read_widths(
        self, head: dict[str, Any], under: dict[str, Any], about: dict[str, Any]
    ) -> None:
        file = self.file
        if not self.long:
            first = file.get(head.get("FirstChar"))
            widths = [file.get(w) for w in file.list(head.get("Widths"))]
            if widths and isinstance(first, int):
                self.widths = {first + i: w for i, w in enumerate(widths)
                               if isinstance(w, int | float)}  # fmt: skip
                missing = file.get(about.get("MissingWidth"))
                self.usual = missing if isinstance(missing, int | float) else 0.0
                return
            if re.search(r"(?i)courier|mono", self.name):
                self.usual = 600.0
                return
            table = _SERIF if re.search(r"(?i)times|serif|roman", self.name) else _SANS
            self.widths = {32 + i: int(table[3 * i : 3 * i + 3]) * (1.05 if self.bold else 1.0)
                           for i in range(len(table) // 3)}  # fmt: skip
            self.widths |= {0x95: 350, 0x97: 1000, 0x85: 1000, 0x92: 278, 0xB7: 278}
            self.usual = 556.0
            return
        usual = file.get(under.get("DW"))
        self.usual = float(usual) if isinstance(usual, int | float) else 1000.0
        entries = [file.get(one) for one in file.list(under.get("W"))]
        i = 0
        while i + 1 < len(entries):
            first, then = entries[i], entries[i + 1]
            if not isinstance(first, int):
                i += 1
            elif isinstance(then, list):
                for n, w in enumerate(map(file.get, then)):
                    if isinstance(w, int | float):
                        self.widths[first + n] = w
                i += 2
            else:
                wide = entries[i + 2] if i + 2 < len(entries) else None
                if isinstance(then, int) and isinstance(wide, int | float):
                    self.widths |= dict.fromkeys(range(first, min(then, first + 65535) + 1), wide)
                i += 3

    def _encoding(self, given: Any) -> None:
        """The letters of a font with codes of one byte, where its own table does not say them."""
        about = given if isinstance(given, dict) else {}
        base = given if isinstance(given, Name) else self.file.get(about.get("BaseEncoding"))
        codec = "mac_roman" if base == "MacRomanEncoding" else "cp1252"
        named = (
            bool(base) or bool(about) or not re.search(r"(?i)symbol|dingbat|wingding", self.name)
        )
        found = {}
        for code in range(32, 256) if named else ():
            found[code] = bytes([code]).decode(codec, "replace")
        code = 0
        for one in map(self.file.get, self.file.list(about.get("Differences"))):
            if isinstance(one, int):
                code = one
            elif isinstance(one, Name):
                if (letter := _by_name(one)) != UNREAD or code not in found:
                    found[code] = letter
                code += 1
        self.letters = found | self.letters

    def of(self, data: bytes) -> Iterator[tuple[str, float, bool]]:
        """(the letter, its width, whether it is the one-byte space) of each code of a string."""
        for i in range(0, len(data), self.wide):
            part = data[i : i + self.wide]
            code = int.from_bytes(part)
            text = _utf16(part) if self.direct else self.letters.get(code, UNREAD)
            yield text, self.widths.get(code, self.usual) * self.scale, part == b" "


# --- a page -------------------------------------------------------------------------------------


def _times(a: Matrix, b: Matrix) -> Matrix:
    """First a, then b."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
            a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4],
            a[4] * b[1] + a[5] * b[3] + b[5])  # fmt: skip


def _at(m: Matrix, x: float, y: float) -> tuple[float, float]:
    return x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]


@dataclass
class _State:
    place: Matrix = ONE
    font: Font | None = None
    size: float = 0
    between: float = 0  # after each letter
    words: float = 0  # after each space
    stretch: float = 1
    leading: float = 0
    rise: float = 0
    mode: int = 0


class Reader:
    """Goes through what a page draws."""

    def __init__(self, file: File) -> None:
        self.file = file
        self.fonts: dict[int, Font] = {}
        self.many = 0

    def page(self, page: Page) -> Seen:
        x0, y0, x1, y1 = page.box
        wide, high = x1 - x0, y1 - y0
        place: Matrix = (1, 0, 0, -1, -x0, y1)
        if page.turned == 90:
            place, wide, high = (0, 1, 1, 0, -y0, -x0), high, wide
        elif page.turned == 180:
            place = (-1, 0, 0, 1, x1, -y0)
        elif page.turned == 270:
            place, wide, high = (0, -1, -1, 0, y1, x1), high, wide
        seen = Seen(wide, high)
        self._draw(self.file.contents(page), page.resources, _State(place), seen, 0)
        return seen

    def _font(self, resources: dict[str, Any], name: Any) -> Font | None:
        head = self.file.dict(self.file.dict(resources.get("Font")).get(str(name)))
        if not head:
            return None
        if id(head) not in self.fonts:
            self.fonts[id(head)] = Font(self.file, head)
        return self.fonts[id(head)]

    def _draw(
        self, data: bytes, resources: dict[str, Any], now: _State, seen: Seen, deep: int
    ) -> None:
        file = self.file
        kept: list[_State] = []
        marks: list[tuple[int, list[str] | None, bool]] = []  # (tag, what it says instead, header)
        text = line = ONE
        path: list[tuple[float, float]] = []
        straight = True
        held: list[Any] = []
        at = 0

        def show(said: bytes) -> None:
            nonlocal text
            if now.font is None:
                return
            mark = next((m for m, _, _ in reversed(marks) if m >= 0), -1)
            instead = next((i for _, i, _ in reversed(marks) if i is not None), None)
            hidden = any(h for _, _, h in marks)
            for letter, width, space in now.font.of(said):
                step = (width * now.size + now.between + (now.words if space else 0)) * now.stretch
                if instead is not None:
                    letter = instead.pop() if instead else ""
                whole = _times(
                    (now.size * now.stretch, 0, 0, now.size, 0, now.rise), _times(text, now.place)
                )
                a, b = _at(whole, 0, 0), _at(whole, width, 0)
                upright = (
                    abs(b[1] - a[1]) <= abs(b[0] - a[0]) * 0.02 and b[0] >= a[0] and whole[3] < 0
                )
                size = abs(whole[3]) if upright else max(map(abs, whole[:4]))
                self.many += 1
                if self.many > MAX_LETTERS:
                    raise NoPdf(f"it has more than {MAX_LETTERS} letters")
                if letter and not hidden and size > 0.5:
                    if upright:
                        slant = abs(whole[2]) > 0.1 * size
                        one = Letter(letter, a[0], b[0], a[1], size, now.font, mark, slant)
                        seen.letters.append(one)
                    elif letter.strip():
                        seen.turned += 1
                text = _times((1, 0, 0, 1, step, 0), text)

        def painted(filled: bool) -> None:
            nonlocal path, straight
            if path:
                xs, ys = [p[0] for p in path], [p[1] for p in path]
                seen.boxes.append(Box(min(xs), min(ys), max(xs), max(ys), filled, straight))
            path, straight = [], True

        while True:
            one, at = parse(data, at, refs=False)
            if one is _END:
                return
            if not isinstance(one, Word):
                held.append(one)
                if len(held) > 512:
                    del held[:256]
                continue
            op, args = bytes(one), held
            held = []
            n = [a for a in args if isinstance(a, int | float)]
            if op in (b"Tj", b"'", b'"'):
                if op != b"Tj":
                    line = text = _times((1, 0, 0, 1, 0, -now.leading), line)
                if op == b'"' and len(n) == 2:
                    now.words, now.between = n
                if args and isinstance(args[-1], bytes):
                    show(args[-1])
            elif op == b"TJ":
                for part in args[-1] if args and isinstance(args[-1], list) else ():
                    if isinstance(part, bytes):
                        show(part)
                    elif isinstance(part, int | float):
                        text = _times((1, 0, 0, 1, -part / 1000 * now.size * now.stretch, 0), text)
            elif op == b"Tf" and len(args) >= 2 and n:
                now.font, now.size = self._font(resources, args[-2]), n[-1]
            elif op == b"Tm" and len(n) == 6:
                line = text = (n[0], n[1], n[2], n[3], n[4], n[5])
            elif op in (b"Td", b"TD") and len(n) == 2:
                line = text = _times((1, 0, 0, 1, n[0], n[1]), line)
                now.leading = -n[1] if op == b"TD" else now.leading
            elif op == b"T*":
                line = text = _times((1, 0, 0, 1, 0, -now.leading), line)
            elif op == b"BT":
                line = text = ONE
            elif op == b"Tc" and n:
                now.between = n[0]
            elif op == b"Tw" and n:
                now.words = n[0]
            elif op == b"Tz" and n:
                now.stretch = n[0] / 100
            elif op == b"TL" and n:
                now.leading = n[0]
            elif op == b"Ts" and n:
                now.rise = n[0]
            elif op == b"Tr" and n:
                now.mode = int(n[0])
            elif op == b"q":
                if len(kept) < 1000:
                    kept.append(_State(**{k: getattr(now, k) for k in now.__dataclass_fields__}))
            elif op == b"Q":
                now = kept.pop() if kept else now
            elif op == b"cm" and len(n) == 6:
                now.place = _times((n[0], n[1], n[2], n[3], n[4], n[5]), now.place)
            elif op == b"gs":
                head = file.dict(
                    file.dict(resources.get("ExtGState")).get(str(args[-1] if args else ""))
                )
                own = file.list(head.get("Font"))
                if len(own) == 2 and isinstance(size := file.get(own[1]), int | float):
                    about = file.dict(own[0])
                    now.font = self.fonts.setdefault(id(about), Font(file, about))
                    now.size = size
            elif op == b"re" and len(n) == 4:
                x, y, w, h = n
                path += [
                    _at(now.place, *p) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
                ]
            elif op in (b"m", b"l") and len(n) == 2:
                path.append(_at(now.place, n[0], n[1]))
            elif op in (b"c", b"v", b"y") and len(n) >= 4:
                path.append(_at(now.place, n[-2], n[-1]))
                straight = False
            elif op in (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"):
                painted(True)
            elif op in (b"S", b"s"):
                painted(False)
            elif op == b"n":
                path, straight = [], True
            elif op in (b"BDC", b"BMC"):
                marks.append(self._mark(args, resources))
            elif op == b"EMC":
                if marks:
                    marks.pop()
            elif op == b"BI":
                at = _after_image(data, at)
                seen.images += 1
            elif op == b"Do" and args:
                drawn = file.get(file.dict(resources.get("XObject")).get(str(args[-1])))
                if not isinstance(drawn, Stream):
                    continue
                if file.get(drawn.head.get("Subtype")) == "Image":
                    seen.images += 1
                elif deep < 12:
                    under = [x for x in map(file.get, file.list(drawn.head.get("Matrix")))
                             if isinstance(x, int | float)]  # fmt: skip
                    place = now.place
                    if len(under) == 6:
                        place = _times(
                            (under[0], under[1], under[2], under[3], under[4], under[5]), place
                        )
                    inner = file.dict(drawn.head.get("Resources")) or resources
                    self._draw(file.read(drawn), inner, _State(place), seen, deep + 1)

    def _mark(
        self, args: list[Any], resources: dict[str, Any]
    ) -> tuple[int, list[str] | None, bool]:
        file = self.file
        about = args[-1] if args else None
        if isinstance(about, Name):
            about = file.dict(resources.get("Properties")).get(str(about))
        about = file.dict(about)
        mark, instead = file.get(about.get("MCID")), file.get(about.get("ActualText"))
        said = None
        if isinstance(instead, bytes):
            said = [instead[2:].decode("utf-16-be", "replace") if instead[:2] == b"\xfe\xff"
                    else instead.decode("latin-1")]  # fmt: skip
        header = (
            bool(args) and args[0] == "Artifact" and file.get(about.get("Type")) == "Pagination"
        )
        return mark if isinstance(mark, int) else -1, said, header


def _after_image(data: bytes, at: int) -> int:
    """Behind an image that stands in the text of a page."""
    m = re.compile(rb"\bID[\0\t\n\f\r ]").search(data, at)
    end = re.compile(rb"[\0\t\n\f\r ]EI(?=[\0\t\n\f\r ]|$)").search(data, m.end() if m else at)
    return end.end() if end else len(data)


# --- the tags --------------------------------------------------------------------------------


def tags(file: File) -> dict[tuple[int, int], tuple[tuple[str, int], ...]]:
    """(the page's object, the number of the mark) -> what it is in, from the outside in, each
    with a number of its own: (("H2", 7),), (("L", 8), ("LI", 9), ("LBody", 10))."""
    root = file.dict(file.trailer.get("Root"))
    tree = file.dict(root.get("StructTreeRoot"))
    roles = {k: str(file.get(v)) for k, v in file.dict(tree.get("RoleMap")).items()}
    found: dict[tuple[int, int], tuple[tuple[str, int], ...]] = {}
    numbers = count(1)
    todo: list[tuple[Any, tuple[tuple[str, int], ...], int, int]] = [(tree.get("K"), (), -1, 0)]
    seen: set[Any] = set()
    while todo:
        one, path, page, deep = todo.pop()
        if isinstance(one, Ref):
            if one in seen:
                continue
            seen.add(one)
        one = file.get(one)
        if isinstance(one, int) and not isinstance(one, bool):
            found.setdefault((page, one), path)
        elif isinstance(one, list) and deep < MAX_DEEP:
            todo += [(kid, path, page, deep + 1) for kid in reversed(one)]
        elif isinstance(one, dict) and deep < MAX_DEEP:
            own = one.get("Pg")
            page = own.number if isinstance(own, Ref) else page
            if "MCID" in one:
                todo.append((one["MCID"], path, page, deep + 1))
            elif "K" in one:
                name = str(file.get(one.get("S")) or "")
                for _ in range(5):
                    name = roles.get(name, name)
                todo.append((one["K"], (*path, (name, next(numbers))), page, deep + 1))
    return found


def pages(data: bytes) -> list[Seen]:
    """The pages of a PDF. `NoPdf` says why one cannot be read."""
    file = File(data)
    reader, found = Reader(file), []
    known = tags(file)
    for page in file.pages():
        seen = reader.page(page)
        if page.ref:
            seen.tags = {m: path for (p, m), path in known.items() if p == page.ref.number}
        found.append(seen)
    return found
