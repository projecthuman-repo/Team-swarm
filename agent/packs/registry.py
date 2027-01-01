"""The registries of a repository: which invariants and decisions exist, and their text.

A pack names what binds a prompt by ID alone (INV-027, ADR-0041). The ID is looked up in
the repository the pack is for and the text found there travels with the task. A mention is
no definition, so that the index of the decisions, or a list of related ones, never stands
in for the decision itself. An ID is defined by its own file (by the file's name, its title
or its front matter), by a heading, a list item, a paragraph or a table row that begins with
it, and by an entry of a YAML, TOML or JSON file.

The best place counts (`_binding`): an own file in a registry, a registry of the ID's kind,
any other document, the own file of another ID. Of several definitions there the one that
holds the words of the others binds; what it does not hold is named beside it (`Rule.also`),
and a person says which binds. So is a better place that holds the ID in a line that is not
understood (`Rule.unread`): a remark elsewhere never wins over it in silence.

Packs and change logs define nothing. `.swarm/packs.toml` may name other registries, which
come first: `registries = ["architecture/rules/**"]`.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import subprocess  # nosec B404 - git, with an argv
import tarfile
import tempfile
import tomllib
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from itertools import pairwise, takewhile
from typing import IO, Any

import yaml

from agent import checks_profile

from .markdown import ITEM, LINK, fenced, heading, uncommented
from .model import ID, id_key

SETTINGS = ".swarm/packs.toml"
THEN = ("*.md", "docs/**", "doc/**", "conventions/**", "architecture/**")
# where a rule may be written down too: read, and what one of the others says goes first
LATER = tuple(f"{at}/**" for at in (
    "spec", "specs", ".specify", "requirements", "design", "designs", "rfc", "rfcs", "rules",
    "policies", "governance", "product", "planning")) + ("**/docs/**",)  # fmt: skip
MARKDOWN = (".md", ".mdx", ".markdown", ".txt", ".adoc", ".rst")
DATA = (".yaml", ".yml", ".toml", ".json")
TEXT = MARKDOWN + DATA
MAX_FILE = 1_000_000
LINKED = bytes(bytearray(b"a link"))  # in place of its text: this very object
MAX_LINE = 5_000  # a longer line is no prose: nothing is looked for in it
MAX_TEXT = 6_000  # of one rule, with the task
RIVALS = 20  # so many texts for one ID are compared with each other
# where a definition stands, the best first: named in the settings (an own file, or in any
# other), an own file in a registry of the ID's kind, elsewhere in one, in another document,
# in one of LATER, in the own file of another ID
NAMED_OWN, NAMED, OWN, REGISTRY, DOCUMENT, FURTHER, MENTION = range(7)
# and in what form: the ID's own file, a heading with a title, any other
FILE, HEADING, LINE = range(3)
# a definition; one that counts only in a registry; one in the own file of another ID
FULL, LOOSE, ASIDE = range(3)
_ADR_PLACE = re.compile(
    r"(?:(?<![a-z])adrs?|decisions|decision[-_ ]?(?:records?|logs?))(?![a-z])[^/]*/", re.I
)
_INV_PLACE = re.compile(r"invariants?(?![a-z])[^/]*/", re.I)
_NAMED = re.compile(r"(?:adr|decision|invariant)[^/]*$", re.I)
_COVERAGE = re.compile(  # invariants-coverage.md is about them
    r"(?:adr|decision|invariant)s?[-_. ](?:coverage|tests?|testing|matrix|traceability|audit)"
    r"(?![a-z])[^/]*$", re.I)  # fmt: skip
# IDs of a kind that has registries of its own -> their names
_KINDS = ((re.compile(r"INV-"), re.compile(r"invariant", re.I)),
          (re.compile(r"(?:ADR|D|DEC)-"),
           re.compile(r"(?<![a-z])m?adr|decision", re.I)))  # fmt: skip
_NOT_OURS = re.compile(
    r"(?:^|/)(?:\.git|node_modules|vendor|third_party|testdata|fixtures?|templates?)/"
)
_TEMPLATE = re.compile(
    r"(?:^|/)(?:0+[-_ ]|_)?(?:(?:m?adr|decision|record|invariant)s?[-_ ]?){0,3}template"
    r"(?:[-_. ](?:short|long|full|bare|minimal|madr|example|[a-z]{2}))?\.\w+$", re.I)  # fmt: skip
# translations: 0002-queue.de.md, 0002-queue-de.md, docs/de/adr/0002-queue.md
_LANGUAGES = "de|fr|es|it|pt|nl|pl|ru|zh|ja|ko|tr|cs|sv|da|fi|nb|uk|hu|ro|el|ar|he|hi|vi"
_LANGUAGE = re.compile(rf"(.+)(?:\.[a-z]{{2}}(?:[-_][A-Za-z]{{2,4}})?|[-_](?:{_LANGUAGES}))(\.\w+)")
_FOLDER = re.compile(rf"(?:^|(?<=/))(?:({_LANGUAGES})(?:[-_][A-Za-z]{{2,4}})?|en)/")
_INDEX = re.compile(r"(?:^|/)(?:readme|index)\.\w+$", re.I)
# a change log wherever it is, and what counts as one outside a registry's directory
_CHANGES = re.compile(r"(?:^|/)(?:change-?log|release[-_ ]?notes)(?:[-_.]?v?\d[^/]*)?\.\w+$", re.I)
_LOG = re.compile(
    r"(?:^|/)(?:(?:change-?log|release[-_ ]?notes|releases?[-_ ]?v?\d)[^/]*"
    r"|changes|history|news|releases)(?:\.\w+$|/)", re.I)  # fmt: skip
_PACK = re.compile(
    r"^\s{0,3}pack(?:_id)?\s*:|^#\s[^\n]*\b(?:prompt|swarm|build)\s+pack\b", re.M | re.I
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_YEAR = re.compile(r"(?:19|20)\d\d(?:[-_]\D.*)?$")
_ADR_NAME = re.compile(r"^(?:(adr)[-_ ]?)?0*((?:(?:19|20)\d\d-)?\d{1,5})(?:[-_ .](.*))?$", re.I)
# the headings of an ADR's parts: none is its title
_PART = re.compile(
    r"(?:status|date|deciders|context(?: and problem statement)?|background|summary"
    r"|decision(?: drivers| outcome)?|considered options|consequences"
    r"|kontext|entscheidung|konsequenzen)\W*$", re.I)  # fmt: skip
# the parts that say what is decided, and those that say what comes of it
_NTH = r"^\W*(?:\d{1,2}[.)]?\s+)?"
_DECIDES = re.compile(
    _NTH + r"(?:(?:the|our|final|proposed|unsere|die)\s+)?"
    r"(?:decisions?(?:\s+outcome)?|outcome|solution|resolution|chosen\s+option|choice"
    r"|(?:what\s+)?we\s+decided|entscheidung(?:en)?|beschluss|lösung|ergebnis)"
    r"(?:\W*$|\s*[:(,]|\s+[—–&/-]\s|\s+(?:and|und)\s)", re.I)  # fmt: skip
_FOLLOWS = re.compile(
    _NTH + r"(?:(?:positive|negative)\s+)?(?:consequences?|konsequenz(?:en)?|folgen)\b", re.I
)
_STATUS = re.compile(
    r"^[\s>:#*+_-]{0,8}(?:(?:status|state)[*_]{0,2}(?:\s{0,3}[:=—–|]|(?<=[*_])\s|\s{1,3}-\s)"
    r"|(?:super[sc]eded[ _-]?by|deprecated)[*_]{0,2}\s{0,3}:)[\s*_]{0,4}"
    r"(?!(?:none|no|n/?a|null|false)?\W*$)\S", re.I)  # fmt: skip
# Date: … | Status: …; **Date** … **Status** …
_LATER = re.compile(r"[|·;,]\s*(?=[*_]*(?:status|state)\W*:)|\s(?=(?:\*\*|__)stat(?:us|e)\b)", re.I)
# a status with which a decision binds nobody any more
_ENDED = (r"(?:super[sc]eded|deprecated|rejected|withdrawn|retired|obsolete|replaced\s+by"
          r"|ersetzt|abgelöst|abgelehnt|veraltet)(?![a-z])")  # fmt: skip
OVER = re.compile(rf"\b{_ENDED}", re.I)
# said without the word status: “Superseded by ADR-5.”, “# Use Postgres (superseded)”
_ENDS = re.compile(
    r"^(?!.*\[ \])[\W_]*(?:x\]\W*)?(?:this\s+(?:decision|adr|record)\s+(?:is|was|has\s+been)\s+)?"
    rf"(?:status\]\(\S*?)?{_ENDED}"
    r"(?!(?:[\s_-]*by)?\s*:|\s*\w*\s*(?:alternatives?|options?|approach|ideas?)\b)",
    re.I)  # fmt: skip
_IN_TITLE = re.compile(
    rf"[\[(]\s*({_ENDED}[^\])]{{0,80}})[\])]|(?:^|[—–:]\s*|\s-\s+)({_ENDED})\W*$", re.I
)
_STATED = re.compile(rf"stat(?:us|e)|{_ENDED}", re.I)
_STATUS_PART = re.compile(
    r"^\W*(?:\d{1,2}[.)]?\s+)?(?:decision\s+)?(?:status|state)\W*(?:\([^)]*\)\W*)?$", re.I
)
_UNDER = re.compile(r"^ {0,3}(?:={2,}|-{2,})\s*$")  # the line below a title
_BOLD = re.compile(r"^(\*\*|__)([^*_]{1,60}?)(?:[:.]\1|\1\s*(?::|$))")  # a part's name
_LEAD = r"^\s*(?:(?P<mark>[-*+]|\d+[.)])\s+)?(?:\[[ xX]\]\s+)?"
_FIRST_IDS = re.compile(
    rf"[\"'`*_\[(]{{0,3}}({ID.pattern})[\"'`*_\])]{{0,3}}"
    rf"(?:\s*(?:,|/|&|and)\s*[\"'`*_\[(]{{0,3}}{ID.pattern}[\"'`*_\])]{{0,3}})*"
)
_AFTER = re.compile(r"\s*(?:\([^)]{1,60}\)\s*)?(?:[:—–·|]|[.-](?!\w)|\*\*|__|$)")
# what says nothing about an ID it stands beside: a path, a test, a number; a flag or a
# state alone
_REFERENCE = re.compile(r"[\W\d_]*|\S*(?:::|://)\S*|\S+/|\S+\.[a-z]\w{0,4}|test_\w+", re.I)
_FLAG = re.compile(
    r"\W*(?:null|none|true|false|yes|no|on|off|n/a|ok|okay|done|open|todo|tbd|covered|uncovered"
    r"|tested|untested|checked|verified|passed|failed|planned|pending|unaffected|unchanged|active"
    r"|accepted)\W*", re.I)  # fmt: skip
# scripts that put no space between words: Thai, Burmese, Khmer, Japanese, Chinese
_DENSE = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]")
# ## 1. INV-001 — …, ### Invariant INV-001: …; and ## No amount is a float (INV-001)
_NOUN = r"(?:invariant|rule|constraint|requirement|adr|decision|record|entscheidung|regel)s?"
_BEFORE = re.compile(
    rf"^(?:\d{{1,3}}(?:\.\d{{1,3}})*[.)]?\s+)?(?:{_NOUN}\s*[:#—–-]?\s*)?(?=\W{{0,3}}{ID.pattern})",
    re.I)  # fmt: skip
_BEHIND = re.compile(rf"^(.{{3,}}?)\s*[\[(]((?:{ID.pattern}[\s,/&]*)+)[\])]\s*$")
_ID_COLUMN = re.compile(rf"\W*(?:{_NOUN}\W*)?ids?\W*", re.I)
_ALONE = re.compile(rf"\W*(?:{_NOUN}\W*)?(?:id\W*)?", re.I)
# an entry that is written otherwise: a few words and the ID, a colon or a dash behind it
_ENTRY = re.compile(
    r"^\W*(?:<[^<>]{0,200}>\W*)*(?:(?!(?i:see|per|like|from|in|of|to|for|by|and|or|with|as|not|cf"
    r"|via|under|than|keeps?|related|replaces?|supersedes?|amends?|refs?|covers?|tests?)\b)"
    rf"\w+\W+){{0,3}}?({ID.pattern})(?=\*\*|__|[\"'`*_\])]{{0,4}}(?:\s*(?:[:—–|]|-\s|<)|\s+[A-Z]"
    r"|\W*$))"
)
_KEYED = re.compile(  # code: INV-001; "invariant": "INV-001"; id: inv-001
    rf"[\"']?(?:(?i:{_NOUN}|code|key|name|no|nr|number|ref|uid|identifier|{_NOUN}[_-]?id)[\"']?"
    rf"\s*[:=]\s*[\"']?({ID.pattern})|\bid[\"']?\s*[:=]\s*[\"']?((?:inv|adr)-\d+))[\"']?"
    r"\s*(?:[,}]|$)")  # fmt: skip
# what a remark says that takes a rule back
_BUT = re.compile(
    r"\b(?:except|unless|until|waived?|exempt\w*|exceptions?|no\s+longer|not\s+(?:yet\s+)?enforced"
    r"|suspended|(?:do|does|did)\s+not\s+(?:hold|apply)|drop(?:ped)?|lifted|ignored?)\b",
    re.I,
)
# where a data file defines an ID: `id: INV-001`, `INV-001: …`, `[INV-001]`
_ID_LINE = re.compile(
    rf"^\s*(?:-\s+)?\{{?\s*[\"']?(?:(?i:id)[\"']?\s*[:=]\s*[\"']?({ID.pattern})"
    rf"|({ID.pattern})[\"']?\s*[:=]|\[+\s*[\"']?({ID.pattern})[\"']?\s*\])"
)

Heads = dict[int, tuple[int, str]]  # index of its line -> (level, title)
# index -> (IDs, what follows the list mark, whether there is one)
Starts = dict[int, tuple[list[str], str, bool]]


@dataclass(frozen=True)
class Rule:
    """What an ID stands for in the repository. `title` is empty where none can be told;
    `cut`: the whole text is longer than MAX_TEXT; `decided`: what it decides is whole in
    `text`; `status`: the line that gives it; `also`: where else it is defined, no less
    well and otherwise; `unread`: those of them that hold it in a better place and could not
    be read; `others`: where it stands otherwise and does not bind; `says`: all it says
    beside the ID, a part for each cell or value."""

    id: str
    text: str
    path: str
    line: int
    title: str = ""
    cut: bool = False
    decided: bool = True
    status: str = ""
    also: tuple[str, ...] = ()
    says: tuple[str, ...] = ()
    unread: tuple[str, ...] = ()
    others: tuple[str, ...] = ()


class Repository:
    """The files of one commit: their paths, and the text of those that are read."""

    def __init__(self, name: str, paths: Iterable[str], read: Callable[[str], str]) -> None:
        self.name = name
        self.paths = sorted(paths)
        self.links: list[str] = []  # CLAUDE.md, which is a link to AGENTS.md
        self._read = read
        self._packs: set[str] = set()
        # of the registries: what cannot be read, (place, path, why); an ID -> the entries
        # that were not understood, (place, where, what it says)
        self._broken: list[tuple[int, str, str]] = []
        self._unread: dict[str, list[tuple[int, str, str]]] = {}
        self._every: dict[str, list[tuple[int, int, Rule]]] = {}  # all that defines an ID

    def read(self, path: str) -> str:
        return self._read(path)

    def has(self, path: str) -> bool:
        return path in self._known

    @cached_property
    def _known(self) -> set[str]:
        return set(self.paths)

    @cached_property
    def by_name(self) -> dict[str, list[str]]:
        """The name of a file -> its paths, in small letters."""
        found: dict[str, list[str]] = {}
        for path in map(str.lower, (*self.paths, *self.links)):
            found.setdefault(path.rpartition("/")[2], []).append(path)
        return found

    def without(self, packs: Iterable[str]) -> Repository:
        """These texts are packs: a copy of one in the repository defines nothing."""
        self._packs = {text.strip() for text in packs}
        for made in ("rules", "_lines", "_standing", "titles"):
            self.__dict__.pop(made, None)
        return self

    # --- where it comes from ---------------------------------------------------------

    @classmethod
    def at(cls, checkout: str, ref: str = "HEAD", name: str = "") -> Repository:
        """One commit of a local clone."""

        def git(*args: str, stdin: bytes = b"") -> bytes:
            done = subprocess.run(  # nosec B603 B607
                ["git", "-c", "safe.directory=*", "-C", checkout, *args],
                input=stdin, capture_output=True, timeout=300)  # fmt: skip
            if done.returncode:
                said = done.stderr.decode(errors="replace").strip()
                raise OSError(f"{checkout}: {said[-300:] or 'git ' + args[0] + ' failed'}")
            return done.stdout

        entries = {}  # path -> the object that holds it; no link, no submodule
        links = []
        for entry in git("ls-tree", "-r", "-z", ref).split(b"\0"):
            meta, _, path = entry.partition(b"\t")
            if meta.startswith(b"100"):
                entries[os.fsdecode(path)] = meta.split()[2]
            elif meta.startswith(b"120000"):
                links.append(os.fsdecode(path))
        texts: dict[str, str] = {}

        def read(path: str) -> str:
            if path not in texts:  # the first time all there is to read, in one go
                want = [p for p in entries if p == path or (not texts and repository.wanted(p))]
                out, at = git("cat-file", "--batch", stdin=b"\n".join(
                    entries[p] for p in want) + b"\n"), 0  # fmt: skip
                for p in want:
                    end = out.index(b"\n", at)
                    size = int(out[at:end].split()[2])
                    texts[p] = _decoded(out[end + 1 : end + 1 + size])
                    at = end + 1 + size + 1
            return texts[path]

        first = {p: _decoded(git("cat-file", "blob", entries[p].decode()))
                 for p in (SETTINGS, checks_profile.PATH) if p in entries}  # fmt: skip
        repository = cls(name or os.path.basename(os.path.abspath(checkout)), entries,
                         lambda path: first[path] if path in first else read(path))  # fmt: skip
        repository.links = links
        return repository

    @classmethod
    def cloned(cls, address: str, branch: str, name: str, token: str = "",
               to: str = "") -> Repository:  # fmt: skip
        """The tip of a branch. The token goes to git in its environment, not on a
        command line, and is not in the clone, which stays where `to` names a directory."""
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        if token:
            basic = base64.b64encode(f"swarm-bot:{token}".encode()).decode()
            env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}  # fmt: skip
        stays = contextlib.nullcontext(to)
        with stays if to else tempfile.TemporaryDirectory(prefix="pack-repo-") as tmp:
            done = subprocess.run(  # nosec B603 B607
                ["git", "clone", "-q", "--depth", "1", "--branch", branch, address, tmp],
                capture_output=True, timeout=300, env=env)  # fmt: skip
            if done.returncode:
                said = done.stderr.decode(errors="replace").strip()
                raise OSError(f"cannot clone {name} ({branch}): {said[-300:]}")
            whole = cls.at(tmp, name=name)
            texts = {p: whole.read(p) for p in whole.paths if whole.wanted(p)}
        kept = cls(name, whole.paths, lambda path: texts.get(path, ""))
        kept.links = whole.links
        return kept

    @classmethod
    def active(cls, to: str = "") -> Repository:
        """`integration` of the repository the swarm works on, from the local Forgejo."""
        from agent.openbao import lease_secret

        url = os.environ.get("FORGEJO_URL", "http://localhost:3000").rstrip("/")
        name = "/".join((os.environ.get("FORGEJO_OWNER", "swarm"),
                         os.environ.get("FORGEJO_REPO", "sandbox-repo")))  # fmt: skip
        return cls.cloned(f"{url}/{name}.git", os.environ.get("FORGEJO_BASE_BRANCH", "integration"),
                          name, lease_secret("forgejo"), to)  # fmt: skip

    @classmethod
    def archived(cls, members: Iterable[tuple[str, bytes]], name: str) -> Repository:
        """What `git archive` wrote, as (path, content)."""
        members = list(members)
        texts = {path: _decoded(data) for path, data in members if data is not LINKED}
        found = cls(name, texts, texts.__getitem__)
        found.links = [path for path, data in members if data is LINKED]
        return found

    # --- its registries ----------------------------------------------------------------

    def wanted(self, path: str) -> bool:
        """Files this module ever reads."""
        return (path in (SETTINGS, checks_profile.PATH) or self._place(path) < 3
                or path.lower().endswith(MARKDOWN) and not _NOT_OURS.search(path))  # fmt: skip

    @cached_property
    def named(self) -> list[str]:
        """The registries `.swarm/packs.toml` names."""
        if not self.has(SETTINGS):
            return []
        try:
            found = tomllib.loads(self.read(SETTINGS))
        except tomllib.TOMLDecodeError as err:
            raise ValueError(f"{SETTINGS} is not valid TOML: {err}") from err
        named = found.pop("registries", [])
        if found:
            raise ValueError(f"{SETTINGS}: `{next(iter(found))}` is not read here, only "
                             '`registries = ["rules/**"]` above every [table]')  # fmt: skip
        if not isinstance(named, list) or not all(isinstance(n, str) for n in named):
            raise ValueError(f'{SETTINGS}: `registries` is a list of paths, like ["rules/**"]')
        readable, paths = [p for p in self.paths if p.lower().endswith(TEXT)], []
        for entry in named:
            path = entry.strip().removeprefix("./").strip("/")
            if any(p.startswith(path + "/") for p in self.paths):
                path += "/**"
            if not any(checks_profile.matches(p, [path]) for p in readable):
                raise ValueError(f"{SETTINGS}: `{entry}` names no file that can be read ("
                                 f"{', '.join(TEXT)})")  # fmt: skip
            paths.append(path)
        return paths

    def _place(self, path: str) -> int:
        """0: a registry the settings name, 1: one by its own name, 2: a document, 3: none."""
        if path in self.named:
            return 0
        if (not path.lower().endswith(TEXT) or _TEMPLATE.search(path)
                or self._translates(path)):  # fmt: skip
            return 3
        if checks_profile.matches(path, self.named):
            return 0
        if _NOT_OURS.search(path):
            return 3
        if any(at.search(path) for at in (_ADR_PLACE, _INV_PLACE)) or (
                _NAMED.search(path) and not _COVERAGE.search(path)):  # fmt: skip
            return 1
        if checks_profile.matches(path.lower(), list(THEN)):
            return 2
        later = path.lower().endswith(MARKDOWN) and checks_profile.matches(
            path.lower(), list(LATER))  # fmt: skip
        return 2 if later else 3

    def _translates(self, path: str) -> bool:
        """Whether a file is there that this one is the translation of: no second rule."""
        if m := _LANGUAGE.fullmatch(path):
            names = [m[1] + lang + m[2] for lang in ("", ".en", "-en", "_en")]
            if (path not in names and any(map(self.has, names))) or self.has(names[0]):
                return True
        for m in _FOLDER.finditer(path):
            for original in ("en/", "") if m[1] else ("",):
                folder, _, name = f"{path[: m.start()]}{original}{path[m.end() :]}".rpartition("/")
                there = self._folders.get(folder, set())
                if name in there or (own_of(path)[0] or path) in there:
                    return True
        return False

    @cached_property
    def _folders(self) -> dict[str, set[str]]:
        """A directory -> the names of its files, and the IDs they are the own files of."""
        found: dict[str, set[str]] = {}
        for path in self.paths:
            folder, _, name = path.rpartition("/")
            found.setdefault(folder, set()).update((name, own_of(path)[0] or name))
        return found

    def _texts(self) -> Iterable[tuple[int, str, str]]:
        """(place, path, text) of every file that may define an ID."""
        for path in self.paths:
            place = self._place(path)
            if place > 2 or (place and _is_log(path)):
                continue
            text = self.read(path)
            if text.strip() not in self._packs and not _is_pack(path, text):
                yield place, path, text

    @cached_property
    def rules(self) -> dict[str, Rule]:
        """Every defined ID (id_key) -> its rule, by the best of its definitions."""
        found: dict[str, list[tuple[int, int, Rule]]] = self._every
        found.clear()
        unread = self._unread = {}
        self._broken = []
        for place, path, text in self._texts():
            try:
                if len(text) > MAX_FILE:
                    raise ValueError("it is larger than 1 MB")
                defined = _defined_in(path, text)
            except ValueError as err:
                self._broken += [(place, path, " ".join(str(err).split())[:120])]
                continue
            here = set()
            for form, weight, rule in defined:
                at = (NAMED_OWN, OWN, DOCUMENT)[place] + (form > FILE and place < 2)
                if place and not _ours(rule.id, path):
                    at = DOCUMENT
                if weight == ASIDE or (weight == LOOSE and at == DOCUMENT):
                    at = MENTION
                elif at == DOCUMENT and not checks_profile.matches(path.lower(), list(THEN)):
                    at = FURTHER
                found.setdefault(id_key(rule.id), []).append((at, form, rule))
                here.add(id_key(rule.id))
            if place < 2 and all(form > FILE for form, _, _ in defined):
                for name, line, says in _entry_lines(path, text):
                    if id_key(name) not in here and (not place or _ours(name, path)):
                        unread.setdefault(id_key(name), []).append((place, f"{path}:{line}", says))
        return {key: self._sure(_binding(every), unread.get(key, []))
                for key, every in found.items()}  # fmt: skip

    def _sure(self, bound: tuple[int, Rule], unread: list[tuple[int, str, str]]) -> Rule:
        """A rule with the better places that hold its ID and were not understood."""
        # 0: named, 1: a registry of its kind, 2: elsewhere
        kind, rule = min(bound[0] // 2, 2), bound[1]
        whole = words(" ".join(rule.says))
        left = [at for place, at, says in unread if place < kind and words(says) not in whole]
        left += self._unreadable(rule.id, kind)
        return replace(rule, also=(*rule.also, *left), unread=tuple(left)) if left else rule

    def _unreadable(self, name: str, kind: int = 2) -> list[str]:
        """The registries that may define an ID, no worse than this kind of place, and that
        cannot be read at all."""
        prefix = name.rpartition("-")[0] + "-"
        return [f"{path} ({why})" for place, path, why in self._broken
                if place <= kind and (not place or _ours(name, path))
                and prefix in self.read(path)]  # fmt: skip

    def rule(self, name: str, near: Iterable[str] = ()) -> Rule | None:
        """`near`: documents that the text names. Of several that define an ID, each of its
        own kind (FR-001 in every spec), the only one among these is meant."""
        rule = self.rules.get(id_key(name))
        if rule and rule.also and not rule.unread:
            named = {path.lower() for path in near}
            meant = [one for _, _, one in self._every.get(id_key(name), ())
                     if any(one.path.lower() == path or one.path.lower().endswith(f"/{path}")
                            for path in named)]  # fmt: skip
            if len({one.path for one in meant}) == 1:
                return meant[0]
        return rule

    def holding(self, name: str) -> list[str]:
        """Where an ID stands that nothing defines, the best places first."""
        key = id_key(name)
        entries = [(place, at) for place, at, _ in self._unread.get(key, [])]
        lines = sorted({*entries, *self._lines.get(key, [])})
        return [at for _, at in lines] + self._unreadable(name)

    @cached_property
    def _lines(self) -> dict[str, list[tuple[int, str]]]:
        found: dict[str, list[tuple[int, str]]] = {}
        for place, path, text in self._texts():
            for i, line in enumerate((path.rpartition("/")[2], *text.splitlines())):
                for name in dict.fromkeys(ID.findall(line[:MAX_LINE])):  # 0: the file's name
                    found.setdefault(id_key(name), []).append((place, f"{path}:{max(i, 1)}"))
        return found

    def standing(self, name: str) -> list[str]:
        """Where a name stands that may be an ID, INV-004a too, in any text that is there: first
        the places that are read, then a README of a service, a handbook."""
        return self._standing.get(name) or self._standing.get(id_key(name), [])

    @cached_property
    def _standing(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        texts = sorted(self._texts(), key=lambda one: one[:2])
        seen = {path for _, path, _ in texts}
        for path in self.paths:
            if path in seen or not (path.lower().endswith(MARKDOWN) or _OF_RULES.search(path)) or (
                    _NOT_OURS.search(path) or _TEMPLATE.search(path) or _is_log(path)):  # fmt: skip
                continue
            text = self.read(path)
            if text.strip() not in self._packs and not _is_pack(path, text):
                texts.append((3, path, text))
        for _, path, text in texts:
            for i, line in enumerate(text[:MAX_FILE].splitlines(), 1):
                names = [*_LIKE_AN_ID.findall(line[:MAX_LINE]), *_in_other(line)]
                for name in dict.fromkeys(names):
                    found.setdefault(name, []).append(f"{path}:{i}")
        return found

    @cached_property
    def titles(self) -> list[str]:
        """The first heading of every document that is read here."""
        found = []
        for _, path, text in self._texts():
            if path.lower().endswith(MARKDOWN) and (
                    m := re.search(r"^#[ \t]+(\S.*)$", text[:4000], re.M)):  # fmt: skip
                found.append(m[1].strip())
        return found


_LIKE_AN_ID = re.compile(
    r"(?<![\w-])(?:[A-Z][A-Z0-9]{0,15}-){1,5}\d[\d.]{0,9}(?<=\d)[a-z]?(?![\w-])"
)


def _ours(name: str, path: str) -> bool:
    """Whether a file is by its name a registry of this kind of ID."""
    return any(ids.match(name) and at.search(path) for ids, at in _KINDS)


def _binding(every: list[tuple[int, int, Rule]]) -> tuple[int, Rule]:
    """(place, rule) of an ID that has these definitions, (place, form, rule). Those in the
    best place count. A place alone does not make the best of an own file elsewhere, nor of
    a single word against a sentence, and a registry that has only a title gives way to the
    one document that begins with it and says more."""
    if len(every) == 1:
        return every[0][0], every[0][2]
    best = min(place for place, _, _ in every)
    rules = [rule for place, _, rule in every if place == best]
    if best == REGISTRY:
        rules += [rule for place, form, rule in every if (place, form) == (DOCUMENT, FILE)]
    if best in (REGISTRY, DOCUMENT) and all(map(_brief, rules)):
        more = [one for one in every if one[0] < FURTHER and not _brief(one[2])]
        top = min((one[:2] for one in more), default=None)
        rules += [rule for place, form, rule in more if (place, form) == top]
    if not all(map(_brief, rules)):  # a table's row of single words is a list of labels
        rules = [rule for rule in rules
                 if not (_brief(rule) and _is_row(rule.text.rpartition("\n")[2]))]  # fmt: skip
    found = title = _fullest(rules)
    if best in (OWN, REGISTRY) and not found.also and (begins := _bare(found)):
        longer = [rule for place, _, rule in every if place == DOCUMENT and not _within(rule, found)
                  and words(" ".join(rule.says)).startswith(begins)]  # fmt: skip
        if longer and not (whole := _fullest(longer)).also:
            found = whole
    said = {f"{found.path}:{found.line}", *found.also}
    others = [at for place, _, rule in every if (at := f"{rule.path}:{rule.line}") not in said
              and _otherwise(rule, found, rule in rules or rule == title)]  # fmt: skip
    return best, replace(found, others=tuple(dict.fromkeys(others)))


def _bare(rule: Rule) -> str:
    """The words of an entry that is a title and no more: a heading, a row of an index, the
    own file of a decision without a sentence below its title. Of any other: ""."""
    lines = [x for x in rule.text.splitlines() if x.strip() and not _STATUS.match(x)]
    first, *rest = lines[-1:] if lines and _is_row(lines[-1]) else lines or ["."]
    if re.search(r"(?:\w|^)[.!?;][\"'*_`)|\s]*$", first) or _says("\n".join(rest)) > 3:
        return ""
    return next((words(LINK.sub(r"\1", part)) for part in rule.says if _says(part) > 1), "")


def _otherwise(one: Rule, found: Rule, here: bool) -> bool:
    """Whether a person should look at `one` beside the rule that binds: it says more, or
    other things under the same title, or takes something back; in the same place also what
    it says of less."""
    ours, theirs = words(" ".join(found.says)), words(" ".join(one.says))
    if _BUT.search(one.text) and not _BUT.search(found.text) and theirs not in ours:
        return True
    if _brief(one) or theirs in ours and not here:
        return False
    if _within(one, found):
        return here and theirs in ours and theirs not in (ours, words(found.title))
    below, title = one.text.partition("\n")[2], words(found.title)
    return _within(found, one) or (_says(below) > 3 and title != "" and theirs.startswith(title))


def _fullest(rules: list[Rule]) -> Rule:
    """The one that holds what the others say, the longest such; those it does not hold are
    its `also`."""
    told: dict[str, Rule] = {}
    for rule in rules:
        told.setdefault(words(" ".join(rule.says)), rule)
    size, texts = [len(text) for text in told], list(told.values())
    if len(texts) > RIVALS:
        left = [texts[1:]]
    else:
        left = [[one for one in texts if one is not rule and not _within(one, rule)]
                for rule in texts]  # fmt: skip
    at = min(range(len(left)), key=lambda i: (len(left[i]), 0 if left[i] else -size[i]))
    return replace(texts[at], also=tuple(f"{one.path}:{one.line}" for one in left[at]))


def _within(one: Rule, other: Rule) -> bool:
    """Whether `other` holds the words of all that `one` says, or `one` is a line of
    the README of a registry's directory that points to the file of `other`."""
    if _INDEX.search(one.path) and not own_of(one.path)[0]:
        folder = one.path[: one.path.rfind("/") + 1]
        name = other.path.removeprefix(folder)
        if ((_ADR_PLACE.search(folder) or _INV_PLACE.search(folder)) and name != other.path
                and re.search(rf"(?<![\w-]){re.escape(name)}(?!\w)", one.text)):  # fmt: skip
            return True
    least = 1 if _brief(one) else 2  # a word beside a sentence is a remark on it
    parts = [part for part in one.says if _says(part) >= least]
    text = words(" ".join(other.says))
    return all(words(LINK.sub(r"\1", part)) in text for part in parts)


def _brief(rule: Rule) -> bool:
    return all(_says(part) < 2 for part in rule.says)


@lru_cache(64)  # a line may define a thousand IDs, each with the same text
def words(text: str) -> str:
    """The words of a text in any script, a space on each side."""
    text = _DENSE.sub(r" \g<0> ", unicodedata.normalize("NFC", text).casefold())
    found = re.findall(r"[^\W_]+", text)
    return f" {' '.join(found)} " if found else ""


def _decoded(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace")


def _is_pack(path: str, text: str) -> bool:
    """A pack that is kept in the repository names IDs, it defines none."""
    return path.lower().endswith(MARKDOWN) and bool(_PACK.search(text[:4000]))


def _is_log(path: str) -> bool:
    """A change log mentions IDs. In a registry's directory `release.md` is a subject."""
    inside = _ADR_PLACE.search(path) or _INV_PLACE.search(path)
    return bool(_CHANGES.search(path) or (not inside and _LOG.search(path)))


def own_of(path: str) -> tuple[str, str]:
    """The ID and the words that the name of its own file gives: 0041-one-ledger.md,
    ADR-0046.md, ADR-2024-003-queue.md, 0047/README.md, invariants/INV-002-cents.md. A date
    gives none, nor does a file beside the README in the folder of a decision."""
    folder, _, name = path.rpartition("/")
    stem = re.sub(r"\.[a-zA-Z]+$", "", name)
    stem = re.sub(r"^(?:inv|dec|d)(?=-\d)", lambda m: m[0].upper(), stem)
    if stem.lower() in ("readme", "index"):
        folder, _, stem = folder.rpartition("/")
    inv, place = ID.match(stem), _ADR_PLACE.search(folder + "/")
    if inv and (_INV_PLACE.search(folder + "/") if inv[0].startswith("INV-")
                else place and inv[0].startswith(("D-", "DEC-"))):  # fmt: skip
        return inv[0], " ".join(re.split(r"[-_. ]+", stem[inv.end() :])).strip()
    below = f"{folder}/"[place.end() :].split("/") if place else []
    m = None if _DATE.match(stem) else _ADR_NAME.match(stem)
    if m and (m[1] or place) and not any(_ADR_NAME.match(x) and not _YEAR.match(x) for x in below):
        return f"ADR-{m[2]}", " ".join(re.split(r"[-_. ]+", m[3] or "")).strip()
    return "", ""


def _live(text: str) -> list[str]:
    """The lines of a text without what stands between <!-- and -->."""
    lines = text.splitlines()
    if "<!--" not in text:
        return lines
    # a line that is no prose has no code span either; to look for one would take long
    seen = [line if len(line) <= MAX_LINE and line.count("`") < 100 else line.replace("`", " ")
            for line in lines]  # fmt: skip
    left = uncommented(seen)[0]
    return [line if new == old else new for line, old, new in zip(lines, seen, left, strict=True)]


# data that holds rules, wherever it is: governance/rules.yaml, .cursor/rules/a.mdc
_OF_RULES = re.compile(r"(?:^|[/_.-])(?:governance|rules?|polic(?:y|ies)|decisions?|invariants?|"
                       r"constraints?|standards?|guardrails)\b.*\.(?:ya?ml|toml|json|mdc|txt)$",
                       re.I)  # fmt: skip
# - ADR 12: …, - LUM_4: …, - LUM-3 to LUM-5: …
_OTHER_ENTRY = re.compile(r"[\s>*+#|-]*(?:\d{1,3}[.)]\s+)?[*_`\[]{0,3}"
                          r"([A-Z][A-Z0-9]{1,15})(?:[ _](\d{1,5})|"
                          r"-(\d{1,5})\s*(?:to|until|[–—-]|\.\.\.?|…)\s*(?:\1-)?(\d{1,5}))"
                          r"[*_`\]]{0,3}\s*[:|—–-]")  # fmt: skip


def _in_other(line: str) -> list[str]:
    """The IDs an entry begins with in a spelling that is not read as a definition."""
    m = _OTHER_ENTRY.match(line[:200])
    if not m:
        return []
    if m[2]:
        return [f"{m[1]}-{int(m[2])}"]
    low, high = int(m[3]), int(m[4])
    return [f"{m[1]}-{n}" for n in range(low, high + 1)] if low < high < low + 200 else []


def _entry_lines(path: str, text: str) -> Iterable[tuple[str, int, str]]:
    """(ID, line, what is said) for the lines of a registry that look like entries, in
    whatever spelling: what is not among its rules was not understood."""
    lines = _live(text)
    left = uncommented(text.splitlines())[2] if "<!--" in text else None
    if left is not None:  # a comment that nothing closes hides the rest
        lines[left:] = text.splitlines()[left:]
    if m := re.match(r"0*(\d{1,4})[-_ ]", path.rpartition("/")[2]):
        if _INV_PLACE.search(path):  # invariants/001-no-float.md
            yield f"INV-{m[1]}", 1, path.rpartition("/")[2]
    data = path.lower().endswith(DATA)
    for i, line in enumerate(lines):
        if len(line) > MAX_LINE or not ID.search(line.upper()):
            continue
        after = "\n".join(lines[i + 1 : i + 4])
        m = _ENTRY.match(line)
        if data:
            found = [((k[1] or k[2]).upper(), f"{line[k.end() :]} {after}")
                     for k in _KEYED.finditer(line)]  # fmt: skip
            if m and not found and line.lstrip()[:1] != "#":
                found = [(m[1], line[m.end() :])]
        elif line.count("|") > 1 or " | " in line:
            cells = [cell.strip(" *_`[]()") for cell in _cells(line)]
            found = [(cell, " ".join(c for c in cells if c != cell)) for cell in cells
                     if ID.fullmatch(cell)][:1]  # fmt: skip
        elif m:
            rest, alone = line[m.end() :], _ALONE.fullmatch(line[: m.start(1)])
            found = [(m[1], after if alone and not _says(rest) else rest)]
        else:
            m = re.match(rf"\s*[-*+#].*[\[(]({ID.pattern})[\])]\W*$", line)
            found = [(m[1], line)] if m and not re.search(r"\]\(|\w/\w|\.md\b", line) else []
        yield from ((name, i + 1, says) for name, says in found if _says(says) > 1)


def defined_in(text: str) -> list[tuple[Rule, str]]:
    """(rule, its words) for each ID that a pack explains in its own text, beside its prompts."""
    return [(rule, rule.title or next(iter(rule.says), "")) for form, weight, rule
            in _defined_in("pack.md", text) if form != FILE and weight == FULL]  # fmt: skip


def _defined_in(path: str, text: str) -> list[tuple[int, int, Rule]]:
    """(form, weight, rule) for each ID the file defines."""
    if path.lower().endswith(DATA):
        return _entries(path, text)
    lines = _live(text)
    front, body = _front(lines)
    skip, heads = fenced(lines), _heads(lines, path, body)
    found: list[tuple[int, int, Rule]] = []
    first = next(iter(heads.values()), (0, ""))
    own, name = own_of(path)
    leading = _ids_of(first[1])
    named = [n for n in [str(front.get("id", ""))] if ID.fullmatch(n)]
    tops = [h for h in heads.values() if h[0] == 1 and _ids_of(h[1], only_lead=True)]
    if own and not named:
        says = [n for n in leading if n.startswith("ADR-") and first[0] == 1 and own[:4] == "ADR-"]
        named = [*says, own][:1]
    elif not named and first[0] == 1 and len(tops) == 1:
        named = [n for n in leading[:1] if n.startswith("ADR-")]
    if named:
        titles = takewhile(lambda t: not _PART.match(t), (_title(h[1]) for h in heads.values()))
        title = _title(str(front.get("title", ""))) or next((t for t in titles if t), name)
        above = _shown(front).splitlines() or lines[1 : max(body - 1, 1)]
        whole = "\n".join([*above, "", *lines[body:]])
        found.append((FILE, FULL, _rule(named[0], whole, path, 1, title, (title, whole))))

    def add(form: int, names: list[str], text: str, at: int, title: str,
            says: Iterable[str] = (), weight: int = FULL) -> None:  # fmt: skip
        says = tuple(says) or (title, text.partition("\n")[2])
        for name in names:
            if not (named and (name.startswith("ADR-") or name == named[0])):
                rule = _rule(name, text, path, at + 1, title, says)
                found.append((form, ASIDE if named else weight, rule))

    starts = _starts(lines, body, skip, heads)
    top: list[str] = []  # the head of the table a row is in
    for i in range(body, len(lines)):
        if i in heads:
            if names := _ids_of(_BEFORE.sub("", heads[i][1]), only_lead=True):
                title = _title(_BEFORE.sub("", heads[i][1]))
                add(HEADING if title else LINE, names, _under(lines, i, heads), i, title)
            elif m := _BEHIND.match(heads[i][1]):
                add(HEADING, ID.findall(m[2]), _under(lines, i, heads), i, _title(m[1]),
                    weight=LOOSE)  # fmt: skip
        elif i in starts:
            names, rest, mark = starts[i]
            whole = _item(lines, i, skip, heads) if mark else (
                _paragraphs(lines, i, skip, heads, starts))  # fmt: skip
            add(LINE, names, whole, i, _title(rest))
        elif i not in skip and _is_row(lines[i]):
            if i == body or not _is_row(lines[i - 1]):
                top = [line.strip() for line in lines[i : i + 2]]
                top = top if set("|-") <= set(top[-1]) <= set("|:- \t") else []
            names, others = _row(lines[i], top)
            if names:
                add(LINE, names, "\n".join([*top, lines[i].strip()]), i,
                    _title(" | ".join(others)), others,
                    FULL if _FIRST_IDS.match(_cells(lines[i])[0]) else LOOSE)  # fmt: skip
    return found


def _heads(lines: list[str], path: str, start: int = 0) -> Heads:
    """The headings outside a fenced block: with #, underlined, and in AsciiDoc with =."""
    skip = fenced(lines)
    adoc = path.lower().endswith(".adoc")
    found: Heads = {}
    for i in range(start, len(lines)):
        line = lines[i]
        if i in skip:
            continue
        if h := heading(line):
            found[i] = h
        elif adoc:
            if m := re.match(r"^(={1,6})\s+(\S.*)$", line):
                found[i] = (len(m[1]), m[2].rstrip())
        elif i + 1 < len(lines) and i + 1 not in skip and _UNDER.match(lines[i + 1]):
            level = 1 if "=" in lines[i + 1] else 2
            alone = i == start or not lines[i - 1].strip() or _UNDER.match(lines[i - 1])
            if level == 2 and ITEM.match(line):
                continue  # a list, and a line across the page
            if alone and re.match(r"^ {0,3}(?![|>])\S.*\w", line):
                found[i] = (level, line.strip())
    return found


def _starts(lines: list[str], body: int, skip: set[int], heads: Heads) -> Starts:
    """The list items and paragraphs that define an ID. In the middle of a paragraph a line
    begins one when the line above has ended and punctuation follows the ID; one of the two
    is enough for an ID in bold or code below another definition. Any other is a wrapped
    line that happens to begin with an ID."""
    found: Starts = {}
    begun = False  # the paragraph began with a definition
    for i in range(body, len(lines)):
        line = lines[i]
        if i in skip or i in heads or not line.strip() or len(line) > MAX_LINE or _is_row(line):
            begun = False
            continue
        m = re.match(_LEAD, line)
        mark, rest = bool(m and m["mark"]), line[m.end() :] if m else line
        above = lines[i - 1] if i > body and i - 1 not in heads else ""
        if above.strip() and not mark and not _UNDER.match(above) and i - 1 not in skip:
            ids = _FIRST_IDS.match(rest)
            ended = above.endswith(("  ", "\\")) or (
                above.rstrip(" *_`\"')")[-1:] in (".", ":", ";", "!", "?"))  # fmt: skip
            said = bool(ids and _AFTER.match(rest[ids.end() :]))
            if ended + said < (1 if begun and rest[:1] in "`*_[" else 2):
                continue
        else:
            begun = False
        if not _FIRST_IDS.match(rest.strip()):
            continue
        if not _says(rest) and len(ID.findall(rest)) == 1:  # it, or its state, stands alone
            at = next((k for k in (i + 1, i + 2) if k < len(lines) and lines[k].strip()), 0)
            below = lines[at][:MAX_LINE]
            if (at == i + 1 or (at and mark and _indent(below) > _indent(line))) and not (
                    at in skip or at in heads or _is_row(below) or ITEM.match(below)
                    or _FIRST_IDS.match(below.strip())):  # fmt: skip
                rest = f"{rest} {below.strip()}"
        if names := _ids_of(rest, loose=mark) if _says(rest) else []:
            found[i], begun = (names, rest, mark), not mark
    return found


def _is_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def _row(line: str, top: Iterable[str] = ()) -> tuple[list[str], list[str]]:
    """(the IDs a table's row defines, its other cells). They stand in the first cell, or in
    the column that the head of the table, `top`, calls ID."""
    cells = _cells(line) if len(line) <= MAX_LINE else [""]
    heads = [cell for head in list(top)[:1] for cell in _cells(head)]
    at = next((k for k, (head, cell) in enumerate(zip(heads, cells, strict=False))
               if _ID_COLUMN.fullmatch(head) and _FIRST_IDS.fullmatch(cell)), 0)  # fmt: skip
    others = [cell for k, cell in enumerate(cells) if k != at and not (at and cell.isdigit())]
    return (_ids_of(cells[at], only_lead=True) if any(map(_says, others)) else []), others


@lru_cache(64)
def _says(text: str) -> int:
    """How many words `text` has beside IDs, paths, names of tests and numbers."""
    text = ID.sub(" ", text)
    if _FLAG.fullmatch(text):
        return 0
    parts = re.split(r"[\s,;|`'\"()\[\]*]+", text)
    said = [part for part in parts if not _REFERENCE.fullmatch(part.rstrip(".:"))]
    return len(words(" ".join(said)).split())


def _front(lines: list[str]) -> tuple[dict, int]:
    """(front matter, index of the line after it)"""
    if lines and lines[0].rstrip() == "---":
        for i in range(1, min(len(lines), 200)):
            if lines[i].rstrip() == "---":
                try:
                    front = (_documents("\n".join(lines[1:i])) or [None])[0]
                except (yaml.YAMLError, ValueError, TypeError, RecursionError):
                    front = None
                return (front if isinstance(front, dict) else {}), i + 1
    return {}, 0


def _ids_of(text: str, only_lead: bool = False, loose: bool = False) -> list[str]:
    """The IDs `text` begins with, when something is said about them: `INV-001: …`,
    `INV-001, INV-002 — …`. An ID alone, or a list of them, is a reference. `only_lead`:
    nothing needs to follow; `loose`: no punctuation needs to."""
    m = _FIRST_IDS.match(text.strip())
    if not m:
        return []
    rest = text.strip()[m.end() :]
    if not only_lead:
        if not re.search(r"\w{2,}", ID.sub(" ", rest)):
            return []
        opened = re.match(r"^[\"'`*_\[(]*(?:\*\*|__)", text.strip())
        if not (loose or opened or _AFTER.match(rest)):
            return []
    return ID.findall(m[0])


def _title(text: str) -> str:
    """What a heading, an item or a row says, without its ID or number."""
    text = re.sub(r"[*`]|(?<!\w)__|__(?!\w)", "", LINK.sub(r"\1", text)).strip(" \t|")
    text = re.sub(rf"^[\[(\"']*(?:{ID.pattern}[\])\"']*[\s,/]*)+", "", text)
    text = re.sub(r"^(?:architectur(?:e|al)\s+)?decision\s+record(?=\W*$|\s*[:—–-]\s|\s+\d)\s*", "",
                  text, flags=re.I)  # fmt: skip
    text = re.sub(r"^(?:ADR[ -]?)?(?:\d{4}-)?\d+(?=\s*[.:)—–-]\s)", "", text, flags=re.I)
    return re.sub(r"^(?:\([^)]{1,60}\))?[\s:—–.·|)\]-]+", "", " " + text).strip()


def _rule(name: str, text: str, path: str, line: int, title: str, says: tuple[str, ...]) -> Rule:
    text = text.strip()
    if len(text) <= MAX_TEXT and not _STATED.search(text):
        return Rule(name, text, path, line, title, says=says)
    lines = text.splitlines()
    skip, heads = fenced(lines), _heads(lines, path)
    heads |= {i: (7, m[2]) for i, x in enumerate(lines)
              if i not in skip and i not in heads and (m := _BOLD.match(x))}  # fmt: skip
    heads = dict(sorted(heads.items()))
    decision = is_decision(name)
    status = _status(lines, heads, decision)
    short, decided = _bounded(text, lines, heads, status, decision)
    return Rule(name, short, path, line, title, short != text, decided, status, (), says)


def is_decision(name: str) -> bool:
    return bool(_KINDS[1][0].match(name))


def _under(lines: list[str], at: int, heads: Heads) -> str:
    """A heading and its text, to the next heading of its level or above."""
    end = at + 1
    while end < len(lines) and not (end in heads and heads[end][0] <= heads[at][0]):
        end += 1
    return "\n".join(lines[at:end])


def _item(lines: list[str], at: int, skip: set[int], heads: Heads) -> str:
    """A list item with its wrapped lines and what is indented below it, blank lines
    between or not."""
    deep = _indent(lines[at])
    end = after = at + 1
    while after < len(lines):
        line = lines[after]
        if line.strip():
            out = _indent(line) <= deep and (after > end or ITEM.match(line))
            if after in heads or (out and not (after in skip and after - 1 in skip)):
                break
            end = after + 1
        after += 1
    return "\n".join(lines[at:end])


def _paragraphs(lines: list[str], at: int, skip: set[int], heads: Heads, starts: Starts) -> str:
    """A paragraph that begins with an ID, and what is below it up to the next heading or
    definition; a table in which a row is one ends it too."""
    end = at + 1
    while end < len(lines):
        line, above = lines[end], lines[end - 1]
        if end in heads or end in starts:
            break
        if end not in skip:
            if not above.strip() and _FIRST_IDS.match(re.sub(_LEAD, "", line)):
                break
            if _is_row(line) and not _is_row(above):
                rows = takewhile(_is_row, (lines[i] for i in range(end, len(lines))))
                if any(_row(row)[0] for row in rows):
                    break
        end += 1
    return "\n".join(lines[at:end])


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _status(lines: list[str], heads: Heads, decision: bool) -> str:
    """What a text says of its own state: a line like `Status: superseded by ADR-0005`
    above its first part, or a part of that name; of a decision a table's cell too, a word
    like superseded in its title, and a line that begins with one."""
    below = [*(i for i in heads if heads[i][0] < 7), len(lines), len(lines)][1]
    said = [x for line in lines[:below] for x in _LATER.split(line[:MAX_LINE]) if _STATUS.match(x)]
    if decision:
        said += _in_table(lines[:below])
        name = next((name for level, name in heads.values() if level < 7), "")
        said += [m[1] or m[2] for m in _IN_TITLE.finditer(name)]
        said += [x for i, x in enumerate(lines[:below]) if heads.get(i, (7, ""))[0] > 6
                 and _ENDS.match(x) and not _STATUS.match(x)]  # fmt: skip
    parts = [i for i, (_, name) in heads.items() if _STATUS_PART.match(name)]
    said += ["Status: " + _under(lines, i, heads).partition("\n")[2]
             for i in parts if not _STATUS.match(lines[i])]  # fmt: skip
    return "; ".join(" ".join(re.sub(r"[*#>]", "", x).split()).strip("-+ ") for x in said)[:300]


def _in_table(lines: list[str]) -> list[str]:
    """What stands beside a table's cell `Status`, or below it in the table's head."""
    rows = {i: _cells(x) for i, x in enumerate(lines) if _is_row(x) and len(x) <= MAX_LINE}
    said = []
    for i, cells in rows.items():
        for k, cell in enumerate(cells):
            if cell.strip(" *_:").lower() == "status":
                head = i + 1 in rows and set("".join(rows[i + 1])) <= set(":- ")
                found = cells[1:2] * (k == 0) + rows.get(i + 2, [])[k : k + 1] * head
                said += [f"Status: {' / '.join(x for x in found if x)}"] * any(found)
    return said


def _bounded(
    text: str, lines: list[str], heads: Heads, status: str, decision: bool
) -> tuple[str, bool]:
    """(at most MAX_TEXT characters, whether what binds is whole in them). A longer text
    keeps its beginning, its status and the beginning of every part; a decision whose
    headings say what is decided keeps that and what comes of it. The longest are cut."""
    if len(text) <= MAX_TEXT:
        return text, True
    first = next((i for i in heads if heads[i][0] < 7), -1)
    title = first if first >= 0 and not _PART.match(heads[first][1]) else -1
    at = [i for i in heads if i > title]
    lead = lines[: at[0] if at else len(lines)]
    parts = [(not decision, "\n".join(lead))]  # (whether it is what binds, its text)
    end = 0
    for i in at if decision else ():
        decides = bool(_DECIDES.match(heads[i][1]))
        if i >= end and (decides or _FOLLOWS.match(heads[i][1])):
            parts.append((decides, _under(lines, i, heads)))
            end = i + parts[-1][1].count("\n") + 1
    left = "…" if any(binds for binds, _ in parts[1:]) else ""
    if not left:
        bare = not decision and not "".join(lead[title + 1 :]).strip()
        parts = parts[:1] + [(bare and a == at[0], "\n".join(lines[a:b]))
                             for a, b in pairwise([*at, len(lines)])]  # fmt: skip
    most = room = MAX_TEXT - len(status) - 8 - 4 * len(parts)
    for i, size in enumerate(sorted(len(part) for _, part in parts)):
        if size * (len(parts) - i) > room:
            most = room // (len(parts) - i)
            break
        room -= size
    begins, *others = [_cut(part.strip(), most) for _, part in parts]
    short = _cut("\n\n".join(x for x in (begins, status, left, *others) if x), MAX_TEXT)
    whole = [len(part) <= most for binds, part in parts if binds]
    return short.removesuffix("\n…") + "\n…", bool(whole) and all(whole)


def _cut(text: str, most: int) -> str:
    """At most `most` characters, cut between paragraphs."""
    if len(text) <= most:
        return text
    for stop in ("\n\n", "\n", ". ", " "):
        end = text.rfind(stop, most // 2, most)
        if end > 0:
            return text[: end + (stop == ". ")] + "\n…"
    return text[: max(most, 0)] + "\n…"


class _Twice(list[Any]):
    """The values of an ID that is a key of one mapping more than once."""


def _mapping(pairs: Iterable[tuple[Any, Any]]) -> dict[Any, Any]:
    found: dict[Any, Any] = {}
    for key, value in pairs:
        if key in found and ID.fullmatch(str(key)):
            before = found[key]
            value = _Twice([*(before if isinstance(before, _Twice) else [before]), value])
        found[key] = value
    return found


class _Loader(yaml.BaseLoader):
    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        made = [[self.construct_object(one, deep=True) for one in pair] for pair in node.value]
        return _mapping((key, value) for key, value in made)


def _documents(text: str) -> list[Any]:
    """The documents of a YAML text. bandit's B506 warns of a loader that can build any
    object; this one is a BaseLoader, which builds text, lists and mappings and nothing else
    (SafeLoader, which B506 accepts, would make 3.10 a 3.1 and NO a False)."""
    return list(yaml.load_all(text, _Loader))  # nosec B506 - builds text, lists and mappings only


def _entries(path: str, text: str) -> list[tuple[int, int, Rule]]:
    """The entries of a data file: a mapping with an `id:`, or an ID as a key. Every value
    stays as it is written: 3.10 is no 3.1 and NO no False. What one entry holds of another
    ID counts only if the file has no entry of its own for it. ValueError: no such file."""
    try:
        if path.lower().endswith(".toml"):
            data: Any = tomllib.loads(text, parse_float=str)
        elif path.lower().endswith(".json"):
            data = json.loads(text, parse_float=str, object_pairs_hook=_mapping)
        else:
            data = _documents(text)
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as err:
        mark = getattr(err, "problem_mark", None)
        why = f"line {mark.line + 1}: {getattr(err, 'problem', '')}" if mark else str(err)
        raise ValueError(f"it cannot be parsed, {why}") from err
    found: list[tuple[bool, Rule]] = []
    lines: dict[str, list[int]] = {}  # ID -> the lines that define it
    named: dict[str, int] = {}  # -> the first that names it
    for i, line in enumerate(text.splitlines(), 1):
        if m := _ID_LINE.match(line):
            lines.setdefault(m[1] or m[2] or m[3], []).append(i)
        for name in ID.findall(line):
            named.setdefault(name, i)

    def add(name: str, said: Any, inside: bool) -> None:
        at = lines.get(name) or [named.get(name, 1)]
        line = at.pop(0) if len(at) > 1 else at[0]
        title = said if isinstance(said, str) else ""
        if isinstance(said, dict):
            low = {str(k).lower(): v for k, v in said.items()}
            for key in ("title", "name", "text", "statement", "rule", "invariant", "decision",
                        "summary", "description"):  # fmt: skip
                if isinstance(low.get(key), str) and not title:
                    title = low[key].strip().splitlines()[0] if low[key].strip() else ""
        says = tuple(_values(said))
        if not any(map(_says, says)):
            return  # `INV-001: tests/test_money.py`: where it is checked, not what it is
        body = _shown(said)
        body = body if name in body else f"{name}: {body}"
        found.append((inside, _rule(name, body, path, line, title, says)))

    def walk(node: Any, deep: int = 0, inside: bool = False) -> None:
        if deep > 20:
            return
        if isinstance(node, dict):
            ids = [v for k, v in node.items() if str(k).lower() == "id" and isinstance(v, str)]
            own = [v for v in ids if ID.fullmatch(v)]
            for name in own:
                add(name, node, inside)
            inside = inside or bool(own)
            for key, value in node.items():
                if ID.fullmatch(str(key)):
                    for one in value if isinstance(value, _Twice) else [value]:
                        add(str(key), one, inside)
                elif value not in own:
                    walk(value, deep + 1, inside)
        elif isinstance(node, list):
            for value in node:
                walk(value, deep + 1, inside)

    walk(data)
    own = {id_key(rule.id) for inside, rule in found if not inside}
    return [(LINE, FULL, rule) for inside, rule in found
            if not (inside and id_key(rule.id) in own)]  # fmt: skip


def _values(value: Any, deep: int = 0) -> Iterable[str]:
    """The texts an entry holds, without its `id:`."""
    if deep > 20:
        return
    if isinstance(value, dict):
        for key, one in value.items():
            if str(key).lower() != "id":
                yield from _values(one, deep + 1)
    elif isinstance(value, list):
        for one in value:
            yield from _values(one, deep + 1)
    elif value is not None:
        yield str(value).lower() if isinstance(value, bool) else str(value)


def _shown(value: Any, deep: int = 0) -> str:
    """The value of an entry as text: the words as they are written, whatever the file."""
    if deep > 20:
        return "…"
    if isinstance(value, dict):
        parts = [(f"{key}:", v) for key, v in value.items()]
    elif isinstance(value, list):
        parts = [("-", v) for v in value]
    else:
        text = "" if value is None else str(value).strip()
        return text.lower() if isinstance(value, bool) else text
    out = []
    for name, v in parts:
        text = _shown(v, deep + 1)
        if "\n" in text or (isinstance(v, dict | list) and v):
            out += [name, *(f"  {line}" if line else "" for line in text.splitlines())]
        else:
            out.append(f"{name} {text}".rstrip())
    return "\n".join(out)


def unpacked(stream: IO[bytes], prefix: str) -> tuple[list[bytes], list[tuple[str, bytes]]]:
    """(the files outside `prefix` in their order, those under it) of one or more tar
    archives in a row. Nothing is written: the members are read, never extracted, and a
    file of the repository that is no text keeps only its name."""
    outside: list[bytes] = []
    inside: list[tuple[str, bytes]] = []
    with tarfile.open(fileobj=stream, mode="r|", ignore_zeros=True) as tar:
        for member in tar:
            path = member.name
            if member.issym() and path.startswith(prefix):
                inside.append((path[len(prefix) :], LINKED))
            data = tar.extractfile(member) if member.isfile() else None
            if data is None:
                continue
            if path.startswith(prefix):
                wanted = path.lower().endswith(TEXT)
                inside.append((path[len(prefix) :], data.read(MAX_FILE + 1) if wanted else b""))
            else:
                outside.append(data.read())
    return outside, inside
