"""Command lines as a shell reads them (lane B, row B11): quotes, here-documents, loops and
lines that go on below, as far as it takes to tell one command from the next and which
programs each of them starts. Nothing is run here."""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass, field

from agent.commands import program, unwrapped

_PLAIN = re.compile(r"[^\s'\"\\$`;&|()<>]+")
_OPERATOR = re.compile(r"&&|\|\||;;&?|;&|&>>?|<<<|<<-?|>>|>&|<&|>\||<>|\|&|[;&|()<>]")
_ASSIGNS = re.compile(r"[A-Za-z_]\w*(?:\[[^\]\s]*\])?\+?=")
_JOINS = {"&&", "||", "|", "|&"}
_REDIRECTS = {"<", ">", ">>", ">&", "<&", ">|", "<>", "&>", "&>>", "<<<", "<<", "<<-"}
_OPENS = {"if", "for", "while", "until", "case", "select", "{"}
_CLOSES = {"fi", "done", "esac", "}"}
_GOES_ON = {"then", "do", "else", "elif", "!", "time"}  # a command follows
_HEADS = {"for", "case", "select", "function"}  # and here none does, up to the end of the line


@dataclass(frozen=True)
class Token:
    kind: str  # word, op, end (of a line)
    text: str  # as it is written
    start: int
    stop: int
    inner: tuple[str, ...] = ()  # the commands in it: $(…)
    whole: bool = True  # its quotes are closed

    @property
    def value(self) -> str:
        """The word without its quotes."""
        try:
            return "".join(shlex.split(self.text)) if re.search(r"['\"\\]", self.text) \
                else self.text  # fmt: skip
        except ValueError:
            return self.text


@dataclass
class Step:
    """One program a command starts."""

    argv: list[str]
    words: list[Token] = field(default_factory=list)
    sets: list[str] = field(default_factory=list)  # DB=x before it
    before: str = ""  # the operator, or the word of the shell, before it: |, &&, !
    after: str = ""  # the operator behind it: |, &&, &
    under: str = ""  # the word that opened what it stands in: if, while
    written: bool = True  # False: it stands in a $(…) or behind `bash -c`
    redirects: bool = False  # > out.txt
    fed: bool = False  # by a file or a here-document: <


@dataclass
class Statement:
    text: str
    line: int  # of its first word, from 0
    steps: list[Step]
    whole: bool  # its quotes, its loops and its here-documents are closed
    defines: bool = False  # it is a function


# --- words and operators ----------------------------------------------------------------------


def _closing(text: str, at: int) -> tuple[int, bool]:
    """Behind the quote, `$(`, `${` or back tick that opens at `at`, and whether it closes."""
    stack = []
    i, n = at, len(text)
    while i < n:
        c, top = text[i], stack[-1] if stack else ""
        if top == "'":
            i = text.find("'", i)
            if i < 0:
                return n, False
            stack.pop()
        elif c == "\\":
            i += 1
        elif c == top:
            stack.pop()
        elif c == "$" and text[i + 1 : i + 2] in ("(", "{"):
            stack.append(")" if text[i + 1] == "(" else "}")
            i += 1
        elif c == '"' or c == "`" or (c == "'" and top != '"'):
            stack.append(c)
        elif c == "(" and top == ")":
            stack.append(")")
        i += 1
        if not stack:
            return min(i, n), True
    return n, False


def tokens(text: str) -> list[Token]:
    found: list[Token] = []
    waits: list[tuple[str, bool]] = []  # the here-documents that begin below
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\n":
            found.append(Token("end", c, i, i + 1))
            i += 1
            for mark, tabs in waits:
                closed = False
                while i < n and not closed:
                    end = text.find("\n", i)
                    end = n if end < 0 else end
                    line = text[i:end]
                    closed = (line.lstrip("\t") if tabs else line).rstrip("\r") == mark
                    i = min(end + 1, n)
                if closed:  # the end of its last line ends the command, too
                    found[-1] = Token("end", text[found[-1].start : i], found[-1].start, i)
                else:
                    found[-1] = Token("end", text[found[-1].start : n], found[-1].start, n,
                                      whole=False)  # fmt: skip
            waits = []
        elif c.isspace():
            i += 1
        elif c == "\\" and text[i + 1 : i + 2] == "\n":
            i += 2
        elif c == "#":
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif (m := _OPERATOR.match(text, i)) and text[i : i + 2] not in ("<(", ">("):
            found.append(Token("op", m[0], i, m.end()))
            i = m.end()
        else:
            word = _word(text, i)
            found.append(word)
            i = word.stop
            if len(found) > 1 and found[-2].text in ("<<", "<<-"):
                waits.append((word.value, found[-2].text == "<<-"))
    return found


def _word(text: str, start: int) -> Token:
    i, n, whole = start, len(text), True
    inner: list[str] = []
    while i < n:
        c = text[i]
        if m := _PLAIN.match(text, i):
            i = m.end()
        elif c == "\\":
            if text[i + 1 : i + 2] == "\n":
                break
            i = min(i + 2, n)
        elif c in "'\"`" or c == "$" and text[i + 1 : i + 2] in ("(", "{"):
            end, closed = _closing(text, i)
            whole = whole and closed
            if c != "'":
                inner += _inside(text[i:end])
            i = end
        elif c == "$":
            i += 1
        elif c == "(" and i > start and _ASSIGNS.fullmatch(text, start, i):  # files=(a b)
            end = text.find(")", i)
            whole = whole and end >= 0
            i = n if end < 0 else end + 1
        elif i == start and text[i : i + 2] in ("<(", ">("):  # diff <(one) <(other)
            end, whole = _closing(f"${text[i + 1 :]}", 0)
            inner.append(text[i + 2 : i + end - 1])
            i += end
        elif c in "<>" and re.fullmatch(r"\d", text[start:i]):  # 2>
            break
        else:
            break
    return Token("word", text[start:i], start, i, tuple(inner), whole)


def _inside(text: str) -> list[str]:
    """The commands of each outermost $(…) and `…` in a word."""
    found, i = [], 0
    while m := re.compile(r"\\.|\$\((?!\()|`", re.S).search(text, i):
        if m[0][0] == "\\":
            i = m.end()
            continue
        end, closed = _closing(text, m.start())
        if closed:
            found.append(text[m.end() : end - 1])
        i = max(end, m.end())
    return found


# --- commands ---------------------------------------------------------------------------------


def statements(text: str, semicolons: bool = False) -> list[Statement]:
    """The commands of a text, one for each line that ends one; with `semicolons` also where
    one stands. What goes on in the next line is put into one."""
    found: list[Statement] = []
    held: list[Token] = []
    depth = 0
    ready = True  # the next word is a program
    case = 0
    words = tokens(text)
    for n, token in enumerate(words):
        if token.kind == "end":
            after = next((t for t in words[n + 1 :] if t.kind != "end"), None) if held else None
            goes_on = held and held[-1].text in _JOINS and held[-1].kind == "op" or (
                after is not None and after.kind == "op" and after.text in _JOINS)  # fmt: skip
            if held and (depth > 0 or goes_on):
                held.append(token)
            elif held:
                found.append(_statement(text, held, depth == 0, token))
                held = []
            ready = True
            continue
        if token.kind == "op":
            if token.text == ";" and depth == 0 and semicolons:
                if held:
                    found.append(_statement(text, held, True, None))
                held, ready = [], True
                continue
            if token.text == "(":
                depth += 1
            elif token.text == ")" and depth > case:
                depth -= 1
            held.append(token)
            ready = token.text not in _REDIRECTS
            if token.text == ")" and len(held) > 2 and held[-2].text == "(":
                ready = True  # check() {
            continue
        if ready and token.text in _OPENS:
            depth += 1
            case += token.text == "case"
            ready = token.text not in _HEADS
        elif ready and token.text in _CLOSES:
            depth = max(depth - 1, 0)
            case -= token.text == "esac" and case > 0
            ready = False
        elif ready and token.text in _GOES_ON:
            ready = True
        elif ready and _ASSIGNS.match(token.text):
            ready = True
        else:
            ready = False
        held.append(token)
    if held:
        found.append(_statement(text, held, depth == 0, None))
    return found


def _statement(text: str, held: list[Token], closed: bool, end: Token | None) -> Statement:
    while held and held[-1].kind == "end":
        held = held[:-1]
    document = any(t.kind == "op" and t.text in ("<<", "<<-") for t in held)
    first, last = held[0], held[-1]
    whole = closed and all(t.whole for t in held) and not (
        last.kind == "op" and last.text in _JOINS) and (end is None or end.whole)  # fmt: skip
    many = any(t.kind == "end" for t in held)
    nested = any(t.kind == "word" and t.text in _OPENS or t.text == "(" for t in held)
    if document and end is not None:
        said = text[first.start : end.stop].rstrip("\n")
    elif document or many and nested:
        said = text[first.start : last.stop]
    else:
        said, at = "", first.start
        for token in held:
            if token.kind == "end":
                continue
            gap = text[at : token.start]
            said += (gap if "\n" not in gap and "#" not in gap else " ") + token.text
            at = token.stop
    defines = len(held) > 3 and [t.text for t in held[1:3]] == ["(", ")"] or (
        held[0].text == "function")  # fmt: skip
    return Statement(said, text.count("\n", 0, first.start), list(_steps(held)), whole, defines)


def _steps(held: list[Token], written: bool = True, deep: int = 0) -> Iterator[Step]:
    """The programs of a command, in their order, with those in $(…) and behind `bash -c`."""
    step = Step([], written=written)
    opened: list[str] = []
    head = skip = False

    def ended(after: str) -> Iterator[Step]:
        nonlocal step
        if after == "\n" and not step.argv and not step.sets:
            return  # below && and |
        if after == ")" and step.under == "case":  # a pattern
            step.argv = []
        step.after = after
        if step.argv or step.sets:
            yield step
            yield from _within(step, deep)
        step = Step([], before=after, under=opened[-1] if opened else "", written=written)

    for token in held:
        if token.kind != "word":
            if token.text in _REDIRECTS:
                skip = step.redirects = True
                step.fed = step.fed or token.text.startswith("<")
                if step.argv and re.fullmatch(r"\d", step.argv[-1]) and (
                        step.words[-1].stop == token.start):  # fmt: skip
                    step.argv.pop(), step.words.pop()
            else:
                head = False
                yield from ended("\n" if token.kind == "end" else token.text)
            continue
        if skip or head:
            skip = False
            for inner in token.inner if deep < 3 else ():
                yield from _steps(tokens(inner), False, deep + 1)
            continue
        if not step.argv and not step.sets:
            if token.text in _OPENS:
                opened.append(token.text)
                head = token.text in _HEADS
                step.under, step.before = token.text, token.text
                continue
            if token.text in _CLOSES:
                opened[-1:] = []
                continue
            if token.text in _GOES_ON:
                if token.text == "then" or token.text == "do":
                    opened[-1:] = ["do"]
                step.before, step.under = token.text, opened[-1] if opened else ""
                continue
            if token.text == "function":
                head = True
                continue
        if not step.argv and _ASSIGNS.match(token.text):
            step.sets.append(token.text)
        else:
            step.argv.append(token.value)
        step.words.append(token)
    yield from ended("")


def _within(step: Step, deep: int) -> Iterator[Step]:
    """What a step starts besides itself."""
    if deep >= 3:
        return
    for word in step.words:
        for inner in word.inner:
            yield from _steps(tokens(inner), False, deep + 1)
    argv = step.argv
    while argv:
        name = program(argv[0])
        if name in ("bash", "sh", "zsh", "dash"):
            at = next((i for i, a in enumerate(argv) if re.fullmatch(r"-[a-z]*c", a)), None)
            if at is not None and len(argv) > at + 1:
                yield from _steps(tokens(argv[at + 1]), False, deep + 1)
            return
        inner: list[str] = []
        if name in ("xargs", "nohup", "sudo", "command", "watch"):
            inner = _behind(argv)
        elif name in ("env", "timeout", "nice", "time", "exec"):
            inner = unwrapped(argv)
        if not inner or inner == argv:
            return
        yield Step(inner, written=False, before=step.before, after=step.after)
        argv = inner


def _behind(argv: list[str]) -> list[str]:
    """`xargs -n 1 rm -f`: the program behind the options."""
    rest = argv[1:]
    while rest and rest[0].startswith("-"):
        rest = rest[2:] if re.fullmatch(r"-[nIPLsdEu]", rest[0]) else rest[1:]
    return rest


def steps_of(command: str) -> list[Step]:
    """Every program a command starts, each with its arguments: `cd api && DB=x pytest -q` is
    `cd api` and `pytest -q`."""
    return [step for one in statements(command) for step in one.steps if step.argv]


def without_starter(step: Step) -> tuple[int, int] | None:
    """Where `uv run --frozen `, or `.venv/bin/`, stands before the program of a step: these
    bring a virtual environment, and here it is the image's own. None: there is no such."""
    argv = step.argv
    name = program(argv[0])
    if m := re.match(r"(?:\./)?(?:\.?venv|env)/bin/(?=\S)", step.words[len(step.sets)].text):
        at = step.words[len(step.sets)].start
        return at, at + m.end()
    if name not in ("uv", "uvx", "poetry", "pdm", "hatch", "pipenv", "rye"):
        return None
    inner = unwrapped(argv[: len(argv)])
    words = step.words[len(step.sets) :]
    for i in range(1, len(argv)):  # `uv run python -m pytest` is `python -m pytest`
        rest = argv[i:]
        if unwrapped(rest) == inner and unwrapped([*argv[:i], "x"]) == ["x"]:
            return words[0].start, words[i].start
    return None


def first_program(text: str) -> str:
    """The name of the first program, "" when the text is no whole command."""
    found = statements(text.strip())
    if not found or not all(one.whole for one in found):
        return ""
    step = next((s for s in found[0].steps if s.argv), None)
    return program(step.argv[0]) if step else ""


# a word of a sentence, and no argument
_PROSE = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "and", "or", "but", "of", "to",
    "with", "without", "for", "from", "in", "into", "on", "at", "by", "as", "if", "when", "that",
    "this", "these", "those", "it", "its", "no", "not", "never", "must", "should", "may", "can",
    "will", "have", "has", "stay", "stays", "still", "your", "you", "we", "our", "every", "each",
    "all", "any", "than", "then", "there", "here", "sure", "runs", "run", "passes", "pass",
    "reports", "does", "do", "only", "after", "before", "until", "while",
}  # fmt: skip


def typed(text: str) -> bool:
    """Whether a line without back ticks is what a person types, and no sentence that begins
    with the name of a program: `go vet ./...`, and not "go to the quay and count"."""
    text = text.strip()
    found = statements(text)
    if len(found) != 1 or not found[0].whole or not found[0].steps:
        return False
    if re.search(r"(?<!\.)\.$|[!?:,;]$", text) or re.match(r"git \w+$", text) and (
            text[4:] not in ("status", "diff", "log", "show")):  # fmt: skip
        return False
    words = [t for s in found[0].steps for t in s.words if s.written]
    argv = next((s.argv for s in found[0].steps if s.argv), [])
    if len(argv) < 2:
        return bool(argv) and bool(found[0].steps[0].sets)
    if any(t.text.lower() in _PROSE for t in words[1:]) and not (
            program(argv[0]) in ("npm", "pnpm", "yarn", "uv", "poetry", "bun", "go", "cargo")
            and argv[1] == "run"
            and not any(a.lower() in _PROSE for a in argv[2:])):  # fmt: skip
        return False
    marked = any(re.search(r"^-|[/.=:*]|^\d+$", a) for a in argv[1:])
    return marked or len(argv) <= 3


# --- what hides that something failed --------------------------------------------------------

_HARMLESS = {"true", ":", "echo", "printf", "cat", "date", "touch", "sleep", "wait", "ls"}


def _fails(step: Step) -> bool:
    """Whether a step is there to end badly: `exit 1`, `false`, `exit $?`."""
    name = program(step.argv[0])
    return name == "false" or name in ("exit", "return") and step.argv[1:] != ["0"]


def hides(text: str, deep: int = 0) -> bool:
    """Whether a command ends well although what it checks does not: `pytest || true`,
    `if pytest; then echo ok; fi`, `bash -c "pytest; true"`."""
    return any(_hides(one, deep) for one in statements(text))


def _hides(one: Statement, deep: int) -> bool:
    steps = [step for step in one.steps if step.argv and step.written]
    fails = any(map(_fails, steps))
    for i, step in enumerate(steps):
        if i and (step.before == "||" or steps[i - 1].after == "||"):  # … || echo no
            other = steps[i:] if step.before in ("{", "(") else [step]
            harmless = all(program(s.argv[0]) in _HARMLESS | {"exit", "return"} for s in other)
            if harmless and not any(map(_fails, other)):
                return True
        name = program(step.argv[0])
        asked = step.under in ("if", "elif", "while")
        # ! pytest: green when it finds something
        if step.before == "!" and name in _CHECKS and not (asked and fails):
            return True
        if asked and not fails and name not in _CONDITIONS:
            return True
        if name in ("bash", "sh", "zsh") and deep < 3:
            flags = [a for a in step.argv[1:] if a[:1] == "-"]
            strict = any("e" in f for f in flags if f[1:2] != "-")
            if step.before in ("|", "|&") and not strict:
                return True
            at = next((n for n, a in enumerate(step.argv) if re.fullmatch(r"-\w*c", a)), 0)
            if at and len(step.argv) > at + 1:
                inner = step.argv[at + 1]
                parts = statements(inner, semicolons=True)
                last = [s for s in parts[-1].steps if s.argv] if parts else []
                if hides(inner, deep + 1) or not strict and len(parts) > 1 and last and all(
                        program(s.argv[0]) in _HARMLESS or s.argv == ["exit", "0"]
                        for s in last):  # fmt: skip
                    return True
    return False


_CHECKS = {"pytest", "mypy", "ruff", "tox", "nox", "black", "flake8", "pylint", "npm", "pnpm",
           "yarn", "npx", "node", "go", "cargo", "make", "just", "task"}  # fmt: skip
# what an `if` may ask without checking the work: `if [ -f a.py ]; then pytest; fi`
_CONDITIONS = {"[", "[[", "test", "command", "which", "type", "true", ":", "grep", "read", "cd"}
