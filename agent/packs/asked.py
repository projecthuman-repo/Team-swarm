"""What the task of an older pack's prompt says beside the prompt's own text (lane B, row B11).

The text stays as it is written. What it asks of the change is said once more in the words
that every engine here understands: which files, which commands the gate runs, which it does
not, and when to stop. And one sentence says what the swarm does itself, whatever the text
wants of branches and pull requests.
"""

from __future__ import annotations

from .known import WRITTEN
from .model import Pack, Prompt
from .registry import Repository
from .verify import Judged, gates_absent, of

BLOCKED = "SWARM_BLOCKED.md"  # agent/sandbox.py: this file ends the task, and a person is asked
OURS = (
    "The swarm itself makes the branch, the commits, the push and the pull request of this prompt, "
    "and each prompt is a session of its own: whatever the text above says of branches, commits, "
    "pushes, pull requests or sessions, do none of it, only change the files."
)


def is_written(pack: Pack) -> bool:
    return pack.form == WRITTEN


def shared(prompt: Prompt) -> str:
    """The part of the text that the prompts of one phase have in common."""
    if not prompt.shared.strip():
        return ""
    return f"## For the prompts of “{prompt.phase or 'this part'}”\n\n{prompt.shared}"


def files(pack: Pack, prompt: Prompt) -> str:
    if prompt.files:
        tests = [t.name.split("::")[0] for t in prompt.tests if "::" in t.name or "/" in t.name]
        more = " and the files of the tests above" if set(tests) - {f.name for f in prompt.files} \
            else ""  # fmt: skip
        return "Touch only these files" + more + ":\n" + _list([f.name for f in prompt.files])
    if pack.paths:
        return "The whole pack works only in these places:\n" + _list([p.name for p in pack.paths])
    return ""


def commands(judged: list[Judged]) -> list[str]:
    out = []
    if run := [one.runs for one in judged if one.runs]:
        out.append("These commands end without an error, run in the root of the repository:\n"
                   + _list(run))  # fmt: skip
    if by := [one for one in judged if one.by]:
        out.append("These are the repository's own checks, and green:\n" + "\n".join(
            f"- `{one.command.name}` (here: `{one.by}`)" for one in by))  # fmt: skip
    if left := [one for one in judged if one.why]:
        out.append("Nobody runs these here, so do not wait for them: who reviews the change looks "
                   "at what they are for:\n" + "\n".join(
                       f"- {_code(one.command.name)}: {one.why}" for one in left))  # fmt: skip
    return out


def gates(pack: Pack, prompt: Prompt, repository: Repository | None) -> list[str]:
    """What is said of the gates a prompt names: those that are checks here, and the others."""
    absent = {g.name for g in gates_absent(prompt.gates, pack, repository)}
    here = [g.name for g in prompt.gates if g.name not in absent]
    out = ["These checks are green: " + ", ".join(f"`{n}`" for n in here)] if here else []
    if absent:
        names = [g.name for g in prompt.gates if g.name in absent]
        what = "these names" if len(names) > 1 else "the name"
        out.append(f"The repository has no check of {what}: {', '.join(f'`{n}`' for n in names)}. "
                   "Unless the text above tells you to write one, leave that alone.")  # fmt: skip
    return out


def when_to_stop(prompt: Prompt) -> str:
    if not prompt.stops:
        return ""
    return (
        "## When to stop\n\nLook at this before you change anything. If one of these is so, change "
        f"no file and write `{BLOCKED}` at the root of the repository, with the one that is met "
        "and what you saw. That ends the prompt, and a person is asked:\n\n"
        + "\n".join(f"- {s.name}" for s in prompt.stops)
    )


def held_to(pack: Pack, prompt: Prompt, repository: Repository | None) -> list[str]:
    """What stands under "What the change is held to", beside the tests."""
    parts = [*gates(pack, prompt, repository), *commands(of(prompt, repository))]
    if one := files(pack, prompt):
        parts.append(one)
    return parts


def judged_by(pack: Pack, prompt: Prompt, repository: Repository | None) -> str:
    """Who judges a prompt that names no test."""
    whom = "the repository's own checks"
    if any(one.runs for one in of(prompt, repository)):
        whom += ", its commands"
    if prompt.done:
        return f"{whom} and a reviewer, against its definition of done (line {prompt.done[0]})"
    return f"{whom} and a reviewer: it says nowhere when it is done"


def _list(names: list[str]) -> str:
    return "\n".join(f"- {_code(n)}" for n in dict.fromkeys(names))


def _code(text: str) -> str:
    if "\n" in text:
        return "\n  ```bash\n" + "\n".join(f"  {line}" for line in text.splitlines()) + "\n  ```"
    return f"`` {text} ``" if "`" in text else f"`{text}`"
