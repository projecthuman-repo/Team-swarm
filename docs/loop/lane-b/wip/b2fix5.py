R='/home/user/team-swarm/'
def edit(path, pairs):
    s=open(R+path).read()
    for a,b in pairs:
        n=s.count(a)
        assert n==1,(path,n,a[:100]); s=s.replace(a,b)
    open(R+path,'w').write(s)
p=R+'agent/packs/checklist.py'; s=open(p).read()
a=s.index('# the words of an item that says of its names'); b=s.index('def names_of(')
s=s[:a]+'''# "all CI gates", "every named test": what the item says of all of them is looked at
_ALL_GATES = re.compile(r"\\b(?:all|every)\\s+(?:(?:of|the|its|named|ci|pack[’']s)\\s+)*gates?\\b", re.I)
_ALL_TESTS = re.compile(r"\\b(?:all|every)\\s+(?:(?:of|the|its)\\s+)*named\\s+tests?\\b", re.I)
# the words of an item that says of its names no more than what is looked at: that they are
# there, and of tests and gates that they are green. "All tests", "the suite", "on main",
# "every commit" and any number say more
_THERE = re.compile(r"(?:a|an|and|are|as|at|be|both|branch|exists?|files?|has|have|here|in|integration"
                    r"|is|it|now|of|on|present|still|that|the|there|these|they|this|tip|well|with"
                    r"|written)", re.I)  # fmt: skip
_GREEN = re.compile(r"(?:checks?|ci|collected|gates?|green|named|pass|passed|passes|passing|run|runs"
                    r"|tests?)", re.I)  # fmt: skip


'''+s[b:]
a=s.index('def says_more(text: str)'); b=s.index('def evaluate(')
s=s[:a]+'''def says_more(text: str, tests: list[str], gates: list[str]) -> bool:
    """Whether an item says more than that its names are there and green."""
    left = _ALL_TESTS.sub(" ", _ALL_GATES.sub(" ", CODE.sub(" ", text)))
    for word in re.findall(r"\\w+", left):
        if _GREEN.fullmatch(word):
            if not (tests or gates) or (word.lower() in ("test", "tests") and not tests):
                return True
        elif not _THERE.fullmatch(word):
            return True
    return False


'''+s[b:]
x='        more = gone or says_more(item.name)\n'; assert s.count(x)==1
s=s.replace(x,'        more = gone or says_more(item.name, own_tests, own_gates)\n')
open(p,'w').write(s)

edit('agent/packs/start.py',[
('''    fixed = red["position"] - 1 if red and first else max((p["position"] for p in begun), default=0)
''','''    fixed = max((p["position"] for p in begun if not (p is red and first)), default=0)
'''),
('''        moved = place.get(at, at) != at
''','''        moved = place.get(at, at) - at
        if moved < 0:
            raise Refused(f"{pack.name}: a prompt that stood before prompt {number}, which is "
                          f"{_is(p)}, is not in the file: put it back, left out or not")  # fmt: skip
'''),
('''    return "merged" if line["status"] == "merged" else "at work"
''','''    return {"merged": "merged", "red": "red"}.get(line["status"], "at work")
'''),
])
edit('tests/lane_b_forge.py',[
('''            case "PATCH", ["issues", n] if int(n) in self.keeps_open and "state" in body:
                return 412, {"message": "cannot close this issue because it has open dependencies"}
''','''            case "PATCH", ["issues" | "pulls", n] if int(n) in self.keeps_open and "state" in body:
                return 412, {"message": "cannot close this issue because it has open dependencies"}
'''),
('issues that depend on another: closing is a 412','what depends on another: closing is a 412'),
])
s=open(R+'tests/test_lane_b_packs_run.py').read()
def once(x,y):
    global s
    n=s.count(x); assert n==1,(n,x[:90]); s=s.replace(x,y)
once('''"INSERT INTO tasks(task_id, role, status, title, payload) VALUES($1, 'backend', 'failed', 't', $2)"''',
'''"INSERT INTO tasks(task_id, role, status, title, budget_tokens, payload) VALUES($1, 'backend', 'failed', 't', 1, $2)"''')
once('"prompt 2, where TO= holds, is gone: held after prompt 1"','"prompt P2, where TO= holds, is gone: held after prompt P1"')
once('''    assert asked[-1]["gates"] == ["full", "lint"]''','''    assert asked[-1][0]["gates"] == ["full", "lint"]''')
once('''    assert await swarm.tasks() == 1 and await swarm.state() == ("running", "waiting")
    await fails(swarm)
''','''    assert await swarm.tasks() == 1 and await swarm.state() == ("running", "waiting")
    await swarm.conn.execute("UPDATE tasks SET status='failed', failure_reason='again'")
''')
open(R+'tests/test_lane_b_packs_run.py','w').write(s)
