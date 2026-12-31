"""PHC-fit round, A5a: the server bounds the bot. The hooks run in real git here; what Forgejo's
API does with them is proven on a running one (scripts/lane_a_proofs.sh)."""

import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import forgejo_admin
from tests.test_p1_commands import ROOT

HOOKS = {"pre-receive": "pre-receive-swarm-human.sh",
         "reference-transaction": "reference-transaction-swarm-human.sh"}  # fmt: skip


class Server:
    def __init__(self, tmp, bounded):
        self.work, self.bare = tmp / "work", tmp / "served.git"
        self.work.mkdir()
        self.git(self.work, "init", "-q", "-b", "main")
        self.commit()
        for name in ("integration", "release/x", "feature/a", "sync/main", "topic"):
            self.git(self.work, "branch", name)
        self.git(self.work, "tag", "v1")
        self.git(tmp, "clone", "-q", "--mirror", str(self.work), str(self.bare))
        shutil.rmtree(self.bare / "hooks")
        (self.bare / "hooks").mkdir()
        for name, source in HOOKS.items():
            text = Path(f"{ROOT}/deploy/forgejo/{source}").read_text()
            hook = self.bare / "hooks" / name
            hook.write_text(text.replace("@BOT@", "swarm-bot").replace("@BOUNDED@", bounded))
            hook.chmod(0o755)

    def git(self, where, *args, who=""):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.work), "GITEA_PUSHER_NAME": who}
        names = ["-c", "user.name=x", "-c", "user.email=x@x.invalid"]
        check = not who and where != self.bare
        return subprocess.run(["git", *names, *args], cwd=where, env=env, text=True,
                              capture_output=True, check=check)  # fmt: skip

    def commit(self):
        self.git(self.work, "commit", "-q", "--allow-empty", "-m", "x")

    def push(self, who, *args):
        said = self.git(self.work, "push", "-q", str(self.bare), *args, who=who)
        return said.returncode == 0, said.stderr

    def there(self, *args):  # as Forgejo's API does it: git in the repository, no name
        said = self.git(self.bare, *args)
        return said.returncode == 0, said.stderr


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path, "1")


REFUSED = ("HEAD:refs/heads/release/y", "HEAD:refs/heads/release/x", "HEAD:refs/heads/feature",
           "HEAD:refs/heads/Feature/x", "HEAD:refs/tags/v2", "HEAD:refs/notes/x",
           ":refs/heads/release/x", ":refs/heads/topic", ":refs/tags/v1",
           "HEAD:refs/for/main/x")  # fmt: skip


@pytest.mark.parametrize("ref", REFUSED)
def test_the_bot_pushes_only_its_own_branches(server, ref):
    server.commit()
    ok, said = server.push("swarm-bot", ref)
    assert not ok and f"swarm-bot pushes only branches feature/*, not {ref.split(':')[1]}" in said
    # for a human it is as it was
    if ref not in ("HEAD:refs/for/main/x", "HEAD:refs/heads/feature"):  # beside feature/a: git's no
        assert server.push("swarm-admin", ref)[0]


def test_one_refused_ref_refuses_them_all(server):
    server.commit()
    assert not server.push("swarm-bot", "HEAD:refs/heads/feature/b", "HEAD:refs/tags/v2")[0]
    assert not server.there("rev-parse", "-q", "--verify", "refs/heads/feature/b")[0]


def test_the_bots_own_branches_as_before(server):
    server.commit()
    assert server.push("swarm-bot", "HEAD:refs/heads/feature/a")[0]
    server.git(server.work, "commit", "-q", "--allow-empty", "--amend", "-m", "again")
    assert not server.push("swarm-bot", "HEAD:refs/heads/feature/a")[0]
    assert server.push("swarm-bot", "-f", "HEAD:refs/heads/feature/a")[0]  # a task given again
    assert server.push("swarm-bot", ":refs/heads/feature/a")[0]
    # what it merges into integration comes by here too; the branch's rule judges that
    assert server.push("swarm-bot", "HEAD:refs/heads/integration")[0]


def test_what_the_api_deletes_and_renames(server):
    for name in ("release/x", "topic"):
        ok, said = server.there("branch", "-D", name)
        assert not ok and f"{name} is deleted with git (git push --delete), not here" in said
    for old, new in (("feature/a", "release/a"), ("release/x", "feature/b"), ("topic", "other")):
        ok, said = server.there("branch", "-m", old, new)
        assert not ok and "only a branch feature/* is renamed here" in said, (old, new)
    assert server.there("branch", "-m", "feature/a", "feature/b")[0]
    assert server.there("branch", "-D", "feature/b")[0]
    server.git(server.bare, "branch", "settle/main-1", "main")
    assert server.there("branch", "-D", "settle/main-1")[0]  # merged
    server.commit()
    assert server.push("swarm-admin", "HEAD:refs/heads/settle/main-2")[0]
    assert "stays until its commits" in server.there("branch", "-D", "settle/main-2")[1]
    assert server.push("swarm-admin", ":refs/heads/settle/main-2")[0]
    assert server.there("branch", "-D", "sync/main")[0]  # `make sync`: merged, so nothing goes
    names = server.git(server.bare, "for-each-ref", "--format=%(refname)").stdout.split()
    assert names == ["refs/heads/integration", "refs/heads/main", "refs/heads/release/x",
                     "refs/heads/topic", "refs/tags/v1"]  # fmt: skip


@pytest.mark.parametrize("who", ["swarm-checker", "forgejo-actions", "gitea-actions"])
def test_whoever_works_for_the_bot_opens_no_more(server, who):
    """The bot turns a pull request to another branch while the checker merges it, and what
    it pushes to feature/* may start a job of Forgejo's own."""
    server.commit()
    for ref in (
        "HEAD:refs/heads/release/x",
        "HEAD:refs/heads/new",
        "HEAD:refs/tags/v2",
        ":refs/heads/topic",
    ):
        assert not server.push(who, ref)[0], ref
    assert server.push(who, "HEAD:refs/heads/integration")[0]
    assert server.push(who, "HEAD:refs/heads/feature/a")[0] is (who != "swarm-checker")


def test_a_tag_or_a_note_that_the_api_makes(server):
    """For a changed release Forgejo makes the tag without a look at its rule for tags."""
    for args in (("tag", "v7"), ("tag", "-d", "v1"), ("update-ref", "refs/tags/v8", "main"),
                 ("-c", "user.name=x", "-c", "user.email=x@x.invalid",
                  "notes", "add", "-m", "x", "main")):  # fmt: skip
        ok, said = server.there(*args)
        assert not ok and "is made and deleted with git (git push), not here" in said, args
    assert server.git(server.bare, "tag").stdout.split() == ["v1"]
    # a mirror of the owner's takes what its source has
    server.git(server.work, "tag", "v9")
    assert server.there("fetch", "-q", str(server.work), "refs/tags/*:refs/tags/*")[0]


def test_a_feature_goes_into_main_by_way_of_integration(server):
    """A human allows the merge into integration, and the bot turns the pull request to main."""
    server.commit()
    assert server.push("swarm-bot", "HEAD:refs/heads/feature/b")[0]
    server.commit()  # Forgejo's merge commit, in the name of who allowed it
    ok, said = server.push("swarm-admin", "HEAD:refs/heads/main")
    assert not ok and "feature/b is not in integration" in said
    assert server.push("swarm-checker", "HEAD:refs/heads/integration")[0]
    assert server.push("swarm-admin", "HEAD:refs/heads/main")[0]
    # a branch of its own that is at an old commit of main keeps nobody
    assert server.push("swarm-bot", "main:refs/heads/feature/old")[0]
    server.commit()
    assert server.push("swarm-admin", "HEAD:refs/heads/main")[0]


def test_sync_brings_what_a_person_finished_at_home(server):
    """A red feature/* that a human mended and merged in the source."""
    server.commit()
    assert server.push("swarm-bot", "HEAD:refs/heads/feature/red")[0]
    server.commit()
    assert not server.push("swarm-admin", "HEAD:refs/heads/main")[0]
    assert server.push("swarm-admin", "HEAD:refs/heads/sync/main")[0]
    assert server.push("swarm-admin", "HEAD:refs/heads/main")[0]


def test_gits_own_work_goes_on(server):
    assert server.there("pack-refs", "--all")[0] and server.there("gc", "-q")[0]
    assert server.there("update-ref", "refs/pull/1/head", "main")[0]
    assert server.there("update-ref", "-d", "refs/pull/1/head")[0]


def test_switched_off_it_is_as_in_4_4(tmp_path):
    server = Server(tmp_path, "0")
    server.commit()
    for ref in REFUSED:
        if ref not in ("HEAD:refs/for/main/x", "HEAD:refs/heads/feature"):
            assert server.push("swarm-bot", ref)[0], ref
    assert not server.push("swarm-bot", "HEAD:refs/heads/main")[0]  # lane C's
    assert server.there("branch", "-m", "feature/a", "release/a")[0]


def test_the_rule_for_tags_comes_and_goes(capsys):
    rules = [{"id": 7, "name_pattern": "*", "whitelist_usernames": ["somebody"]}]  # not ours

    def api(method, path, json=None, **_):
        if path == "/user":
            return {"login": "swarm-admin"}
        if method == "POST":
            rules.append({"id": 8, **json})
        if method == "DELETE":
            rules[:] = [r for r in rules if not path.endswith(f"/{r['id']}")]
        return list(rules)

    forgejo_admin.bounds(api, "1")
    forgejo_admin.bounds(api, "1")
    assert [r["id"] for r in rules] == [7, 8] and rules[1]["whitelist_usernames"] == ["swarm-admin"]
    assert capsys.readouterr().out.count("changed: only swarm-admin") == 1
    forgejo_admin.bounds(api, "0")
    assert [r["id"] for r in rules] == [7]


def test_every_repository_on_the_server_gets_them(capsys):
    """Also one that is not served now, or was taken out: the bot may still write there."""
    text = Path(f"{ROOT}/scripts/forgejo_gates.sh").read_text()
    every, rest = text.split('if [ "${1:-}" = bounds ]; then')[1].split("\nfi\n", 1)
    assert "*.git" in every and "install_bounds" in every and 'admin bounds "$bounded" all' in every
    served = rest.split('if [ "$(chosen SWARM_LOCAL_CI)" = 0 ]; then')[0]  # with the check or not
    assert "install_bounds" in served and 'admin bounds "$bounded"' in served
    assert "forgejo_gates.sh bounds" in Path(f"{ROOT}/scripts/start.sh").read_text()
    names = [
        {"full_name": n, "owner": {"login": n.split("/")[0]}, "archived": n == "swarm/old"}
        for n in ("swarm/a", "swarm/old", "swarm/b", "me/c")
    ]
    made = []

    def api(method, path, json=None, **_):
        if path == "/user":
            return {"login": "swarm-admin"}
        if path.startswith("/repos/search"):
            return {"data": names if "page=1&" in path else []}
        if method == "POST":
            made.append(path)
        return []

    forgejo_admin.bounds(api, "1", True)
    assert made == ["/repos/swarm/a/tag_protections", "/repos/swarm/b/tag_protections"]
