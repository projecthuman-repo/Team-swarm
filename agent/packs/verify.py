"""What becomes of the commands with which a prompt wants its work verified (lane B, row B11).

The agents' gate runs in an image without a network, and has the tools that are in it: those
of the agent image, and what the repository's checks profile adds. A command that can run
there is the last stage of the gate for this prompt (`Task.verify_cmd`). Any other one is
named with its reason, to the person who checks the pack and in the task: nobody ran it, and
no green gate says that it passed.
"""

from __future__ import annotations

import re
import shlex
import shutil
from collections.abc import Iterable
from dataclasses import dataclass

from agent import checks_profile, named_gates, test_runners, toolchain
from agent.checks_profile import Profile
from agent.commands import program, unwrapped

from .model import Named, Pack, Prompt
from .parts import SHELL, steps_of
from .registry import Repository

# what every repository without a profile is checked with (agent/sandbox.py)
FAST, CHECKS = "ruff check --force-exclude", "ruff check .;pytest -q"
# what the swarm does itself, and no command of a prompt
_OURS = re.compile(
    r"^(?:git (?:add|commit|push|pull|fetch|checkout|switch|branch|merge|rebase|tag|stash|reset"
    r"|remote|clone|worktree)|gh|glab|tea)(?: |$)"
)
_FETCHES = re.compile(
    r"^(?:pip3?|npm|pnpm|yarn|bun|uv|poetry|pdm|cargo|go|gem|bundle|apt|apt-get|brew|playwright)"
    r" (?:pip )?(?:install|ci|i|add|sync|get|update|upgrade|mod download|fetch)(?: |$)"
)
_STAYS = re.compile(
    r"(?: )(?:runserver|http\.server|--watch|--reload)(?: |$)|^tail -[fF]|^watch "
    r"|^(?:npm|pnpm|yarn|bun|make|just|task) (?:run )?(?:dev|start|serve|watch|preview|up|run)$"
    r"|^(?:uvicorn|gunicorn|hypercorn|celery|streamlit|jupyter)(?: |$)"
    r"|^(?:flask|fastapi) (?:run|dev)"
)
# these show something, and end the same way whatever they show
_SHOWS = re.compile(
    r"^(?:grep|rg|find|ls|cat|head|tail|wc|tree|jq|yq|awk|sed|echo|printf|stat|du|sha256sum"
    r"|git (?:status|log|show|grep|diff(?! --(?:exit-code|quiet|check))))(?: |$)"
)
_ENDS_ALL_THE_SAME = re.compile(r"--(?:check|version|help|dry-run|collect-only)\b")
_OPEN = re.compile(r"<[A-Za-z][^<>|]*>|…|\.\.\.(?!\S)|\bTBD\b")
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
    judged = [_one(command, repository, profile, tools) for command in prompt.commands]
    return [one for one in judged if one]


def _one(command: Named, repository: Repository | None, profile: Profile,
         tools: set[str]) -> Judged | None:  # fmt: skip
    text = command.name
    steps = steps_of(text)
    said = [" ".join([program(argv[0]), *argv[1:]]) for argv in steps]
    said = [s for s in said if s.split(" ")[0] not in SHELL or s.split(" ")[0] in ("bash", "sh")]
    if any(map(_OURS.match, said)):
        rest = [s for s in said if not _OURS.match(s)]
        return Judged(command, why="that is the swarm's own work") if rest else None
    if _OPEN.search(text) or "$ARGUMENTS" in text:
        return Judged(command, why="it is no exact command")
    if by := _covered(steps, profile):
        return Judged(command, by=by)
    for step, argv in zip(said, [a for a in steps if _counts(a)], strict=False):
        inner = " ".join(unwrapped(argv))
        if _FETCHES.search(step) or _FETCHES.search(inner):
            return Judged(command, why="it fetches from the network, which an agent does not have")
        if not _ENDS_ALL_THE_SAME.search(step) and (
                _STAYS.search(step) or _STAYS.search(inner)):  # fmt: skip
            return Judged(command, why="it does not end by itself")
    if re.search(r"(?<![&>])&\s*(?:$|\n)", text):
        return Judged(command, why="it goes on in the background")
    ends = " ".join([program(steps[-1][0]), *steps[-1][1:]]) if steps else ""
    if _SHOWS.search(ends) and not re.search(r"(?:^|\s)!\s|\bexit\b|\btest\b|\[ ", text):
        return Judged(command, why="it only shows something, and a person has to read it")
    runs = text
    for argv in steps:
        name = argv[0]
        if name in SHELL or program(name) in SHELL or _there(name, repository, tools):
            continue
        inside = unwrapped(argv)
        venv = re.match(rf"^{_VENVS}(?= [\w./])", " ".join(argv))
        if venv and inside and _there(inside[0], repository, tools):
            runs = re.sub(rf"(?<![\w-]){re.escape(venv[0])} ", "", runs)
            continue
        return Judged(command, why=f"there is no `{program(name)}` in the image the agents work in",
                      lacks=program(name))  # fmt: skip
    return Judged(command, runs=runs)


def _counts(argv: list[str]) -> bool:
    return program(argv[0]) not in SHELL or program(argv[0]) in ("bash", "sh")


def _covered(steps: list[list[str]], profile: Profile) -> str:
    """The checks of the repository that a command is, word by word or by its name there."""
    found = []
    for argv in (a for a in steps if program(a[0]) not in SHELL):
        if len(argv) == 1 and argv[0] in checks_profile.STAGES:
            return ""
        checks = named_gates.resolve(shlex.join(argv), profile)
        if not checks:
            return ""
        found += [named_gates.shown(c) for _, c in checks]
    return ", ".join(dict.fromkeys(found))


def _there(name: str, repository: Repository | None, tools: set[str]) -> bool:
    if "/" in name:  # a script of the repository, or one that the prompt writes
        path = re.sub(r"^\./", "", name)
        return not path.startswith(("/", "~", "..", "node_modules/")) or bool(shutil.which(name))
    return program(name) in tools or shutil.which(name) is not None


def script(judged: Iterable[Judged]) -> str:
    """The one command that runs all that can run: what the gate takes (`verify_cmd`). Every
    line is shown before it runs, and the first that fails ends it."""
    lines = [one.runs for one in judged if one.runs]
    if not lines:
        return ""
    if len(lines) == 1 and _plain(lines[0]):
        return lines[0]
    alone = [x if _plain(x) else f"({x}\n)" for x in lines]  # a `cd` holds for its command only
    return shlex.join(["bash", "-exo", "pipefail", "-c", "\n".join(alone)])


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
