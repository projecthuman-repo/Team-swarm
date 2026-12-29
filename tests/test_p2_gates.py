"""Product round P2: the local check of pull requests, without a Forgejo. Its live
proofs are scripts/product_proofs.sh (docs/loop/product-evidence.tsv)."""

import json
import os
import socket
import subprocess
import sys
import threading
import types

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from agent import ci_checker, ci_sandbox  # noqa: E402
from scripts import forgejo_admin, render_gates  # noqa: E402

PROFILE = """[[fast]]
run = ["ruff", "check", "--force-exclude"]
files = ["**/*.py"]
[[types]]
run = ["mypy", "app"]
[[full]]
run = ["pytest", "-q", "a b"]
"""
IDENTITY = {f"GIT_{k}_{v}": "t@t" for k in ("AUTHOR", "COMMITTER") for v in ("NAME", "EMAIL")}


def git(cwd, *args, check=True, **env):
    r = subprocess.run(["git", *args], cwd=cwd, env=os.environ | IDENTITY | env, text=True,
                       capture_output=True)  # fmt: skip
    assert r.returncode == 0 or not check, r.stderr
    return r.stdout.strip() if check else r


# --- the workflow ------------------------------------------------------------------------


def test_the_workflow_is_one_gates_job_on_the_bases_word():
    text = render_gates.render(PROFILE)
    flow = yaml.safe_load(text)
    assert flow["name"] == "swarm-gates" and list(flow["jobs"]) == ["gates"]
    on = flow[True]  # YAML 1.1 reads `on` so
    assert list(on) == ["pull_request_target"]
    assert on["pull_request_target"]["branches"] == ["integration"]
    steps = flow["jobs"]["gates"]["steps"]
    assert all("run" in s and "uses" not in s for s in steps)
    # nothing of a pull request but its number reaches the shell, and that as a variable
    assert "${{" not in steps[0]["run"]
    assert steps[0]["env"] == {"NUMBER": "${{ github.event.pull_request.number }}"}
    shown = [
        text.index(x) for x in ("fast: ruff check", "types: mypy app", "full: pytest -q 'a b'")
    ]
    assert shown == sorted(shown)
    assert render_gates.CONTEXT == "swarm-gates / gates (pull_request_target)"


def test_a_profile_cannot_write_into_the_workflow():
    evil = '[[full]]\nrun = ["x\\njobs: {evil: {runs-on: swarm-gates}}"]\n'
    assert list(yaml.safe_load(render_gates.render(evil))["jobs"]) == ["gates"]


def test_a_repositorys_own_gates_job_is_found():
    own = "name: ci\njobs:\n  gates:\n    runs-on: docker\n"
    assert render_gates.own_gates("x.yaml", own) == ("ci / gates (*)", "docker")
    assert render_gates.own_gates("x.yaml", "jobs: {test: {runs-on: docker}}") is None
    assert render_gates.own_gates("x.yaml", render_gates.render(PROFILE)) is None
    assert render_gates.own_gates("x.yaml", "[]") is None


# --- the rule on integration -------------------------------------------------------------


class Forgejo:
    """The calls forgejo_admin makes, on a rule and files in memory."""

    def __init__(self, files=(), rule=None):
        self.files, self.calls = dict(files), []
        self.rule = {"enable_push": False, "enable_push_whitelist": False,
                     "push_whitelist_usernames": None, "protected_file_patterns": "",
                     "status_check_contexts": ["gates"], "enable_status_check": True,
                     "required_approvals": 0} | (rule or {})  # fmt: skip
        self.pushed_with = None
        self.fails = False

    def __call__(self, method, path, missing_ok=False, json=None):
        if method != "GET":
            self.calls.append((method, path))
        if path.endswith("/branch_protections/integration"):
            if method == "PATCH":
                self.rule |= json
            return dict(self.rule)
        if "/contents/" in path:
            import base64

            name = path.split("/contents/")[1].split("?")[0]
            if method == "POST":
                self.pushed_with = dict(self.rule)
                if self.fails:
                    raise SystemExit("refused")
                self.files[name] = base64.b64decode(json["content"]).decode()
                return {}
            if name in self.files:
                return {"content": base64.b64encode(self.files[name].encode()).decode()}
            found = [{"type": "file", "name": n.rsplit("/", 1)[1], "path": n}
                     for n in self.files if n.startswith(name + "/")]  # fmt: skip
            return found or None
        if path == "/user":
            return {"login": "swarm-admin"}
        return {"max_repo_creation": 0}


def test_integration_needs_the_status_and_the_checkers_approval(capsys):
    api = Forgejo({".swarm/checks.toml": PROFILE})
    forgejo_admin.on(api)
    assert "mypy app" in api.files[render_gates.PATH]
    assert api.pushed_with["push_whitelist_usernames"] == ["swarm-admin"]
    rule = api.rule
    assert rule["enable_push"] is False and rule["push_whitelist_usernames"] == []
    assert rule["status_check_contexts"] == [render_gates.CONTEXT]  # exact: no pattern
    assert rule["required_approvals"] == 1 and rule["enable_approvals_whitelist"]
    assert rule["approvals_whitelist_username"] == ["swarm-checker"]
    # a status and an approval can outlive the commit they were given for: who merges
    # is what decides, and the bot is not among them
    assert rule["enable_merge_whitelist"]
    assert rule["merge_whitelist_usernames"] == ["swarm-checker", "swarm-admin"]
    assert rule["dismiss_stale_approvals"] and rule["ignore_stale_approvals"]
    for path in (".forgejo/**", ".github/**", ".gitea/**", ".swarm/**"):
        assert path in rule["protected_file_patterns"].split(";")
    assert capsys.readouterr().out.count("changed:") == 2
    api.calls.clear()
    forgejo_admin.on(api)  # again: nothing
    assert api.calls == [] and capsys.readouterr().out == ""


def test_the_branch_is_closed_again_when_the_commit_fails():
    api = Forgejo({".swarm/checks.toml": PROFILE}, {"protected_file_patterns": "x/**"})
    api.fails = True
    with pytest.raises(SystemExit):
        forgejo_admin.on(api)
    assert api.rule["enable_push"] is False and api.rule["protected_file_patterns"] == "x/**"


def test_the_labels_a_task_can_carry_are_made_once(capsys):
    made, have = [], {"swarm-ready"}

    def api(method, path, missing_ok=False, json=None):
        if path.split("?")[0].endswith("/labels"):
            if method == "POST":
                made.append(json["name"])
                have.add(json["name"])
            return [{"name": n} for n in have]
        if path.endswith("/permission"):
            return {"permission": "write"}
        return [{"login": n} for n in ("swarm-bot", "swarm-checker")]

    forgejo_admin.access(api)
    assert sorted(made) == ["bug", "swarm-tests-change"]
    capsys.readouterr()
    forgejo_admin.access(api)
    assert len(made) == 2 and capsys.readouterr().out == ""


def test_switching_it_off_restores_what_forgejo_setup_makes():
    api = Forgejo({".swarm/checks.toml": PROFILE})
    forgejo_admin.on(api)
    forgejo_admin.off(api, "gates")
    assert api.rule["status_check_contexts"] == ["gates"] and api.rule["required_approvals"] == 0
    assert api.rule["protected_file_patterns"] == "" and not api.rule["enable_approvals_whitelist"]
    assert not api.rule["enable_merge_whitelist"]


def test_a_repository_with_its_own_gates_job_keeps_it(capsys):
    own = {".forgejo/workflows/ci.yaml": "name: ci\njobs:\n  gates:\n    runs-on: docker\n"}
    api = Forgejo(own)
    forgejo_admin.on(api)
    assert api.files == own and api.rule["status_check_contexts"] == ["ci / gates (*)"]
    assert "own ci / gates (*) on docker" in capsys.readouterr().out


# --- what the bot may push ---------------------------------------------------------------


@pytest.fixture
def served(tmp_path):
    bare, work = tmp_path / "served.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    git(tmp_path, "init", "-q", "-b", "integration", str(work))
    for name in (".swarm/checks.toml", ".forgejo/workflows/swarm-gates.yaml", "a.py"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text("x\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "base")
    git(work, "push", "-q", str(bare), "integration")
    text = open(os.path.join(ROOT, "deploy/forgejo/pre-receive-swarm-protect.sh")).read()
    hook = bare / "hooks/pre-receive"
    hook.write_text(text.replace("@BOT@", "swarm-bot"))
    hook.chmod(0o755)

    def push(ref, who="swarm-bot", src="HEAD"):
        r = git(work, "push", "-q", "-f", str(bare), f"{src}:{ref}", check=False,
                GITEA_PUSHER_NAME=who)  # fmt: skip
        assert r.returncode == 0 or "only a human may push that" in r.stderr, r.stderr
        return r.returncode == 0

    def change(name, text="other\n"):
        git(work, "checkout", "-qf", "--detach", "integration")
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink() if text is None else path.write_text(text)
        git(work, "add", "-A")
        git(work, "commit", "-qm", name)

    return types.SimpleNamespace(work=work, push=push, change=change)


def test_the_bot_pushes_code_and_not_what_defines_the_checks(served):
    served.change("a.py")
    assert served.push("refs/heads/feature/x")
    assert served.push("refs/heads/feature/x", src="")  # and may delete it
    for name, text in (
        (".swarm/checks.toml", "[[full]]\n"),
        (".swarm/checks.toml", None),
        (".forgejo/workflows/mine.yaml", "on: push\n"),
        (".github/workflows/mine.yaml", "on: push\n"),
        (".gitea/x", "x\n"),
    ):
        served.change(name, text)
        for ref in ("refs/heads/feature/y", "refs/tags/v1", "refs/for/integration/x"):
            assert not served.push(ref), (name, ref)
        assert served.push("refs/heads/feature/human", who="swarm-admin")


def test_the_bot_cannot_hide_a_change_in_its_history(served):
    served.change(".swarm/checks.toml")
    git(served.work, "checkout", "-q", "--orphan", "fresh")  # no common commit
    git(served.work, "commit", "-qm", "orphan")
    assert not served.push("refs/heads/feature/z")


# --- the judge ---------------------------------------------------------------------------


@pytest.fixture
def judge(monkeypatch, tmp_path, served):
    """ci_checker over a real repository, a Forgejo in memory and a scripted sandbox."""
    bare = tmp_path / "served.git"
    (tmp_path / "swarm").mkdir()
    bare.rename(tmp_path / "swarm/app.git")
    bare = tmp_path / "swarm/app.git"
    (tmp_path / "token").write_text("s3cret-token\n")
    monkeypatch.setattr(ci_checker, "TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.setattr(ci_checker, "FORGEJO", f"file://{tmp_path}")
    monkeypatch.setattr(ci_checker, "REPO", "swarm/app")
    state = types.SimpleNamespace(reviews=[], said=[], seen=[], during=lambda: None, green=True,
                                  base="integration", open="open", work=served.work,
                                  author="swarm-bot")  # fmt: skip

    def api(method, path, **kw):
        if method == "POST":
            state.reviews.append(kw["json"])
            return {}
        if path.startswith("/branches/"):
            return {"commit": {"id": git(bare, "rev-parse", "integration")}}
        head = git(bare, "rev-parse", "refs/pull/1/head")
        return {"state": state.open, "base": {"ref": state.base}, "head": {"sha": head},
                "user": {"login": state.author}}  # fmt: skip

    def sandbox(bundle, say):
        where = tmp_path / f"seen{len(state.seen)}"
        git(tmp_path, "clone", "-q", bundle["path"], str(where), "--branch", "merge")
        state.seen.append(where)
        assert git(where, "rev-list", "--count", "HEAD") == "2"
        assert git(where, "rev-parse", "HEAD^") == bundle["base"]
        state.during()
        orders = "one\n::set-env name=PATH::x\r##[add-path]y"
        return {"green": state.green, "stage": "" if state.green else "full", "output": orders,
                "failed": ["pytest -q"], "stages": {"full": 2000}}  # fmt: skip

    monkeypatch.setattr(ci_checker, "api", api)
    monkeypatch.setattr(ci_checker, "in_the_sandbox", sandbox)
    state.check = lambda: ci_checker.check(1, state.said.append)

    def change(name, text, ref="refs/pull/1/head"):
        served.change(name, text)
        git(served.work, "push", "-qf", str(bare), f"HEAD:{ref}")
        return git(served.work, "rev-parse", "HEAD")

    state.change, state.bare = change, bare
    return state


def test_green_approves_exactly_what_was_checked(judge):
    head = judge.change("b.py", "b\n")
    base = judge.change("c.py", "c\n", ref="refs/heads/integration")  # integration went on
    assert judge.check() == git(judge.bare, "rev-parse", "refs/pull/1/head")
    review = judge.reviews[0]
    assert (review["event"], review["commit_id"]) == ("APPROVED", head)
    assert review["body"].startswith("gates green")
    # the merge result was judged, not the branch
    assert (judge.seen[0] / "b.py").exists() and (judge.seen[0] / "c.py").exists()
    assert base != head


def test_red_names_the_stage_in_its_first_line(judge):
    judge.change("b.py", "b\n")
    judge.green = False
    assert judge.check() is None
    assert judge.reviews[0]["event"] == "REQUEST_CHANGES"
    assert judge.reviews[0]["body"].splitlines()[0] == "gates red in full: pytest -q"


def test_a_conflict_is_red_without_running_anything(judge):
    judge.change("a.py", "mine\n")
    judge.change("a.py", "theirs\n", ref="refs/heads/integration")
    assert judge.check() is None
    assert judge.seen == [] and "conflicts with integration" in judge.reviews[0]["body"]


def test_what_moved_meanwhile_is_checked_again(judge):
    judge.change("b.py", "b\n")

    def move():
        judge.during = lambda: None
        judge.head = judge.change("b.py", "newer\n")

    judge.during = move
    assert judge.check() == git(judge.bare, "rev-parse", "refs/pull/1/head")
    assert len(judge.seen) == 2 and [r["commit_id"] for r in judge.reviews] == [judge.head]
    judge.during = lambda: judge.change("c.py", os.urandom(8).hex(), ref="refs/heads/integration")
    with pytest.raises(ci_checker.NotChecked, match="moved"):
        judge.check()
    assert len(judge.reviews) == 1  # nothing approved


def test_only_the_bots_green_pull_requests_are_merged(judge, monkeypatch):
    judge.change("b.py", "b\n")
    judge.author = "a-human"
    assert judge.check() == ""  # green, approved, and theirs to merge
    judge.author = "swarm-bot"
    monkeypatch.setenv("SWARM_AUTO_MERGE", "0")
    assert judge.check() == ""


@pytest.mark.parametrize("answers,merged,asked", [
    ([405, 405, 200], True, 3),  # the status arrives a moment after the verdict
    ([409], False, 1),  # the branch has moved: another commit than the one checked
    ([405] * 50, False, None),  # it never will: files that define the checks
])  # fmt: skip
def test_the_merge_names_the_commit_that_was_checked(monkeypatch, tmp_path, answers, merged, asked):
    (tmp_path / "t").write_text("t")
    monkeypatch.setattr(ci_checker, "TOKEN_FILE", str(tmp_path / "t"))
    monkeypatch.setattr(ci_checker, "MERGE_WAIT_S", 0.1)
    monkeypatch.setattr(ci_checker.time, "sleep", lambda s: threading.Event().wait(0.01))
    sent = []

    def post(url, json, **kw):
        sent.append(json)
        return types.SimpleNamespace(status_code=answers[len(sent) - 1], text="")

    monkeypatch.setattr(ci_checker.requests, "post", post)
    assert ci_checker.merge(1, "abc") is merged
    assert all(j == {"Do": "merge", "head_commit_id": "abc"} for j in sent)
    assert asked in (None, len(sent))


@pytest.mark.parametrize("field,value", [("open", "closed"), ("base", "main")])
def test_only_an_open_pull_request_into_integration_is_judged(judge, field, value):
    judge.change("b.py", "b\n")
    setattr(judge, field, value)
    with pytest.raises(ci_checker.NotChecked):
        judge.check()
    assert judge.reviews == [] and judge.seen == []


def test_no_output_can_give_the_runner_orders(judge, monkeypatch):
    """Over HTTP, as the job reads it."""
    import urllib.request
    from http.server import ThreadingHTTPServer

    judge.change("b.py", "b\n")
    merged = []
    monkeypatch.setattr(ci_checker, "merge", lambda *a: merged.append(a))
    judge.green = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), ci_checker.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        lines = urllib.request.urlopen(f"{url}/check/1", timeout=30).read().decode().splitlines()
        assert lines[-1] == "verdict: red" and all(x.startswith("| ") for x in lines[:-1])
        assert "| ##[add-path]y" in lines and "s3cret" not in "".join(lines)
        assert merged == []
        judge.green = True
        assert urllib.request.urlopen(f"{url}/check/1", timeout=30).read().endswith(b": green\n")
        with ci_checker._one_at_a_time:  # held until the merge was asked for
            assert merged == [(1, git(judge.bare, "rev-parse", "refs/pull/1/head"))]
        for path in ("/check/0", "/check/1x", "/check/../x", "/"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(url + path, timeout=5)
    finally:
        server.shutdown()


# --- the sandbox -------------------------------------------------------------------------


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(ci_sandbox, "REPO", str(tmp_path / "repo"))
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "merge")

    def commit(**files):
        for name, text in files.items():
            path = work / name.replace("__", "/").replace("_dot_", ".")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git(work, "add", "-A")
        git(work, "commit", "-qm", "x")
        return git(work, "rev-parse", "HEAD")

    def run(base, head):
        bundle = tmp_path / "bundle"
        git(work, "bundle", "create", "-q", str(bundle), "merge")
        ours, theirs = socket.socketpair()
        data = bundle.read_bytes()
        request = {"base": base, "head": head, "size": len(data)}
        ours.sendall(json.dumps(request).encode() + b"\n" + data)
        ci_sandbox.serve(theirs)
        theirs.close()
        answer = b""
        while more := ours.recv(1 << 16):
            answer += more
        return json.loads(answer)

    return types.SimpleNamespace(commit=commit, run=run)


GREEN = '[[full]]\nrun = ["sh", "-c", "exit 0"]\n'


def test_the_profile_is_the_bases(sandbox):
    red = GREEN.replace("exit 0", "echo WRONG; exit 1")
    base = sandbox.commit(**{"_dot_swarm__checks_dot_toml": red})
    head = sandbox.commit(**{"_dot_swarm__checks_dot_toml": GREEN})
    got = sandbox.run(base, head)
    assert got["green"] is False and got["stage"] == "full" and "WRONG" in got["output"]
    assert got["failed"] == ["sh -c 'echo WRONG; exit 1'"]


def test_a_green_gate_and_one_that_cannot_run(sandbox, tmp_path):
    base = sandbox.commit(**{"_dot_swarm__checks_dot_toml": GREEN})
    head = sandbox.commit(a_dot_py="x = 1\n")
    assert sandbox.run(base, head)["green"] is True
    import shutil

    shutil.rmtree(tmp_path / "repo")
    got = sandbox.run(base, "0" * 40)  # no such commit
    assert (got["green"], got["stage"]) == (False, "setup") and got["output"]


def test_a_check_that_never_ends_is_red(sandbox, monkeypatch):
    monkeypatch.setattr(ci_sandbox, "GATE_TIMEOUT_S", 1)
    base = sandbox.commit(**{"_dot_swarm__checks_dot_toml": GREEN.replace("exit 0", "sleep 30")})
    got = sandbox.run(base, base)
    assert got["green"] is False and "time limit" in got["output"]


def test_nothing_on_the_sockets_directory_stays(tmp_path):
    place = tmp_path / "gates"
    (place / "deep/er").mkdir(parents=True)
    (place / "deep/er/file").write_text("x")
    (place / "sandbox.sock").write_text("x")
    (place / "link").symlink_to("/etc")
    (place / "deep").chmod(0)
    place.chmod(0o500)
    ci_sandbox.empty(str(place))
    assert os.listdir(place) == [] and os.path.isdir("/etc")


# --- how the three containers are sealed -------------------------------------------------


def test_the_services_are_sealed_like_the_agents():
    services = yaml.load(open(os.path.join(ROOT, "deploy/compose.yaml")), yaml.BaseLoader)[
        "services"
    ]
    for name in ("actions-runner", "gate-checker", "gate-sandbox"):
        s = services[name]
        assert s["read_only"] == "true" and s["cap_drop"] == ["ALL"], name
        assert s["security_opt"] == ["no-new-privileges=true"] and s["profiles"] == ["gates"]
        assert s["pids_limit"] and s["mem_limit"] and s["restart"] == "unless-stopped"
        assert not {"privileged", "ports", "devices", "cap_add", "user"} & set(s)
        assert "docker.sock" not in json.dumps(s)
    assert services["gate-sandbox"]["network_mode"] == "none"
    assert "init" not in services["gate-sandbox"]  # it is process 1 itself
    for name in ("actions-runner", "gate-checker"):
        assert services[name]["networks"] == ["swarm-internal"]
    # who holds which secret
    holds = {v.split(":")[0]: [] for s in services.values() for v in s.get("volumes", [])}
    for name, s in services.items():
        for v in s.get("volumes", []):
            holds[v.split(":")[0]].append(name)
    assert holds["gates-runner"] == ["actions-runner"]
    assert holds["gates-checker"] == ["gate-checker"]
    environment = json.dumps(services["gate-sandbox"]["environment"])
    assert "TOKEN" not in environment and "BAO" not in environment


def test_no_secret_on_a_command_line_and_none_in_openbao():
    text = open(os.path.join(ROOT, "scripts/forgejo_gates.sh")).read()
    code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    assert "--secret-stdin" in code and "--token" not in code and "openbao" not in code.lower()
    assert "umask 077" in code
    provision = open(os.path.join(ROOT, "scripts/forgejo_provision.sh")).read()
    stored = provision[provision.index('bot="$SECRETS') :]
    assert "swarm-checker" not in stored
