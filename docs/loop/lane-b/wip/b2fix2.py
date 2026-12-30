R='/home/user/team-swarm/'
def edit(path, pairs):
    s=open(R+path).read()
    for a,b in pairs:
        n=s.count(a)
        assert n==1,(path,n,a[:100]); s=s.replace(a,b)
    open(R+path,'w').write(s)

edit('agent/packs/forge.py',[
('''import re
from urllib.parse import quote
''','''import re
from collections.abc import Iterable
from urllib.parse import quote
''')])

edit('agent/packs/release.py',[
('''def withdrawn(forge: Forge, line, why: str) -> None:
    """The pull request and the issue of an earlier try are closed."""
    old = forge.pull(line["pr_number"], "") if line["pr_number"] else None
    if old and old["state"] == "open":
        forge.close_pull(old["number"], why)
    forge.close_issue(line["issue"], why)
''','''async def let_go(conn, forge: Forge, line, why: str) -> bool:
    """What a try of this prompt left open is closed: its pull request, its issue, and the
    one the morning triage opened for its task. -> whether the pull request is merged."""
    is_merged = False
    if line["task_id"]:
        task = await conn.fetchrow(
            "SELECT pr_number, triage_issue FROM tasks WHERE task_id=$1", line["task_id"])  # fmt: skip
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
'''),
('''    if line["tries"]:  # it was red: what was there gives way to a new start
        withdrawn(forge, line, "The prompt starts again, as a new issue and task.")
        forge.close_marked(red_mark(pack.name, line["number"]), "The prompt starts again.")
    bound = rules''','''    again = "The prompt starts again, as a new issue and task."
    if await let_go(conn, forge, line, again):  # somebody was faster
        raise Changed(f"the pull request of prompt {line['number']} of {pack.name} was merged")
    bound = rules'''),
('''    issue = forge.issue(mark, title, text, labels)
    tid = ''','''    issue = forge.issue(mark, title, text, labels)
    forge.sweep(pack.name, [issue], "The pack goes on.")
    tid = '''),
('''        await conn.execute(
            "UPDATE pack_prompts SET status='released', issue=$3, task_id=$4, released_at=now(), "
''','''        await conn.execute(
            "UPDATE pack_prompts SET status='released', issue=$3, task_id=$4, released_at=now(), "
            "sent=digest, "
'''),
('''def red_mark(pack: str, prompt: str) -> str:
    """What every needs-human issue about this prompt begins its mark with."""
    return f"<!-- pack-red:{pack}/{prompt}/"


''',''),
('from .forge import LABEL, Forge  # noqa: E402','from .forge import LABEL, Forge  # noqa: E402'),
])

edit('scripts/dlq_triage.py',[
('''from ingest import engine_route  # noqa: E402
''','''from agent.packs.release import gone_on  # noqa: E402
from ingest import engine_route  # noqa: E402
'''),
('''            task = task_pb2.Task.FromString(row["payload"])
            task.attempt += 1
            role = task.role or row["role"]
''','''            task = task_pb2.Task.FromString(row["payload"])
            if why := await gone_on(conn, task):  # lane B: a prompt of a pack
                raise ReplayRefused(why)
            task.attempt += 1
            role = task.role or row["role"]
'''),
('''        async with conn.transaction():
            # R17: as a replay by id''','''        async with conn.transaction():
            if why := await gone_on(conn, task):  # lane B: a prompt of a pack
                raise ReplayRefused(why)
            # R17: as a replay by id'''),
])

edit('agent/packs/runner.py',[
('from .release import Changed, TooLong, Unresolved, red_mark, release, withdrawn','from .release import Changed, TooLong, Unresolved, let_go, release'),
('''            "SELECT 1 FROM pack_prompts WHERE pack_id=$1 AND position=$2 AND status=$3 AND "
            "digest=$4 AND tries=$5 AND role=$6 AND engine=$7 AND model=$8",
            *(line[k] for k in ("pack_id", "position", "status", "digest", "tries", "role",
                                "engine", "model")))  # fmt: skip
''','''            "SELECT 1 FROM pack_prompts WHERE pack_id=$1 AND position=$2 AND status=$3 AND "
            "digest=$4 AND tries=$5 AND role=$6 AND engine=$7 AND model=$8 AND number=$9",
            *(line[k] for k in ("pack_id", "position", "status", "digest", "tries", "role",
                                "engine", "model", "number")))  # fmt: skip
'''),
('''            withdrawn(forge, line, "The pack goes on without this prompt.")
            await conn.execute(
                "UPDATE pack_prompts SET issue=NULL "
                "WHERE pack_id=$1 AND position=$2 AND status='skipped'",
                pack_id, line["position"])  # fmt: skip
''','''            await let_go(conn, forge, line, "The pack goes on without this prompt.")
            await conn.execute("UPDATE pack_prompts SET issue=NULL WHERE pack_id=$1 AND issue=$2 "
                               "AND status='skipped'", pack_id, line["issue"])  # fmt: skip
'''),
('''    if row["until"] and after["position"] > row["until"]:
''','''    if row["until"] is not None and after["position"] > row["until"]:
'''),
('''    if after["task_id"]:  # it starts again: is the earlier task really over?
        state, why, pull = await look(conn, forge, after)
        if state == "merged":
            await merged(conn, forge, row, after, pull or {})
            return f"prompt {after['number']} is merged after all: {why}"
        if await conn.fetchval("SELECT 1 FROM tasks WHERE task_id=$1 AND status = ANY($2::text[])",
                               after["task_id"], list(ALIVE)):  # fmt: skip
            await _waits(conn, pack_id, f"prompt {after['number']}: its earlier task "
                         f"{str(after['task_id'])[:8]} is started again and {why}")  # fmt: skip
            return ""
''','''    if after["task_id"]:  # it starts again: is the earlier try really over?
        state, why, pull = await look(conn, forge, after)
        if state != "red" and after["sent"] == after["digest"]:
            return await _taken_back(conn, row, after, why)
        if state == "merged":
            return await stop_red(conn, forge, row, after, f"{why}, with the text the prompt had "
                                  "before", pull["number"] if pull else None)  # fmt: skip
        if state == "wait":
            await _waits(conn, pack_id, f"prompt {after['number']}: its earlier task, with the "
                         f"text it had before, is not over: {why}")  # fmt: skip
            return ""
'''),
('''async def merged(conn, forge: Forge, row, line, pull: dict) -> None:
    said = f"Merged with #{pull.get('number')}."
    forge.close_issue(line["issue"], said)
    forge.close_marked(red_mark(row["name"], line["number"]), said)  # of a stop cut short
''','''async def _taken_back(conn, row, line, why: str) -> str:
    """The earlier try of a prompt that was to start again goes on: somebody replayed its
    task, or put its pull request right. No second one beside it."""
    async with conn.transaction():
        await unchanged(conn, row, line)
        await conn.execute("UPDATE pack_prompts SET status='released' "
                           "WHERE pack_id=$1 AND position=$2",
                           line["pack_id"], line["position"])  # fmt: skip
    return f"prompt {line['number']}: its earlier task goes on: {why}"


async def merged(conn, forge: Forge, row, line, pull: dict) -> None:
    said = f"Merged with #{pull.get('number')}."
    await let_go(conn, forge, line, said)
    forge.sweep(row["name"], [], said)
'''),
('''    name, number = row["name"], line["number"]
    after = await''','''    name, number = row["name"], line["number"]
    other = pull and line["status"] == "waiting"  # merged, with another text than the file's
    after = await'''),
('''        f"- `make pack-continue PACK={name}`: goes on if its pull request is merged by now, else "
        "starts the prompt again, as a new task;",
        f"- `make pack FILE=<the pack> FROM={number}`: starts it again with the text you changed; "
        "ENGINE= and MODEL= give it to another engine;",
        f"- `make pack-continue PACK={name} ANYWAY=1`: goes on without it.",
    ]
    mark = f"{red_mark(name, number)}{line['tries']} -->"
    issue = forge.needs_human(mark, f"Pack {name}: prompt {number} is red", "\\n".join(text))
    try:
        await _stopped(conn, row, line, why, pull, issue)
    except Changed:
        forge.close_issue(issue, "The pack was changed at this moment, and goes on.")
        raise
    triaged = await conn.fetchval("SELECT triage_issue FROM tasks WHERE task_id=$1",
                                  line["task_id"]) if line["task_id"] else None  # fmt: skip
    if triaged and triaged != issue:  # the morning triage saw the task first
        forge.close_issue(triaged, f"The task is a prompt of the pack `{name}`: see #{issue}.")
    return''','''        *([f"- `make pack-continue PACK={name}`: goes on, and what was merged counts as the "
           "prompt. What its new text adds goes into a new prompt after it."] if other else [
            f"- `make pack-continue PACK={name}`: goes on if its pull request is merged by now, "
            "else starts the prompt again, as a new task;",
            f"- `make pack FILE=<the pack> FROM={number}`: starts it again with the text you "
            "changed. FROM= names the first prompt that runs, so name one you put before it to "
            "begin with that. ENGINE= and MODEL= give it to another engine;",
            f"- `make pack-continue PACK={name} ANYWAY=1`: goes on without it."]),
    ]  # fmt: skip
    mark = f"<!-- pack-red:{name}/{number}/{line['tries']} -->"
    issue = forge.needs_human(mark, f"Pack {name}: prompt {number} is red", "\\n".join(text))
    triaged = await conn.fetchval("SELECT triage_issue FROM tasks WHERE task_id=$1",
                                  line["task_id"]) if line["task_id"] else None  # fmt: skip
    if triaged != issue:  # the morning triage saw the task first
        forge.close_issue(triaged, f"The task is a prompt of the pack `{name}`: see #{issue}.")
    forge.sweep(name, [issue, line["issue"]], f"The pack stopped: see #{issue}.")
    try:
        await _stopped(conn, row, line, why, pull, issue)
    except Changed:
        forge.close_issue(issue, "The pack was changed at this moment, and goes on.")
        raise
    return'''),
('''    if pack.checklist:
        await _waits(conn, row["pack_id"], "all prompts are merged; the checklist is looked at")
    since = await conn.fetchval("SELECT base_sha FROM packs WHERE pack_id=$1", row["pack_id"])
''','''    if pack.checklist:
        await _waits(conn, row["pack_id"], "no prompt is left; the checklist is looked at")
    lines = await prompts_of(conn, row["pack_id"])
    done = [p["number"] for p in lines if p["status"] == "merged"]
    left_out = [p["number"] for p in lines if p["status"] == "skipped"]
    since = await conn.fetchval("SELECT base_sha FROM packs WHERE pack_id=$1", row["pack_id"])
'''),
('''    text = [f"Every prompt of the pack `{row['name']}` is merged into `{forge.base}`.", ""]
''','''    text = [f"Every prompt of the pack `{row['name']}` is merged into `{forge.base}`."
            if not left_out else
            f"Of the pack `{row['name']}` are merged into `{forge.base}`: "
            f"{', '.join(done) or 'none'}. Left out by a person: {', '.join(left_out)}.",
            ""]  # fmt: skip
'''),
('''        f"Pack {row['name']}: at its STOP gate", "\\n".join(text))  # fmt: skip
''','''        f"Pack {row['name']}: at its STOP gate", "\\n".join(text))  # fmt: skip
    forge.sweep(row["name"], [issue], f"The pack is at its STOP gate: see #{issue}.")
'''),
])
