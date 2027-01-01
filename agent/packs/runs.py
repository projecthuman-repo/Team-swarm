"""The command lines a prompt wants run to verify its work (lane B, row B11).

Those of a block in a shell's language, what stands between back ticks, and in a part that
verifies a bare line that somebody types. A command the text forbids is none, and one that it
gives to a person (by hand, after the merge) is said to be that.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from textwrap import dedent
from typing import TYPE_CHECKING

from agent.commands import unwrapped

from . import shell
from .acceptance import RUNNERS, is_test
from .blocks import Line
from .markdown import CODE, ITEM
from .model import Named

if TYPE_CHECKING:
    from .parts import Part

SHELLS = {
    "", "bash", "sh", "shell", "console", "zsh", "shell-session", "shellsession", "shellscript",
    "bash-session", "terminal", "powershell", "cmd", "ksh", "fish",
}  # fmt: skip
# what a command line begins with; a word of these is a program wherever it stands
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
    "govulncheck", "rustfmt", "rustup", "clippy-driver", "java", "javac", "kotlinc", "swiftlint",
    "swiftformat", "dvc", "mlflow", "papermill", "jupyter", "ffmpeg", "git", "test", "grep", "rg",
    "diff", "cat", "ls", "find", "jq", "yq", "awk", "sed", "export", "cd", "source", "echo",
    "printf", "wc", "head", "tail", "tree", "stat", "du", "sha256sum", "true", "false", "set",
    "mkdir", "rm", "cp", "mv", "twine", "uvicorn", "gunicorn", "celery", "flask", "fastapi",
}  # fmt: skip
# these are in every image or in the shell itself, and prove nothing by themselves
SHELL = {
    "cd", "export", "source", "echo", "printf", "true", "false", "set", "mkdir", "rm", "cp", "mv",
    "test", "[", "[[", "ls", "cat", "wc", "head", "tail", "find", "grep", "diff", "awk", "sed",
    "stat", "du", "sha256sum", "sort", "uniq", "tr", "cut", "xargs", "tee", "env", "time",
    "timeout", "sleep", "bash", "sh", ".", "exit", "pushd", "popd", "unset", "alias", "touch",
    "read", "shift", "return", "local", "trap", "wait", "exec", "command", "nice", "nohup", "cmp",
    "basename", "dirname", "seq", "date", "chmod", "ln", "rmdir", "mktemp", "which", "type",
    ":", "eval", "let", "break", "continue", "kill",
}  # fmt: skip
_SETS = {"cd", "export", "source", ".", "set", "pushd", "popd", "unset", "alias", "shopt"}
# --- the words around a command -----------------------------------------------------------------

_NO = r"(?:do\s+not|don[’']?t|never|must\s+not|may\s+not|can\s?not|should\s+not)"
_NOBODY = r"\b(?:nobody|no\s+one|none\s+of\s+you)\b[^.;]*$"
_RUNS = r"(?:run|call|use|execute|type|start|launch|invoke)"
# "Do not skip `pytest`", "never commit without `ruff check`": it is to be run
_NOT_THAT = re.compile(
    rf"\b{_NO}\s+(?:\w+\s+)?(?:skip|forget|omit|miss|leave|merge|commit|push|finish|stop|end|close|"
    r"open|proceed|continue|go|declare|claim|consider|call|mark|hand|report|say|assume)\b"
    r"(?!\s*$)", re.I)  # fmt: skip
# right before the command
_FORBIDS = re.compile(
    rf"\b(?:{_NO}|no\s+need\s+(?:to|for)|without|instead\s+of|rather\s+than|not|avoid|skip|omit|"
    r"refrain\s+from|leave\s+out)\s+(?:\w+\s+){0,2}$|"
    rf"\b{_NO}\s+{_RUNS}\b[^.;]*$|\bunder\s+no\s+circumstances\b[^.;]*$", re.I)  # fmt: skip
# the sentence above a list or a block that means what is below it
_BELOW = (r"(?:\s+(?:any\s+of\s+|all\s+of\s+|one\s+of\s+)?(?:this|these|it|them|that|the\s+"
          r"(?:following|next|commands?|block|script|lines?)|anything|what|here|yet|now|on|in|before|"
          r"until|after|unless|by|from)\b[^.;]*)?[\s.:]*$")  # fmt: skip
_FORBIDS_BELOW = re.compile(
    rf"\b(?:{_NO}|no\s+need\s+to)\s+{_RUNS}{_BELOW}|^\W*(?:never|avoid|skip|forbidden|not)\W*$|"
    r"\bunder\s+no\s+circumstances\b|\b(?:is|are|must|may|should)\s+(?:not|never)\s+(?:to\s+)?be\s+"
    r"(?:run|executed|used|called|typed|started)\b", re.I)  # fmt: skip
_POINTS_BELOW = re.compile(r":[*_]*$|\b(?:this|these|it|them|the\s+following|below|next)\b", re.I)
# behind it
_FORBIDDEN = re.compile(
    r"^[^.;]{0,60}?\b(?:(?:must|may|should|can|is|are)\s*(?:not|n[’']t|never)\s+(?:to\s+)?(?:be\s+)?"
    r"(?:run|executed|used|called|typed|started|touched|part\s+of|needed|required|in\s+scope)\b|"
    r"is\s+(?:forbidden|off[ -]limits|out\s+of\s+scope|optional)\b|"
    rf"(?:do\s+not|don[’']?t|never)\s+{_RUNS}\b)|"
    r"^\W*(?:never|no|not\s+(?:in|for|part\s+of)\b[^|]*|optional|forbidden|do\s+not)\W*(?:\||$)|"
    r"\b(?:leave|skip|omit)\s+(?:it|that|this|them|those)(?:\s+(?:out|alone|away|for\s+now))?\b",
    re.I)  # fmt: skip
_EXAMPLE = re.compile(r"\b(?:for\s+(?:example|instance)|e\.\s?g\.|such\s+as|(?:a|any)\s+call\s+"
                      r"(?:like|of)),?\W*$", re.I)  # fmt: skip
_BY_HAND = re.compile(
    r"\bby\s+hand\b|\bmanual(?:ly)?\b|\bafter\s+(?:the\s+|this\s+)?(?:\w+\s+)?(?:merge|release|"
    r"deploy(?:ment)?|pr\s+is\s+merged)\b|\bonce\s+(?:it\s+is\s+)?(?:merged|deployed|released)\b|"
    r"\bon\s+(?:your|the\s+owner[’']s)\s+(?:own\s+)?(?:machine|laptop|computer)\b|"
    r"\b(?:i|a\s+person|a\s+human|the\s+owner|the\s+operator)(?:\s+will|[’']ll)?\s+(?:runs?|does|do|"
    r"check|try|look)\b|\b(?:owner|operator|human)s?\s+only\b|\bnot\s+by\s+you\b|"
    r"\b(?:leave|leaves|left|goes?|that\s+is|up)\b[^.;]{0,40}\bto\s+(?:me|us|the\s+(?:owner|operator|team)|"
    r"a\s+(?:person|human))\b|\bfor\s+(?:me|us|[A-Z]\w+|the\s+\w+|a\s+(?:person|human))\s+to\s+(?:run|do|"
    r"check|try|look)\b|^\W*(?:owner|operator|me|human|person)\s*:", re.I)  # fmt: skip
_NOT_BY_HAND = re.compile(r"\b(?:no|not|nothing|never|without|instead\s+of)\b[^.;]*$", re.I)
_MEANT_TO_FAIL = re.compile(
    r"^[^.;]{0,40}?\b(?:(?:must|should|has\s+to|needs\s+to|will|is\s+expected\s+to)"
    r"\s+(?:still\s+)?(?:fail|error|be\s+(?:red|refused|rejected)|exit\s+(?:with\s+)?(?:an?\s+)?"
    r"(?:exit\s+)?"
    r"(?:code\s+|status\s+)?(?:[1-9]|non-?zero)|return\s+(?:an?\s+)?(?:[1-9]|non-?zero|error))|"
    r"fails?\b(?!\s+(?:if|when|on|unless|the)\b)|is\s+(?:refused|rejected|red)\b|"
    r"(?:gives|yields|has|shows|leaves|with)\s+(?:an?\s+)?(?:exit\s+)?(?:code|status)\s+(?:of\s+)?(?:[1-9]\d*|"
    r"non-?zero)\b|"
    r"(?:exits|ends|returns)\s+(?:with\s+)?(?:an?\s+)?(?:code\s+|status\s+|exit\s+code\s+)?(?:[1-9]\d*\b|"
    r"non-?zero|error))", re.I)  # fmt: skip
# "Leave `x` to me", "Owner: `x`"
_LEFT = re.compile(r"\b(?:leave|left)\s*$", re.I)
_TO_ME = re.compile(r"^\s*(?:to|for)\s+(?:me|us|the\s+\w+|a\s+(?:person|human)|[A-Z]\w+)\b")
_MINE = re.compile(r"(?:^|[|*_-])\W*(?:owner|operator|me|human|person)\s*:\W*$", re.I)
# "The night job runs `x` at two": what something else does
_ANOTHER = re.compile(
    r"\b(?:jobs?|cron|services?|timers?|workflows?|hooks?|robots?|schedulers?|daemons?|containers?|"
    r"images?|servers?|workers?|deploy\w*|releases?|entry\s?points?|units?)\s+"
    r"(?:(?:then|also|still|already|now)\s+)?(?:runs?|calls?|starts?|executes?|uses?|is|are)\s+$",
    re.I)  # fmt: skip
# what makes of a command in a later paragraph one that is to be run
_ORDERS = re.compile(
    r"\b(?:re-?run|run|execute|check|verify|prove|try|call|type|use|must|should|has\s+to|have\s+to|"
    r"pass|passes|green|clean|succeeds?|exits?|ends?|works?|prints?|reports?|finds?|shows?|returns?|"
    r"gives?)\b", re.I)  # fmt: skip
MANY = 20  # lines that set something: then all of it runs as one
PERSON = "the text leaves it to a person"
FAILS = "it is meant to fail, and a person has to look at how"
OPTIONAL = "the text calls it optional"


def _before(said: str) -> str | None:
    """What the words right before a command say of it: None: it is none that is to be run."""
    said = re.sub(r"[*_:]+\s*$", " ", said.strip()) + " "
    if _EXAMPLE.search(said) and not re.search(r"\b(?:run|checks?|commands?|tests?)\b", said, re.I):
        return None
    if _NOT_THAT.search(said):
        return ""
    return None if _FORBIDS.search(said) or re.search(_NOBODY, said, re.I) else _hand(said)


def _above(said: str) -> str | None:
    """What a label or a sentence says of all that stands below it."""
    if _NOT_THAT.search(said):
        return ""
    return None if _FORBIDS_BELOW.search(said) else _hand(said)


def _behind(said: str) -> str | None:
    """What the words behind a command say of it, up to the next one."""
    if m := _FORBIDDEN.search(said):
        return OPTIONAL if re.search(r"optional", m[0], re.I) else None
    m = _MEANT_TO_FAIL.search(said)
    then = m and re.search(r"\b(?:and|then|but)\b.*\b(?:pass|passes|green|succeeds?|clean)\b",
                           said[m.end() :])  # fmt: skip
    if m and not then and not re.search(r"\b(?:no|not|never|without)\b|n[’']t\b", m[0]):
        return FAILS
    return _hand(re.split(r",|\band\b", said)[0])


def _hand(said: str) -> str:
    m = _BY_HAND.search(said)
    return PERSON if m and not _NOT_BY_HAND.search(said[: m.start()]) else ""


def _all_say(*said: str | None) -> str | None:
    """One that forbids it wins, and then one that gives a reason."""
    return None if None in said else next((one for one in said if one), "")


def commands(part: Part, verifies: bool) -> Iterable[tuple[Named, str]]:
    """(the command, why nobody runs it here or "")."""
    # what stands above a line and means it: (how deep it stands, its last sentence)
    above: list[tuple[int, str]] = [(-2 if part.by == "heading" else -1, f"{part.name}:")]
    goes_on = ""  # the paragraph or item that a line goes on with
    paragraphs = 0
    for lang, lines in _blocks(part.lines):
        if lang is not None:
            told = _all_say(*(_above(said) for _, said in above))
            if lang in SHELLS and told is not None:
                for command, its in of_a_block(lines, lang):
                    yield command, told or its
            goes_on = ""
            continue
        line = lines[0]
        text = re.sub(r"^\s*>\s?", "", line.text).strip()
        if not text:
            goes_on = ""
            continue
        item = ITEM.match(line.text)
        deep = len(line.text) - len(line.text.lstrip()) if item or line.text[:2] == "  " else -1
        paragraphs += not goes_on and not item
        later = paragraphs > 1 and part.by != "heading" and not item and text[0] != "|"
        if not goes_on or item:
            above = [(d, said) for d, said in above if d < deep or d < 0 and item or d == -2]
            goes_on = ""
        told = _all_say(*(_above(said) for _, said in above))
        whole = f"{goes_on} {text}".strip()[-600:]
        if told is not None:
            for command, its in _in_a_line(text, goes_on, line.at, verifies, later):
                yield command, told or its
        goes_on = whole
        last = re.split(r"(?<=[.!?])\s+", whole)[-1]
        above = [(d, said) for d, said in above if d != deep or item and d < 0]
        if item or _POINTS_BELOW.search(last):
            above.append((deep, last))


def _in_a_line(text: str, goes_on: str, at: int, verifies: bool,
               later: bool = False) -> Iterable[tuple[Named, str]]:  # fmt: skip
    """The commands of one line; `goes_on`: what its sentence began with in the lines above.
    `later`: in a paragraph below the one that a lead begins, which may speak of other things."""
    spans = list(CODE.finditer(text))
    row = text[:1] == "|"
    for n, m in enumerate(spans):
        name = m[2].strip()
        if not _is_command(name, verifies):
            continue
        said = f"{goes_on[-400:]} {text[max(m.start() - 400, 0) : m.start()]}"
        said = re.split(r"(?<=[.;!?])\s|\s\|\s", said)[-1]
        behind = re.split(r"[.;!?](?:\s|$)", text[m.end() : m.end() + 400])[0]
        if _ANOTHER.search(said) or later and not _ORDERS.search(f"{said}{behind}"):
            continue
        if _LEFT.search(said) and _TO_ME.match(behind) or _MINE.search(said):
            yield Named(name, at), PERSON
            continue
        if row:  # any of its cells
            told = _all_say(_before(said), *(_behind(c) for c in behind.split("|") if c.strip()))
        else:
            until = spans[n + 1].start() - m.end() if n + 1 < len(spans) else len(behind)
            told = _all_say(_before(said), _behind(behind[:until]), _hand(behind[:until]))
        if told is not None:
            yield Named(name, at), told
    if spans or not verifies or _before(text) is None or _behind(text) is None:
        return
    cells = [c.strip() for c in text.strip("|").split("|")] if row else [text]
    for bare in cells:
        bare = re.sub(r"^(?:(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)?(?:[$]\s+)?", "", bare)
        bare = re.split(r"\s+(?:—|–|->|→|passes|is (?:green|clean))(?:\s|$)", bare)[0]
        run = re.match(r"(?:then|now|please)?\s*(?:run|execute)\b:?\s+(.+)", bare, re.I)
        # Run pytest tests/test_a.py and ruff check quay.
        pieces = re.split(r"\s*,\s*(?:and\s+)?(?:then\s+)?|\s+(?:and\s+then|and|then)\s+",
                          run[1].rstrip(".")) if run else [bare]  # fmt: skip
        for one in pieces:
            if _program(one) in TOOLS - SHELL and shell.typed(one):
                yield Named(one, at), _hand(text)


def _blocks(lines: list[Line]) -> Iterable[tuple[str | None, list[Line]]]:
    """The lines of each code block together, any other line by itself."""
    held: list[Line] = []
    for line in lines:
        if held and (line.code != held[-1].code or line.at != held[-1].at + 1):
            yield held[0].code, held
            held = []
        if line.code is None:
            yield None, [line]
        else:
            held.append(line)
    if held:
        yield held[0].code, held


def of_a_block(lines: list[Line], lang: str) -> Iterable[tuple[Named, str]]:
    """The commands of a block, each with why nobody runs it or ""; what only sets the place or
    the environment goes before each that follows it. Of a session with prompts, only what was
    typed. A comment says of a command what the words around it say elsewhere."""
    said = [n for n in lines if n.text.strip()]
    if said and all(re.match(r"\s*\d{1,2}[.)]\s+\S", n.text) for n in said):  # 1. pytest tests
        lines = [Line(n.at, re.sub(r"^\s*\d+[.)]\s+", "", n.text), n.code) for n in said]
    typed = _typed(lines)
    text = dedent("\n".join(re.sub(r"^\s*[$%]\s+", "", n.text) if typed else n.text
                            for n in typed or lines)).rstrip().rstrip("\\")  # fmt: skip
    lines = typed or lines
    before: list[str] = []
    together: list[shell.Statement] = []  # one sets what the next ones need: a variable, a server
    why = ""  # of all in `together`
    for one in shell.statements(text):
        at = lines[min(one.line, len(lines) - 1)].at
        if (told := _commented(lines, one.line)) is None:
            continue
        one.text = _ACTIVATES.sub("", one.text)  # the image has its own environment
        argvs = [s.argv for s in one.steps if s.argv]
        sets = not argvs or all(a[0] in _SETS for a in argvs)
        one.text = re.sub(r"\s+(?:->|=>|→|⇒)\s.*$", "", one.text) or one.text  # … -> 3 passed
        if not one.whole or not lang and not sets and (
                not one.defines and _first(one) not in TOOLS):  # fmt: skip
            if lang:  # as it stands: nobody can run it, and that is said
                yield Named(one.text, at), told
            continue
        if "activate" in one.text and sets:
            continue
        if not together and not _holds(one) and len(before) < MANY:
            if sets:
                before.append(one.text)
            else:
                yield Named(" && ".join([*before, one.text]), at), told
            continue
        together.append(one)
        why = why or told
    if together:
        yield Named("\n".join([*before, *(one.text for one in together)]),
                    lines[min(together[0].line, len(lines) - 1)].at), why  # fmt: skip


_ACTIVATES = re.compile(r"^(?:source|\.)\s+\S*/activate\s*(?:&&|;)\s*")


def _commented(lines: list[Line], i: int) -> str | None:
    """What the comment beside a command or right above it says of it."""
    beside = re.search(r"\s#+\s+([^#]*)$", lines[i].text) if i < len(lines) else None
    told = _all_say(_above(beside[1]), _behind(beside[1])) if beside else ""
    above: list[str] = []
    while i and re.match(r"\s*#", lines[i - 1].text):
        i -= 1
        above.insert(0, lines[i].text.strip(" #"))
    return _all_say(told, _above(" ".join(above))) if above else told


def _typed(lines: list[Line]) -> list[Line]:
    """Of a session with prompts what was typed, a here-document up to its end."""
    found: list[Line] = []
    mark = ""
    for line in lines:
        if mark:
            found.append(line)
            mark = "" if line.text.strip() == mark else mark
        elif re.match(r"^\s*[$%]\s+\S", line.text) or found and found[-1].text.endswith("\\"):
            found.append(line)
            m = re.search(r"<<-?\s*['\"]?(\w+)", line.text)
            mark = m[1] if m else ""
    return found


def _holds(one: shell.Statement) -> bool:
    """Whether what follows needs this very run of it: a function, `f=$(mktemp)`, `app &`,
    `cat > a.py`."""
    return one.defines or any(
        step.after == "&" or not step.argv and any("$(" in s or "`" in s for s in step.sets)
        or step.redirects and step.argv and _program(step.argv[0]) in ("cat", "echo", "printf")
        and re.search(r">\s*(?!&|/dev/null)\S", one.text) for step in one.steps)  # fmt: skip


def _first(one: shell.Statement) -> str:
    step = next((s for s in one.steps if s.argv), None)
    return shell.program(step.argv[0]) if step else ""


def _program(text: str) -> str:
    return shell.first_program(text)


def _is_command(text: str, verifies: bool) -> bool:
    program = _program(text)
    if is_test(text) or not program:
        return False
    if program in SHELL and shell.typed(text):  # cd web && pytest, timeout 60 pytest, bash a.sh
        found = shell.statements(text)
        if all(one.whole for one in found) and any(
                _program(name) in TOOLS - SHELL or re.fullmatch(r"[\w./-]+\.(?:sh|bash|py)", name)
                for one in found for step in one.steps if step.written
                for name in (*step.argv[:1], *_started(step.argv))):  # fmt: skip
            return True
    if program in TOOLS - SHELL:
        return " " in text or verifies
    if re.match(r"^(?:\./|scripts?/|bin/)[\w./-]+(?:\s|$)", text):
        return " " in text or verifies or bool(re.search(r"^\./|\.(?:sh|bash)$", text))
    return verifies and " " in text and _checks(text)


def _started(argv: list[str]) -> list[str]:
    """What the shell's own word starts: `timeout 60 pytest`, `bash scripts/check.sh`."""
    if argv and _program(argv[0]) in ("bash", "sh") and len(argv) > 1:
        return [next((a for a in argv[1:] if a[:1] != "-"), "")]
    return unwrapped(argv)[:1]


def _checks(text: str) -> bool:
    """`test -f a.py`, `! grep -rn print app`: a command of the shell that fails."""
    return bool(re.match(r"(?:!\s|test\s+-|\[\s|diff\s|cmp\s|grep\s+-\w*q|grep\s.*\|)", text))
