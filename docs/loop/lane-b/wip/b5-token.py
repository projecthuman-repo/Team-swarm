"""The lane's git gets the bot's token in its environment, never in an argument."""
import sys
T = sys.argv[1] + "/"
def edit(path, pairs):
    s = open(T + path).read()
    for a, b in pairs:
        assert s.count(a) == 1, (path, s.count(a), a[:90])
        s = s.replace(a, b)
    open(T + path, "w").write(s)
edit("agent/sandbox.py", [
('''async def workspace_diff(repo: str, env: dict, base: str) -> str:
''', '''def signed_in(remote: str, secret: str, env: dict) -> tuple[str, dict]:
    """(`remote` without its sign-in, `env` with it), as git takes both. Lane B: an engine
    lane runs on a person's machine, where everybody can read a command line (`ps`)."""
    scheme, _, rest = remote.partition("://")
    user, at, address = rest.partition("@")
    if not (secret and at and secret in user):
        return remote, env
    count = int(env.get("GIT_CONFIG_COUNT", "0"))
    host = address.split("/", 1)[0]
    return f"{scheme}://{address}", {
        **env, "GIT_CONFIG_COUNT": str(count + 1),
        f"GIT_CONFIG_KEY_{count}": f"http.{scheme}://{host}/.extraHeader",
        f"GIT_CONFIG_VALUE_{count}": f"Authorization: token {secret}"}  # fmt: skip


async def workspace_diff(repo: str, env: dict, base: str) -> str:
'''),
('''    remote = source or pushed_to
''', '''    remote, push_env = source or pushed_to, git_env
    if source:  # lane B: the escalation lane's way is as it was
        pushed_to, push_env = signed_in(pushed_to, secret, git_env)
'''),
('''        await _run([*git, "push", *force, pushed_to, f"HEAD:refs/heads/{branch}"], push_repo,
                   git_env, 300)  # fmt: skip
        return result
''', '''        await _run([*git, "push", *force, pushed_to, f"HEAD:refs/heads/{branch}"], push_repo,
                   push_env, 300)  # fmt: skip
        return result
'''),
])
edit("agent/hosted/flow.py", [
('''    await sandbox._clone([*git, "clone", "--depth", "1"], sandbox._remote(secret), "kept",
                         workdir, env)  # fmt: skip
''', '''    remote, signed = sandbox.signed_in(sandbox._remote(secret), secret, env)
    await sandbox._clone([*git, "clone", "--depth", "1"], remote, "kept", workdir, signed)
'''),
])
edit("tests/test_lane_b_engines.py", [
('''async def test_the_repositorys_own_guidance_is_read_at_the_base(engine_lane):
''', '''async def test_the_bots_token_is_in_no_command(engine_lane, monkeypatch):
    """Everybody on a machine can read the arguments of a command, only its owner the
    environment. git signs in with it: the Forgejo here is one that lets nobody else in."""
    it, seen, run = engine_lane, [], sandbox._run
    address = "http://localhost:3000/swarm/sandbox-repo.git"
    monkeypatch.setattr(sandbox, "_remote", lambda secret: address.replace("//", f"//swarm-bot:{secret}@"))

    async def watched(cmd, cwd, env, timeout, **kw):
        seen.append((list(cmd), dict(env)))
        return await run([str(it.remote.path) if part == address else part for part in cmd],
                         cwd, env, timeout, **kw)  # fmt: skip

    monkeypatch.setattr(sandbox, "_run", watched)
    assert (await it.run(new_task()))[0] == "done"
    assert not [cmd for cmd, _ in seen if "leased-token" in " ".join(cmd)]
    remote = [(cmd, env) for cmd, env in seen if address in cmd]
    assert {"clone", "push"} == {word for cmd, _ in remote for word in cmd} & {"clone", "push"}
    for _, env in remote:
        assert env["GIT_CONFIG_KEY_0"] == "http.http://localhost:3000/.extraHeader"
        assert env["GIT_CONFIG_VALUE_0"] == "Authorization: token leased-token"
    others = [env for cmd, env in seen if address not in cmd]
    assert others and "leased-token" not in str(others)


async def test_the_repositorys_own_guidance_is_read_at_the_base(engine_lane):
'''),
])
