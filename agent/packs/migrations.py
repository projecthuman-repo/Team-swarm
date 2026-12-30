"""The migrations a pack names, and the order they have to come in.

Every directory of migrations counts for itself. A migration is what its files share:
`0004_ledger.up.sql` and `0004_ledger.down.sql` are one.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field

# up to the directory (or one below it, for one database), then the file's or (Prisma) the
# directory's name
_PATH = re.compile(
    r"(?<![\w./@-])((?:[\w.@-]+/){0,12}?(?:[Mm]igrations?|migrate|alembic/versions|drizzle)/"
    r"(?:[\w.@-]+/){0,3}?)"
    r"((?:V\d[\w.]*?__|R__|\d{3,14}[-_.])[\w.-]*\w|V?\d{1,14}\.\w+)(?:/[\w.-]+)?"
)
_FILE = re.compile(r"`((?:V\d[\w.]*?__|\d{3,14}[-_])[\w.-]*\w\.[a-z]{2,4})`")
_LARAVEL = re.compile(r"^(\d{4})_(\d{2})_(\d{2})_(\d{6})_")
_FLYWAY = re.compile(r"^V(\d+(?:[._]\d+)*)__")
_NUMBER = re.compile(r"^(\d{1,14})(?=[-_.]|$)")
_NOT_ONE = re.compile(r"(?:^|/)(?:meta|_*tests?_*|fixtures?|testdata|node_modules|docs?)/", re.I)
_HALF = re.compile(r"(?:\.(?:up|down|rollback|undo|designer))?(?:\.\w{1,5})?$", re.I)


@dataclass(frozen=True)
class Migration:
    place: str  # the directory; "" when the pack gives a name alone
    number: tuple[int, ...]
    name: str  # without direction and extension
    file: str = field(default="", compare=False)


def number_of(name: str) -> tuple[int, ...] | None:
    if m := _LARAVEL.match(name):
        return (int("".join(m.groups())),)
    if m := _FLYWAY.match(name):
        return tuple(int(n) for n in re.split(r"[._]", m[1]))
    m = _NUMBER.match(name)
    return (int(m[1]),) if m else None


def named(text: str) -> Migration | None:
    """A path, a file's name or a bare number, as a header lists it."""
    text = re.sub(r"^(?:\.{1,2}/)+", "", text.strip())
    place, _, name = text.rpartition("/")
    if found := _PATH.fullmatch(text):
        place, name = found[1].rstrip("/"), found[2]
    number = number_of(name)
    if number is None:
        return None
    return Migration(place + "/" if place else "", number, _HALF.sub("", name), name)


def in_text(line: str) -> list[Migration]:
    """Those whose path a line names."""
    if len(line) > 5000:
        return []
    found = [m for m in (named(p[0]) for p in _PATH.finditer(line)) if m]
    return [m for m in found if not (_NOT_ONE.search(m.place) or m.file.endswith((".md", ".mdx")))]


def by_name(line: str, there: dict[str, dict[tuple[int, ...], dict[str, str]]]) -> list[Migration]:
    """Those a line names by the file alone, `0004_ledger.sql`: a file of the kind that is
    in the repository's directories of migrations."""
    kinds = {file.rpartition(".")[2] for numbers in there.values()
             for files in numbers.values() for file in files.values()}  # fmt: skip
    found = [named(m[1]) for m in _FILE.finditer(line[:5000]) if m[1].rpartition(".")[2] in kinds]
    return [m for m in found if m]


def in_tree(
    paths: list[str], places: Collection[str] = ()
) -> dict[str, dict[tuple[int, ...], dict[str, str]]]:
    """Directory -> number -> the migrations there, name -> file. `places`: directories a
    pack calls so, whatever their names."""
    there: dict[str, dict[tuple[int, ...], dict[str, str]]] = {}
    for path in paths:
        one = named(path) if path[: path.rfind("/") + 1] in places else None
        for m in [one] if one else in_text(path):
            there.setdefault(m.place, {}).setdefault(m.number, {}).setdefault(m.name, m.file)
    return there
