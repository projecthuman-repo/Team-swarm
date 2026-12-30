R='/home/user/team-swarm/'
p=R+'agent/packs/start.py'
s=open(p).read()
a=s.index('def _row(pack: Pack, prompt'); b=s.index('async def _go(conn, row) -> str:')
s=s[:a]+'''def _row(pack: Pack, prompt: Prompt, engine: str, model: str, status: str) -> tuple[dict, str]:
    """(the prompt's columns, what a person has to know about its model)."""
    runs, wants, left = runs_on(pack, prompt, engine, model)
    values = {"number": prompt.number, "title": prompt.title, "digest": prompt.digest(),
              "role": prompt.role or pack.role or DEFAULT_ROLE, "engine": runs, "model": wants,
              "status": status}  # fmt: skip
    return values, (f"prompt {prompt.number} asks for `{left}`, which {runs or 'local'} does not "
                    "run: it gets the engine's own model" if left else "")  # fmt: skip


# what a prompt that was started before takes along to its new place
PAST = {"tries": 0, "sent": "", "issue": None, "task_id": None, "pr_number": None,
        "released_at": None}  # fmt: skip


async def _put(conn, pack_id: int, at: int, values: dict) -> None:
    given = {**PAST, **values}
    names = ", ".join(given)
    places = ", ".join(f"${i}" for i in range(3, len(given) + 3))
    await conn.execute(f"INSERT INTO pack_prompts(pack_id, position, {names}) "  # noqa: S608 - names of ours
                       f"VALUES($1, $2, {places})", pack_id, at, *given.values())  # nosec B608 # fmt: skip


'''+s[b:]
a=s.index('async def _again(conn, row, pack'); b=s.index('def _stands(status: str)')
s=s[:a]+'''def found_again(old: list, pack: Pack) -> dict[int, Any]:
    """The rows of before by the place their prompt has in the file now: a prompt is known by
    its text, whatever its number has become, and else by its number, whatever it says."""
    found: dict[int, Any] = {}
    left = {p["position"]: p for p in old}
    ways = (lambda p: (p["number"].lower(), p["digest"]), lambda p: p["digest"],
            lambda p: p["number"].lower())  # fmt: skip
    now = {at: {"number": p.number, "digest": p.digest()} for at, p in enumerate(pack.prompts, 1)}
    for way in ways:
        by: dict[Any, Any] = {}
        for p in left.values():
            by.setdefault(way(p), p)
        for at, prompt in now.items():
            if at not in found and way(prompt) in by:
                found[at] = by.pop(way(prompt))
                del left[found[at]["position"]]
    for p in left.values():  # one that was started, and another stands in its place
        if p["tries"] and p["position"] in now and p["position"] not in found:
            found[p["position"]] = p
    return found


async def _again(conn, row, pack: Pack, text: str, typed: Typed, seen=None) -> list[str]:
    """The same pack once more: what is out stays as it is, what waits follows the file."""
    name, status = row["name"], row["status"]
    pack.name = name
    old = await prompts_of(conn, row["pack_id"])
    now = found_again(old, pack)
    place = {p["position"]: at for at, p in now.items()}
    begun = [p for p in old if p["status"] in OUT]
    red: Any = next((p for p in begun if p["status"] == "red"), None)
    first = _first(pack, old, place, red, typed)
    if red and first:  # it starts again, or is left out
        if seen is None or seen["tries"] != red["tries"]:
            raise Changed(f"prompt {red['number']} of {name} was changed at this moment")
        await _over(conn, red)
    # up to here nothing changes any more
    fixed = red["position"] - 1 if red and first else max((p["position"] for p in begun), default=0)
    _kept(pack, [p for p in begun if p["position"] <= fixed], place)
    if 0 < first <= fixed:
        raise Refused(f"{name}: FROM={typed.first}: prompt {pack.prompts[fixed - 1].number} is "
                      "released already")  # fmt: skip
    gone = [p for p in old if p["position"] > fixed and p["position"] not in place]
    for p in gone:
        if p["tries"] and (p["status"] != "skipped" or p["issue"]):
            raise Refused(f"{name}: prompt {p['number']} was started before, and the file has none "
                          "in its place: put it back")  # fmt: skip
    until, said_until = _until(row, pack, old, place, typed, max(fixed, first), fixed)
    engine = typed.engine or row["engine"]
    # a model that was typed belongs to the engine that was typed with it
    model = typed.model or (row["model"] if engine == row["engine"] else "")
    if status == "passed":
        engine, model = row["engine"], row["model"]
    begins = _begins(old, place)
    want, changes, notes = {}, [], []
    for at, prompt in enumerate(pack.prompts, 1):
        was = now.get(at)
        if at <= fixed and not (was and was["status"] == "red"):
            continue
        if at <= fixed:
            state = "red"
        elif first:
            state = "waiting" if at >= first else "skipped"
        elif was:
            state = "skipped" if was["status"] == "skipped" else "waiting"
        else:
            state = "waiting" if at >= begins else "skipped"
        want[at], note = _row(pack, prompt, engine, model, state)
        want[at] |= {k: was[k] for k in PAST} if was else {}
        changes += _change(was, want[at])
        notes += [note] if note and state != "skipped" else []
    changes += [f"prompt {p['number']} is gone" for p in gone]
    if status == "passed" and (changes or until != row["until"]):
        raise Refused(f"{name} has run and its STOP gate is passed: what comes now is a new pack, "
                      "with a name and a number of its own")  # fmt: skip
    if status in ACTIVE and pack.program and pack.program != row["program"]:
        await _alone(conn, row, pack.program)
    said = [*changes, *(notes if changes else [])]
    if (engine, model) != (row["engine"], row["model"]) and not any(" runs on " in c for c in said):
        said.append(f"what starts from now on runs on {engine or LOCAL}"
                    + (f", {model}" if model else ""))  # fmt: skip
    if not said and row["text"] != text:
        said = ["the text around the prompts is taken as it is now"]
    fresh = await conn.fetchrow(
        "UPDATE packs SET text=$2, path=$3, title=$4, program=$5, number=$6, engine=$7, model=$8, "
        "until=$9 WHERE pack_id=$1 RETURNING *",
        row["pack_id"], text, pack.path, pack.title, pack.program, pack.number, engine, model,
        until)  # fmt: skip
    were = {p["position"]: {k: p[k] for k in (*PAST, *COLUMNS)} for p in old}
    if gone or any(were.get(at) != {k: v[k] for k in (*PAST, *COLUMNS)} for at, v in want.items()):
        await _rewrite(conn, row["pack_id"], fixed, want)
    if red and first:
        r = place.get(red["position"], 0)
        runs = f" on {want[first]['engine']}" if want[first]["engine"] else ""
        if first == r:
            said.append(f"prompt {pack.prompts[r - 1].number} starts again, as a new task{runs}")
        else:
            back = f"prompt {pack.prompts[r - 1].number} starts again after it" if first < r else \\
                   f"without prompt {red['number']}"  # fmt: skip
            said.append(f"goes on with prompt {pack.prompts[first - 1].number}{runs}, {back}")
    said += said_until
    if status == "waiting":
        return [f"{name}: {line}" for line in said] + [await _go(conn, fresh)]
    looked_at = [[(i.name, checklist.names_of(i.name, p)) for i in p.checklist]
                 + [p.allow_missing_gates] for p in (parsed(row), pack)]  # fmt: skip
    if ((red and first) or status == "gate" and (changes or looked_at[0] != looked_at[1])
            or status == "held" and (changes or until != row["until"])):  # fmt: skip
        await _goes_on(conn, row)
        said.append("goes on")
    return [f"{name}: {line}" for line in said or [f"nothing changed; it is {_stands(status)}"]]


async def _rewrite(conn, pack_id: int, fixed: int, want: dict[int, dict]) -> None:
    """The rows after `fixed` anew, each with what it has behind it; of a red prompt that
    stays red only who runs it when it starts again."""
    await conn.execute("DELETE FROM pack_prompts WHERE pack_id=$1 AND position > $2",
                       pack_id, fixed)  # fmt: skip
    for at, values in want.items():
        if at > fixed:
            await _put(conn, pack_id, at, values)
        else:
            await conn.execute("UPDATE pack_prompts SET role=$3, engine=$4, model=$5 WHERE "
                               "pack_id=$1 AND position=$2", pack_id, at,
                               *(values[k] for k in ("role", "engine", "model")))  # fmt: skip


async def _over(conn, line) -> None:
    """In a transaction: the task of a red prompt is over still. `make dlq-replay` takes the
    row for itself, and asks in turn whether the prompt has gone on (release.gone_on)."""
    if line["task_id"] and await conn.fetchval(
            "SELECT status FROM tasks WHERE task_id=$1 FOR SHARE", line["task_id"]) in ALIVE:  # fmt: skip
        raise Changed(f"the task of prompt {line['number']} was started again at this moment")


async def _alone(conn, row, name: str) -> None:
    """A pack that has begun joins a program only when none of it is at work."""
    other = await conn.fetchrow(
        "SELECT name, status FROM packs WHERE repo=$1 AND program=$2 AND pack_id <> $3 AND "
        "status = ANY($4::text[])", row["repo"], name, row["pack_id"], list(ACTIVE))  # fmt: skip
    if other:
        raise Refused(f"{row['name']} has begun, and {other['name']} of the program {name} is "
                      f"{_stands(other['status'])}: one at a time. Leave `program:` as it was "
                      "until one of them is done")  # fmt: skip


def _first(pack: Pack, old: list, place: dict[int, int], red, typed: Typed) -> int:
    """FROM= as a place; 0: not typed, or where the pack began: the same command again."""
    if not typed.first:
        return 0
    first = position(pack, typed.first, "FROM")
    began = min((place[p["position"]] for p in old
                 if p["status"] != "skipped" and p["position"] in place), default=0)  # fmt: skip
    return 0 if first == began and not (red and place.get(red["position"]) == first) else first


def _begins(old: list, place: dict[int, int]) -> int:
    """The place of the first prompt to run. What the file gets before it is left out as the
    others there are, which FROM= left out; once something was started, nothing is."""
    if any(p["tries"] for p in old) or not any(p["status"] == "skipped" for p in old):
        return 0
    there = [(place[p["position"]], p["status"]) for p in old if p["position"] in place]
    runs = [at for at, status in there if status != "skipped"]
    return min(runs) if runs else max((at for at, _ in there), default=0) + 1


def _kept(pack: Pack, begun: list, place: dict[int, int]) -> None:
    """What is released is not changed any more."""
    for p in begun:
        at, number = p["position"], p["number"]
        new = pack.prompts[at - 1] if at <= len(pack.prompts) else None
        if new and (new.number, new.digest()) == (number, p["digest"]):
            continue
        moved = place.get(at, at) != at
        if p["status"] == "red":
            if new is None:
                raise Refused(f"{pack.name}: prompt {number} is red, and the file has none in its "
                              "place: put one there, or go on without it: make pack-continue "
                              f"PACK={pack.name} ANYWAY=1")  # fmt: skip
            if moved:
                raise Refused(f"{pack.name}: prompt {number} is red, and the file has another "
                              f"before it, “{new.title}”: FROM={new.number} begins with that")  # fmt: skip
            raise Refused(f"{pack.name}: prompt {number} is red, and the file has another text in "
                          f"its place: FROM={new.number} starts it again with that")  # fmt: skip
        if new and moved:
            raise Refused(f"{pack.name}: the file has “{new.title}” in the place of prompt "
                          f"{number}, which is {_is(p)}: what is new goes after it")  # fmt: skip
        raise Refused(f"{pack.name}: the file has another text for prompt {number}, which is "
                      f"{_is(p)}. What is released is not changed any more: put its text back, "
                      "and write what is to be different as a new prompt after it")  # fmt: skip


def _is(line) -> str:
    return "merged" if line["status"] == "merged" else "at work"


def _until(row, pack: Pack, old: list, place: dict[int, int], typed: Typed, reached: int,
           fixed: int) -> tuple[int | None, list[str]]:  # fmt: skip
    """TO=, as typed now or before: the place of the last prompt to release, and what there
    is to say of it. 0: hold before the first."""
    kept, said = row["until"], []
    if kept is not None and kept not in place:  # its prompt is gone: after the last before it
        lost = next((p["number"] for p in old if p["position"] == kept), "")
        kept = max((at for was, at in place.items() if was < kept), default=0)
        if lost:
            said = [f"prompt {lost}, where TO= holds, is gone: held {_after(pack, kept)}"]
    elif kept is not None:
        kept = place[kept]
    if not typed.last:
        return kept, said
    until = position(pack, typed.last, "TO")
    if until == kept:
        return kept, said
    if until >= reached:
        # all are out: there is nothing to hold, now or later
        return (kept, []) if row["status"] == "passed" else (until, [f"held {_after(pack, until)}"])
    if len(pack.prompts) > fixed:
        raise Refused(f"{pack.name}: TO={typed.last} comes before prompt "
                      f"{pack.prompts[max(reached, 1) - 1].number}")  # fmt: skip
    return kept, said


def _after(pack: Pack, at: int) -> str:
    return f"after prompt {pack.prompts[at - 1].number}" if at else "before the first prompt"


'''+s[b:]
a=s.index('def _change(old: Any, want: Any)'); b=s.index('async def _goes_on(conn, row)')
s=s[:a]+'''def _change(old: Any, want: dict) -> list[str]:
    """What is new about a prompt that is not out."""
    number, out = want["number"], want["status"] == "skipped"
    if old is None:
        return [f"prompt {number} is new" + (", and left out: the pack begins after it" if out
                                             else "")]  # fmt: skip
    if out and old["status"] == "skipped":
        return []
    said = []
    if old["number"] != number:
        said.append(f"was prompt {old['number']}")
    if out:
        return [f"prompt {number} is left out"] if old["status"] != "red" else []
    if old["digest"] != want["digest"]:
        said.append("takes its new text")
    if old["status"] == "skipped":
        said.append("is back")
    if any(old[k] != want[k] for k in ("engine", "model", "role")):
        model = f", {want['model']}" if want["model"] else ""
        runs = want["engine"] or "the agents of this machine"
        said.append(f"runs on {runs}{model}, as {want['role']}")
    return [f"prompt {number} {words}" for words in said]


'''+s[b:]
def once(x,y):
    global s
    n=s.count(x); assert n==1,(n,x[:90]); s=s.replace(x,y)
once('ACTIVE = ("running", "red", "held", "gate")  # a pack that has begun and is not passed\n',
'''ACTIVE = ("running", "red", "held", "gate")  # a pack that has begun and is not passed
COLUMNS = ("number", "title", "digest", "role", "engine", "model", "status")
''')
once('from .runner import DATABASE_URL, look, of_program, parsed, prompts_of, tally, unchanged',
'from .runner import ALIVE, DATABASE_URL, look, of_program, parsed, prompts_of, tally, unchanged')
once('''    said: list[str] = []
    async with conn.transaction():
        await _locked(conn)
        for pack in packs:
            row = await named(conn, repo, pack.name)
            if row is None:
                said += await _new(conn, repo, pack, texts[pack.path], typed)
''','''    said: list[str] = []
    given = [pack.name.lower() for pack in packs]
    async with conn.transaction():
        await _locked(conn)
        for pack in packs:
            row = await named(conn, repo, pack.name)
            if row is None:
                said += await _needs(conn, repo, pack, given)
                said += await _new(conn, repo, pack, texts[pack.path], typed)
''')
once('''async def _new(conn, repo: str,''','''async def _needs(conn, repo: str, pack: Pack, given: list[str]) -> list[str]:
    """`depends_on:` of a pack that is new. Within a program its order sees to that."""
    said = []
    for name in pack.depends_on:
        other = await named(conn, repo, name)
        if other is None:
            said += [] if name.lower() in given else [f"{pack.name} depends on {name}, which was "
                                                      "not run here"]  # fmt: skip
        elif other["status"] != "passed" and not (
                pack.program and other["program"] == pack.program):  # fmt: skip
            raise Refused(f"{pack.name} depends on {other['name']}, which is "
                          f"{_stands(other['status'])}: give it when that is done, or name one "
                          "`program:` in both, and they follow each other")  # fmt: skip
    return said


async def _new(conn, repo: str,''')
once('''            values, _ = _row(pack, pack.prompts[line["position"] - 1], row["engine"], row["model"],
                             "waiting")  # fmt: skip
            await _put(conn, row["pack_id"], line["position"], values)
            said = f"prompt {line['number']} starts again, as a new task"
''','''            values, _ = _row(pack, pack.prompts[line["position"] - 1], row["engine"], row["model"],
                             "waiting")  # fmt: skip
            await conn.execute("UPDATE pack_prompts SET status='waiting', reason=NULL, role=$3, "
                               "engine=$4, model=$5 WHERE pack_id=$1 AND position=$2",
                               row["pack_id"], line["position"],
                               *(values[k] for k in ("role", "engine", "model")))  # fmt: skip
            runs = f" on {values['engine']}" if values["engine"] else ""
            said = f"prompt {line['number']} starts again, as a new task{runs}"
''')
once('''    async def change() -> str:
        said = why
''','''    async def change() -> str:
        said = why
        if state == "red":
            await _over(conn, line)
''')
open(p,'w').write(s)
