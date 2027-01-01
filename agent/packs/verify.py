"""What becomes of the commands with which a prompt wants its work verified (lane B, row B11).

The agents' gate runs in an image without a network, and has the tools that are in it: those
of the agent image, and what the repository's checks profile adds. A command that can run
there is the last stage of the gate for this prompt (`Task.verify_cmd`). Any other one is
named with its reason, to the person who checks the pack and in the task: nobody ran it, and
no green gate says that it passed.
"""

from __future__ import annotations

import importlib.util
import re
import shlex
import shutil
from collections.abc import Iterable
from dataclasses import dataclass

from agent import checks_profile, named_gates, test_runners, toolchain
from agent.checks_profile import Profile
from agent.commands import program, unwrapped

from . import shell
from .model import Named, Pack, Prompt
from .registry import Repository
from .runs import _SETS, SHELL

# what every repository without a profile is checked with (agent/sandbox.py)
FAST, CHECKS = "ruff check --force-exclude", "ruff check .;pytest -q"
# what the swarm does itself, and no command of a prompt
_OURS = re.compile(
    r"^(?:git (?:add|commit|push|pull|fetch|checkout|switch|branch|merge|rebase|tag|stash|reset"
    r"|remote|clone|worktree)|gh|glab|tea)(?: |$)"
)
_READS = re.compile(
    r"^git (?:status|diff|log|show|grep|rev-parse|rev-list|ls-files|ls-tree|check-ignore|describe|"
    r"blame|cat-file|merge-base|check-attr|version|help|--version|shortlog|name-rev)(?: |$)"
)
_FETCHES = re.compile(
    r"^(?:pip3?|npm|pnpm|yarn|bun|uv|poetry|pdm|cargo|go|gem|bundle|apt|apt-get|brew|playwright)"
    r" (?:-\S+ )*(?:pip |mod )?(?:install|ci|i|add|sync|get|update|upgrade|download|fetch)(?: |$)"
    r"|^(?:curl|wget) \S*(?:https?://)?(?!\S*(?:localhost|127\.0))[\w-]+(?:\.[\w-]+)+/?"
    r"|^git (?:submodule|lfs)(?: |$)"
)
_STAYS = re.compile(
    r" (?:\S*/)?(?:runserver|http\.server|serve|server\.py|dev\.(?:sh|py)|watch\.sh|--watch|"
    r"--reload|--looponfail|-f --looponfail)(?= |$)|^tail (?:.* )?-[fF]|^watch "
    r"|^(?:\S*/)?(?:dev|serve|start|watch)(?:\.sh)?$"
    r"|^(?:npm|pnpm|yarn|bun|make|just|task) (?:run )?(?:dev|start|serve|watch|preview|up|run)$"
    r"|^(?:uvicorn|gunicorn|hypercorn|celery|streamlit|jupyter)(?: |$)"
    r"|^(?:flask|fastapi) (?:run|dev)|^sleep (?:infinity|\d{3,})"
)
_ASKS = re.compile(
    r"^(?:python[\d.]*|node|bash|sh|zsh|psql|sqlite3|ipython|irb)$|^(?:bash|sh) -[il]+$"
    r"|^python[\d.]* (?:-i|-m pdb)(?: |$)| --pdb(?: |$)|^(?:vim?|nano|less|more|read)(?: |$)"
)
_PUBLISHES = re.compile(
    r"^(?:twine|npm publish|pnpm publish|yarn publish|cargo publish|docker push|helm push|"
    r"vercel|netlify|wrangler|flyctl|fly|heroku|firebase)(?: |$)| -m twine(?: |$)"
    r"|^(?:\S*/)?[\w-]*(?:deploy|publish|release|rollout|promote|push(?!d\b)|"
    r"upload)\w*(?:\.\w+)?(?: |$)"
    r"|^(?:make|just|task|npm run|pnpm|yarn|(?:bash|sh|python[\d.]*) \S*?)[ /]"
    r"(?:deploy|publish|release|rollout|promote|upload)[\w-]*(?:\.\w+)?(?: |$)"
)
_REMOVES = re.compile(r"^(?:rm|rmdir|mv|shred|dd|truncate|unlink)(?: |$)|^find .* -delete(?: |$)")
_REWRITES = re.compile(
    r"^ruff format(?!.* --(?:check|diff))|^ruff .*--(?:unsafe-)?fix|^ruff .*--add-noqa"
    r"|^(?:black|isort)(?!.* (?:--check(?:-only)?|--diff|-c)(?: |$)) |^(?:prettier|biome) .*--write"
    r"|^eslint .*--fix|^gofmt .*-w|^sed (?:\S+ )*-i"
)
_DATABASE = re.compile(r"(?:^|/)manage\.py (?:migrate|flush|loaddata)| manage\.py migrate"
                       r"|^alembic (?:upgrade|downgrade)")  # fmt: skip
# these show something, and end the same way whatever they show
_SHOWS = re.compile(
    r"^(?:grep|rg|find|ls|cat|head|tail|wc|tree|jq|yq|awk|sed|echo|printf|stat|du|sha256sum|sort"
    r"|uniq|cut|tr|tee|date|cd|export|set|source|git)(?: |$)"
)
# and with these they say whether it is so
_SAYS = re.compile(
    r"^(?:grep|rg) (?:-\S+ )*-(?:[a-zA-Z]*q|-quiet)|^(?:jq|yq) (?:-\S+ )*-(?:[a-z]*e|-exit-status)"
    r"|^git diff .*--(?:exit-code|quiet|check)|^git check-ignore|^(?:test|\[|\[\[|diff|cmp|"
    r"exit)(?: |$)"
)
_ENDS_ALL_THE_SAME = re.compile(r"--(?:check|version|help|dry-run|collect-only)\b")
_OPEN = re.compile(r"<[A-Za-z](?:[^<>|]*[^<>|\s])?>|…|\.\.\.(?!\S)|\bTBD\b|\bpath/to/|\bYOUR_|"
                   r"(?<!\$)\{(?:your|the|name|file|path|module|test)\w*\}", re.I)  # fmt: skip
_PYTHON = {"pytest", "unittest"}
_PYTEST = ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")
# `name`, `tests/test_a.py::name`, `tests/test_a.py::TestShelf::name`, each with [cases]
_PY_TEST = re.compile(r"^(?P<file>\S+\.py::)?(?P<suites>(?:\w+::)*)(?P<name>[a-z_]\w*)(?=$|\[)")
# these bring a virtual environment that is the image's own here
_VENVS = r"(?:uv|poetry|pdm|hatch|pipenv|rye) run"


@dataclass(frozen=True)
class Judged:
    """One command: what the gate runs for it, or why it runs nothing."""

    command: Named
    runs: str = ""  # as the gate runs it
    by: str = ""  # the repository's own check that is this command
    why: str = ""  # nobody runs it: in a few words
    lacks: str = ""  # the tool that is not there


def profile_of(repository: Repository | None) -> Profile:
    """The checks an agent's change passes there, without what the operator set otherwise."""
    if repository and repository.has(checks_profile.PATH):
        try:
            return checks_profile.parse(repository.read(checks_profile.PATH))
        except checks_profile.ProfileError:
            pass  # the gate is red then, and says so
    return named_gates.own_gate(FAST, CHECKS)


def settle(pack: Pack, repository: Repository | None) -> None:
    """pytest runs no function whose name does not begin with "test", and a pack may name its
    test without it: where nothing else runs the tests, `test_<name>` is the one that is asked
    for, in the task as in the gate."""
    if repository is None:
        return
    found = {runner.name for runner in _runners(profile_of(repository))} or {""}
    if any("python_functions" in repository.read(name) for name in _PYTEST if repository.has(name)):
        return  # the repository has said itself what a test is called
    said: dict[str, int] = {}
    for prompt in pack.prompts:
        named = []
        for test in prompt.tests:
            m = _PY_TEST.match(test.name)
            if m and not m["name"].startswith("test") and (m["file"] or found <= _PYTHON):
                said.setdefault(f"`{m['name']}`", test.line)
                test = Named(f"{m['file'] or ''}{m['suites']}test_{m['name']}", test.line)
            named.append(test)
        if named != prompt.tests:
            prompt.tests = list(dict.fromkeys(named))
    if said:
        what = "each of them is" if len(said) > 1 else "it is"
        pack.note(min(said.values()), f"{', '.join(said)}: pytest runs no test of such a name, so "
                                      f"{what} looked for with `test_` before it")  # fmt: skip


def runners_of(repository: Repository | None) -> list[test_runners.Runner]:
    return _runners(profile_of(repository))


def _runners(profile: Profile) -> list[test_runners.Runner]:
    """What runs the tests there, as the gate finds it (agent/acceptance.py)."""
    runs = [profile.tests_run, *(check.run for check in profile.full)]
    found = [runner for run in runs if run and (runner := test_runners.of(run))]
    return found or ([] if profile.tests_run else test_runners.RUNNERS[:1])


def _tools(profile: Profile) -> set[str]:
    """What the image of a repository with this profile has beside the agent image's own."""
    chain = profile.toolchain
    apt = chain.get("apt", [])
    there = {*(apt if isinstance(apt, list) else [])}
    there |= {key for key, value in chain.items() if isinstance(value, str)}
    for tool in chain.get("tools", []) if isinstance(chain.get("tools"), list) else []:
        there |= set(toolchain.commands(tool)) if isinstance(tool, dict) else set()
    for stage in checks_profile.STAGES:
        for check in getattr(profile, stage):
            there |= {program(check.run[0]), *(unwrapped(check.run)[:1])}
    return there


def of(prompt: Prompt, repository: Repository | None) -> list[Judged]:
    """What becomes of each command of a prompt, as its repository is now."""
    if not prompt.commands:
        return []
    profile = profile_of(repository)
    tools = _tools(profile)
    judged = [_one(command, repository, profile, tools, prompt.left.get(command.name, ""))
              for command in prompt.commands]  # fmt: skip
    return [one for one in judged if one]


def _one(command: Named, repository: Repository | None, profile: Profile,
         tools: set[str], left: str = "") -> Judged | None:  # fmt: skip
    text = command.name
    found = shell.statements(text)
    steps = [step for one in found for step in one.steps if step.argv]
    if not steps or not all(one.whole for one in found):
        return Judged(command, why="it is no whole command")
    said = [_said(step) for step in steps]
    ours = [bool(_OURS.match(s)) for s in said]
    if any(ours):
        rest = [s for s, o in zip(said, ours, strict=True) if not o and _program(s) not in SHELL]
        return Judged(command, why="that is the swarm's own work") if rest else None
    if left:
        return Judged(command, why=left)
    if _OPEN.search(_without_documents(text)) or "$ARGUMENTS" in text:
        return Judged(command, why="it is no exact command")
    if by := _covered(found, profile):
        return Judged(command, by=by)
    if why := next(filter(None, map(_never, steps, said)), ""):
        return Judged(command, why=why)
    if any(s.after == "&" for s in steps) and len(steps) == 1:
        return Judged(command, why="it goes on in the background")
    if any(s.after == "&" for s in steps):
        return Judged(command, why="it needs what goes on in the background")
    if shell.hides(text):
        return Judged(command, why="it ends well whatever it finds")
    runs = _in_this_image(text, found, repository, tools)
    if isinstance(runs, Judged):
        return Judged(command, why=runs.why, lacks=runs.lacks)
    if not _can_fail(steps, said):
        return Judged(command, why="it only shows something, and a person has to read it")
    return Judged(command, runs=runs)


def _said(step: shell.Step) -> str:
    """A step as one line: the program's name and its arguments."""
    argv = list(step.argv)
    if program(argv[0]) == "git":  # git -C . --no-pager push
        while len(argv) > 1 and argv[1].startswith("-") and argv[1] not in ("--version", "--help"):
            del argv[1 : 3 if argv[1] in ("-C", "-c", "--git-dir", "--work-tree") else 2]
    name = argv[0] if "/" in argv[0] and not argv[0].startswith(".venv") else program(argv[0])
    return " ".join([name.removeprefix("./"), *argv[1:]])


def _never(step: shell.Step, said: str) -> str:
    """Why nobody runs a step, whatever the image has."""
    inner = " ".join(unwrapped(step.argv))
    both = [said, inner] if inner else [said]
    if said.startswith("git ") and not _READS.match(said) and not _FETCHES.match(said):
        return "it changes the repository itself"
    if any(map(_FETCHES.search, both)):
        return "it fetches from the network, which an agent does not have"
    if any(map(_ENDS_ALL_THE_SAME.search, both)):
        return ""
    for pattern, why in (
        (_PUBLISHES, "it publishes or deploys"),
        (_REMOVES, "it removes or moves files"),
        (_REWRITES, "it rewrites the files, and does not check them"),
        (_DATABASE, "it needs a database that runs"),
        (_STAYS, "it does not end by itself"),
    ):
        if any(map(pattern.search, both)):
            return why
    if _ASKS.search(said) and step.before not in ("|", "|&") and not step.fed:
        return "it waits for what a person types"
    return ""


def _without_documents(text: str) -> str:
    """A command without what its here-documents and its quotes hold: `<T>` is code there."""
    for token in reversed(shell.tokens(text)):
        if token.kind == "end" or re.search(r"['\"]", token.text):
            text = f"{text[: token.start]}\n{text[token.stop :]}"
    return text


def _can_fail(steps: list[shell.Step], said: list[str]) -> bool:
    """Whether a command says by how it ends whether all is well."""
    top = [(step, s) for step, s in zip(steps, said, strict=True) if step.written]
    if not all(_SHOWS.search(s) for _, s in top):
        return any(
            _program(s) not in SHELL or _started(step) or _SAYS.search(s) or _sets_up(s)
            or s.split(" ")[0] in ("bash", "sh") for step, s in top)  # fmt: skip
    return any(step.before in ("!", "if", "while", "until") or step.after == "||" or _SAYS.search(s)
               for step, s in top)  # fmt: skip


def _started(step: shell.Step) -> bool:
    """`timeout 60 pytest`: what the shell's own word starts is a program."""
    inner = unwrapped(step.argv)
    return bool(inner) and program(inner[0]) not in SHELL


def _sets_up(said: str) -> bool:
    return said.split(" ")[0] in ("mkdir", "touch", "cp")


def _program(said: str) -> str:
    return program(said.split(" ")[0])


def _in_this_image(text: str, found: list[shell.Statement], repository: Repository | None,
                   tools: set[str]) -> str | Judged:  # fmt: skip
    """The command as it runs here: without `uv run` and without `| head`. Or the tool that is
    not there."""
    own = {one.steps[0].argv[0] for one in found if one.defines and one.steps
           and one.steps[0].argv}  # its functions  # fmt: skip
    cuts: list[tuple[int, int]] = []
    for one in shell.statements(text):
        for step in one.steps:
            if not step.argv or step.argv[0] in own:
                continue
            name = step.argv[0]
            if program(name) in SHELL:
                continue
            place = shell.without_starter(step) if step.written else None
            inside = unwrapped(step.argv)
            if place and inside and _there(inside[0], repository, tools):
                cuts.append(place)
            elif module := _no_module(step.argv, repository):
                why = f"there is no `{module}` in the image the agents work in"
                return Judged(Named("", 0), lacks=module, why=why)
            elif not _there(name, repository, tools):
                lacks = program(name)
                why = f"there is no `{lacks}` in the image the agents work in"
                return Judged(Named("", 0), lacks=lacks, why=why)
    for start, stop in sorted(set(cuts), reverse=True):
        text = text[:start] + text[stop:]
    # what fails is shown, and nothing is found when nothing fails
    m = re.search(r"\b(?:pytest|ruff|mypy)\b[^|\n]*(\|\s*grep(?:\s+-[a-zA-Z]+)*\s+"
                  r"('[^']*'|\"[^\"]*\"|\S+)\s*)$", text)  # fmt: skip
    if m and re.search(r"fail|error|warn", m[2], re.I) and not re.search(r"\s-\w*[qvc]", m[1]):
        text = text[: m.start(1)].rstrip()
    # `| head` ends before the program does, and then it is red for that
    return re.sub(r"\s*\|\s*head(?:\s+-(?:n\s*)?\d+)?\s*$", "", text)


def _covered(found: list[shell.Statement], profile: Profile) -> str:
    """The checks of the repository that a command is, word by word or by its name there."""
    checks_ = []
    for one in found:
        for step in one.steps:
            plain = step.written and not step.sets and not step.redirects and step.before in (
                "", "&&", ";") and step.after in ("", "&&", ";")  # fmt: skip
            if not plain or program(step.argv[0]) in SHELL:
                return ""
            if len(step.argv) == 1 and step.argv[0] in checks_profile.STAGES:
                return ""
            checks = named_gates.resolve(shlex.join(step.argv), profile)
            if not checks:
                return ""
            checks_ += [named_gates.shown(c) for _, c in checks]
    return ", ".join(dict.fromkeys(checks_))


def _there(name: str, repository: Repository | None, tools: set[str]) -> bool:
    if "/" in name:  # a script of the repository, or one that the prompt writes
        path = re.sub(r"^\./", "", name)
        return not path.startswith(("/", "~", "..", "node_modules/")) or bool(shutil.which(name))
    return program(name) in tools or shutil.which(name) is not None


# what `python -m` starts and the image may not have
_MODULES = {"coverage", "black", "isort", "flake8", "pylint", "bandit", "build", "tox", "nox",
            "twine", "alembic", "uvicorn", "gunicorn", "flask", "django", "celery", "mkdocs",
            "sphinx", "playwright", "pre_commit", "pytest_cov", "xdist", "safety", "pip_audit",
            "poetry", "ipykernel", "jupyter", "streamlit", "locust", "pytest", "ruff",
            "mypy"}  # fmt: skip


def _no_module(argv: list[str], repository: Repository | None) -> str:
    """The module that `python -m` shall start and that is not there, or ""."""
    inner = unwrapped(argv) or argv
    for args in (argv, inner):
        if re.fullmatch(r"python[\d.]*", program(args[0])) and args[1:2] == ["-m"] and args[2:]:
            name = args[2].split(".")[0]
            its_own = repository and any(path.startswith((f"{name}/", f"src/{name}/", f"{name}.py"))
                                         for path in repository.paths)  # fmt: skip
            if name in _MODULES and not its_own and not shutil.which(name) and not _module(name):
                return name
    return ""


def _module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def script(judged: Iterable[Judged]) -> str:
    """The one command that runs all that can run: what the gate takes (`verify_cmd`). Every
    line is shown before it runs, and the first that fails ends it: `a && b` and `! a` in the
    middle of a script do not do that by themselves, so each has a shell of its own."""
    lines = [one.runs for one in judged if one.runs]
    if not lines:
        return ""
    if len(lines) == 1 and _plain(lines[0]):
        return lines[0]
    return shlex.join(["bash", "-exo", "pipefail", "-c", "\n".join(map(_alone, lines))])


def _alone(run: str) -> str:
    """One command of the script. What several lines have in common, a variable or a place,
    stays theirs, and each of them has to end well."""
    if _plain(run):
        return run
    parts = [shell.every_one_counts(_shown(one)) for one in shell.statements(run, semicolons=True)]
    run = ""
    asked = -1  # up to where a status is not ours to judge: cmd --bad; test $? -eq 2
    for i, part in enumerate(parts):
        if i > asked and (asked := _asks_for(parts, i)) > i:
            run += "set +e\n"
        run += part
        if i == asked:
            run += "\n[ $? -eq 0 ] || exit 1\nset -e\n" if i + 1 < len(parts) else ""
        elif i + 1 < len(parts):
            run += "\n" if i < asked else "\n[ $? -eq 0 ]\n"
    # with -q it ends as soon as it has found it, and what writes to it is ended by that
    run = re.sub(r"\|\s*(grep|rg)\s+-(\w*)q(\w*)(?=\s)", lambda m: f"| {m[1]} >/dev/null"
                 + (f" -{m[2]}{m[3]}" if m[2] or m[3] else ""), run)  # fmt: skip
    if re.search(r"\|\s*head\b", run) and not re.search(r"\b(?:pytest|mypy|ruff)\b", run):
        run = f"set +o pipefail\n{run}"  # and so does head
    return f"({' ' if run[:1] == '(' else ''}{run}\n)"  # (( is arithmetic


def _asks_for(parts: list[str], i: int) -> int:
    """Which command asks how command `i` has ended, by itself or by what was kept of it."""
    after = parts[i + 1 :]
    kept = re.fullmatch(r"\s*(\w+)=\$\{?\?\}?\s*", after[0]) if after else None
    for n, part in enumerate(after):
        name = r"\?" if n == 0 else kept[1] if kept else r"\b\B"
        asks = rf"\s*(?:if\s+)?(?:test|\[\[?|\(\()\s[^;\n]*\$\{{?{name}(?!\w)"
        if re.match(asks, part):
            return i + 1 + n
    return i


def _shown(one: shell.Statement) -> str:
    """A command between others that only shows something ends as it likes: `grep -rn TODO .`,
    and `grep print src && exit 1` is well when nothing is found."""
    steps = [step for step in one.steps if step.argv]
    if len(steps) > 1 and steps[-1].before == "&&" and shell.fails(steps[-1]) and (
            not any(step.before == "||" or step.under for step in steps)):  # fmt: skip
        return f"{one.text} || :"
    said = [_said(step) for step in steps]
    shows = steps and one.whole and not any(step.redirects or step.sets for step in steps) and all(
        _SHOWS.search(s) and s.split(" ")[0] not in _SETS for s in said)  # fmt: skip
    return f"{one.text} || :" if shows and not _can_fail(steps, said) else one.text


def _plain(line: str) -> bool:
    """Whether it runs without a shell."""
    try:
        argv = shlex.split(line)
    except ValueError:
        return False
    return not re.search(r"[|&;<>()$`*?~\n{}\[\]!#]", line) and "=" not in argv[0] and (
        argv[0] not in SHELL and " ".join(argv) == line)  # fmt: skip


def look(pack: Pack, repository: Repository | None) -> None:
    """One note for each reason why commands of a pack are run by nobody, and one for the gates
    that are no check of the repository (with STRICT=1 a problem)."""
    if repository is None:
        return
    absent = gates_absent([g for p in pack.prompts for g in p.gates], pack, repository)
    if absent:
        names = ", ".join(dict.fromkeys(f"`{g.name}`" for g in absent))
        many = len({g.name for g in absent}) > 1
        pack.doubt(absent[0].line, f"{names} {'are no checks' if many else 'is no check'} of "
                   f"{repository.name}: the pull request says so and does not wait for "
                   f"{'them' if many else 'it'}")  # fmt: skip
    left: dict[str, list[tuple[Prompt, Judged]]] = {}
    for prompt in pack.prompts:
        for one in of(prompt, repository):
            if one.why:
                left.setdefault(one.why, []).append((prompt, one))
    for why, them in left.items():
        named: dict[str, list[str]] = {}
        for prompt, one in them:
            named.setdefault(_short(one.command.name), []).append(prompt.number)
        shown = [f"`{c}` (prompt{'' if len(set(n)) == 1 else 's'} "
                 f"{', '.join(dict.fromkeys(n))})" for c, n in named.items()]  # fmt: skip
        more = f" and {len(shown) - 5} more" if len(shown) > 5 else ""
        pack.note(them[0][1].command.line, f"{why}: nobody runs {', '.join(shown[:5])}{more}. The "
                                           "task says so, and a reviewer has to look")  # fmt: skip


def gates_absent(gates: list[Named], pack: Pack, repository: Repository | None) -> list[Named]:
    """Of the gates a prompt names, those that the repository's checks do not have."""
    if repository is None:
        return []
    profile = profile_of(repository)
    allowed = {" ".join(name.split()).lower() for name in pack.allow_missing_gates}
    return [g for g in gates if " ".join(g.name.split()).lower() not in allowed
            and not named_gates.resolve(g.name, profile)]  # fmt: skip


def _short(text: str) -> str:
    first = text.strip().splitlines()[0]
    return first if first == text.strip() and len(first) < 90 else f"{first[:80]} …"
