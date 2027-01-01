"""What a prompt says of itself, in whatever words it was written (lane B, row B11).

A prompt of an older pack has headings, bold leads (`**Your task.** …`), labels, or parts in
capitals, often in one fenced block that is to be pasted. Here it is divided at these, and of
its parts four things are taken where they are there:

    files     that may be touched
    stops     the conditions on which the work ends and a person is asked
    tests     and gates its acceptance names, as in every other pack
    commands  that verify it, to be compared with the repository's own checks

A part that is not there is no problem, and what a part says that nobody can check by a
machine stays in the task's text: the reviewer reads it.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass, field

from .acceptance import RUNNERS, acceptance, in_command, is_test, short
from .markdown import BRACKETS, CODE, ITEM, fences, heading, plain, words
from .model import Named, Pack, Prompt
from .outline import PARTS, mended

_FILES = re.compile(
    r"^(?:files?|paths?|allowed (?:files?|paths?)|scope lock|repo paths(?: touched)?|"
    r"file scope|write scope|files? in scope)$|"
    r"\bfiles? (?:(?:that )?(?:you|it|this|the)\b.*\b)?(?:may|can|touched|allowed|to "
    r"(?:touch|create|"
    r"modify|edit|change|write|add|update))|\b(?:touch|edit|modify|change|write to|create) only\b|"
    r"\bonly (?:touch|edit|modify|change|write|create)\b|\bfiles? (?:created|modified|changed)\b"
)
_NOT_FILES = re.compile(r"\b(?:not|never|forbidden|off limits|out of scope|read)\b")
_STOPS = re.compile(
    r"^(?:hard )?stop(?:ping)?(?: (?:conditions?|criteria|rules?|and ask.*|if.*|when.*))$|"
    r"^(?:ask|escalate|halt|pause|abort)(?: (?:me|a person|a human|the owner|first))? (?:if|"
    r"when)\b|"
    r"^when to (?:stop|ask)\b"
)
_ACCEPTS = re.compile(
    r"^(?:the )?(?:acceptance|definition of done|dod|done|exit (?:criteria|gate)|success criteria)"
    r"(?: (?:criteria|tests?|when|means|if|checks?|gates?|looks like))*$|^(?:named |exact |new )?"
    r"tests?(?: (?:to (?:write|add|pass)|names?|that must pass))*$|^(?:ci )?gates?$|"
    r"^this (?:prompt )?is done when$"
)
_VERIFIES = re.compile(r"^(?:self )?(?:verif\w+|validation|validate|check your work|proof)\b")
_ENDS_LIST = re.compile(r"^\s*(?:#|`{3,}|~{3,})")
_LEAD = re.compile(r"^\s*(?:[-*+]\s+)?(\*\*|__)(?P<name>[^*_].{0,78}?)\1\s*(?P<mark>[:.—–-]*)\s*"
                   r"(?P<rest>.*)$")  # fmt: skip
_CAPITALS = re.compile(r"^\s{0,3}(?P<name>[A-Z][A-Z0-9 /&'’-]{2,48}[A-Z0-9])\s*(?:\([^()]*\)\s*)?"
                       r"(?::\s*(?P<rest>.*)|\s*)$")  # fmt: skip
_LABEL = re.compile(r"^\s{0,3}(?:[-*+]\s+)?(?P<name>[A-Z][\w "
                    r"/'’,-]{2,72}?)\s*(?:\([^()]{0,60}\)\s*)?"
                    r":(?:\s+(?P<rest>\S.*))?$")  # fmt: skip
_PASTED = {"", "text", "txt", "prompt", "markdown", "md", "plaintext", "claude"}
_SHELL = {"", "bash", "sh", "shell", "console", "zsh", "shell-session", "terminal", "powershell"}
_PATH = re.compile(
    r"(?<![\w/.@-])(?:\.{0,2}/)?(?:[\w@.*{}\[\]<>…-]+/)+(?:[\w@.*{}\[\]<>…-]+)?"
    r"|(?<![\w/.@-])[\w@*{}\[\]<>-]*[\w@*\]}>]\.[A-Za-z][A-Za-z0-9]{0,8}(?![\w/(])"
    r"|(?<![\w/.-])(?:Makefile|Dockerfile|Containerfile|Justfile|\.gitignore|\.env\.example)\b"
)
# what else a command line begins with; a word of these is a program wherever it stands
TOOLS = RUNNERS | {
    "ruff", "mypy", "black", "isort", "eslint", "prettier", "tsc", "biome", "shellcheck",
    "pre-commit", "bandit", "semgrep", "gitleaks", "trivy", "syft", "grype", "cosign", "actionlint",
    "hadolint", "yamllint", "markdownlint", "vale", "sqlfluff", "squawk", "psql", "sqlite3",
    "alembic", "atlas", "flyway", "dbt", "buf", "protoc", "openapi-generator", "spectral",
    "docker", "docker-compose", "podman", "kubectl", "helm", "kustomize", "kind", "k3d", "minikube",
    "tilt", "skaffold", "argocd", "flux", "istioctl", "terraform", "tofu", "terragrunt", "pulumi",
    "ansible-playbook", "packer", "vault", "bao", "conftest", "opa", "kyverno", "aws", "gcloud",
    "az", "gh", "glab", "flyctl", "fly", "vercel", "netlify", "wrangler", "supabase", "firebase",
    "heroku", "curl", "wget", "http", "nats", "redis-cli", "kafka-topics", "k6", "locust", "wrk",
    "ollama", "nvidia-smi", "xcodebuild", "xcrun", "adb", "fastlane", "expo", "eas", "storybook",
    "lighthouse", "cypress", "just", "task", "rake", "rubocop", "golangci-lint", "gofmt",
    "govulncheck",
    "rustfmt", "rustup", "clippy-driver", "java", "javac", "kotlinc", "swiftlint", "swiftformat",
    "dvc", "mlflow", "papermill", "jupyter", "ffmpeg", "git", "test", "grep", "rg", "diff", "cat",
    "ls", "find", "jq", "yq", "awk", "sed", "export", "cd", "source", "echo", "printf", "wc",
    "head",
    "tail", "tree", "stat", "du", "sha256sum", "true", "false", "set", "mkdir", "rm", "cp", "mv",
}  # fmt: skip
# these are in every image or in the shell itself, and prove nothing by themselves
SHELL = {
    "cd", "export", "source", "echo", "printf", "true", "false", "set", "mkdir", "rm", "cp", "mv",
    "test", "[", "ls", "cat", "wc", "head", "tail", "find", "grep", "diff", "awk", "sed", "stat",
    "du", "sha256sum", "sort", "uniq", "tr", "cut", "xargs", "tee", "env", "time", "timeout",
    "sleep",
    "bash", "sh", ".",
}  # fmt: skip


@dataclass
class Line:
    at: int  # from 1
    text: str
    code: str | None = None  # the language of the block it stands in; None: it stands in none


@dataclass
class Part:
    name: str  # in plain words: acceptance criteria
    at: int = 0
    kinds: frozenset[str] = frozenset()  # files, stops, accepts, verifies
    known: bool = False
    by: str = ""  # heading, lead, capitals, label
    lines: list[Line] = field(default_factory=list)


def kinds_of(name: str) -> frozenset[str]:
    """What a part with this name holds."""
    found = set()
    if _FILES.search(name) and not _NOT_FILES.search(name):
        found.add("files")
    if _STOPS.search(name):
        found.add("stops")
    if _ACCEPTS.search(name):
        found.add("accepts")
    if _VERIFIES.search(name):
        found |= {"accepts", "verifies"}
    return frozenset(found)


def said_by(lines: list[str], first: int) -> list[Line]:
    """The lines of a prompt as they speak: a block that is to be pasted is opened, any other
    is code. `first`: the number of the first line."""
    shown = mended(lines)[0]
    blocks = {a: b for a, b in fences(shown)}
    found: list[Line] = []
    i = 0
    while i < len(lines):
        if i not in blocks:
            found.append(Line(first + i, lines[i]))
            i += 1
            continue
        end = blocks[i]
        lang = re.sub(r"^[\s>*+-]*[`~]{3,}\s*", "", lines[i]).split(" ")[0].strip("{}. ").lower()
        inner = shown[i + 1 : end]
        if lang in _PASTED and _speaks(inner, lines):
            found.append(Line(first + i, ""))
            found += said_by(lines[i + 1 : end], first + i + 1)
        else:
            found += [Line(first + n, lines[n], lang) for n in range(i + 1, end)]
        found.append(Line(first + end, ""))
        i = end + 1
    return found


def _speaks(inner: list[str], whole: list[str]) -> bool:
    """Whether a block is the prompt itself: it has parts of one, or most of the text."""
    said = [line for line in inner if line.strip()]
    named = [p for p in map(_begins, inner) if p and p[0].known]
    return len(named) > 1 or (
        len(said) * 2 >= sum(1 for line in whole if line.strip()) and
        sum(len(line.split()) > 4 for line in said) * 2 >= len(said)
    )  # fmt: skip


def _begins(line: str) -> tuple[Part, str] | None:
    """(the part that begins in this line, what else stands in it)."""
    if h := heading(line):
        name = words(re.sub(r"^\W*\d{1,3}(?:\.\d+)*[.)]?\s+", "", plain(h[1])))
        return Part(name, 0, kinds_of(name), name in PARTS, "heading"), ""
    if m := _LEAD.match(line):
        name = words(m["name"])
        known = name in PARTS or bool(kinds_of(name))
        ended = m["mark"].strip("—–-") or m["name"].rstrip()[-1:] in ".:?" or not m["rest"]
        if name and (ended or (known and m["mark"])):
            return Part(name, 0, kinds_of(name), known, "lead"), m["rest"]
    if m := _CAPITALS.match(line):
        name = words(m["name"])
        known = name in PARTS or bool(kinds_of(name))
        if known or m["rest"] is None or len(name.split()) < 4:
            return Part(name, 0, kinds_of(name), known, "capitals"), m["rest"] or ""
    if m := _LABEL.match(line):
        name = words(m["name"])
        known = name in PARTS or bool(kinds_of(name))
        if known or not m["rest"]:
            return Part(name, 0, kinds_of(name), known, "label"), m["rest"] or ""
    return None


_RANK = {"heading": 0, "capitals": 1, "lead": 2, "label": 3}


def parts_of(pack: Pack, prompt: Prompt) -> list[Part]:
    """A prompt divided at its headings, leads and labels; the first part has no name."""
    lines = pack.lines[prompt.span.start : prompt.span.stop]
    found = [Part("", prompt.span.start + 1)]
    above: Part | None = None  # the last one of a higher rank that is known
    for line in said_by(lines, prompt.span.start + 1):
        begun = _begins(line.text) if line.code is None and line.text.strip() else None
        if begun is None:
            found[-1].lines.append(line)
            continue
        part, rest = begun
        part.at = line.at
        if above and _RANK[part.by] <= _RANK[above.by]:
            above = None
        if not part.known and above:  # **Unit.** below ### Acceptance criteria
            part.kinds = above.kinds
        elif part.kinds and (above is None or _RANK[part.by] < _RANK[above.by]):
            above = part
        elif part.known and not part.kinds and part.by != "label":
            above = None
        if part.by in ("lead", "label") and not part.known and not part.kinds and (
                part.by == "label"):  # fmt: skip
            above = None
        if rest.strip():
            part.lines.append(Line(line.at, rest))
        found.append(part)
    return found


# --- what is taken from them -------------------------------------------------------------------


def read(pack: Pack, prompt: Prompt) -> None:
    """The parts of an older pack's prompt, into the prompt. What is unclear is a doubt."""
    parts = parts_of(pack, prompt)
    prompt.files = _once(n for p in parts if "files" in p.kinds for n in _files(p))
    prompt.stops = [s for p in parts if "stops" in p.kinds for s in _sentences(p)]
    prompt.repository = prompt.repository or _repository(parts)
    accepts = [p for p in parts if "accepts" in p.kinds]
    prompt.done = [p.at for p in accepts if "verifies" not in p.kinds]
    prompt.commands = _once(c for p in accepts for c in _commands(p))
    shadow = Pack(path=pack.path, form=pack.form, gates=pack.gates)
    tests: list[Named] = []
    gates: list[Named] = []
    for part in accepts:
        lines = [(line.at - 1, line.text) for line in part.lines if line.code is None]
        if part.name in ("tests", "test") or part.name.startswith(("named test", "exact test")):
            lines = _under("Tests:", part.at - 1, lines)
        elif re.search(r"\bgates?$", part.name) and "exit" not in part.name:
            lines = _under("CI gates:", part.at - 1, lines)
        t, g = acceptance(lines, shadow)
        tests += t
        gates += g
    prompt.tests = _once(tests)
    prompt.gates = _once(gates)
    for problem in shadow.problems:
        pack.doubt(problem.line, f"prompt {prompt.number}: {problem.message}")
    pack.notes += shadow.notes
    for command in prompt.commands:
        there = {t.name for t in prompt.tests}
        prompt.tests += [Named(name, command.line) for name in in_command(command.name)
                         if is_test(name) and name not in there]  # fmt: skip


def _under(label: str, at: int, lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The lines of a list with the label that names it, on its own line. They count from 0
    here, as the acceptance is read."""
    if lines and lines[0][0] == at:
        return [(at, f"{label} {lines[0][1]}"), *lines[1:]]
    return [(at, label), *lines] if lines else []


def _once(names: Iterable[Named]) -> list[Named]:
    return list({n.name: n for n in reversed(list(names))}.values())[::-1]


def _of_the_list(part: Part) -> list[Line]:
    """The lines that belong to a part: below a label only its list, not the text after it."""
    if part.by not in ("label", "lead"):
        return part.lines
    kept: list[Line] = []
    listed = gap = False
    for line in part.lines:
        if not line.text.strip():
            gap = True
            continue
        item = bool(ITEM.match(line.text)) or line.code is not None
        if listed and gap and not item and not line.text[:1].isspace():
            break
        listed = listed or item
        gap = False
        kept.append(line)
    return kept


def _files(part: Part) -> Iterable[Named]:
    for line in _of_the_list(part):
        text = line.text
        if re.search(r"\b(?:not|never|except|outside|nothing else)\b", text) and "`" not in text:
            continue
        spans = [m[2].strip() for m in CODE.finditer(text)]
        named = [s for s in spans if _PATH.fullmatch(s)]
        if not named:
            m = ITEM.match(text)
            bare = BRACKETS.sub(" ", m[1] if m else text)
            named = [n.rstrip(".,;") for n in _PATH.findall(re.split(r"\s[—–]\s", bare)[0])]
        elif cut := re.search(r"\b(?:not|never|except|but not)\b", text):
            named = [s for s in named if text.find(s) < cut.start()]
        yield from (Named(n, line.at) for n in named if n and not n.startswith("http"))


def _sentences(part: Part) -> list[Named]:
    """The items of a list, or the paragraphs of a text."""
    found: list[Named] = []
    fresh = True
    for line in _of_the_list(part) if part.by == "label" else part.lines:
        text = line.text.strip()
        if not text or line.code is not None or re.fullmatch(r"[-*_=]{3,}", text):
            fresh = True
            continue
        item = ITEM.match(line.text)
        if item and len(line.text) - len(line.text.lstrip()) < 2 or fresh:
            found.append(Named(item[1].strip() if item else text, line.at))
        else:
            found[-1] = Named(f"{found[-1].name} {text}", found[-1].line)
        fresh = False
    return [f for f in found if re.search(r"\w", f.name) and words(f.name) not in ("none", "n a")]


def _repository(parts: list[Part]) -> str:
    """`REPO: tern` in capitals or as a label."""
    for part in parts:
        if part.name in ("repo", "repository", "target repo", "target repository") and part.lines:
            text = plain(part.lines[0].text).split(" (")[0].strip().rstrip(".")
            m = re.fullmatch(r"(?:https?://[^/\s]+/|git@[^:\s]+:)?([\w.-]+(?:/[\w.-]+)?)", text)
            if m:
                return re.sub(r"\.git$", "", m[1])
    return ""


def _commands(part: Part) -> Iterable[Named]:
    """Command lines: those of a block in a shell's language, what is marked as one in the text,
    and in a part that verifies a bare line that begins with a program."""
    for lang, lines in _blocks(part):
        if lang is not None:
            if lang in _SHELL:
                yield from _of_a_block(lines, lang)
            continue
        line = lines[0]
        text = line.text.strip()
        spans = [m[2].strip() for m in CODE.finditer(line.text)]
        found = [s for s in spans if _is_command(s, "verifies" in part.kinds)]
        yield from (Named(s, line.at) for s in found)
        if not spans and "verifies" in part.kinds:
            bare = re.sub(r"^(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?|^[$]\s+", "", text)
            if " " in bare and _program(bare) in TOOLS - SHELL and not re.search(r"[.!?]$", bare):
                yield Named(re.split(r"\s+(?:—|–|->|→|passes|is (?:green|clean))(?:\s|$)", bare)[0],
                            line.at)  # fmt: skip


def _blocks(part: Part) -> Iterable[tuple[str | None, list[Line]]]:
    """The lines of each code block together, any other line by itself."""
    held: list[Line] = []
    for line in part.lines:
        if held and (line.code != held[-1].code or line.at != held[-1].at + 1):
            yield held[0].code, held
            held = []
        if line.code is None:
            yield None, [line]
        else:
            held.append(line)
    if held:
        yield held[0].code, held


# a line that goes on below: a here-document, a loop, a function
_LONG = re.compile(r"<<-?\s*['\"]?\w|^\s*(?:for|while|until|if|case|function)\s|[{(]\s*$")
_SETS = {"cd", "export", "source", ".", "set", "pushd", "unset", "alias"}


def _of_a_block(lines: list[Line], lang: str) -> Iterable[Named]:
    """The commands of a block, one a line; what only sets the place or the environment goes
    before each that follows it. Of a session with prompts, only what was typed."""
    typed = [n for n in lines if re.match(r"^\s*[$%]\s+\S", n.text)]
    lines = typed or lines
    said = [n for n in lines if n.text.strip() and not n.text.lstrip().startswith("#")]
    if any(_LONG.search(n.text) for n in said):
        if lang:
            yield Named("\n".join(n.text for n in lines).strip("\n"), said[0].at)
        return
    held, before = "", []
    for line in said:
        text = re.sub(r"^[$%]\s+", "", line.text.strip())
        text = f"{held} {text}".strip()
        if text.endswith("\\"):
            held = text[:-1].strip()
            continue
        held = ""
        text = re.sub(r"\s+#\s.*$", "", text)
        steps = steps_of(text)
        if steps and all(argv[0] in _SETS for argv in steps) or not steps:
            if "activate" not in text:  # the image has its own environment
                before.append(text)
        elif lang or _program(text) in TOOLS:
            yield Named(" && ".join([*before, text]), line.at)


def _program(text: str) -> str:
    """The first word of a command that is one: without what it sets before."""
    try:
        argv = shlex.split(text)
    except ValueError:
        argv = text.split()
    while argv and re.match(r"^[A-Za-z_]\w*=", argv[0]):
        argv = argv[1:]
    return argv[0].rsplit("/", 1)[-1] if argv else ""


def _is_command(text: str, verifies: bool) -> bool:
    program = _program(text)
    if is_test(text) or not program:
        return False
    if program in TOOLS - SHELL:
        return " " in text or verifies
    return bool(re.match(r"^(?:\./|scripts?/|bin/)[\w./-]+(?:\s|$)", text)) and (
        " " in text or verifies)  # fmt: skip


# words of the shell itself: what follows is the command
_WORDS = {"!", "do", "then", "else", "elif", "if", "while", "until", "time", "{", "}"}
_NO_STEP = {"for", "case", "esac", "done", "fi", "select", "function"}
_HERE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n\s*\2(?=\n|$)", re.S)


def steps_of(command: str) -> list[list[str]]:
    """The programs a command line runs, each with its arguments: `cd api && DB=x pytest -q` is
    [[cd, api], [pytest, -q]]."""
    text = _HERE.sub(r"\3", command).replace("\\\n", " ").replace("\n", " ; ")
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        parts = list(lexer)
    except ValueError:
        parts = text.split()
    found: list[list[str]] = [[]]
    for word in parts:
        if re.fullmatch(r"[;&|()]+", word):
            found.append([])
        else:
            found[-1].append(word)
    out = []
    for argv in found:
        while argv and (argv[0] in _WORDS or re.match(r"^[A-Za-z_]\w*=", argv[0])):
            argv = argv[1:]
        cut = next((i for i, word in enumerate(argv) if re.fullmatch(r"[<>&]+", word)), len(argv))
        argv = argv[:cut]  # `> out.txt`
        if argv and re.fullmatch(r"\d", argv[-1]) and cut:
            argv = argv[:-1] if len(argv) > 1 else argv  # 2>&1
        if argv and argv[0] not in _NO_STEP:
            out.append(argv)
    return out


__all__ = ["Part", "SHELL", "kinds_of", "parts_of", "read", "short", "steps_of"]
