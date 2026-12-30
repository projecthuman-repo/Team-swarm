"""Random walks over what people, agents, the runner and Forgejo do to packs.
usage: walk.py ROOT [--walks N] [--steps N] [--seed S] [--only SEED] [--no FEATURE,...] [-v]
Features: cut, hook, world, down, replay, lose, insert, program, rule, triage"""
import argparse, asyncio, collections, contextlib, io, json, os, random, re, sys, traceback, uuid

ap = argparse.ArgumentParser()
ap.add_argument("root"); ap.add_argument("--walks", type=int, default=200); ap.add_argument("--steps", type=int, default=25)
ap.add_argument("--seed", type=int, default=1); ap.add_argument("--only", type=int); ap.add_argument("--no", default="")
ap.add_argument("-v", action="store_true"); ap.add_argument("--stop", type=int, default=0)
ap.add_argument("--ignore", default="")
A = ap.parse_args()
OFF = set(filter(None, A.no.split(",")))
IGNORE = set(filter(None, A.ignore.split(",")))
sys.path.insert(0, A.root); os.chdir(A.root)
os.environ.update(FORGEJO_URL="http://fake", FORGEJO_OWNER="swarm", FORGEJO_REPO="sandbox-repo", SWARM_OPEN_PR="0")
import asyncpg
from agent import agent_worker, acceptance, pull_requests as pulls, forgejo_issues
from agent.packs import checklist, forms, release, runner, start, status, forge as forge_mod
from agent.packs.forge import Forge, Unreachable
from agent.packs.registry import Repository
from agent.packs.start import Refused, Typed
from tests.lane_b_forge import PackForge
import scripts.dlq_triage as dlq
task_pb2 = agent_worker.task_pb2
REPO = "swarm/sandbox-repo"
RULES = {"docs/invariants.md": "- INV-001: No amount is ever a float.\n"}

class Killed(BaseException): pass
class Bad(Exception): pass

class Fake(PackForge):
    def __init__(self):
        import http.server
        class S:  # no server
            server_port = 0
            def serve_forever(self): pass
        import tests.lane_b_forge as m
        old = m.ThreadingHTTPServer; m.ThreadingHTTPServer = lambda *a: S()
        super().__init__(); m.ThreadingHTTPServer = old

class R:
    def __init__(s, code, out): s.status_code, s.text = code, out if isinstance(out, str) else json.dumps(out); s.content = s.text.encode()
    def json(s): return json.loads(s.text)

W = None  # the walk that is on

def http(method, path, body, params):
    W.sync_hook()
    W.before_write(method, path) if method != "GET" else None
    if W.down: return R(503, {"message": "down"})
    out = W.fake.handle(method, path.strip("/").split("/"), {k: str(v) for k, v in (params or {}).items()}, json.loads(json.dumps(body or {})))
    r = R(*out)
    if method != "GET": W.after_write(method, path)
    return r
def _call(method, path, token, ok=(200, 201), json=None, params=None, **kw):
    from urllib.parse import unquote
    r = http(method, unquote(path), json, params)
    if r.status_code in ok or 400 <= r.status_code < 500: return r
    raise pulls.PullRequestNotOpened(f"{method} {path}: HTTP {r.status_code}")
pulls._call = _call
class Req:
    RequestException = forge_mod.requests.RequestException
    @staticmethod
    def post(url, json=None, **kw): return http("POST", "/issues", json, None)
forge_mod.requests = Req
def label_id(token, name="needs-human"):
    for l in W.fake.labels:
        if l["name"] == name: return l["id"]
    W.fake.labels.append({"id": 100 + len(W.fake.labels), "name": name}); return W.fake.labels[-1]["id"]
forgejo_issues.label_id = label_id; forge_mod.label_id = label_id
def snapshot(self):
    W.sync_hook(); W.sync_hook()
    files = {} if W.rule_gone else RULES
    return Repository(REPO, files, files.__getitem__)
Forge.snapshot = snapshot

WRITE = re.compile(r"\s*(INSERT|UPDATE|DELETE)")
class Tx:
    def __init__(s, c): s.c = c
    async def __aenter__(s): await s.c.hook(); s.t = s.c.conn.transaction(); return await s.t.__aenter__()
    async def __aexit__(s, *a): return await s.t.__aexit__(*a)
class C:
    """The connection, where a kill or somebody else can come in at any statement."""
    def __init__(s, conn): s.conn = conn
    def transaction(s): return Tx(s)
    async def hook(s):
        if not s.conn.is_in_transaction(): await W.async_hook()
    async def do(s, how, q, *a):
        await s.hook()
        w = WRITE.match(q)
        if w: W.before_write("SQL", q[:60])
        r = await getattr(s.conn, how)(q, *a)
        if w: W.after_write("SQL", q[:60])
        return r
    async def execute(s, q, *a): return await s.do("execute", q, *a)
    async def fetch(s, q, *a): return await s.do("fetch", q, *a)
    async def fetchrow(s, q, *a): return await s.do("fetchrow", q, *a)
    async def fetchval(s, q, *a): return await s.do("fetchval", q, *a)

VERSIONS = {}  # digest -> (number, version)
def pack_text(name, prompts, head="", items=("all read by a person",), ctx="cents"):
    out = [f"---\npack: {name}\n{head}gates: [full]\n---\nEverything counts in {ctx}.\n"]
    for num, ver in prompts:
        out.append(f"## Prompt {num} — Step {num}\n\n### Context\nc\n### Objective\no\n### Constraints\n- INV-001\n"
                   f"### Steps\n1. do it <{num}|v{ver}>\n### Acceptance Criteria\nTests: `tests/test_s{num}.py::test_one`\n\nCI gates: `full`\n"
                   "### Out-of-scope\nnone\n### Idempotency Note\nSafe.\n")
    out.append("## Pack Completion Checklist\n" + "\n".join(f"- [ ] {i}" for i in items) + "\n\n## STOP gate\nA person looks.\n")
    return "\n".join(out)

class Walk:
    def __init__(s, seed, conn, conn2):
        s.seed, s.r = seed, random.Random(seed)
        s.raw, s.raw2, s.conn, s.conn2 = conn, conn2, C(conn), C(conn2)
        s.fake = Fake(); s.down = False; s.rule_gone = False
        s.cut_at = None; s.hooks = 0; s.world = 0; s.nested = False; s.writes = 0; s.lose = False
        s.log = []; s.left = collections.defaultdict(dict); s.known_tasks = {}; s.extra = set(); s.done_digest = {}
        s.program = "program" not in OFF and s.r.random() < 0.4
        s.names = ["p-1", "p-2", "p-3"] if s.program else ["p-1"]
        s.files = {n: {"prompts": [("1", 0), ("2", 0), ("3", 0)][: s.r.randint(2, 3)], "items": ["all read by a person"], "ctx": "cents"} for n in s.names}
        s.last_status = {}; s.by_go_on = False; s.quiet = 0

    def bad(s, why):
        if why.split(':')[0] not in IGNORE: raise Bad(why)
    # -- interference --
    def say(s, *a):
        s.log.append(("    " if s.nested else "  ") + " ".join(str(x) for x in a))
        if A.v: print(s.log[-1])
    def before_write(s, *a):
        if s.nested or s.cut_at is None: return
        s.cut_at -= 1
        if s.cut_at == 0: s.cut_at = None; s.say("KILLED before", a[0], a[1][:70]); raise Killed
    after_write = lambda s, *a: s._after(*a)
    def _after(s, *a):
        if s.nested or s.cut_at is None: return
        s.cut_at -= 1
        if s.cut_at == 0: s.cut_at = None; s.say("KILLED after", a[0], a[1][:70]); raise Killed
    def sync_hook(s):
        if s.nested or s.world <= 0 or "world" in OFF: return
        if s.r.random() < 0.15:
            s.world -= 1
            open_ = [n for n, p in s.fake.pulls.items() if p["state"] == "open"]
            if open_:
                n = s.r.choice(open_); what = s.r.choice(["merge", "merge", "close"])
                if what == "merge": s.fake.merge(n)
                else: s.fake.pulls[n]["state"] = "closed"
                s.nested = True; s.say("meanwhile Forgejo:", what, f"#{n}"); s.nested = False
    async def async_hook(s):
        if s.nested or s.hooks <= 0 or "hook" in OFF: return
        if s.r.random() < 0.12:
            s.hooks -= 1; s.nested = True
            keep = s.conn; s.conn = s.conn2
            try: s.say("meanwhile:"); await s.one(s.r.choice(["pack", "pack", "go_on", "agent", "replay", "agent"]))
            finally: s.conn = keep; s.nested = False

    # -- actions --
    def text(s, name, f=None):
        f = f or s.files[name]
        head = f"program: led\nnumber: {name[-1]}\n" if s.program else ""
        t = pack_text(name, f["prompts"], head, f["items"], f["ctx"])
        for p in forms.read("x.md", t).prompts:
            VERSIONS[p.digest()] = (p.number, re.search(r"<(\w+)\|v(\d+)>", p.text)[2])
        return t
    def edit(s, name):
        f = json.loads(json.dumps(s.files[name])); f["prompts"] = [tuple(p) for p in f["prompts"]]
        what = s.r.choice(["none", "none", "change", "change", "add", "drop", "ctx", "items"] + ([] if "insert" in OFF else ["insert", "insert"]))
        ps = f["prompts"]
        if what == "change": i = s.r.randrange(len(ps)); ps[i] = (ps[i][0], ps[i][1] + 1)
        elif what == "add" and len(ps) < 6: ps.append((str(int(re.match(r"\d+", ps[-1][0])[0]) + 1), 0))
        elif what == "drop" and len(ps) > 1 and ("insert" not in OFF or True): ps.pop()
        elif what == "insert":
            nums = [p[0] for p in ps]; i = s.r.randrange(len(ps))
            new = re.match(r"\d+", nums[i])[0] + "a"
            if new in nums: ps.pop(nums.index(new))
            else: ps.insert(i + 1, (new, 0))
        elif what == "ctx": f["ctx"] = s.r.choice(["cents", "euros"])
        elif what == "items": f["items"] = s.r.choice([["all read by a person"], ["all CI gates are green"], ["`docs/a.md` is there"]])
        return f, what

    async def forge_(s): return Forge("t")
    async def one(s, what):
        await getattr(s, "do_" + what)()

    async def run(s, coro_f, what):
        out = io.StringIO(); ok = False
        try:
            with contextlib.redirect_stdout(out): rc = await coro_f()
            ok = rc in (0, None) or isinstance(rc, list); res = f"-> {rc}"
        except Refused as e: res = f"REFUSED {e}"
        except release.Changed as e: res = f"CHANGED {e}"
        except Unreachable as e: res = f"UNREACHABLE {e}"
        s.say(what, res, "|", out.getvalue().strip().replace("\n", " / ")[:300])
        return ok, res

    async def do_pack(s, again=False):
        name = s.r.choice(s.names)
        f, what = s.edit(name)
        nums = [p[0] for p in f["prompts"]]
        typed = {}
        if s.r.random() < 0.3: typed["first"] = s.r.choice(nums)
        if s.r.random() < 0.15: typed["last"] = s.r.choice(nums)
        if s.r.random() < 0.15: typed["engine"] = s.r.choice(["claude", "local"])
        await s.pack_cmd(name, f, typed, what)
    async def pack_cmd(s, name, f, typed, what):
        text = s.text(name, f)
        rep = Repository(REPO, RULES, RULES.__getitem__)
        before = await s.rows()
        ok, res = await s.run(lambda: start.start([(f"{name}.md", text.encode())], rep, Typed(**typed), s.conn, Forge("t")),
                         f"make pack {name} [{','.join(a + ('' if not v else f'v{v}') for a, v in f['prompts'])}] {what} {typed or ''}")
        nums = [p[0] for p in f["prompts"]]
        if ok:
            s.files[name] = f
            if typed.get("first"):
                i = nums.index(typed["first"])
                st = {p["number"]: p["status"] for p in before["prompts"] if p["name"] == name}
                for n in nums[:i]:
                    if st.get(n) not in ("released", "merged"): s.left[name][n] = "left"
                for n in nums[i:]:
                    if n in s.left[name]: s.left[name][n] = "maybe"
            mine = [p for p in (await s.rows())["prompts"] if p["name"] == name]
            if not any(p["tries"] for p in mine):  # before the pack's first: left out as those are
                for p in mine:
                    if p["status"] == "skipped": s.left[name].setdefault(p["number"], "left")
            if not s.nested and s.cut_at is None and not s.hooks and not s.world:
                a = await s.snap()
                ok2, res2 = await s.run(lambda: start.start([(f"{name}.md", text.encode())], Repository(REPO, RULES, RULES.__getitem__), Typed(**typed), s.conn, Forge("t")), "   the same again")
                b = await s.snap()
                if a != b: s.bad(f"twice: the same command again changed something: {[(x, y) for x, y in zip(a, b) if x != y][:2]}")
                if not ok2: s.bad(f"twice-refused: the same command again is refused: {res2}")
    async def snap(s):
        out = []
        for t in ("packs", "pack_prompts", "tasks", "outbox"):
            for r in await s.raw.fetch(f"SELECT * FROM {t} ORDER BY 1, 2"):
                d = dict(r); d.pop("updated_at", None); out.append(d)
        return out
    async def rows(s):
        c = s.raw2 if s.raw.is_in_transaction() else s.raw
        return {"packs": await c.fetch("SELECT * FROM packs ORDER BY number, pack_id"),
                "prompts": await c.fetch("SELECT k.name, p.* FROM pack_prompts p JOIN packs k USING(pack_id) ORDER BY k.pack_id, position")}
    async def do_go_on(s):
        name = s.r.choice(s.names); anyway = s.r.random() < 0.3
        await s.go(name, anyway)
    async def go(s, name, anyway):
        before = await s.rows()
        red = [(p["name"], p["number"]) for p in before["prompts"] if p["status"] == "red" and p["name"] == name]
        def ask(names, since, say=print):
            if s.r2() < 0.2: raise acceptance.Unavailable("away")
            ok = s.r2() < 0.7
            return {"green": ok, "stage": "full", "acceptance": [{"kind": k[:-1], "name": n, "ok": ok, "said": ""} for k in ("tests", "gates") for n in names[k]]}
        s.by_go_on = True
        if anyway and red:
            for n, k in red: s.left[n][k] = s.left[n].get(k) or "maybe"
        await s.run(lambda: start.go_on(s.conn, Forge("t"), name, anyway, ask), f"make pack-continue {name} {'ANYWAY=1' if anyway else ''}")
        after = await s.rows()
        if anyway:
            for n, k in red:
                now = next((p["status"] for p in after["prompts"] if (p["name"], p["number"]) == (n, k)), None)
                if now == "skipped": s.left[n][k] = "left"
    def r2(s): return s.r.random()
    async def do_tick(s):
        def ask(names, since, say=print):
            if s.r2() < 0.2: raise acceptance.Unavailable("away")
            ok = s.r2() < 0.7
            return {"green": ok, "stage": "full", "acceptance": [{"kind": k[:-1], "name": n, "ok": ok, "said": ""} for k in ("tests", "gates") for n in names[k]]}
        try: await s.run(lambda: runner.advance(s.conn, Forge("t"), ask), "tick")
        except (asyncpg.PostgresError,) as e: s.bad(f"tick: {e!r}")
    async def do_cut_tick(s):
        s.cut_at = s.r.randint(1, 14)
        try: await s.do_tick()
        except Killed: pass
        s.cut_at = None
    async def do_hook_tick(s):
        s.hooks = 1; s.world = 1
        try: await s.do_tick()
        finally: s.hooks = s.world = 0
    async def do_hook_pack(s):
        s.hooks = 1; s.world = 1
        try: await s.do_pack()
        finally: s.hooks = s.world = 0
    async def do_hook_go(s):
        s.hooks = 1; s.world = 1
        try: await s.do_go_on()
        finally: s.hooks = s.world = 0
    async def do_down_tick(s):
        s.down = True
        try: await s.do_tick()
        finally: s.down = False
    async def do_lose_tick(s):
        s.fake.loses = 1; await s.do_tick(); s.fake.loses = 0
    async def do_rule(s): s.rule_gone = not s.rule_gone; s.say("the rule is", "gone" if s.rule_gone else "back")
    async def live(s, *st):
        return await (s.raw2 if s.nested else s.raw).fetch("SELECT task_id, status, pr_number, triage_issue FROM tasks WHERE status = ANY($1::text[]) ORDER BY created_at, task_id", list(st))
    async def do_agent(s):
        c = s.raw2 if s.nested else s.raw
        ts = await s.live("pending", "claimed")
        if not ts: return
        t = s.r.choice(ts); how = s.r.choice(["claimed", "done", "done", "done", "failed"])
        await s.agent(c, t, how)
    async def agent(s, c, t, how):
        if how == "done":
            n = s.fake.open_pull(f"feature/{t['task_id']}")
            await c.execute("UPDATE tasks SET status='done', pr_number=$2 WHERE task_id=$1", t["task_id"], n)
            s.say(f"agent: task {str(t['task_id'])[:4]} opens #{n}")
        elif how == "failed":
            await c.execute("UPDATE tasks SET status='failed', failure_reason='gate red' WHERE task_id=$1", t["task_id"]); s.say(f"agent: task {str(t['task_id'])[:4]} fails")
        else: await c.execute("UPDATE tasks SET status='claimed' WHERE task_id=$1", t["task_id"]); s.say(f"agent: task {str(t['task_id'])[:4]} claimed")
    async def do_pull(s):
        open_ = [n for n, p in s.fake.pulls.items() if p["state"] == "open"]
        if not open_: return
        n = s.r.choice(open_); what = s.r.choice(["merge", "merge", "merge", "merge", "close", "elsewhere", "red", "green", "again"])
        if what == "merge": s.fake.merge(n)
        elif what == "close": s.fake.pulls[n]["state"] = "closed"
        elif what == "elsewhere": s.fake.merge(n, into="main")
        elif what == "red": s.fake.review(n, "REQUEST_CHANGES", "gates red")
        elif what == "green": s.fake.status(n, "success")
        else: s.fake.pulls[n]["head"]["sha"] = uuid.UUID(int=s.r.getrandbits(128)).hex + "0" * 8
        s.say(f"pull #{n}:", what)
    async def do_replay(s):
        if "replay" in OFF: return
        c = s.raw2 if s.nested else s.raw
        ts = await s.live("failed")
        if not ts: return
        t = s.r.choice(ts)
        cur = await c.fetchval("SELECT 1 FROM pack_prompts WHERE task_id=$1", t["task_id"])
        if not cur and "oldreplay" in OFF: return
        class P:
            def acquire(s_):
                @contextlib.asynccontextmanager
                async def a(): yield c
                return a()
        try: await dlq.replay_task_by_id(P(), str(t["task_id"]))
        except dlq.ReplayRefused as e: s.say("make dlq-replay REFUSED", e); return
        s.replayed = getattr(s, "replayed", set()) | {t["triage_issue"]}
        s.say(f"make dlq-replay {str(t['task_id'])[:4]}", "" if cur else "(an earlier try)")
        if not cur: s.extra.add(t["task_id"])
    async def do_triage(s):
        c = s.raw
        for t in await c.fetch("SELECT * FROM tasks WHERE status='failed' AND triaged_at IS NULL"):
            title, body = dlq.issue_body(t)
            s.fake.number += 1; n = s.fake.number
            s.fake.issues[n] = {"number": n, "state": "open", "title": title, "body": body, "labels": ["needs-human"], "comments": []}
            await c.execute("UPDATE tasks SET triaged_at=now(), triage_issue=$2 WHERE task_id=$1", t["task_id"], n)
            s.say(f"triage: #{n} for {str(t['task_id'])[:4]}")

    # -- what has to hold --
    async def check(s, by):
        rows = await s.rows()
        packs = {p["name"]: p for p in rows["packs"]}
        of = collections.defaultdict(list)
        for p in rows["prompts"]: of[p["name"]].append(p)
        tasks = {t["task_id"]: t for t in await s.raw.fetch("SELECT * FROM tasks")}
        fresh = [t for t in tasks if t not in s.known_tasks]
        def of_task(t):
            m = task_pb2.Task.FromString(tasks[t]["payload"]); v = re.search(r"<(\w+)\|v(\d+)>", m.title)
            return m.pack.pack, m.pack.prompt, v[2], m
        for t in fresh:
            pk, num, ver, m = of_task(t); s.known_tasks[t] = (pk, num)
            line = next((p for p in of[pk] if p["task_id"] == t), None)
            if line is None: s.bad(f"orphan-task: task for {pk}/{num} belongs to no prompt")
            for p in of[pk]:
                if p["position"] < line["position"] and p["status"] not in ("merged", "skipped"): s.bad(f"order: {pk}/{num} went out while {p['number']} is {p['status']}")
            if s.left[pk].get(num) == "left": s.bad(f"left-out-released: {pk}/{num} was left out by a person and went out")
            s.left[pk].pop(num, None)
            if VERSIONS.get(line["digest"]) != (num, ver): s.bad(f"text: the task of {pk}/{num} has v{ver}, its row {VERSIONS.get(line['digest'])}")
            if m.engine != line["engine"]: s.bad("engine of the task")
            if packs[pk]["until"] and line["position"] > packs[pk]["until"]: s.bad(f"beyond-to: {pk}/{num} went out, TO= is {packs[pk]['until']}")
        merged_prs = {p["head"]["ref"]: n for n, p in s.fake.pulls.items() if p["merged"] and p["base"]["ref"] == "integration"}
        for name, lines in of.items():
            for p in lines:
                if p["status"] == "merged":
                    t = p["task_id"]
                    if t is None or f"feature/{t}" not in merged_prs: s.bad(f"merged: {name}/{p['number']} counts as merged and no pull request of it is")
                    pk, num, ver, _ = of_task(t)
                    if VERSIONS.get(p["digest"]) != (num, ver): s.bad(f"merged-other: {name}/{p['number']} {VERSIONS.get(p['digest'])} counts as merged; what was merged is {num} v{ver}")
                if p["status"] == "skipped" and p["number"] not in s.left[name]: s.bad(f"skipped: {name}/{p['number']} is skipped and nobody left it out")
                key = (name, p["position"])
                if p["status"] in ("released", "merged"):
                    if key in s.done_digest and s.done_digest[key] != (p["task_id"], p["digest"]) and s.done_digest[key][0] == p["task_id"]: s.bad(f"changed: released {key} was changed")
                    s.done_digest[key] = (p["task_id"], p["digest"])
        live = collections.Counter(s.known_tasks[t] for t in tasks if tasks[t]["status"] in ("pending", "claimed", "escalated"))
        for (pk, num), n in live.items():
            if n > 1: s.bad(f"two-live{'-replayed' if any(t in s.extra for t in tasks) else ''}: {n} live tasks for {pk}/{num}")
        # two merged pull requests for one prompt with the same text
        active = [n for n, p in packs.items() if p["status"] in ("running", "red", "held", "gate")]
        if len(active) > 1: s.bad(f"program: {active} are active")
        for n, p in packs.items():
            if p["status"] == "held" and p["until"] is None: s.bad(f"held-lifted: {n} is held and TO= is lifted")
            if p["status"] == "gate" and p["checklist"] and len(json.loads(p["checklist"])) != 0:
                now_ = [i.name.replace("`", "") for i in runner.parsed(p).checklist]; then = [i["text"].replace("`", "") for i in json.loads(p["checklist"])]
                if now_ != then: s.bad(f"gate-old: {n} is at its gate with {then}, its file says {now_}")
            if p["status"] in ("gate", "passed") and any(q["status"] not in ("merged", "skipped") for q in of[n]): s.bad(f"gate-early: {n} is {p['status']} and has {[q['status'] for q in of[n]]}")
            was = s.last_status.get(n)
            if was != p["status"]:
                if p["status"] == "passed" and not s.by_go_on: s.bad(f"gate: {n} passed by {by}")
                if was in (None, "waiting") and p["status"] == "running":
                    late = [m for m, q in packs.items() if m < n and q["status"] != "passed"]
                    if late: s.bad(f"program-order: {n} starts and {late} is not passed")
            s.last_status[n] = p["status"]
        s.by_go_on = False
        return packs, of, tasks

    async def settled(s):
        """After two clean looks nothing is open that is answered."""
        for _ in range(2): await s.do_tick()
        packs, of, tasks = await s.check("tick")
        ok_i, ok_p = set(), set()
        for n, p in packs.items():
            if p["status"] in ("red", "gate"): ok_i.add(p["issue"])
            for q in of[n]:
                if q["status"] in ("released", "red", "waiting"): ok_i.add(q["issue"]); ok_p.add(f"feature/{q['task_id']}")
        for i in s.fake.issues.values():
            if i["state"] == "open" and i["number"] not in ok_i:
                kind = "gate" if "STOP gate" in i["title"] else "red" if " is red" in i["title"] else "triage" if i["title"].startswith("[failed]") else "prompt"
                if kind == "triage":
                    if i["number"] in getattr(s, "replayed", ()): continue  # 4.4's own: a replay leaves it
                    t = next((t for t in tasks.values() if t["triage_issue"] == i["number"]), None)
                    cur = t and next((q for l in of.values() for q in l if q["task_id"] == t["task_id"]), None)
                    if t is None or t["status"] == "failed" and cur is not None and cur["status"] == "red" or cur is None or cur["status"] != "released":
                        s.bad(f"open-triage: issue #{i['number']} {i['title'][:50]!r} stays open")
                    continue
                if kind == "red" and any(q["status"] == "released" and f"pack-red:{n}/{q['number']}/" in i["body"] for n in of for q in of[n]): continue  # closed when it is merged
                s.bad(f"open-{kind}: issue #{i['number']} {i['title']!r} stays open and belongs to nothing")
        for n, p in s.fake.pulls.items():
            if p["state"] == "open" and p["head"]["ref"] not in ok_p:
                if any(str(t) in p["head"]["ref"] for t in s.extra): continue
                s.bad(f"open-pull: #{n} stays open and belongs to nothing")

    async def finish(s):
        """From here on everybody does the ordinary thing: does it end?"""
        s.say("--- the ordinary way on"); s.rule_gone = False
        for _ in range(80):
            await s.do_tick(); packs, of, tasks = await s.check("tick")
            if packs and all(p["status"] == "passed" for p in packs.values()): break
            for t in await s.live("pending", "claimed"): await s.agent(s.raw, t, "done")
            for n, p in s.fake.pulls.items():
                if p["state"] == "open" and any(q["status"] == "released" and str(q["task_id"]) in p["head"]["ref"] for l in of.values() for q in l): s.fake.merge(n)
            for n, p in packs.items():
                if p["status"] == "red": await s.go(n, False)
                if p["status"] in ("held", "waiting"): await s.go(n, False)
                if p["status"] == "gate": await s.go(n, True)
                await s.check("go")
        else:
            s.bad("dead-end: " + ", ".join(f"{n} {p['status']} ({p['reason']}) {[q['status'] for q in of[n]]}" for n, p in packs.items() if p["status"] != "passed"))
        for n, l in of.items():
            for q in l:
                if q["status"] not in ("merged", "skipped"): s.bad(f"lost: {n}/{q['number']} is {q['status']} and the pack is done")

    async def go_walk(s):
        global W
        W = s
        name = s.r.choice(s.names); await s.pack_cmd(name, s.files[name], {}, "first"); await s.check("pack")
        acts = {"pack": 4, "go_on": 4, "tick": 8, "agent": 6, "pull": 6}
        for f, k, w in (("cut", "cut_tick", 3), ("hook", "hook_tick", 3), ("hook", "hook_pack", 1), ("hook", "hook_go", 2), ("down", "down_tick", 1),
                        ("lose", "lose_tick", 1), ("rule", "rule", 1), ("triage", "triage", 1), ("replay", "replay", 1)):
            if f not in OFF: acts[k] = w
        for i in range(A.steps):
            what = s.r.choices(list(acts), list(acts.values()))[0]
            await s.one(what); await s.check(what)
            if s.r.random() < 0.1: await s.settled()
        await s.settled(); await s.finish(); await s.settled()

async def main():
    url = os.environ["DATABASE_URL"]; schema = f"walk_{uuid.uuid4().hex[:10]}"
    admin = await asyncpg.connect(url); await admin.execute(f"CREATE SCHEMA {schema}")
    st = {"search_path": f"{schema}, public", "synchronous_commit": "off"}
    conn, conn2 = await asyncpg.connect(url, server_settings=st), await asyncpg.connect(url, server_settings=st)
    await conn.execute(open(os.path.join(A.root, "db/schema.sql")).read())
    bad = collections.defaultdict(list); n = 0
    try:
        for seed in [A.only] if A.only is not None else range(A.seed, A.seed + A.walks):
            await conn.execute("TRUNCATE packs, pack_prompts, tasks, outbox RESTART IDENTITY CASCADE")
            w = Walk(seed, conn, conn2); n += 1
            try: await w.go_walk()
            except Bad as e:
                kind = str(e).split(":")[0]
                if kind not in IGNORE: bad[kind].append((len(w.log), seed, str(e), w.log))
            except Killed: bad["killed-outside"].append((len(w.log), seed, "", w.log))
            except Exception as e:
                bad["crash " + type(e).__name__].append((len(w.log), seed, traceback.format_exc()[-1500:], w.log))
                for c in (conn, conn2):
                    if c.is_in_transaction(): await c.execute("ROLLBACK")
            if A.stop and sum(map(len, bad.values())) >= A.stop: break
    finally:
        await admin.execute(f"DROP SCHEMA {schema} CASCADE"); await admin.close(); await conn.close(); await conn2.close()
    print(f"{n} walks, {sum(map(len, bad.values()))} bad")
    for kind, found in sorted(bad.items()):
        found.sort(key=lambda x: x[0]); L, seed, why, log = found[0]
        print(f"\n== {kind}: {len(found)} walks, seeds {[f[1] for f in found[:8]]}\n   shortest (seed {seed}): {why}")
        print("\n".join(log[-28:]) if not A.v else "")
import time, logging
logging.disable(logging.CRITICAL)
t0 = time.time(); asyncio.run(main()); print(f"{time.time() - t0:.0f} s")
