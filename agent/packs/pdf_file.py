"""What is in a PDF file: its objects, its streams and its pages (lane B, row B13).

Of the Python library alone: no image of this repository holds a program that reads PDFs, and
none has to be added to it. It reads what a program prints (Chrome, Word, Google Docs,
LibreOffice, LaTeX, ReportLab); a file that is locked or damaged is refused in plain words. The
objects are found one after the other from the top, so that a broken table of contents (`xref`)
does no harm.
"""

from __future__ import annotations

import base64
import re
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, NamedTuple

MAX_FILE = 64 << 20
MAX_TEXT = 256 << 20  # all its streams together, unpacked
MAX_PAGES = 2000
MAX_DEEP = 60
_SPACE = b"\0\t\n\f\r "
_ENDS = b"()<>[]{}/%" + _SPACE
_NUMBER = re.compile(rb"[+-]*(?:\d+\.?\d*|\.\d+)")
_WORD = re.compile(rb"[^()<>\[\]{}/%\0\t\n\f\r ]+")
_BLANK = re.compile(rb"(?:[\0\t\n\f\r ]+|%[^\r\n]*)*")
_REF = re.compile(
    rb"(\d{1,10})[\0\t\n\f\r ]+(\d{1,5})[\0\t\n\f\r ]+R(?![^()<>\[\]{}/%\0\t\n\f\r ])"
)
_OBJECT = re.compile(rb"(?<!\d)(\d{1,10})[\0\t\n\f\r ]+(\d{1,5})[\0\t\n\f\r ]+obj\b")


class NoPdf(Exception):
    """Why a file cannot be read, in plain words."""


class Name(str):
    """/Type"""


class Ref(NamedTuple):
    number: int
    generation: int


class Word(bytes):
    """An operator, or a word that should not be there."""


@dataclass
class Stream:
    head: dict[str, Any]
    raw: bytes


_END = Word(b"")


# --- objects ----------------------------------------------------------------------------------


def _text(data: bytes, at: int) -> tuple[bytes, int]:
    """A string in round brackets; `at`: behind the first."""
    found, deep = bytearray(), 1
    while at < len(data):
        c = data[at]
        at += 1
        if c == 0x5C:  # \
            if m := re.compile(rb"[0-7]{1,3}").match(data, at):
                found.append(int(m[0], 8) & 255)
                at = m.end()
                continue
            n = data[at : at + 1]
            at += 1
            if n == b"\r" and data[at : at + 1] == b"\n":
                at += 1
            elif n not in b"\r\n":
                found += {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(n, n)
            continue
        if c == 0x28:
            deep += 1
        elif c == 0x29:
            deep -= 1
            if not deep:
                break
        found.append(c)
    return bytes(found), at


def parse(data: bytes, at: int, refs: bool = True, deep: int = 0) -> tuple[Any, int]:
    """The object at `at`, and where the next begins. `_END` at the end."""
    at = _BLANK.match(data, at).end()  # type: ignore[union-attr]
    if at >= len(data) or deep > MAX_DEEP:
        return _END, len(data)
    c = data[at]
    if c == 0x2F:  # /
        m = _WORD.match(data, at + 1)
        name = re.sub(rb"#([0-9A-Fa-f]{2})", lambda x: bytes([int(x[1], 16)]), m[0] if m else b"")
        return Name(name.decode("latin-1")), m.end() if m else at + 1
    if c == 0x28:
        return _text(data, at + 1)
    if data[at : at + 2] == b"<<":
        return _dict(data, at + 2, refs, deep)
    if c == 0x3C:
        end = data.find(b">", at)
        end = len(data) if end < 0 else end
        digits = re.sub(rb"[^0-9A-Fa-f]", b"", data[at + 1 : end])
        return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode()), end + 1
    if c == 0x5B:
        found, at = [], at + 1
        while True:
            one, at = parse(data, at, refs, deep + 1)
            if one is _END or one == b"]" and isinstance(one, Word):
                return found, at
            found.append(one)
    if c in b"]{})" or data[at : at + 2] == b">>":
        size = 2 if c == 0x3E else 1
        return Word(data[at : at + size]), at + size
    if refs and 0x30 <= c <= 0x39 and (m := _REF.match(data, at)):
        return Ref(int(m[1]), int(m[2])), m.end()
    if m := _NUMBER.match(data, at):
        number = re.sub(rb"^[+-]*(?=[+-])|\+", b"", m[0])
        return (float(number) if b"." in number else int(number)), m.end()
    if not (m := _WORD.match(data, at)):
        return Word(data[at : at + 1]), at + 1
    word = m[0]
    fixed = {b"true": True, b"false": False, b"null": None}
    return (fixed[word] if word in fixed else Word(word)), m.end()


def _dict(data: bytes, at: int, refs: bool, deep: int) -> tuple[dict[str, Any], int]:
    found: dict[str, Any] = {}
    while True:
        key, at = parse(data, at, refs, deep + 1)
        if key is _END or isinstance(key, Word):
            if key in (b">>", b""):
                return found, at
            continue
        if not isinstance(key, Name):
            continue
        value, after = parse(data, at, refs, deep + 1)
        if isinstance(value, Word):  # /Key >>
            if value in (b">>", b""):
                return found, after
            at = after
            continue
        found[str(key)] = value
        at = after


# --- what a stream holds ------------------------------------------------------------------------


def _lzw(data: bytes, early: int, limit: int) -> bytes:
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    found, size, width, held, bits, last = [], 0, 9, 0, 0, b""
    for byte in data:
        held, bits = held << 8 | byte, bits + 8
        while bits >= width:
            code = held >> (bits - width) & (1 << width) - 1
            bits -= width
            held &= (1 << bits) - 1
            if code == 256:
                del table[258:]
                width, last = 9, b""
                continue
            if code == 257 or code > len(table):
                return b"".join(found)
            one = table[code] if code < len(table) else last + last[:1]
            found.append(one)
            size += len(one)
            if size > limit:
                raise NoPdf("what it holds is too much to unpack")
            if last:
                table.append(last + one[:1])
            last = one
            width = min(12, max(9, (len(table) + early).bit_length()))
    return b"".join(found)


def _run_length(data: bytes) -> bytes:
    found, at = bytearray(), 0
    while at < len(data) and data[at] != 128:
        n = data[at]
        if n < 128:
            found += data[at + 1 : at + 2 + n]
            at += n + 2
        else:
            found += data[at + 1 : at + 2] * (257 - n)
            at += 2
    return bytes(found)


def _ascii85(data: bytes) -> bytes:
    data = re.sub(rb"[\0\t\n\f\r ]", b"", data).removeprefix(b"<~").split(b"~")[0]
    try:
        return base64.a85decode(data)
    except ValueError:
        return b""


def _unpredicted(data: bytes, parms: dict[str, Any]) -> bytes:
    """Without the predictor that made it smaller: PNG's, as the object streams have it."""
    kind = parms.get("Predictor", 1)
    colors, bits = parms.get("Colors", 1), parms.get("BitsPerComponent", 8)
    columns = parms.get("Columns", 1)
    if not isinstance(kind, int) or kind < 10 or not all(
            isinstance(n, int) and 0 < n < 1 << 20 for n in (colors, bits, columns)):  # fmt: skip
        return data
    wide, step = (columns * colors * bits + 7) // 8, max(1, colors * bits // 8)
    found, above = bytearray(), bytearray(wide)
    for at in range(0, len(data), wide + 1):
        how, row = data[at], bytearray(data[at + 1 : at + 1 + wide].ljust(wide, b"\0"))
        for i in range(wide):
            a = row[i - step] if i >= step else 0
            b = above[i]
            c = above[i - step] if i >= step else 0
            if how == 1:
                row[i] = row[i] + a & 255
            elif how == 2:
                row[i] = row[i] + b & 255
            elif how == 3:
                row[i] = row[i] + (a + b) // 2 & 255
            elif how == 4:
                p = a + b - c
                near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
                row[i] = row[i] + near & 255
        found += row
        above = row
    return bytes(found)


# --- the file -----------------------------------------------------------------------------------


@dataclass
class Page:
    head: dict[str, Any]
    resources: dict[str, Any]
    box: tuple[float, float, float, float]
    turned: int
    ref: Ref | None = None


@dataclass
class File:
    data: bytes
    objects: dict[int, Any] = field(default_factory=dict)
    trailer: dict[str, Any] = field(default_factory=dict)
    left: int = MAX_TEXT
    unpacked: dict[int, bytes] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if len(self.data) > MAX_FILE:
            raise NoPdf(f"it has more than {MAX_FILE >> 20} MB")
        if b"%PDF-" not in self.data[:1024]:
            raise NoPdf("it is no PDF, whatever its name says")
        packed: list[Stream] = []
        at = 0
        while m := _OBJECT.search(self.data, at):
            one, at = parse(self.data, m.end())
            if isinstance(one, dict):
                one, at = self._stream(one, at)
            self.objects[int(m[1])] = one
            if isinstance(one, Stream):
                if one.head.get("Type") == "XRef":
                    self._trail(one.head)
                elif one.head.get("Type") == "ObjStm":
                    packed.append(one)
        for m in re.finditer(rb"\btrailer[\0\t\n\f\r ]*(?=<<)", self.data):
            self._trail(parse(self.data, m.end())[0])
        if "Encrypt" in self.trailer:
            raise NoPdf("it is locked (encrypted): print it again without a password")
        for stream in packed:
            self._open(stream)
        if not self.objects:
            raise NoPdf("nothing in it can be read: it is damaged or not whole")

    def _trail(self, head: Any) -> None:
        if isinstance(head, dict):
            self.trailer |= {k: v for k, v in head.items() if k in ("Root", "Encrypt")}

    def _stream(self, head: dict[str, Any], at: int) -> tuple[Any, int]:
        m = re.compile(rb"[\0\t\n\f\r ]*stream(?:\r\n|\n|\r)?").match(self.data, at)
        if not m:
            return head, at
        size = self.get(head.get("Length"))
        begin = m.end()
        if isinstance(size, int) and size >= 0 and re.compile(
                rb"[\0\t\n\f\r ]*endstream").match(self.data, begin + size):  # fmt: skip
            return Stream(head, self.data[begin : begin + size]), begin + size
        end = self.data.find(b"endstream", begin)
        end = len(self.data) if end < 0 else end
        return Stream(head, self.data[begin:end].removesuffix(b"\n").removesuffix(b"\r")), end

    def _open(self, stream: Stream) -> None:
        """The objects that stand in an object stream."""
        text, many = self.read(stream), self.get(stream.head.get("N"))
        first = self.get(stream.head.get("First"))
        if not isinstance(many, int) or not isinstance(first, int):
            return
        numbers = [int(n) for n in re.findall(rb"\d+", text[:first])[: 2 * many]]
        for number, where in zip(numbers[::2], numbers[1::2], strict=False):
            self.objects[number] = parse(text, first + where)[0]

    def get(self, one: Any) -> Any:
        """What a reference stands for."""
        for _ in range(20):
            if not isinstance(one, Ref):
                return one
            one = self.objects.get(one.number)
        return None

    def dict(self, one: Any) -> dict[str, Any]:
        one = self.get(one)
        return one.head if isinstance(one, Stream) else one if isinstance(one, dict) else {}

    def list(self, one: Any) -> list[Any]:
        one = self.get(one)
        return one if isinstance(one, list) else [] if one is None else [one]

    def read(self, stream: Stream) -> bytes:
        """A stream, unpacked; what an image holds stays as it is."""
        if id(stream) in self.unpacked:
            return self.unpacked[id(stream)]
        data = stream.raw
        names = self.list(stream.head.get("Filter", stream.head.get("F")))
        parms = self.list(stream.head.get("DecodeParms", stream.head.get("DP")))
        for i, name in enumerate(map(self.get, names)):
            how = self.dict(parms[i]) if i < len(parms) else {}
            how = {k: self.get(v) for k, v in how.items()}
            if name in ("FlateDecode", "Fl"):
                data = _unpredicted(self._inflate(data), how)
            elif name in ("LZWDecode", "LZW"):
                early = how.get("EarlyChange", 1)
                data = _unpredicted(_lzw(data, 1 if early else 0, self.left), how)
            elif name in ("ASCII85Decode", "A85"):
                data = _ascii85(data)
            elif name in ("ASCIIHexDecode", "AHx"):
                digits = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
                data = bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
            elif name in ("RunLengthDecode", "RL"):
                data = _run_length(data)
            else:
                break
        self.left -= len(data)
        if self.left < 0:
            raise NoPdf("what it holds is too much to unpack")
        self.unpacked[id(stream)] = data
        return data

    def _inflate(self, data: bytes) -> bytes:
        for bits in (15, -15):
            unpack = zlib.decompressobj(bits)
            found = bytearray()
            try:
                for at in range(0, len(data), 1 << 16):  # what came before a fault counts
                    found += unpack.decompress(
                        data[at : at + (1 << 16)], self.left - len(found) + 1
                    )
                    if len(found) > self.left:
                        raise NoPdf("what it holds is too much to unpack")
            except zlib.error:
                pass
            if found:
                return bytes(found)
        return b""

    def pages(self) -> Iterator[Page]:
        root = self.dict(self.trailer.get("Root"))
        if "Pages" not in root:
            root = next((one for one in self.objects.values() if isinstance(one, dict)
                         and one.get("Type") == "Catalog" and "Pages" in one), {})  # fmt: skip
        todo: list[tuple[Any, dict[str, Any], int]] = [(root.get("Pages"), {}, 0)]
        seen: set[Any] = set()
        many = 0
        while todo:
            ref, above, deep = todo.pop()
            head = self.dict(ref)
            if isinstance(ref, Ref):
                if ref in seen:
                    continue
                seen.add(ref)
            own = above | {k: head[k] for k in ("Resources", "MediaBox", "CropBox", "Rotate")
                           if k in head}  # fmt: skip
            if "Kids" in head and deep < MAX_DEEP:
                todo += [(kid, own, deep + 1) for kid in reversed(self.list(head["Kids"]))]
                continue
            if "Contents" not in head and head.get("Type") != "Page":
                continue
            many += 1
            if many > MAX_PAGES:
                raise NoPdf(f"it has more than {MAX_PAGES} pages")
            box = [self.get(n) for n in self.list(own.get("CropBox", own.get("MediaBox")))]
            if len(box) != 4 or not all(isinstance(n, int | float) for n in box):
                box = [0, 0, 612, 792]
            turned = self.get(own.get("Rotate"))
            yield Page(head, self.dict(own.get("Resources")),
                       (min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]),
                        max(box[1], box[3])), turned % 360 if isinstance(turned, int) else 0,
                       ref if isinstance(ref, Ref) else None)  # fmt: skip

    def contents(self, page: Page) -> bytes:
        found = [self.get(one) for one in self.list(page.head.get("Contents"))]
        return b"\n".join(self.read(one) for one in found if isinstance(one, Stream))
