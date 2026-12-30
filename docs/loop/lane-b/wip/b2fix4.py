R='/home/user/team-swarm/'
def edit(path, pairs):
    s=open(R+path).read()
    for a,b in pairs:
        n=s.count(a)
        assert n==1,(path,n,a[:100]); s=s.replace(a,b)
    open(R+path,'w').write(s)
edit('agent/packs/start.py',[
('        want[at] |= {k: was[k] for k in PAST} if was else {}\n','        want[at] |= {k: was[k] for k in PAST} if was else PAST\n'),
('''    if line["task_id"] and await conn.fetchval(
            "SELECT status FROM tasks WHERE task_id=$1 FOR SHARE", line["task_id"]) in ALIVE:  # fmt: skip
        raise''','''    status = await conn.fetchval("SELECT status FROM tasks WHERE task_id=$1 FOR SHARE",
                                 line["task_id"])  # fmt: skip
    if status in ALIVE:
        raise'''),
('''                raise Refused(f"{pack.name}: prompt {number} is red, and the file has another "
                              f"before it, “{new.title}”: FROM={new.number} begins with that")  # fmt: skip
''','''                raise Refused(f"{pack.name}: prompt {number} is red, and the file has another "
                              f"before it: FROM={new.number} begins with that")  # fmt: skip
'''),
])
edit('agent/packs/release.py',[('''        task = await conn.fetchrow(
            "SELECT pr_number, triage_issue FROM tasks WHERE task_id=$1", line["task_id"])  # fmt: skip
''','''        task = await conn.fetchrow("SELECT pr_number, triage_issue FROM tasks WHERE task_id=$1",
                                   line["task_id"])  # fmt: skip
''')])
edit('tests/test_lane_b_packs_run.py',[
('''    await swarm.tick()
    assert await swarm.tasks() == 1 and "is started again" in (await swarm.row())["reason"]
    line = await swarm.conn.fetchrow("SELECT * FROM pack_prompts WHERE position=1")
    number = swarm.fake.open_pull(f"feature/{line['task_id']}")
    await swarm.conn.execute("UPDATE tasks SET status='done', pr_number=$1", number)
    swarm.fake.merge(number)
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")
''','''    [said] = await swarm.tick()
    assert "prompt 1: its earlier task goes on" in said
    assert await swarm.tasks() == 1 and await swarm.state() == ("running", "released waiting")
    number = await swarm.done()
    swarm.fake.status(number, "pending")
    await swarm.tick()  # its checks run: no second task beside it
    assert await swarm.tasks() == 1 and not swarm.fake.open_issues("needs-human")
    swarm.fake.merge(number)
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")
'''),
])
