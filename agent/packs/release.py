"""One prompt of a pack becomes one issue and one task (lane B, row B2).

The task says everything its engine needs: the pack's text for every prompt, the prompt as
it is written, the text of each rule it names, and the exact names it is held to. The row
goes in with its outbox row in one transaction; only the relay publishes (Hard Rule 2).
"""

from __future__ import annotations

import ast
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "gen"))

from swarm.v1 import task_pb2  # noqa: E402

from agent import repos  # noqa: E402
from ingest import engine_route  # noqa: E402

from . import asked, known, verify  # noqa: E402
from .acceptance import is_test  # noqa: E402
from .forge import LABEL, Forge  # noqa: E402
from .markdown import plain  # noqa: E402
from .model import Pack, Prompt, id_key  # noqa: E402
from .registry import Repository  # noqa: E402

DEFAULT_BUDGET = int(os.environ.get("DEFAULT_BUDGET_TOKENS", "200000"))
MAX_RULES = 40_000  # characters of all rules of a prompt together; longer ones are cut first
MAX_BODY = 600_000  # bytes: NATS takes 1 MiB, and what it refuses the relay sends again for ever
TESTS_CHANGE = "swarm-tests-change"  # agent/sandbox.py: existing tests may be edited


class Changed(Exception):
    """The pack was changed while its prompt was being released."""


class TooLong(Exception):
    """More text than one message of the stream holds."""


class Unresolved(Exception):
    """A constraint whose text is not to be found (any more)."""


def rules(prompt: Prompt, repository: Repository, packs: list[Pack],
          pack: Pack | None = None) -> list[tuple[str, str]]:  # fmt: skip
    """(ID and where it stands, text) of each constraint, as `integration` has it now; of
    one a pack of the program assigns and nobody has written down yet, its title. `pack`: the
    prompt's own. What nobody defined when it was given is left to known.told."""
    assigned = {id_key(name): (name, title, one.name) for one in packs
                for name, (title, _) in {**one.adrs, **one.invariants}.items()}  # fmt: skip
    in_scope, said, defined = {}, {}, None
    if pack and pack.form == known.WRITTEN:  # what a later pack says does not hold yet
        in_scope, said = known.series(packs, pack).ids, known.series(packs, pack).said
        assigned = {key: (name, said, one.name) for key, (name, said, one, _, how)
                    in in_scope.items() if how == "introduced"}  # fmt: skip
    if pack and pack.defined is not None:
        defined = {id_key(name) for name in pack.defined}
    found, missing = [], []
    for constraint in prompt.constraints:
        key = id_key(constraint.name)
        rule = known.rule_of(constraint.name, repository, pack, prompt) if pack and (
            pack.form == known.WRITTEN) else repository.rule(constraint.name)  # fmt: skip
        if rule and rule.also:
            if pack is None or pack.strict or pack.form != known.WRITTEN:
                raise Unresolved(f"{constraint.name}: {rule.path}:{rule.line} and "
                                 f"{', '.join(rule.also)} define it, each otherwise")  # fmt: skip
            found.append((f"{constraint.name} ({rule.path}:{rule.line})",
                          f"{rule.text}\n\n(also defined, otherwise, at {', '.join(rule.also)}: "
                          "read these too, and keep to each of them)"))  # fmt: skip
        elif rule:
            found.append((f"{constraint.name} ({rule.path}:{rule.line})", rule.text))
        elif defined and key in defined:  # it was there when the pack was given
            missing.append(constraint.name)
        elif key in said and not (key in in_scope and in_scope[key][1]):
            name, title, holder, line = said[key]
            if title not in plain(f"{pack.context}\n{prompt.shared}"):  # else it is above
                found.append((name, f"{title} (so says the pack {holder.name} at its line {line}; "
                                    f"{repository.name} has no text of it)"))  # fmt: skip
        elif own := assigned.get(key):
            name, title, holder = own
            if title or not in_scope:
                found.append(
                    (
                        name,
                        f"{title or 'no title'} (the number is assigned by the "
                        f"pack {holder}; {repository.name} has no text of it yet)",
                    )
                )
        elif defined is None or key in defined:
            missing.append(constraint.name)
        elif key in in_scope:
            name, title, holder, _, _ = in_scope[key]
            if title:
                found.append((name, f"{title} (so says the header of the pack {holder.name}; "
                                    f"{repository.name} has no text of it)"))  # fmt: skip
    if missing:
        raise Unresolved(f"{', '.join(missing)}: nothing in {repository.name} defines it any more")
    return fair(found)


def fair(rules: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """All of them within MAX_RULES: short ones whole, the longest cut to one length."""
    lengths = sorted(len(text) for _, text in rules)
    left, most = MAX_RULES, max(lengths, default=0)
    for i, length in enumerate(lengths):
        if length * (len(lengths) - i) > left:
            most = left // (len(lengths) - i)
            break
        left -= length
    return [(name, text if len(text) <= most else
             f"{text[:most].rstrip()} …\n\n(cut here: the whole text stands at the place above)")
            for name, text in rules]  # fmt: skip


def body(pack: Pack, prompt: Prompt, bound: list[tuple[str, str]], tests_change: list[str],
         undefined: str = "", repository: Repository | None = None) -> str:  # fmt: skip
    """The text of the issue and of the task. `undefined`: what known.told says of it."""
    parts = []
    older = asked.is_written(pack)
    if pack.context:
        parts.append(f"## For every prompt of this pack\n\n{pack.context}")
    if older and (shared := asked.shared(prompt)):
        parts.append(shared)
    parts.append(f"## Prompt {prompt.number} — {prompt.title}\n\n{prompt.text}")
    if bound:
        parts.append("## The rules that bind this change\n\n" + "\n\n".join(
            f"### {name}\n\n{text}" for name, text in bound))  # fmt: skip
    if undefined:
        parts.append(f"## What nothing here defines\n\n{undefined}")
    named = []
    if prompt.tests:
        named.append("These tests exist under exactly these names afterwards, and pass:\n"
                     + "\n".join(f"- `{t.name}`" for t in prompt.tests))  # fmt: skip
    if older:
        named += asked.held_to(pack, prompt, repository)
    elif prompt.gates:
        named.append("These checks are green: " + ", ".join(f"`{g.name}`" for g in prompt.gates))
    if tests_change:
        named.append(f"They go into files that exist ({', '.join(tests_change)}): add to them, and "
                     "leave the tests that are there as they are.")  # fmt: skip
    if named:
        parts.append("## What the change is held to\n\n" + "\n\n".join(named))
    if older:
        parts += [
            one
            for one in (
                asked.when_to_stop(prompt),
                f"## What the swarm does itself\n\n{asked.OURS}",
            )
            if one
        ]
    at = [p.number for p in pack.prompts].index(prompt.number) + 1
    parts.append(f"_Prompt {prompt.number} of the pack `{pack.name}`, {at} of {len(pack.prompts)}. "
                 "Only this prompt: the others have tasks of their own._")  # fmt: skip
    return "\n\n".join(parts)


def grown_test_files(prompt: Prompt, forge: Forge) -> list[str]:
    """The test files that exist and lack a test the prompt names: the task has to be
    allowed to edit them. PACK_TESTS_CHANGE=0: never."""
    if os.environ.get("PACK_TESTS_CHANGE", "1") == "0":
        return []
    texts: dict[str, str | None] = {}
    # an older pack says itself which test files may change
    grown = [f.name for f in prompt.files if is_test(f.name) and forge.text(f.name) is not None]
    for test in prompt.tests:
        m = re.match(r"^(\S+?\.\w+)(?:::| > | › )(.+)$", test.name)
        if not m:
            continue
        path, names = m[1], re.split(r"::| > | › ", m[2])
        if path not in texts:
            texts[path] = forge.text(path)
        there = texts[path]
        if there is not None and path not in grown and not defines(path, there, names):
            grown.append(path)
    return grown


# of a test that is not in Python: `func TestPost(`, `it("posts one entry"`. One that is a
# `.todo` or a `.skip` is still to be written
_DEFINES = (r"^\s*(?:[\w.<>@]+\s+)*(?:(?:def|fn|fun|func|function|void)\s+{0}\s*(?:\(|$)"
            r"|(?:it|test|specify)(?:\.(?:only|concurrent|sequential))*"
            r"\s*\(?\s*(['\"`]){0}\1)")  # fmt: skip


def defines(path: str, text: str, names: list[str]) -> bool:
    """Whether a file surely holds the test `names`, a class or a group before what is in it.
    False in doubt: a case of a parametrized test, a group in another language than Python."""
    if not path.endswith(".py"):
        text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
        return len(names) == 1 and bool(re.search(_DEFINES.format(re.escape(names[0])), text, re.M))
    try:
        inside: list = ast.parse(text).body
    except (SyntaxError, ValueError, RecursionError):
        return False
    for name in names:
        found = next((n for n in inside if getattr(n, "name", None) == name), None)
        if found is None:
            return False
        inside = getattr(found, "body", [])
    return True


def mark_of(pack: str, prompt: str, digest: str, tries: int) -> str:
    return f"<!-- pack:{pack}/{prompt}/{digest[:8]}/{tries} -->"


async def let_go(conn, forge: Forge, line, why: str) -> dict | None:
    """What a try of this prompt left open is closed: its pull request, its issue, and the
    one the morning triage opened for its task. -> the pull request, when it is merged."""
    is_merged = None
    if line["task_id"]:
        task = await conn.fetchrow("SELECT pr_number, triage_issue FROM tasks WHERE task_id=$1",
                                   line["task_id"])  # fmt: skip
        pull = forge.pull(task["pr_number"], f"feature/{line['task_id']}")
        is_merged = forge.withdraw(pull, why)
        forge.close_issue(task["triage_issue"], why)
    forge.close_issue(line["issue"], why)
    return is_merged


async def gone_on(conn, task) -> str:
    """Why the task of a prompt cannot be replayed; "": it can. Asked by `make dlq-replay`
    (scripts/dlq_triage.py), which holds the task's row: a prompt that starts again while
    its earlier task lives would come in twice."""
    if not task.pack.pack or not await conn.fetchval("SELECT to_regclass('pack_prompts')"):
        return ""
    row = await conn.fetchrow("SELECT pack_id, name FROM packs WHERE repo=$1 AND name=$2",
                              task.pack.repository, task.pack.pack)  # fmt: skip
    if row is None:
        return ""
    status = await conn.fetchval("SELECT status FROM pack_prompts WHERE pack_id=$1 AND task_id=$2",
                                 row["pack_id"], uuid.UUID(task.task_id))  # fmt: skip
    if status in ("released", "red"):
        return ""
    why = {"waiting": "starts again as a new task", "skipped": "was left out",
           "merged": "is merged"}.get(status, "has another task by now")  # fmt: skip
    return f"prompt {task.pack.prompt} of the pack {row['name']} {why} (make pack-status)"


async def release(conn, forge: Forge, row, line, pack: Pack, packs: list[Pack],
                  repository: Repository, unchanged) -> tuple[int, str]:  # fmt: skip
    """Issue and task for the prompt in `line` (a row of pack_prompts) of the pack in
    `row`. -> (issue, task). Repeated after a cut, it finds what it had made."""
    prompt = pack.prompts[line["position"] - 1]
    again = "The prompt starts again, as a new issue and task."
    if await let_go(conn, forge, line, again):  # somebody was faster
        raise Changed(f"the pull request of prompt {line['number']} of {pack.name} was merged")
    known.bind(pack, repository, packs)
    if asked.is_written(pack):
        verify.settle(pack, repository)
    bound = rules(prompt, repository, packs, pack)
    grown = grown_test_files(prompt, forge)
    text = body(pack, prompt, bound, grown,
                known.told(pack, prompt, packs, repository)
                if pack.form == known.WRITTEN or not pack.strict else "",
                repository)  # fmt: skip
    if (size := len(text.encode())) > MAX_BODY:
        raise TooLong(f"its text is {size} bytes long with the pack's: a task holds {MAX_BODY}")
    title = f"{prompt.title} ({pack.name}, prompt {prompt.number})"
    if len(title) > 255:
        title = f"{prompt.title[:200]}… ({prompt.number})"
    labels = [f"role:{line['role']}", LABEL]
    if line["engine"]:
        labels.append(engine_route.LABEL + line["engine"])
    if grown:
        labels.append(TESTS_CHANGE)
    mark = mark_of(pack.name, prompt.number, line["digest"], line["tries"])
    issue = forge.issue(mark, title, text, labels)
    forge.sweep(pack.name, [issue], "The pack goes on.")
    tid = str(uuid.uuid4())
    task = task_pb2.Task(
        task_id=tid, role=line["role"], title=f"{title}\n\n{text}", branch=f"feature/{tid}",
        budget_tokens=DEFAULT_BUDGET, engine=line["engine"], model=line["model"],
        pack=task_pb2.PackPrompt(
            pack=pack.name, prompt=prompt.number, repository=row["repo"],
            tests=[t.name for t in prompt.tests], gates=[g.name for g in prompt.gates],
            allow_missing_gates=pack.allow_missing_gates))  # fmt: skip
    if asked.is_written(pack):  # its own commands are the gate's last stage
        task.verify_cmd = verify.script(verify.of(prompt, repository))
        absent = verify.gates_absent(prompt.gates, pack, repository)
        task.pack.allow_missing_gates.extend(dict.fromkeys(g.name for g in absent))
    repos.stamp(task, row["repo"])  # lane C: its repository's own queue
    subject = engine_route.routed(repos.subject(line["role"], "", task.queue), task)
    try:
        tid = await _recorded(conn, row, line, issue, title, labels, task, subject, unchanged)
    except Changed:
        forge.close_issue(issue, "The pack was changed before this prompt was released.")
        raise
    return issue, tid


async def _recorded(conn, row, line, issue: int, title: str, labels: list[str], task,
                    subject: str, unchanged) -> str:  # fmt: skip
    """The task, its outbox row and the prompt's, in one transaction. -> the task's id"""
    tid = task.task_id
    async with conn.transaction():
        await unchanged(conn, row, line)
        ext_id = f"forgejo:{row['repo']}#{issue}"
        inserted = await conn.fetchval(
            "INSERT INTO tasks(task_id, role, status, ext_id, title, branch, payload, "
            "budget_tokens, labels, repo, engine, model) "
            "VALUES($1, $2, 'pending', $3, $4, $5, $6, $7, $8, $9, $10, $11) "
            "ON CONFLICT (ext_id) DO NOTHING RETURNING task_id",
            uuid.UUID(tid), line["role"], ext_id, title, task.branch, task.SerializeToString(),
            DEFAULT_BUDGET, labels, row["repo"], line["engine"], line["model"])  # fmt: skip
        if inserted is None:  # somebody labelled the issue `swarm-ready` first: that task it is
            tid = str(await conn.fetchval("SELECT task_id FROM tasks WHERE ext_id=$1", ext_id))
        else:
            await conn.execute("INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                               subject, tid, task.SerializeToString())  # fmt: skip
        await conn.execute(
            "UPDATE pack_prompts SET status='released', issue=$3, task_id=$4, released_at=now(), "
            "sent=digest, "
            "tries=tries+1, reason=NULL, pr_number=NULL, merged_sha=NULL "
            "WHERE pack_id=$1 AND position=$2",
            row["pack_id"], line["position"], issue, uuid.UUID(tid))  # fmt: skip
    return tid
