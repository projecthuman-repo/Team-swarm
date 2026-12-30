"""What a manifest, a container file or a CI file names (PHC-fit round, lane D, D4).

`names_in(path, text)` gives (where, name) for each: `npm`, `pypi`, `go`, `crates`,
`images` without registry and tag, `charts` of Helm, `actions` of a workflow. agent/canon.py
compares them; scripts/profile_stack.py proposes a profile from them.

The files come from the change that is judged, so nothing here may hang, raise or grow
without a bound: every pattern is linear, a file that does not parse is NotRead, and so is
one nested deeper than Python reads. YAML is read event by event, never constructed; what is
no YAML (a Helm template) is read line by line, and the caller is told.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

MAX_DEPTH = 500
MAX_SLOW = 1 << 18  # YAML without libyaml: some MB would take minutes
MAX_WORD = 500  # of an image's name, or of a part of it
MAX_TOML = 1 << 20  # a table for each two characters: 8 MB of `a.a.a` take 2 GB
MAX_PARTS = 30  # of a dotted name in it
UNKNOWN = "unknown"  # where a line stands whose image cannot be told
_CODE = (".md", ".rst", ".py", ".js", ".ts", ".go", ".rs", ".java", ".html", ".lock", ".tpl",
         ".dockerignore", ".containerignore")  # fmt: skip


class NotRead(Exception):
    """The file does not parse. `deep`: it may for a tool that nests deeper than Python."""

    def __init__(self, why: str, deep: bool = False) -> None:
        super().__init__(why)
        self.deep = deep


# --- which files -------------------------------------------------------------------------------


def _dockerfile(name: str) -> bool:
    name = name.lower()
    return not name.endswith(_CODE) and bool(
        re.fullmatch(r"(docker|container)file([._-].*)?|.*\.(docker|container)file", name)
    )


def requirements(path: str) -> bool:
    folder, name = os.path.split(path)
    return name.endswith((".txt", ".in")) and ("requirements" in name or os.path.basename(folder)
                                               == "requirements")  # fmt: skip


_BY_NAME = re.compile(
    r"(docker-)?compose([._-].*)?\.(ya?ml|json)|\.?devcontainer\.json|values([._-].*)?\.ya?ml|"
    r"(action|chart|requirements|kustomization|\.(gitlab-ci|woodpecker|drone))\.ya?ml",
    re.I)  # fmt: skip
_CI = re.compile(r"(^|/)\.(forgejo|gitea|github|woodpecker)/(workflows/)?[^/]+\.ya?ml$")
_PACKAGES = ("package.json", "deno.json", "deno.jsonc", "pyproject.toml", "Pipfile", "go.mod",
             "Cargo.toml")  # fmt: skip


def certain(path: str) -> bool:
    """Its name says that it is a manifest: one that cannot be read is not passed over."""
    name = os.path.basename(path)
    return bool(name in _PACKAGES or requirements(path) or _dockerfile(name)
                or _BY_NAME.fullmatch(name) or _CI.search(path))  # fmt: skip


def speaks(path: str) -> bool:
    """A file of a kind that may name things; by its path alone, before anything is read."""
    return certain(path) or path.endswith((".yml", ".yaml", ".json"))


# --- small readers --------------------------------------------------------------------------------

_JSON_TOKEN = re.compile(r'("[^"\\]*(?:\\.[^"\\]*)*(?:"|\\?\Z))|//[^\n]*|/\*.*?(?:\*/|\Z)', re.S)
_LAST_COMMA = re.compile(r'("[^"\\]*(?:\\.[^"\\]*)*(?:"|\\?\Z))|,(?=\s*[}\]])', re.S)


def _integer(digits: str) -> int | float:
    return int(digits) if len(digits) < 400 else float(digits)  # Python refuses thousands


def jsonc(text: str) -> Any:
    """JSON, also with comments and last commas. ValueError when it is not even that."""
    try:
        return json.loads(text, parse_int=_integer)
    except ValueError:
        plain = _JSON_TOKEN.sub(lambda m: m.group(1) or " ", text)
        plain = _LAST_COMMA.sub(lambda m: m.group(1) or "", plain)
        return json.loads(plain, parse_int=_integer)


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _under(data: Any, *keys: str) -> dict:
    for key in keys:
        data = _dict(data).get(key)
    return _dict(data)


# --- packages -------------------------------------------------------------------------


def requirement(line: Any) -> str:
    """The project a requirement names, as PyPI writes it (PEP 503, 508); "" for a line of
    another kind. A line of prose is of another kind: a name is followed by what may follow."""
    if not isinstance(line, str):
        return ""
    line = re.sub(r"^\s*(-e|--editable)[\s=]\s*", "", line[:2000]).strip()
    m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(?=$|[<>=!~;@#(\\]|--)", line)
    if m is None:
        m = re.search(r"[#&]egg=([A-Za-z0-9][A-Za-z0-9._-]*)", line) or re.search(
            r"/([A-Za-z0-9][A-Za-z0-9._]*(?:-[A-Za-z][A-Za-z0-9._]*)*)-\d[^/\s]*\.(?:whl|tar\.gz|zip)",
            line)  # fmt: skip
    return re.sub(r"[-_.]+", "-", m.group(1)).lower() if m else ""


def _npm(data: Any) -> Iterable[str]:
    for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        for name, spec in _under(data, key).items():
            yield str(name)
            yield from _npm_spec(spec)
    waiting = [_under(data, "overrides"), _under(data, "resolutions"),
               _under(data, "pnpm", "overrides")]  # fmt: skip
    while waiting:  # what a dependency brings is not the change's choice; what replaces it is
        for spec in waiting.pop().values():
            if isinstance(spec, dict):
                waiting.append(spec)
            else:
                yield from _npm_spec(spec)


def _npm_spec(spec: Any) -> Iterable[str]:
    """What a version says that is no version: an alias, a repository, an archive."""
    spec = str(spec)[:2000]
    if spec.startswith((".", "/", "~")):  # a folder of this repository
        return
    if m := re.match(r"(?i)npm:(@?[^@\s]+)", spec):
        yield m.group(1)
    elif m := re.match(r"https?://[^/]+/(@[^/]+/[^/]+|[^/]+)/-/", spec):
        yield m.group(1)
    elif m := re.match(r"(?i)(?:(?:github|gitlab|bitbucket):|git\+\w+://[^/]+/|git://[^/]+/|"
                       r"(?:ssh://)?git@[^/:]+[:/]|https?://(?:github|gitlab|bitbucket)\.\w+/)?[\w.-]+/([\w.-]+?)"
                       r"(?:\.git)?(?:[#/]|$)", spec):  # fmt: skip
        yield m.group(1)


def _deno(data: Any) -> Iterable[str]:
    for table in (_under(data, "imports"), *_under(data, "scopes").values()):
        for spec in _dict(table).values():
            if m := re.match(r"(?i)npm:/?(@[^/@\s]+/[^/@\s]+|[^/@\s]+)", str(spec)):
                yield m.group(1)


def _pyproject(data: dict) -> Iterable[str]:
    lists = [_under(data, "project").get("dependencies"),
             _under(data, "build-system").get("requires"),
             _under(data, "tool", "uv").get("dev-dependencies"),
             *_under(data, "project", "optional-dependencies").values(),
             *_under(data, "dependency-groups").values(),
             *_under(data, "tool", "pdm", "dev-dependencies").values(),
             *(_dict(e).get(k) for e in _under(data, "tool", "hatch", "envs").values()
               for k in ("dependencies", "extra-dependencies"))]  # fmt: skip
    for lines in lists:
        yield from (requirement(line) for line in (lines if isinstance(lines, list) else []))
    poetry = _under(data, "tool", "poetry")
    for table in (poetry, *_under(poetry, "group").values()):
        for key in ("dependencies", "dev-dependencies"):
            yield from (requirement(name) for name in _under(table, key))


def _cargo(data: Any) -> Iterable[str]:
    waiting = [data]
    while waiting:
        for key, value in _dict(waiting.pop()).items():
            if key.endswith("dependencies"):
                for name, spec in _dict(value).items():
                    yield str(_dict(spec).get("package", name))
            waiting.append(value)


def _go(text: str) -> Iterable[str]:
    block = ""
    for line in text.splitlines():
        code, _, comment = line.partition("//")
        words = [w.strip("\"'`") for w in code.split()]
        if words[:1] == [")"]:
            block = ""
        elif words[1:2] == ["("]:
            block = words[0]
        elif words:
            verb, rest = (block, words) if block else (words[0], words[1:])
            if verb == "require" and rest and "indirect" not in comment.split():
                yield rest[0]
            elif verb == "replace" and "=>" in rest[:-1]:
                there = rest[rest.index("=>") + 1]
                yield "" if there.startswith((".", "/")) else there


# --- images ---------------------------------------------------------------------------


def expand(text: str, given: dict[str, str] | None = None) -> str:
    """${X:-default} and $X, with what is given; a name nobody gives is nothing."""
    given = given or {}
    text = re.sub(r"\$?\{\{[^{}]{0,500}\}\}", "", text[:4000])  # a template's, a workflow's

    def value(m: re.Match) -> str:
        here = given.get(m[1] or m[2], "")
        return m[4] if m[3] and (m[3] == "-" and not here or m[3] == "+" and here) else here

    for _ in range(8):  # the innermost first
        done = re.sub(r"\$(\w+)|\$\{(\w+)(?::?([-+?])([^${}]{0,500}))?\}", value, text)
        if done == text:
            break
        text = done[:4000]  # each round can multiply it
    return text


def image_name(ref: str, given: dict[str, str] | None = None) -> str:
    """docker.io/library/redis:7@sha256:… -> redis; public.ecr.aws/docker/library/x -> x"""
    ref = expand(ref.strip().strip("\"'"), given)
    ref = re.sub(r"^\w[\w+.-]*://", "", ref).split("@")[0].strip("/")
    while True:
        first, slash, rest = ref.partition("/")
        if not slash or not ("." in first or ":" in first or first == "localhost"):
            break
        ref = rest
    ref = re.sub(r"^(.*/)?library/", "", ref)
    last = ref.rpartition("/")[2]
    return ref[: len(ref) - len(last)] + last.split(":")[0]


_WORDS = re.compile(r"""(?:[^\s"'\\]+|\\.?|"[^"\\]*(?:\\.[^"\\]*)*(?:"|\\?\Z)|'[^']*(?:'|\Z))+""",
                    re.S)  # fmt: skip


def _heredocs(words: list[str]) -> list[tuple[str, bool]]:
    """(the word that ends it, tabs may stand before it) of an instruction's here-documents:
    a word of its own, `<<EOF`, `3<<-"END-OF-FILE"`; not `<<<` and not `1<<n`."""
    found = (re.fullmatch(r"\d*<<(-?)([^<]+)", w) for w in words)
    return [(re.sub(r"[\"'\\]", "", m[2]), bool(m[1])) for m in found if m]


def _instructions(text: str) -> Iterable[list[str]]:
    """A Containerfile's instructions in words, split and joined as BuildKit's parser does;
    comments and the text of here-documents left out."""
    lines = [line.rstrip("\r") for line in text.split("\n")]
    escape = "\\"
    for line in lines:  # directives stand at the very top, before any other comment
        m = re.match(r"#[ \t]*(syntax|escape|check)[ \t]*=[ \t]*(\S)", line, re.I)
        if m is None:
            break
        if m[1].lower() == "escape":
            escape = m[2]
    parts: list[str] = []
    until: list[tuple[str, bool]] = []
    for at, line in enumerate([*lines, ""]):
        if until:
            word, tabs = until[-1]
            if (line.lstrip("\t") if tabs else line) == word:
                until.pop()
            continue
        if at < len(lines) and (line.lstrip().startswith("#") or not line.strip()):
            continue
        bare = line.rstrip(" \t")
        if bare.endswith(escape) and not bare.endswith(escape * 2):
            parts.append(bare[:-1])
            continue
        whole = "".join([*parts, line])
        parts = []
        words = whole.split()
        first = 1 if words and words[0].upper() == "ONBUILD" else 0
        if words[first:] and words[first].upper() in ("RUN", "COPY", "ADD"):
            words = _WORDS.findall(whole)  # a blank may stand in quotes there
            until = _heredocs(words)[::-1]
        yield words[first:]


def _bare(word: str) -> str:
    return re.sub(r"[\"'`\\]", "", word)  # quotes and escapes; no image's name has one


def _plain(word: str, given: dict[str, str]) -> str:
    """A word as Docker reads it, with what is given. What cannot be told stays a ${…}."""
    return expand(_bare(word), given) if len(word) <= 4000 else "${…}"


def _containerfile(text: str) -> Iterable[tuple[str, str]]:
    """The images FROM, COPY --from and RUN --mount name; not the file's own stages. A FROM
    whose image cannot be told (`${A%x}`) is UNKNOWN."""
    given: dict[str, str] = {}
    own: set[str] = set()
    stages = 0
    for verb, *words in (w for w in _instructions(text) if w):
        flags = list(itertools.takewhile(lambda w: w.startswith("--"), words))
        rest, refs = words[len(flags) :], []
        if verb.upper() == "ARG" and not stages:  # one inside a stage is not for a FROM
            for name, equals, value in (w.partition("=") for w in rest):
                if equals:
                    given[name] = _plain(value, given)[:MAX_WORD]
        elif verb.upper() == "FROM":
            refs = rest[:1]
            stages += 1
        elif verb.upper() in ("COPY", "ADD"):
            refs = [f[7:] for f in map(_bare, flags) if f.startswith("--from=")]
        elif verb.upper() == "RUN":
            refs = [m for f in map(_bare, flags)
                    for m in re.findall(r"(?:^--mount=|,)from=([^,\s]+)", f)]  # fmt: skip
        for ref in refs:
            plain = _plain(ref, given)
            name = image_name(re.sub(r"\$\{.*", "%", plain))
            if "$" in plain and "%" in name:
                if verb.upper() == "FROM":
                    yield UNKNOWN, f"FROM {ref[:MAX_WORD]}"
            elif plain.lower() not in own and not plain.isdigit():
                yield "images", name
        if verb.upper() == "FROM" and len(rest) > 2 and rest[1].upper() == "AS":
            own.add(rest[2].lower())


# --- YAML -----------------------------------------------------------------------------


@dataclass
class _At:
    """An open mapping or list: the key it stands under, and what was read of it."""

    under: str
    mapping: bool
    key: str | None = None  # the key whose value comes next
    keys: set[str] = field(default_factory=set)
    said: list[tuple[str, str]] = field(default_factory=list)  # its scalars


# where `image: redis` is a container's, and not a picture's or a card's
_ROOTS = {"apiVersion", "services", "jobs", "steps", "pipeline", "pipelines", "runs", "releases",
          "helmCharts"}  # fmt: skip
_BESIDE = {"command", "args", "env", "environment", "ports", "volumes", "volumeMounts", "script",
           "entrypoint", "imagePullPolicy", "commands", "restart", "depends_on", "tag"}  # fmt: skip


def _yaml(text: str, shaped: bool = False) -> list[tuple[str, str]] | None:
    """What a YAML file names; None when it is none (a template) or there is no fast parser
    for one of its length. `shaped`: by its name it is a manifest. Event by event: the
    parser's own graph is built by recursion, and a file nested deep enough ends the process
    there."""
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:  # the agent's image has it only through its engine
        return None
    loader = getattr(yaml, "CSafeLoader", None)
    if loader is None and len(text) > MAX_SLOW:
        return None
    found: list[tuple[str, str]] = []
    document: list[tuple[str, str, bool]] = []
    anchors: dict[str, str] = {}
    root = _At("", False)
    stack = [root]
    try:
        for event in yaml.parse(text, Loader=loader or yaml.SafeLoader):
            here = stack[-1]
            if isinstance(event, yaml.CollectionStartEvent):
                here.keys.add(here.key or "")
                under = (here.key or "") if here.mapping else here.under
                stack.append(_At(under, isinstance(event, yaml.MappingStartEvent)))
                if len(stack) > MAX_DEPTH:
                    raise NotRead("it is nested too deep to be read", deep=True)
            elif isinstance(event, yaml.CollectionEndEvent):
                root = stack.pop()  # the last one to go is the document's own
                document += _names(root)
                here = stack[-1]
                here.key = "" if here.mapping and here.key is None else None  # a key, or a value
            elif isinstance(event, yaml.DocumentEndEvent):
                known = shaped or bool(root.keys & _ROOTS)
                found += [(where, name) for where, name, sure in document if sure or known]
                document, root = [], _At("", False)
            elif isinstance(event, (yaml.ScalarEvent, yaml.AliasEvent)):
                if isinstance(event, yaml.AliasEvent):
                    value = anchors.get(event.anchor, "")
                else:
                    value = event.value
                    anchors[event.anchor or ""] = value
                if here.mapping and here.key is None:
                    here.key = value
                else:
                    here.keys.add(here.key or "")
                    here.said.append((here.key or "", value))
                    here.key = None
    except (yaml.YAMLError, ValueError):
        return None
    return found


def _action(value: str) -> set[str]:
    """owner/name of what a workflow uses, and that with its folder; also of an address."""
    path = re.sub(r"^\w+://[^/]+/", "", value).split("@")[0]
    owner, _, rest = path.partition("/")
    name, slash, folder = rest.partition("/")
    whole = f"{owner}/{name.removesuffix('.git')}"
    return {whole, whole + slash + folder.rstrip("/")}


def _names(at: _At) -> Iterable[tuple[str, str, bool]]:
    """(where, name, whatever kind of file it stands in)"""
    for key, value in at.said:
        if value.startswith(("docker://", "docker-image://")):
            yield "images", image_name(value), True
        elif key == "image":
            if not re.search(r"(?i)\.(png|jpe?g|svg|gif|webp|avif|ico)$", value):
                whole = re.search(r"[:/@]", expand(value)) or at.keys & _BESIDE
                yield "images", image_name(value), bool(whole)
        elif key == "newName" and at.under == "images":  # kustomize
            yield "images", image_name(value), True
        elif key == "container" and at.keys & {"steps", "runs-on"}:  # a job
            yield "images", image_name(value), True
        elif key == "repository" and (at.under.lower().endswith("image") or at.keys & {
                "tag", "digest", "pullPolicy", "registry"}):  # fmt: skip
            yield "images", image_name(value), True  # Helm's values
        elif key == "uses" and not value.startswith("."):
            yield from (("actions", name, True) for name in _action(value))
        elif key == "chart" or (key == "name" and (at.under == "helmCharts" or (
                at.under == "dependencies" and at.keys & {"repository", "version"}))):  # fmt: skip
            yield "charts", value.rstrip("/").rpartition("/")[2], False
        elif key == "dockerfile_inline":
            yield from ((where, name, True) for where, name in _containerfile(value))


_LINE = re.compile(r"(?:^|[\s{,])[\"']?(image|repository|newName|uses)[\"']?\s*:[ \t]*"
                   r"(\"[^\"\n]{1,500}\"|'[^'\n]{1,500}'|(?:\$\{[^}\n]{0,500}\}|\{\{[^}\n]{0,500}\}\}"
                   r"|[^\s,{}\"']){1,500})")  # fmt: skip


def _template(text: str) -> Iterable[tuple[str, str]]:
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*", "", line)
        for key, value in _LINE.findall(line):
            value = value.strip("\"'")
            if key != "uses":
                yield "images", image_name(value)
            elif not value.startswith((".", "docker:")):
                yield from (("actions", name) for name in _action(value))
        yield from (("images", image_name(m)) for m in re.findall(r"docker://([^\s\"']+)", line))


# --- one file ---------------------------------------------------------------------------


def _yaml_or_lines(path: str, text: str, by_line: list[str]) -> Iterable[tuple[str, str]]:
    found = _yaml(text, certain(path))
    if found is None:
        by_line.append(path)
        return _template(text)
    return found


_TOML_TEXT = re.compile(
    r'''"""[^"\\]*(?:(?:\\.|"(?!""))[^"\\]*)*(?:"{3,5}|\\?\Z)|"[^"\\\n]*(?:\\[^\n][^"\\\n]*)*"?'''
    r"""|'''[^']*(?:'(?!'')[^']*)*(?:'{3,5}|\Z)|'[^'\n]*'?|\#[^\n]*""", re.S)  # fmt: skip


def _toml(text: str) -> dict:
    """tomllib walks a dotted name part by part, and a table's again for each key in it."""
    if len(text) > MAX_TOML:
        raise NotRead(f"it is longer than {MAX_TOML >> 20} MB, which is much for TOML", deep=True)
    names = re.split(r"[=,\[\]{}\n]", _TOML_TEXT.sub("_", text))
    if any(name.count(".") >= MAX_PARTS for name in names):
        raise NotRead(f"it has a name of more than {MAX_PARTS} parts", deep=True)
    return tomllib.loads(text)


def _read(path: str, text: str, by_line: list[str]) -> Iterable[tuple[str, str]]:
    name = os.path.basename(path)
    if name == "package.json":
        yield from (("npm", n) for n in _npm(jsonc(text)))
    elif name in ("deno.json", "deno.jsonc"):
        yield from (("npm", n) for n in _deno(jsonc(text)))
    elif name == "pyproject.toml":
        yield from (("pypi", n) for n in _pyproject(_toml(text)))
    elif name == "Pipfile":
        data = _toml(text)
        for key in ("packages", "dev-packages"):
            yield from (("pypi", requirement(n)) for n in _under(data, key))
    elif name == "go.mod":
        yield from (("go", n) for n in _go(text))
    elif name == "Cargo.toml":
        yield from (("crates", n) for n in _cargo(_toml(text)))
    elif _dockerfile(name):
        yield from _containerfile(text)
    elif name.endswith((".yml", ".yaml")):
        yield from _yaml_or_lines(path, text, by_line)
    elif name.endswith(".json") and (certain(path) or '"apiVersion"' in text):
        # it is YAML, but for what JSON writes in two halves: 😀
        plain = re.sub(r"\\(?:(ud[89a-f]..)|.)", lambda m: "?" if m[1] else m[0],
                       json.dumps(jsonc(text), indent=0))  # fmt: skip
        yield from _yaml_or_lines(path, plain, by_line)
    elif not name.endswith(".json"):  # requirements, or a file one of them includes
        yield from (("pypi", requirement(line)) for line in text.splitlines())


def names_in(path: str, text: str, by_line: list[str] | None = None) -> set[tuple[str, str]]:
    """{(where, name)} a file names. NotRead when it does not parse; `by_line` gets the path
    when only its lines were read: less is seen that way."""
    text = text.removeprefix("\ufeff")
    said = by_line if by_line is not None else []
    try:
        return {(where, name) for where, name in _read(path, text, said) if name}
    except RecursionError as err:
        raise NotRead("it is nested too deep to be read", deep=True) from err
    except ValueError as err:
        raise NotRead(f"it does not parse ({str(err)[:200]})") from err


def includes(path: str, text: str) -> set[str]:
    """The requirements files another one (`-r`) or a pyproject.toml (setuptools) reads, as
    paths of the repository."""
    if os.path.basename(path) == "pyproject.toml":
        try:
            dynamic = _under(_toml(text), "tool", "setuptools", "dynamic")
        except (NotRead, ValueError, RecursionError):
            return set()
        tables = [dynamic.get("dependencies"), *_under(dynamic, "optional-dependencies").values()]
        given = [_dict(t).get("file") for t in tables]
        found = [str(f) for g in given for f in (g if isinstance(g, list) else [g]) if f]
    else:
        found = re.findall(r"(?m)^[ \t]*(?:-r|--requirement)[ \t=]*([^\s#]+)", text)
    return {os.path.normpath(os.path.join(os.path.dirname(path), f)) for f in found}
