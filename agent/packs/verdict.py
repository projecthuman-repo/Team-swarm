"""Whether a prompt can be given to an agent as it stands (lane B, row B12).

    ready               it can
    ready, with notes   it can, and somebody should read what is said of it
    needs you           it cannot: it is for another repository, or its work is out of an agent's
                        reach, which has no network, no account, no cluster and no device

`make pack-check` says it of every prompt, and the pack runner stops before the first one that
needs a person. What counts is what a prompt tells its reader to do. That a workflow is to be
written which deploys something, or what a later pack will do, is work on files like any other.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from agent import repos
from agent.test_runners import swarm_names

from . import known, needs, verify
from .chapters import by_a_person
from .markdown import headings, plain
from .model import Pack, Prompt
from .registry import Repository

READY, NOTES, PERSON = "ready", "ready, with notes", "needs you"
# pack_prompts.reason of a prompt that waits
NAMED = "a person named it with FROM="  # and which text of it: then it runs whatever is said here
NEW_TEXT = "its text is another one than what has run"


@dataclass(frozen=True)
class Verdict:
    kind: str
    why: tuple[str, ...] = ()

    def __str__(self) -> str:
        return self.kind + (f": {'; '.join(self.why)}" if self.why else "")


def named(digest: str) -> str:
    return f"{NAMED} ({digest[:12]})"


def settled(line) -> bool:
    """Whether nobody asks about a prompt in the table any more: it has run as it stands there, or
    a person named it with FROM= as it stands there. Another text of it is another question."""
    reason = line["reason"] or ""
    if reason.startswith(NAMED):
        return reason == named(line["digest"])
    return bool(line["tries"]) and reason != NEW_TEXT


# --- where it runs -----------------------------------------------------------------------------


def same(one: str, other: str) -> bool:
    """An owner on another host may differ."""
    return one.rsplit("/", 1)[-1].lower() == other.rsplit("/", 1)[-1].lower()


def registered(name: str) -> str | None:
    """The repository as the swarm serves it; "": it is not registered; None: nobody knows."""
    served = repos.served()
    if not served:
        return None
    return next((one for one in served if same(one, name)), "")


def _elsewhere(pack: Pack, prompt: Prompt, here: str) -> str:
    """Why it cannot run in `here` ("": nobody has said yet where it will run)."""
    name = prompt.repository or pack.repository
    if pack.placed or not name or (here and same(name, here)):
        return ""
    known_as = registered(name)
    if known_as is None:
        return ""
    if not known_as:
        return f"the repository it names, {name}, is not registered (make add-repo)"
    return f"it is for {known_as}, and here is {here}: a pack of its own, with REPO={known_as}" \
        if here else ""  # fmt: skip


def _creates(pack: Pack, prompt: Prompt, here: str) -> str:
    """A repository is made by a person: an agent works in one that is there."""
    its = pack.makes_repository and prompt is pack.prompts[0] and not pack.placed

    def there(name: str) -> bool:
        return bool((here and same(name, here)) or registered(name))

    return "it creates a repository: make it, and register it (make add-repo)" if (
        its or needs.creates(pack, prompt, there)) else ""  # fmt: skip


def _no_runner(pack: Pack, prompt: Prompt, repository: Repository | None) -> str:
    """A named test that the checks of its repository cannot judge: its gate is red whatever the
    agent does (agent/acceptance.py). Who writes a pack in one of the forms here names tests for
    that gate, and is told by it."""
    if repository is None or pack.form != known.WRITTEN or not prompt.tests:
        return ""
    runners = verify.runners_of(repository)
    for test in prompt.tests:
        file = swarm_names.split(test.name)[0]
        if not any(not file or runner.files.search(file) for runner in runners):
            return (f"no test runner among the checks of {repository.name} can judge the test "
                    f"`{needs.short(test.name)}` (.swarm/checks.toml)")  # fmt: skip
    return ""


# --- the verdict -------------------------------------------------------------------------------


def person_for(pack: Pack, prompt: Prompt, repository: Repository | None,
               here: str = "") -> list[str]:  # fmt: skip
    """Why the prompt needs a person, in plain words; nothing: an agent can do it. `here`: the
    repository the pack runs in, where that is known."""
    found = [_elsewhere(pack, prompt, here), _creates(pack, prompt, here),
             needs.by_hand(pack, prompt) or needs.design(pack, prompt)
             or needs.found_in(pack, prompt)[0], _no_runner(pack, prompt, repository)]  # fmt: skip
    return [why for why in found if why]


def _noted(pack: Pack, prompt: Prompt, packs: list[Pack],
           repository: Repository | None) -> list[str]:  # fmt: skip
    """What somebody should read before, and where."""
    span = range(prompt.line, max(prompt.span.stop, prompt.line) + 1)
    lines = sorted({n.line for n in pack.notes if n.line in span})
    found = [f"line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines))}"] if lines else []
    if step := _step_before(pack, prompt):
        found.append(f"“{step}” stands before it, and a person does that")
    if len(names := _several(pack, prompt)) > 1:
        found.append(f"it names several repositories ({', '.join(names)}), and runs in one")
    if later := needs.found_in(pack, prompt)[1]:
        found.append(later)
    if needs.foreign(pack, prompt):
        found.append("its text is not in English, and nobody has judged what it needs")
    if pack.form != known.WRITTEN:
        return found
    left = [one for one in verify.of(prompt, repository) if one.why]
    if left and not any(one.command.line in lines for one in left):
        found.append(f"nobody runs {len(left)} of its commands")
    if repository is not None:
        absent = verify.gates_absent(prompt.gates, pack, repository)
        if absent and not any(g.line in lines for g in absent):
            found.append("it names gates the repository does not have")
        if known.told(pack, prompt, packs, repository):
            found.append("it leans on what the repository does not define")
    return found


def _step_before(pack: Pack, prompt: Prompt) -> str:
    """`## Manual step — rotate the keys` between the prompt before and this one: the pack runs
    past it."""
    at = pack.prompts.index(prompt)
    if not at:
        return ""
    between = pack.lines[pack.prompts[at - 1].span.stop : prompt.line - 1]
    return next((plain(h.title) for h in headings(between) if by_a_person(h.title)), "")


_REPOS = re.compile(r"^\W*repo(?:s|sitory|sitories)?\W*:\W*(.+)$", re.I)


def _several(pack: Pack, prompt: Prompt) -> list[str]:
    """`**Repos:** gannet and gannet-web`, in the prompt or in what all of them share."""
    for lines in (prompt.text.split("\n"), pack.context.split("\n")):
        for line in lines:
            if m := _REPOS.match(line):
                said = plain(m[1]).split(" (")[0].strip(" .")
                names = [n for n in re.split(r"\s*(?:,|;|&|\+|\band\b)\s*", said) if n]
                one = re.compile(r"(?:[\w.-]+/)?[\w.-]+")
                return names if all(map(one.fullmatch, names)) else []
    return []


def of(pack: Pack, prompt: Prompt, packs: list[Pack], repository: Repository | None,
       here: str = "") -> Verdict:  # fmt: skip
    if pack.problems:
        return Verdict(PERSON, ("its pack is refused, see the problems",))
    if why := person_for(pack, prompt, repository, here):
        return Verdict(PERSON, tuple(why))
    if said := _noted(pack, prompt, packs, repository):
        return Verdict(NOTES, tuple(said))
    return Verdict(READY)


def counted(verdicts: Iterable[Verdict]) -> str:
    """`9 ready, 2 ready with notes, 1 needs you`"""
    kinds = [v.kind for v in verdicts]
    people = kinds.count(PERSON)
    return (f"{kinds.count(READY)} ready, {kinds.count(NOTES)} ready with notes, "
            f"{people} need{'s' if people == 1 else ''} you")  # fmt: skip
