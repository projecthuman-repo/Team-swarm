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
_FORBIDS = re.compile(
    r"\b(?:do\s+not|don[’']?t|never|must\s+not|may\s+not|cannot|no\s+need\s+to|without|"
    r"instead\s+of|rather\s+than|not)\s+(?:\w+\s+){0,2}$|"
    r"\b(?:do\s+not|don[’']?t|never|must\s+not|may\s+not)\s+(?:run|call|use|execute|type|start)\b"
    r"[^.;]*$", re.I)  # fmt: skip
_BY_HAND = re.compile(
    r"\bby\s+hand\b|\bmanual(?:ly)?\b|\bafter\s+(?:the\s+|this\s+)?(?:\w+\s+)?(?:merge|release|"
    r"deploy(?:ment)?|pr\s+is\s+merged)\b|\bonce\s+(?:it\s+is\s+)?(?:merged|deployed|released)\b|"
    r"\bon\s+(?:your|the\s+owner[’']s)\s+(?:own\s+)?(?:machine|laptop|computer)\b|"
    r"\b(?:i|a\s+person|a\s+human|the\s+owner|"
    r"the\s+operator)\s+(?:will\s+)?runs?\b", re.I)  # fmt: skip
MANY = 20  # lines that set something: then all of it runs as one
PERSON = "the text leaves it to a person"


def commands(part: Part, verifies: bool) -> Iterable[tuple[Named, str]]:
    """(the command, why nobody runs it here or "")."""
    above = ""
    for lang, lines in _blocks(part.lines):
        if lang is not None:
            if lang in SHELLS and not _forbidden(above):
                why = PERSON if _BY_HAND.search(above) else ""
                yield from ((c, why) for c in of_a_block(lines, lang))
            continue
        line = lines[0]
        text = line.text.strip()
        spans = list(CODE.finditer(line.text))
        for m in spans:
            name = m[2].strip()
            if not _is_command(name, verifies):
                continue
            said = line.text[max(m.start() - 400, 0) : m.start()]
            said = re.split(r"(?<=[.;!?])\s|\s\|\s", said)[-1]
            said = f"{above if not said.strip(' -*+0123456789.)') else ''} {said}"
            behind = re.split(r"[.;!?](?:\s|$)", line.text[m.end() : m.end() + 400])[0]
            if _forbidden(said):
                continue
            hand = _BY_HAND.search(said) or _BY_HAND.search(behind)
            yield Named(name, line.at), PERSON if hand else ""
        if not spans and verifies and not _forbidden(text) and not (
                ITEM.match(line.text) and _forbidden(above)):  # fmt: skip
            cells = [c.strip() for c in text.strip("|").split("|")] if text[:1] == "|" else [text]
            for bare in cells:
                bare = re.sub(r"^(?:(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)?(?:[$]\s+)?", "", bare)
                bare = re.split(r"\s+(?:—|–|->|→|passes|is (?:green|clean))(?:\s|$)", bare)[0]
                if _program(bare) in TOOLS - SHELL and shell.typed(bare):
                    yield Named(bare, line.at), PERSON if _BY_HAND.search(above) else ""
        if text and not (ITEM.match(line.text) and re.search(r":[*_]*$", above)):
            above = text


def _forbidden(said: str) -> bool:
    """Whether the words before a command say that it is not to be run."""
    return bool(_FORBIDS.search(re.sub(r"[*_:]+\s*$", " ", said.strip()) + " "))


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


def of_a_block(lines: list[Line], lang: str) -> Iterable[Named]:
    """The commands of a block; what only sets the place or the environment goes before each
    that follows it. Of a session with prompts, only what was typed."""
    said = [n for n in lines if n.text.strip()]
    if said and all(re.match(r"\s*\d{1,2}[.)]\s+\S", n.text) for n in said):  # 1. pytest tests
        lines = [Line(n.at, re.sub(r"^\s*\d+[.)]\s+", "", n.text), n.code) for n in said]
    typed = _typed(lines)
    text = dedent("\n".join(re.sub(r"^\s*[$%]\s+", "", n.text) if typed else n.text
                            for n in typed or lines)).rstrip().rstrip("\\")  # fmt: skip
    lines = typed or lines
    before: list[str] = []
    together: list[shell.Statement] = []  # one sets what the next ones need: a variable, a server
    for one in shell.statements(text):
        at = lines[min(one.line, len(lines) - 1)].at
        argvs = [s.argv for s in one.steps if s.argv]
        sets = not argvs or all(a[0] in _SETS for a in argvs)
        one.text = re.sub(r"\s+(?:->|=>|→|⇒)\s.*$", "", one.text) or one.text  # … -> 3 passed
        if not one.whole or not lang and not sets and (
                not one.defines and _first(one) not in TOOLS):  # fmt: skip
            if lang:  # as it stands: nobody can run it, and that is said
                yield Named(one.text, at)
            continue
        if "activate" in one.text and sets:  # the image has its own environment
            continue
        if not together and not _holds(one) and len(before) < MANY:
            if sets:
                before.append(one.text)
            else:
                yield Named(" && ".join([*before, one.text]), at)
            continue
        together.append(one)
    if together:
        yield Named("\n".join([*before, *(one.text for one in together)]),
                    lines[min(together[0].line, len(lines) - 1)].at)  # fmt: skip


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
    """Whether what follows needs this very run of it: a function, `f=$(mktemp)`, `app &`."""
    return one.defines or any(
        step.after == "&" or not step.argv and any("$(" in s or "`" in s for s in step.sets)
        for step in one.steps)  # fmt: skip


def _first(one: shell.Statement) -> str:
    step = next((s for s in one.steps if s.argv), None)
    return shell.program(step.argv[0]) if step else ""


def _program(text: str) -> str:
    return shell.first_program(text)


def _is_command(text: str, verifies: bool) -> bool:
    program = _program(text)
    if is_test(text) or not program:
        return False
    if program in TOOLS - SHELL:
        return " " in text or verifies
    if re.match(r"^(?:\./|scripts?/|bin/)[\w./-]+(?:\s|$)", text):
        return " " in text or verifies or bool(re.search(r"^\./|\.(?:sh|bash)$", text))
    return verifies and " " in text and _checks(text)


def _checks(text: str) -> bool:
    """`test -f a.py`, `! grep -rn print app`: a command of the shell that fails."""
    return bool(re.match(r"(?:!\s|test\s+-|\[\s|diff\s|cmp\s|grep\s+-\w*q|grep\s.*\|)", text))
