"""Lane C, C3: `make publish` takes the merged work to the source's own home. The home is a
git server behind a login (tests/git_host.py), the copy a repository; the text is made by
scripts/swarm_publish.py itself, of the pull requests that a test names. Its words have
tests of their own below."""

import json
import os
import sys
from types import SimpleNamespace

import pytest

from tests import git_host
from tests.test_lane_c_sync import EXTRA, FORGEJO, Sourced
from tests.test_lane_c_sync import SPINE as ALL
from tests.test_p1_commands import DOCKER, SPINE

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TEXT = f"""
  run*test\\ -f\\ scripts/swarm_publish.py) ! grep -qx "images of 4.4" "$STUB/state"; exit ;;
  run*swarm_publish.py*) echo "$*" >> "$STUB/calls"; cat > "$STUB/new"
    [ ! -e "$STUB/meanwhile" ] || "$STUB/meanwhile"
    '{sys.executable}' "$STUB/inside.py" "${{!#}}" < "$STUB/new" ;;
"""
# what runs in the agent image, with the pull requests of $STUB/pulls in Forgejo's place
INSIDE = f"""
import asyncio, json, os, sys
sys.path.insert(0, {ROOT!r})
from scripts import swarm_publish as p
known = os.path.join(os.path.dirname(__file__), "pulls")
pulls = json.load(open(known)) if os.path.exists(known) else []
class Conn:
    async def fetchrow(self, sql, branch):
        return next((x["task"] for x in pulls if x["head"]["label"] == branch), None)
    async def close(self): pass
class Forgejo:
    def get(self, path): return []
async def connect(_): return Conn()
p.merged_pulls, p.Forgejo, p.asyncpg.connect = lambda _: pulls, Forgejo, connect
sys.exit(asyncio.run(p.main(sys.argv[1])))
"""
GH = r"""#!/bin/bash
[ "$2" != git-credential ] || exit 1
[ "$GH_PROMPT_DISABLED" ] || [ "$1" = auth ] || echo "it may ask" >> "$STUB/gh.calls"
echo "gh $*" >> "$STUB/gh.calls"
echo "${GH_ENTERPRISE_TOKEN:-none}" >> "$STUB/gh.enterprise"
for word in "$@"; do
  [ "$before" != --body-file ] || cp "$word" "$STUB/gh.body"
  before="$word"
done
has() { grep -qx "$1" "$STUB/state"; }
case "$1 $2" in
  "auth token") has "gh in" && echo gho_x ;;
  "auth status") exit 1 ;; # another account of that host is signed out
  "pr list") # its --jq, as gh 2.89 answers it: the newest first, forks' too
    ours="map(select(.isCrossRepository | not))[0].number // empty"
    case "$*" in
      *"--json number,isCrossRepository --jq $ours")
        ! has "gh pr" || echo 12 ;;
      *) if has "gh fork"; then echo 77; elif has "gh pr"; then echo 12; fi ;;
    esac ;;
  "pr edit") has "gh no" && { echo "GraphQL: not allowed" >&2; exit 1; }; true ;;
  "pr create")
    has "gh no" && { echo "GraphQL: not allowed" >&2; exit 1; }
    echo https://h/pull/13 ;;
esac
"""


class Homed(Sourced):
    def __init__(self, tmp, host):
        super().__init__(tmp, host)
        docker = DOCKER.replace('case "$*" in\n', 'case "$*" in' + TEXT + EXTRA, 1)
        (self.stub / "docker").write_text(docker)
        (self.stub / "inside.py").write_text(INSIDE)
        shutil_copy(self.dir, "publish")

    def publish(self, *args, ok=True):
        r = self.make("publish", "REPO=app", *args)
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        assert "the-login" not in self.calls() + r.stdout + r.stderr
        return r.stdout + r.stderr

    def by_the_swarm(self, sha, title="Add a thing", **row):
        """<sha> is what a pull request of the swarm's brought into integration."""
        path = self.stub / "pulls"
        pulls = json.loads(path.read_text()) if path.exists() else []
        pull, task, _ = entry(len(pulls) + 1, title, **row)
        pull |= {"merge_commit_sha": sha, "task": task}
        pull["head"]["label"] = f"feature/{len(pulls) + 1}"
        path.write_text(json.dumps([*pulls, pull]))
        return sha

    def syncing(self):
        """`make sync` works here too."""
        self.state(ALL)
        docker = self.stub / "docker"
        text = docker.read_text()
        docker.write_text(text.replace('case "$*" in', 'case "$*" in' + FORGEJO, 1))

    def folder(self, **files):
        """It was added from a checkout, on a branch with a commit that nobody pushed."""
        self.git(self.work, "remote", "add", "origin", self.address)
        self.git(self.work, "checkout", "-qb", "wip")
        sha = self.commit(self.work, **files) if files else ""
        self.local("repos/app", f"{self.work}\n")
        self.local("branch/app", "wip\n")
        self.syncing()
        self.sync()
        return sha

    def out(self, sha):
        """Is <sha> at the home, on the swarm's branch?"""
        refs = self.refs()
        return HERE in refs and sha in self.git(self.src, "rev-list", HERE).split()

    def gh(self, *words):
        (self.stub / "gh").write_text(GH)
        (self.stub / "gh").chmod(0o755)
        self.state(SPINE + "".join(w + "\n" for w in words))

    def refs(self):
        listed = self.git(self.src, "for-each-ref", "--format=%(refname) %(objectname)")
        return dict(line.split() for line in listed.splitlines())


def shutil_copy(folder, name):
    import shutil

    shutil.copy2(f"{ROOT}/scripts/{name}.sh", folder / "scripts")


@pytest.fixture
def host(tmp_path):
    with git_host.Host(str(tmp_path / "github")) as running:
        yield running


@pytest.fixture
def tree(tmp_path, host):
    tree = Homed(tmp_path, host)
    tree.there()
    tree.by_the_swarm(tree.merged(b_txt="the swarm's\n"))
    tree.login()
    return tree


HERE = "refs/heads/swarm/integration"


def test_the_merged_work_becomes_a_branch_there_and_nothing_else_moves(tree):
    before = tree.refs()
    said = tree.publish()
    assert tree.refs() == before | {HERE: tree.at("integration")}
    assert "is now" in said and "The swarm's merged work: 1 task" in said
    page = f"{tree.host.url}/phc/app/compare/main...swarm/integration?expand=1"
    assert f"open its pull request into main: {page}" in said
    text = tree.local("publish/app.md")
    assert text.startswith("What was merged into") and "- **Add a thing** (task 0a1b2c3d" in text
    assert "With it come" not in text  # what the swarm set up is its own
    assert "swarm_publish.py phc/app" in tree.calls()
    assert "is up to date" in tree.publish()
    more = tree.merged(c_txt="more\n")
    tree.publish()
    assert tree.refs() == before | {HERE: more}


@pytest.mark.parametrize("branch", ["main", "swarm", "swarm/", "swarm/a..b", "refs/heads/main",
                                    "swarm/x:main", "-f"])  # fmt: skip
def test_no_other_branch_is_taken(tree, branch):
    before = tree.refs()
    tree.publish(f"BRANCH={branch}", ok=False)
    assert tree.refs() == before


def test_a_default_branch_is_refused(tree):
    """Even one that is called as the swarm's own: nothing is pushed to it."""
    tree.git(tree.src, "update-ref", HERE, "main")
    tree.git(tree.src, "symbolic-ref", "HEAD", HERE)
    before = tree.refs()
    said = tree.publish(ok=False)
    assert "swarm/integration is the default branch of" in said and tree.refs() == before
    # and no other name of it
    tree.git(tree.src, "symbolic-ref", "HEAD", "refs/heads/main")
    tree.git(tree.src, "symbolic-ref", HERE, "refs/heads/main")
    before = tree.refs()
    assert "is another name for a branch there" in tree.publish(ok=False)
    assert tree.refs() == before
    assert not any("receive-pack" in path for _, path, _ in tree.host.seen)
    tree.publish("BRANCH=swarm/other")
    assert tree.refs() == before | {"refs/heads/swarm/other": tree.at("integration")}


def test_a_branch_with_commits_of_its_own_is_not_forced(tree):
    tree.publish()
    theirs = tree.commit(tree.work, z_txt="typed there\n")
    tree.git(tree.work, "push", "-qf", tree.src, f"HEAD:{HERE}")
    tree.merged(c_txt="more\n")
    said = tree.publish(ok=False)
    assert "has commits of its own" in said and "BRANCH=swarm/<name>" in said
    assert tree.refs()[HERE] == theirs
    tree.publish("BRANCH=swarm/second")
    assert tree.refs()["refs/heads/swarm/second"] == tree.at("integration")
    assert tree.refs()[HERE] == theirs


def test_a_branch_that_moves_meanwhile_is_not_written_over(tree):
    """Between the look and the push: git refuses, because nothing is forced."""
    tree.publish()
    tree.merged(c_txt="more\n")
    theirs = tree.commit(tree.work, z_txt="typed there\n")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:refs/heads/theirs")
    now = tree.stub / "meanwhile"
    now.write_text(f"#!/bin/bash\ngit -C {tree.src} update-ref {HERE} {theirs}\n")
    now.chmod(0o755)
    said = tree.publish(ok=False)
    assert "did not take swarm/integration" in said and "rejected" in said
    assert tree.refs()[HERE] == theirs


def test_what_this_machine_asks_before_a_push_is_asked(tree):
    """A hook of a developer's or of a company's, for every repository here; the others of
    that folder have no say in the swarm's own clone."""
    tree.git(tree.tmp, "config", "--global", "clone.defaultRemoteName", "upstream")
    hooks = tree.tmp / "hooks"
    hooks.mkdir()
    for name, end in (("pre-push", 1), ("reference-transaction", 1), ("post-checkout", 1)):
        (hooks / name).write_text(f"#!/bin/bash\necho {name} $2 >> $STUB/hooked\nexit {end}\n")
        (hooks / name).chmod(0o755)
    refs = tree.refs()
    tree.git(tree.tmp, "config", "--global", "core.hooksPath", "~/hooks")
    tree.env["HOME"] = str(tree.tmp)
    asked = tree.stub / "hooked"
    said = tree.publish(ok=False)
    assert f"{hooks}/pre-push, which this machine's git asks before a push, was asked" in said
    assert "was not pushed to" in said and "did not take" not in said and tree.refs() == refs
    assert asked.read_text() == f"pre-push {tree.address}\n"
    # what it found, and the way out, are its own words
    (hooks / "pre-push").write_text("#!/bin/bash\necho 'a key in config.py line 3' >&2\nexit 1\n")
    assert "\n  a key in config.py line 3\n" in tree.publish(ok=False)
    # one that is set for a folder of checkouts (includeIf) is asked for those, and the
    # checkout's own is not
    (hooks / "pre-push").write_text(f"#!/bin/bash\necho in the folder >> {asked}\nexit 1\n")
    tree.git(tree.tmp, "config", "--global", "--unset", "core.hooksPath")
    (tree.tmp / "corp").write_text(f"[core]\n\thooksPath = {hooks}\n")
    tree.git(tree.tmp, "config", "--global", f"includeIf.gitdir:{tree.work}/.path",
             str(tree.tmp / "corp"))  # fmt: skip
    tree.git(tree.work, "remote", "add", "origin", tree.address)
    tree.git(tree.work, "config", "core.hooksPath", ".husky")
    tree.local("repos/app", f"{tree.work}\n")
    assert "was not pushed to" in tree.publish(ok=False) and tree.refs() == refs
    assert asked.read_text().endswith("in the folder\n")
    # one added by its address stands nowhere: what is set for the swarm's folder counts, and
    # what this shell gives to every git
    tree.local("repos/app", f"{tree.address}\n")
    tree.git(tree.dir, "init", "-q")
    tree.git(tree.dir, "config", "core.hooksPath", ".husky")
    tree.git(tree.tmp, "config", "--global", "--unset", f"includeIf.gitdir:{tree.work}/.path")
    env = tree.env
    tree.env = env | {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                      "GIT_CONFIG_VALUE_0": str(hooks)}  # fmt: skip
    asked.unlink()
    assert "was not pushed to" in tree.publish(ok=False) and asked.exists()
    tree.env = env
    asked.unlink()
    tree.git(tree.tmp, "config", "--global", f"includeIf.gitdir:{tree.dir}/.path",
             str(tree.tmp / "corp"))  # fmt: skip
    assert "was not pushed to" in tree.publish(ok=False) and asked.exists()
    assert tree.refs() == refs
    (hooks / "pre-push").write_text("#!/bin/bash\nexit 0\n")
    tree.publish()
    assert tree.refs()[HERE] == tree.at("integration")


def test_another_repository_is_not_its_home(tree):
    other = tree.repo("other")
    tree.git(other, "commit", "-q", "--amend", "-m", "another history")
    tree.git(tree.src, "update-ref", "-d", "refs/heads/main")
    tree.git(other, "push", "-q", tree.src, "HEAD:refs/heads/main")
    assert "shares no commit with the copy" in tree.publish(ok=False)
    assert HERE not in tree.refs()


def test_what_the_home_has_is_not_published_again(tree):
    tree.git(tree.src, "fetch", "-q", tree.copy, "integration")
    tree.git(tree.src, "update-ref", "refs/heads/main", "FETCH_HEAD")
    assert "nothing to publish" in tree.publish()
    assert HERE not in tree.refs()


def test_commits_the_copy_does_not_have_are_told(tree):
    tree.source(z_txt="z\n")
    assert "note: main there has 1 commit(s)" in tree.publish()


def test_a_folder_publishes_to_its_origin(tree):
    tree.local("repos/app", f"{tree.work}\n")
    assert "no remote named origin" in tree.publish(ok=False)
    tree.git(tree.work, "remote", "add", "origin", "https://me:pw@h/x.git")
    said = tree.publish(ok=False)
    assert "a password or a token in its address" in said and "pw@" not in said
    tree.git(tree.work, "remote", "set-url", "origin", str(tree.tmp / "elsewhere"))
    assert "not an address on a server" in tree.publish(ok=False)
    tree.git(tree.work, "remote", "set-url", "origin", tree.address)
    refs = tree.git(tree.work, "for-each-ref")
    tree.publish()
    assert tree.refs()[HERE] == tree.at("integration")
    assert tree.git(tree.work, "for-each-ref") == refs  # the checkout is only read


def test_it_goes_where_the_checkout_pushes_and_with_its_login(tree):
    tree.local("repos/app", f"{tree.work}\n")
    git_host.make(tree.host.root, "me/fork")
    tree.git(tree.work, "push", "-q", f"{tree.host.root}/me/fork.git", "main")
    tree.git(tree.work, "remote", "add", "origin", tree.address)
    tree.git(tree.work, "remote", "set-url", "--push", "origin", f"{tree.host.url}/me/fork.git")
    before = tree.refs()
    tree.publish()
    fork = f"{tree.host.root}/me/fork.git"
    assert tree.at(HERE, fork) == tree.at("integration") and tree.refs() == before
    # a helper that only this checkout knows, as somebody with two accounts has it
    settings = tree.tmp / "gitconfig"
    text = settings.read_text()
    settings.write_text(text[: text.index('[credential "')])
    tree.merged(c_txt="more\n")
    assert "with this machine's own git or gh login (" in tree.publish(ok=False)
    tree.git(tree.work, "config", "credential.helper", str(tree.tmp / "helper"))
    tree.publish()
    assert tree.at(HERE, fork) == tree.at("integration")


def test_before_the_first_merge_there_is_nothing(tree):
    (tree.stub / "pulls").unlink()
    tree.git(tree.copy, "update-ref", "refs/heads/integration", "integration~1")
    before = tree.refs()
    assert "nothing to publish yet: on integration is only what the swarm set up" in tree.publish()
    assert tree.refs() == before


def test_a_developers_own_commits_do_not_go_out_unsaid(tree):
    """The checkout had commits that nobody pushed when it was added; so has the copy."""
    sha = tree.folder(**{"q&a_txt_": "a rant\n"})
    before = tree.refs()
    said = tree.publish(ok=False)
    assert "1 commit(s) are not the swarm's" in said and "UNPUSHED=yes" in said
    assert f"  {sha[:9]} change q&a_txt_\n" in said and tree.refs() == before
    mine, tree.env = tree.env, tree.env | {"UNPUSHED": "yes"}  # a word of the command line
    assert "UNPUSHED=yes" in tree.publish(ok=False)
    tree.env = mine
    tree.publish("UNPUSHED=yes")
    assert tree.refs()[HERE] == tree.at("integration")
    told = "With it come 1 commit(s) that were on no branch here and are not the swarm's:"
    told = f"{told}\n\n- {sha[:9]} "
    assert told in tree.local("publish/app.md")
    # again: it is there now, and the text goes on saying so
    assert "is up to date" in tree.publish() and told in tree.local("publish/app.md")
    # pushed to some branch there: no secret any more
    tree.git(tree.src, "update-ref", "-d", HERE)
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:refs/heads/wip")
    said = tree.publish()
    assert "note: the copy follows the branch wip, and the pull request goes into main" in said
    assert "With it come" not in tree.local("publish/app.md")


@pytest.mark.parametrize("how", ["another branch", "its branch is gone", "a note of nothing",
                                 "no notes", "taken back", "an address"])  # fmt: skip
def test_no_way_round_that(tree, how):
    """Whose a commit is does not hang on what was noted of the source, or on what it is now."""
    if how == "an address":  # it was at the home, and was taken away there by force
        tree.syncing()
        sha = tree.source(key_txt="AKIA\n")
        tree.sync()
        clean = tree.rewritten("HEAD~1", ok_txt="clean\n")
        tree.sync(ok=False)
        tree.sync(f"REWRITTEN={clean}")
    else:
        sha = tree.folder(notes_txt="a rant\n")
    notes = tree.dir / "deploy/.local"
    if how == "another branch":
        tree.sync("BRANCH=main")
    elif how == "its branch is gone":
        tree.git(tree.work, "branch", "-m", "wip", "later")
        (notes / "source-at/app").unlink()
    elif how == "a note of nothing":
        (notes / "source-at/app").write_text("0" * 40)
    elif how == "no notes":  # one that 4.4 added
        (notes / "source-at/app").unlink()
        (notes / "branch/app").unlink()
        tree.git(tree.work, "checkout", "-q", "main")
    elif how == "taken back":
        tree.git(tree.work, "reset", "-q", "--hard", "main")
        clean = tree.commit(tree.work, ok_txt="clean\n")
        tree.git(tree.work, "push", "-q", tree.src, "HEAD:refs/heads/wip")
        tree.sync(ok=False)
        tree.sync(f"REWRITTEN={clean}")
    said = tree.publish(ok=False)
    assert "1 commit(s) are not the swarm's" in said and sha[:9] in said
    assert HERE not in tree.refs()


def test_what_a_conflict_kept_back_does_not_count(tree):
    """main has the source's new commit, integration does not: it would not go out."""
    tree.folder()
    sha = tree.commit(tree.work, b_txt="another b\n")
    tree.sync(ok=False)
    assert tree.has("main", sha) and not tree.has("integration", sha)
    tree.publish()
    assert not tree.out(sha) and "With it come" not in tree.local("publish/app.md")
    # settled by hand: the source's commit is asked for, the human's own is not
    mine = tree.human("integration", b_txt="both\n")
    tree.sync(f"SETTLED=integration:{mine}")
    said = tree.publish(ok=False)
    assert "1 commit(s) are not" in said and sha[:9] in said and mine[:9] not in said
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:refs/heads/wip")
    tree.publish()
    assert tree.out(mine) and f"- {mine[:9]} " in tree.local("publish/app.md")


@pytest.mark.parametrize("how", ["--ff-only", "--no-ff"])
def test_the_swarms_work_stays_its_own_in_a_checkout(tree, how):
    """`make results` says how to take it into a checkout; the next sync brings it back."""
    tree.git(tree.swarm, "checkout", "-qb", "feature/2")
    tree.commit(tree.swarm, by="swarm-bot@swarm", c_txt="c\n")
    tree.git(tree.swarm, "checkout", "-q", "integration")
    # Forgejo merges it under the address of whoever clicked
    tree.git(tree.swarm, "-c", "user.email=jo@h.example", "merge", "-q", "--no-ff", "feature/2",
             "-m", "Merge pull request 'Fixes x/_y#12' (#2) into integration")  # fmt: skip
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:integration")
    tree.by_the_swarm(tree.at("integration"), "Fixes a thing")
    tree.folder()
    tree.git(tree.work, "fetch", "-q", tree.copy, "integration")
    tree.git(tree.work, "merge", "-q", how, "FETCH_HEAD", "-m", "Take the swarm's work")
    tree.sync()
    if how == "--no-ff":
        tree.git(tree.work, "push", "-q", tree.src, "HEAD:refs/heads/wip")
    said = tree.publish()
    text = tree.local("publish/app.md")
    assert "With it come" not in text and text.count("- **") == 2
    assert "it closes an issue there, by the message of" in said and "Fixes" in said
    assert ": Fixes x/_y#" in said and r": Fixes x/\_y#" in text


def test_the_checkouts_own_settings_for_the_server_count(tree):
    """A login in a header, a proxy, a certificate: the checkout's own file has them."""
    import base64

    settings = tree.tmp / "gitconfig"
    text = settings.read_text()
    settings.write_text(text[: text.index('[credential "')])
    tree.git(tree.work, "remote", "add", "origin", tree.address)
    tree.local("repos/app", f"{tree.work}\n")
    assert "with this machine's own git or gh login (" in tree.publish(ok=False)
    login = base64.b64encode(b"dev:the-login").decode()
    header = f"Authorization: Basic {login}"
    tree.git(tree.work, "config", f"http.{tree.host.url}/.extraHeader", header)
    said = tree.publish()
    assert tree.refs()[HERE] == tree.at("integration") and login not in said + tree.calls()


def test_an_address_that_is_pushed_elsewhere_is_looked_at_there(tree):
    """pushInsteadOf, as somebody has it who may write to a fork alone."""
    fork = git_host.make(tree.host.root, "me/app")
    tree.git(tree.work, "push", "-q", fork, "main")
    tree.git(tree.tmp, "config", "--global", f"url.{tree.host.url}/me/.pushInsteadOf",
             f"{tree.host.url}/phc/")  # fmt: skip
    before = tree.refs()
    said = tree.publish()
    assert f"swarm/integration at {tree.host.url}/me/app.git is now" in said
    assert tree.at(HERE, fork) == tree.at("integration") and tree.refs() == before
    tree.git(fork, "symbolic-ref", "HEAD", HERE)
    assert "is the default branch of" in tree.publish(ok=False)


def test_the_name_of_another_branch_is_seen_by_any_git(tree):
    tree.git(tree.tmp, "config", "--global", "protocol.version", "0")
    tree.git(tree.src, "symbolic-ref", HERE, "refs/heads/main")
    before = tree.refs()
    assert "is another name for a branch there" in tree.publish(ok=False)
    assert tree.refs() == before


def test_a_server_that_does_not_tell_is_not_believed(tree, monkeypatch):
    """One that answers in the oldest protocol names HEAD's branch, and no other's."""
    monkeypatch.setattr(git_host, "PROTOCOL", False)
    tree.publish()  # what is not there yet is no other name for anything
    more = tree.merged(c_txt="more\n")
    tree.publish()
    assert tree.refs()[HERE] == more
    tree.git(tree.src, "branch", "develop", "main")
    tree.commit(tree.work, z_txt="z\n")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:refs/heads/main")
    tree.git(tree.src, "symbolic-ref", HERE, "refs/heads/develop")
    before = tree.refs()
    said = tree.publish(ok=False)
    assert "is where develop is, and that server does not say" in said and tree.refs() == before
    tree.publish("BRANCH=swarm/other")
    assert tree.refs() == before | {"refs/heads/swarm/other": more}


def test_what_was_looked_at_is_where_it_goes(tree):
    """The checkout names a push address, and pushInsteadOf would send that elsewhere: git
    leaves such an address alone, unless it stands on a command line."""
    fork = git_host.make(tree.host.root, "me/app")
    tree.git(tree.work, "remote", "add", "origin", tree.address)
    tree.git(tree.work, "remote", "set-url", "--push", "origin", tree.address)
    tree.git(tree.tmp, "config", "--global", f"url.{tree.host.url}/me/.pushInsteadOf",
             f"{tree.host.url}/phc/")  # fmt: skip
    # nor does a remote of that name in the user's own settings count
    tree.git(tree.tmp, "config", "--global", "remote.home.url", fork)
    tree.local("repos/app", f"{tree.work}\n")
    said = tree.publish()
    assert f"swarm/integration at {tree.address} is now" in said
    assert tree.refs()[HERE] == tree.at("integration") and not tree.git(fork, "for-each-ref")


def test_a_mirror_is_named_as_what_it_is(tree):
    mirror = git_host.make(tree.host.root, "mirror/app")
    tree.git(tree.work, "push", "-q", mirror, "main")
    tree.git(tree.tmp, "config", "--global", f"url.{tree.host.url}/mirror/.insteadOf",
             f"{tree.host.url}/phc/")  # fmt: skip
    before = tree.refs()
    said = tree.publish()
    assert f"swarm/integration at {tree.host.url}/mirror/app.git is now" in said
    assert f"{tree.host.url}/mirror/app/compare/main..." in said and "/phc/" not in said
    assert tree.at(HERE, mirror) == tree.at("integration") and tree.refs() == before


@pytest.mark.parametrize("own, protocol", [(True, True), (False, True), (False, False)])
def test_a_rule_for_the_folder_the_swarm_stands_in_sends_nothing_elsewhere(
        tree, own, protocol, monkeypatch):  # fmt: skip
    """One place is looked at, named and pushed to: here the mirror's default branch says
    nothing of the home's."""
    monkeypatch.setattr(git_host, "PROTOCOL", protocol)
    mirror = git_host.make(tree.host.root, "mirror/app")
    tree.git(tree.work, "push", "-q", mirror, "main")
    tree.publish()  # the branch is there already
    tree.merged(d_txt="more\n")
    tree.git(tree.dir, "init", "-q")
    rule = [f"url.{tree.host.url}/mirror/.insteadOf", f"{tree.host.url}/phc/"]
    if own:
        tree.git(tree.dir, "config", *rule)
    else:
        tree.git(tree.dir, "config", "--file", str(tree.tmp / "corp"), *rule)
        tree.git(tree.tmp, "config", "--global", f"includeIf.gitdir:{tree.dir}/.path",
                 str(tree.tmp / "corp"))  # fmt: skip
    assert "/mirror/" in tree.git(tree.dir, "ls-remote", "--get-url", tree.address)
    said = tree.publish()
    assert f"swarm/integration at {tree.address} is now" in said and "/mirror/" not in said
    tree.merged(c_txt="more\n")
    tree.git(tree.src, "symbolic-ref", "HEAD", HERE)
    before = tree.refs()
    assert "is the default branch of" in tree.publish(ok=False) and tree.refs() == before
    if not protocol:  # it does not say of which branch this one is another name
        tree.git(tree.src, "branch", "develop", HERE)
        tree.git(tree.src, "symbolic-ref", "HEAD", "refs/heads/develop")
        tree.git(tree.src, "symbolic-ref", HERE, "refs/heads/main")
        before = tree.refs()
        assert "is where main is" in tree.publish(ok=False) and tree.refs() == before


def test_a_rule_that_asks_for_the_remotes_holds_for_all_of_it(tree, monkeypatch):
    """`includeIf "hasconfig:remote.*.url:…"`: to look, to read, to push and to name it by."""
    mirror = git_host.make(tree.host.root, "mirror/app")
    tree.git(tree.work, "push", "-q", mirror, "main", f"main:{HERE}")
    tree.git(tree.dir, "config", "--file", str(tree.tmp / "corp"),
             f"url.{tree.host.url}/mirror/.insteadOf", f"{tree.host.url}/phc/")  # fmt: skip
    tree.git(tree.tmp, "config", "--global",
             f"includeIf.hasconfig:remote.*.url:{tree.host.url}/phc/**.path",
             str(tree.tmp / "corp"))  # fmt: skip
    before = tree.refs()
    said = tree.publish()
    there = f"{tree.host.url}/mirror/app.git"
    assert f"swarm/integration at {there} is now" in said and tree.refs() == before
    assert tree.at(HERE, mirror) == tree.at("integration")
    tree.merged(c_txt="more\n")
    tree.git(mirror, "symbolic-ref", "HEAD", HERE)
    was = tree.at(HERE, mirror)
    assert "is the default branch of" in tree.publish(ok=False)
    assert tree.at(HERE, mirror) == was and tree.refs() == before
    monkeypatch.setattr(git_host, "PROTOCOL", False)
    tree.git(mirror, "branch", "develop", HERE)
    tree.git(mirror, "symbolic-ref", "HEAD", "refs/heads/develop")
    tree.git(mirror, "symbolic-ref", HERE, "refs/heads/main")
    was = tree.at(HERE, mirror)
    assert "is where main is" in tree.publish(ok=False) and tree.at(HERE, mirror) == was


def test_an_image_of_before_is_said_so(tree):
    tree.also("images of 4.4")
    assert "is of an earlier version: make start, and run this again" in tree.publish(ok=False)


def test_a_message_may_hold_anything(tree):
    tree.git(tree.swarm, "checkout", "-q", "integration")
    odd = f"Split \x1ehere\x1d and {'e' * 40} \x1fjo@h.example\x1f there"
    (tree.swarm / "c.txt").write_text("c\n")
    tree.git(tree.swarm, "add", "-A")
    tree.git(tree.swarm, "-c", "user.email=swarm-bot@swarm", "commit", "-qm", odd)
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:integration")
    said = tree.publish()
    assert tree.refs()[HERE] == tree.at("integration") and "not the swarm's" not in said


def test_no_tag_goes_along(tree):
    tree.git(tree.tmp, "config", "--global", "push.followTags", "true")
    tree.git(tree.swarm, "tag", "-am", "nine", "v9")
    tree.git(tree.swarm, "push", "-q", "origin", "v9")
    tree.publish()
    assert not [ref for ref in tree.refs() if "tags" in ref]


def test_no_token_is_taken_or_shown(tree):
    token = "ghp_0123456789abcdefghijklmnopqrstuvwxyz"
    tree.local("repos/app", f"{tree.work}\n")
    address = tree.address.replace("://", f"://{token}@")
    tree.git(tree.work, "remote", "add", "origin", address)
    said = tree.publish(ok=False)
    assert "a password or a token in its address" in said and token not in said + tree.calls()
    tree.git(tree.work, "remote", "set-url", "origin", tree.address.replace("://", "://dev@"))
    said = tree.publish()
    assert "dev@" not in said and tree.refs()[HERE]
    tree.git(tree.work, "config", "remote.origin.url", "--upload-pack=touch${IFS}owned@x:y")
    assert "not an address on a server" in tree.publish(ok=False)
    assert not list(tree.tmp.rglob("owned*"))


@pytest.mark.parametrize("address,secret", [
    ("https://me:pw@h/x", 1), ("https://github_pat_11AA@github.com/x/y", 1),
    ("https://glpat-abc@gitlab.com/x/y", 1), (f"https://{'a' * 40}@github.com/x/y", 1),
    ("ssh://git:pw@h/x", 1), ("https://me@dev.azure.com/o/p", 0), ("ssh://git@h/x", 0),
    ("https://h.example:8443/x/a@b.git", 0), ("git@github.com:x/y.git", 0),
])  # fmt: skip
def test_what_is_a_secret_in_an_address(tree, address, secret):
    assert tree.bash(f"secret_in '{address}' && echo 1 || echo 0").strip() == str(secret)
    shown = tree.bash(f"shown '{address}'")
    assert not secret or "@" not in shown


def test_gh_opens_the_pull_request_or_changes_its_text(tree):
    tree.gh("gh in")
    said = tree.publish()
    assert "opened https://h/pull/13; you merge it" in said and "/compare/" not in said
    calls = (tree.stub / "gh.calls").read_text()
    host = tree.host.url.removeprefix("http://")
    assert f"pr create --repo {host}/phc/app --base main --head swarm/integration" in calls
    assert "it may ask" not in calls
    text = tree.local("publish/app.md")
    body = tree.stub / "gh.body"
    assert "- **Add a thing** (task 0a1b2c3d" in text and body.read_text() == text
    body.unlink()
    # one from a fork has a branch of that name too, and the newest is the first
    tree.gh("gh in", "gh fork")
    assert "opened https://h/pull/13" in tree.publish()
    body.unlink()
    tree.gh("gh in", "gh fork", "gh pr")
    (tree.stub / "gh.calls").write_text("")
    assert "pull request #12 says what is new" in tree.publish()
    calls = (tree.stub / "gh.calls").read_text()
    assert "pr edit 12" in calls and "pr create" not in calls and "pr merge" not in calls
    assert "--title The swarm's merged work: 1 task" in calls and body.read_text() == text
    tree.gh("gh in", "gh no", "gh pr")
    said = tree.publish()
    assert "GraphQL: not allowed" in said and "/phc/app/pull/12" in said and "/compare/" not in said


@pytest.mark.parametrize("named", [None, "GH_HOST", "GITHUB_HOST", "deploy/.env"])
def test_a_companys_token_goes_to_the_companys_server_alone(tree, named):
    """gh 2.89 hands GH_ENTERPRISE_TOKEN out for whatever host it is asked about."""
    tree.gh("gh in")
    token = "made-up-token"
    host = tree.host.url.removeprefix("http://")
    tree.env |= {"GH_ENTERPRISE_TOKEN": token}
    if named == "deploy/.env":
        tree.setting((tree.dir / "deploy/.env").read_text() + f"GH_HOST={host}\n")
    elif named:
        tree.env |= {named: host}
    tree.publish()
    assert set((tree.stub / "gh.enterprise").read_text().split()) == {token if named else "none"}
    # and as the password that git sends, which own_git asks gh for
    settings = tree.tmp / "gitconfig"
    text = settings.read_text()
    settings.write_text(text[: text.index('[credential "')])
    (tree.stub / "gh.enterprise").unlink()
    (tree.stub / "gh").write_text(
        GH.replace(
            "|| exit 1\n",
            """|| {
  [ -z "$GH_ENTERPRISE_TOKEN" ] || printf 'username=dev\\npassword=the-login\\n'; exit; }\n""",
            1,
        )
    )
    tree.merged(c_txt="more\n")
    said = tree.publish(ok=bool(named))
    hint = f"if it is for {host}, say so with GH_HOST={host} in deploy/.env"
    assert (hint in said) is not bool(named)
    assert token not in said
    assert (tree.refs()[HERE] == tree.at("integration")) is bool(named)
    if named:
        return
    # it is another server's, or the login was not what was missing
    tree.env |= {"GH_HOST": "git.corp.example"}
    said = tree.publish(ok=False)
    assert "cannot read" in said and "GH_ENTERPRISE_TOKEN" not in said
    del tree.env["GH_HOST"]
    settings.write_text(text)
    hook = f"{tree.src}/hooks/pre-receive"
    with open(hook, "w") as f:
        f.write("#!/bin/sh\necho only release managers push here >&2\nexit 1\n")
    os.chmod(hook, 0o755)
    said = tree.publish(ok=False)
    assert "only release managers" in said and "GH_ENTERPRISE_TOKEN" not in said
    # nor where git reads it by SSH, in which gh has no say
    (tree.stub / "ssh").write_text(
        "#!/bin/sh\necho 'git@x: Permission denied (publickey).' >&2\nexit 255\n"
    )
    (tree.stub / "ssh").chmod(0o755)
    tree.git(tree.tmp, "config", "--global", "url.git@git.corp.example:.insteadOf",
             tree.host.url + "/")  # fmt: skip
    said = tree.publish(ok=False)
    assert "Permission denied" in said and "GH_ENTERPRISE_TOKEN" not in said


@pytest.mark.parametrize("words", [(), ("gh in", "gh no")])
def test_without_ghs_help_the_address_is_printed(tree, words):
    tree.gh(*words)
    said = tree.publish()
    assert "compare/main...swarm/integration?expand=1" in said
    assert ("gh did not do it: GraphQL: not allowed" in said) is bool(words)


def test_the_address_of_a_branch_with_an_odd_name(tree):
    tree.git(tree.src, "branch", "-m", "main", "rel#1&100%")
    tree.git(tree.src, "symbolic-ref", "HEAD", "refs/heads/rel#1&100%")
    assert "/compare/rel%231%26100%25...swarm/integration?expand=1" in tree.publish()


def test_why_the_home_cannot_be_read_is_said(tree):
    tree.host.login = "dev:changed"
    said = tree.publish(ok=False)
    assert "with this machine's own git or gh login (" in said and "uthentication failed" in said
    tree.local("repos/app", "http://127.0.0.1:1/x/y.git\n")
    assert "Failed to connect" in tree.publish(ok=False)
    tree.setting("FORGEJO_REPO=app # make start\n")
    (tree.dir / "deploy/.local/repos/app").unlink()
    assert "has no home" in tree.publish(ok=False)


@pytest.mark.parametrize("address,page", [
    ("https://github.com/x/y.git", "https://github.com/x/y"),
    ("https://me@github.com/x/y/", "https://github.com/x/y"),
    ("git@github.com:x/y.git", "https://github.com/x/y"),
    ("ssh://git@github.com:22/x/y.git", "https://github.com/x/y"),
    ("http://127.0.0.1:81/x/y.git", "http://127.0.0.1:81/x/y"),
    ("https://GitHub.com/x/y", "https://github.com/x/y"),
    ("git@github.com-work:x/y.git", "https://github.com/x/y"),  # Host aliases in ~/.ssh/config
    ("git@work:x/y.git", "https://github.com/x/y"),
    ("ssh://git@ssh.github.com:443/x/y.git", "https://github.com/x/y"),
    ("git@nowhere:x/y.git", ""),
])  # fmt: skip
def test_the_page_of_an_address(tree, address, page):
    ssh = tree.stub / "ssh"
    ssh.write_text('#!/bin/bash\n[ "$1 $2" = "-G --" ] || exit 1\ncase "$3" in *work) echo '
                   '"hostname github.com" ;; *) echo "hostname $3" ;; esac\n')  # fmt: skip
    ssh.chmod(0o755)
    assert tree.bash(f"web_of '{address}'").strip() == page


# --- scripts/swarm_publish.py ----------------------------------------------------------------


def entry(number=3, title="Add a thing", task=True, review="gates green (full 9 s)", **row):
    pull = {"number": number, "title": title, "merged_at": f"2026-12-29T10:00:{number:02}Z",
            "head": {"ref": f"feature/{number}"}, "merge_commit_sha": f"{number}" * 40}  # fmt: skip
    row = {"task_id": f"0a1b2c3d-{number}", "ext_id": "forgejo:swarm/app#3", "repair_cycles": 1,
           "first_pass_green": False, "changed_files": 2, "changed_lines": 30,
           "gate_stage1_ms": 900, "gate_types_ms": None, "gate_stage2_ms": 9100} | row  # fmt: skip
    return pull, row if task else None, review


def test_the_text_goes_task_by_task_with_each_gate_summary():
    from scripts.swarm_publish import text

    said = text("phc/app", [entry(), entry(4, "By hand", task=False, review="")])
    title, _, body = said.partition("\n\n")
    assert title == "The swarm's merged work: 1 task"
    assert ("- **Add a thing** (task 0a1b2c3d, 2026-12-29)\n  - checks: gates green (full 9 s); "
            "in the agent's own gate the first try was red (fast 1 s, full 9 s), 1 repair(s); "
            "2 file(s), 30 line(s)\n") in body  # fmt: skip
    assert "- **By hand** (no task, 2026-12-29)\n  - checks: no summary was kept" in body
    for who, by in (("swarm-admin", "a human"), ("swarm-checker", "the local check")):
        pull = entry()[0] | {"merged_by": {"login": who}}
        assert f"(no task, merged by {by}, 2026-12-29)" in text("x/y", [(pull, None, "")])
    assert "Closes" not in body


def test_an_issue_of_the_home_is_closed_by_it_and_no_other():
    from scripts.swarm_publish import text

    said = text("PHC/app", [entry(ext_id="github:phc/App#12"), entry(4, ext_id="github:phc/b#13"),
                            entry(5, ext_id=None)])  # fmt: skip
    assert said.count("Closes #") == 1 and "\nCloses #12\n" in said


@pytest.mark.parametrize("title", [
    "Fixes #12 for @octocat, closes https://github.com/x/y/issues/3 <b>`x`</b>",
    "closes GH-12", "fixes gh-12", "closes HTTPS://github.com/x/y/issues/3", "ftp://h/x",
    "see www.evil.example/x", "&commat;octocat &num;12 &#35;12", "a\u202eb \x1b[31m", "x/y#3 !7",
    "a_https://github.com/x/y/issues/3", "_www.evil.example", "a_www.evil.example b_GH-12",
    "c_@octocat d_#3", "\u4fee\u590dhttps://github.com/x/y/issues/3", "7www.evil.example",
])  # fmt: skip
def test_a_title_calls_nobody_and_closes_nothing(title):
    import re

    from scripts.plain_text import plain

    said = plain(title)
    assert not re.search(r"[@#!]\w|gh-\d|https?:|ftp:|www\.|&(?!amp;)|[<`\x1b\u202e]", said, re.I)
    assert said  # and what it says can still be read


@pytest.mark.parametrize("title, said", [
    ("Add is_even to my_module.py", "Add is_even to my_module.py"), ("a__b", "a__b"),
    ("Mend __init__.py", r"Mend \_\_init\_\_.py"), ("_so_ (_x_)", r"\_so\_ (\_x\_)"),
    ("*a_b* [c_d](e_)", r"a_b c_d (e\_)"), (r"\_a", r"\_a"), ("HIGH-5", "HIGH-5"),
    ("a@-a_b.co", "a@\u200b-a_b.co"), ("~~_x~~ ~/y", r"\_x ~/y"),
    ("x" * 98 + "__y", "x" * 98 + r"\_…"),
])  # fmt: skip
def test_a_name_keeps_its_underscores_and_no_mark_stays(title, said):
    from scripts.plain_text import plain

    assert plain(title) == said


def test_what_means_something_only_here_stays_here():
    from scripts.swarm_publish import text

    title = "See http://forgejo:3000/swarm/app/issues/3 with ghp_0123456789abcdef, not localhost"
    said = text("x/y", [entry(title=title, review="gates red: hvs.CAESIJ0123456789")])
    assert "forgejo" not in said.split("`.forgejo")[0] and "ghp" not in said and "hvs" not in said
    assert "(an address here) with (a token), not localhost" in said


def test_a_message_that_closes_something_there_is_named():
    from scripts.swarm_publish import Commit, closing_words, text

    lines = closing_words([Commit(sha * 40, [], "x@swarm", message) for sha, message in [
        ("a", "Merge pull request 'Fixes #12: thanks' (#3) from feature/x\n\nresolves: x/y#4"),
        ("b", "prefixes #5, a fix for #6, @octocat"), ("c", "")]])  # fmt: skip
    assert [x.replace("\u200b", "") for x in lines] == [
        "- in the message of aaaaaaaaa: Fixes #12",
        "- in the message of aaaaaaaaa: resolves: x/y#4"]  # fmt: skip
    others = [Commit("e" * 40, [], "jo@h", "Fixes #7 @octocat\n\nmore")] * 25
    said = text("x/y", [entry()], lines, others)
    assert lines[0] in said and "#12" not in said and "25 commit(s) that were on no branch" in said
    assert "- eeeeeeeee Fixes" in said and "#7" not in said and "- and 5 more" in said
    assert len(closing_words([Commit("d" * 40, [], "", "fixes #1 " * 99)])) == 21


def test_a_long_list_ends_and_closes_every_issue():
    from scripts.swarm_publish import MOST, text

    said = text("x/y", [entry(n, title="t" * 300, ext_id=f"github:x/y#{n}") for n in range(200)])
    assert f"- {200 - MOST} more, before these\n- **" in said and len(said) < 60000
    assert said.count("- **") == MOST and "(task 0a1b2c3d, 2026-12-29)" in said
    assert [x for x in said.splitlines() if x.startswith("Closes")] == [
        f"Closes #{n}" for n in range(200)]  # fmt: skip


def test_a_task_counts_once_and_what_was_taken_back_closes_nothing():
    from scripts.swarm_publish import Commit, text
    from scripts.swarm_publish import taken_back as of_known

    def taken_back(commits):
        return of_known({c.sha: c for c in commits})

    twice = [entry(n, ext_id="github:x/y#12", task_id="one") for n in (3, 4)]
    back = entry(5, "Gone", ext_id="github:x/y#13", task_id="two")
    said = text("x/y", [*twice, back], undone={back[0]["merge_commit_sha"]})
    assert said.startswith("The swarm's merged work: 2 tasks\n")
    assert said.count("Closes #") == 1 and "Closes #12" in said
    assert "- **Gone** (task two, 2026-12-29, taken back later)" in said

    def commit(sha, message=""):
        return Commit(sha * 40, [], "", message)

    def revert(sha, of):
        return commit(sha, f'Revert "x"\n\nThis reverts commit {of * 40}, reversing\nchanges.')

    assert taken_back([commit("a"), revert("b", "a")]) == {"a" * 40}
    assert taken_back([commit("a"), revert("b", "a"), revert("c", "b")]) == {"b" * 40}
    assert taken_back([revert("a", "b"), revert("b", "a")]) is not None  # nobody's, but it ends
    # the button on a commit's page, in Forgejo
    button = commit("b", f"revert {'a' * 40}\n\nrevert Merge pull request 'x' (#3)")
    assert taken_back([commit("a"), button]) == {"a" * 40}
    # it writes the whole message of the other below, with whom that one had taken back
    again = commit("c", f"revert {'b' * 40}\n\nrevert Revert \"x\"\n\n"
                        f"This reverts commit {'a' * 40}.\n")  # fmt: skip
    assert taken_back([commit("a"), revert("b", "a"), again]) == {"b" * 40}
    # and what it writes where its summary was cleared
    assert taken_back([commit("a"), commit("b", f"Revert: {'a' * 40}")]) == {"a" * 40}


def test_work_is_taken_back_commit_by_commit_too():
    from scripts.swarm_publish import Commit, text, undone_merges

    def known(*back):
        """Two commits, a merge that brought them, and what undoes some of them."""
        made = [Commit("0" * 40, [], "", ""), Commit("1" * 40, ["0" * 40], "", ""),
                Commit("2" * 40, ["1" * 40], "", ""),
                Commit("3" * 40, ["0" * 40, "2" * 40], "", "Merge"),
                Commit("4" * 40, ["3" * 40], "", "Squashed")]  # fmt: skip
        made += [Commit(f"{n + 5}" * 40, [], "", f"This reverts commit {of * 40}.")
                 for n, of in enumerate(back)]  # fmt: skip
        return {c.sha: c for c in made}

    merge, squashed = "3" * 40, "4" * 40
    both = [merge, squashed]
    assert undone_merges(known(), both) == (set(), set())
    assert undone_merges(known("1", "2"), both) == ({merge}, set())
    assert undone_merges(known("1"), both) == (set(), {merge})
    assert undone_merges(known("3"), both) == ({merge}, set())
    assert undone_merges(known("4"), both) == ({squashed}, set())
    assert undone_merges(known("1", "5"), both) == (set(), set())  # taken back, and that too
    # a revert that came by a merge of its own, which a human took back in its turn: the work
    # is there again
    again = known("1", "2") | {c.sha: c for c in (
        Commit("7" * 40, ["4" * 40, "6" * 40], "", "Merge the reverts"),
        Commit("8" * 40, ["7" * 40], "", f"revert {'7' * 40}\n\nMerge the reverts"))}  # fmt: skip
    again["5" * 40].parents, again["6" * 40].parents = ["4" * 40], ["5" * 40]
    assert undone_merges(again, both) == (set(), set())
    del again["8" * 40]
    assert undone_merges(again, both) == ({merge}, set())
    # what a task's own branch tried and took back is not work that was taken back later
    undoes = f"This reverts commit {'1' * 40}."
    tried = known() | {"2" * 40: Commit("2" * 40, ["1" * 40], "", undoes),
                       "a" * 40: Commit("a" * 40, ["2" * 40], "", "the way that worked"),
                       merge: Commit(merge, ["0" * 40, "a" * 40], "", "Merge")}  # fmt: skip
    assert undone_merges(tried, both) == (set(), set())
    tried["b" * 40] = Commit("b" * 40, ["4" * 40], "", f"This reverts commit {'a' * 40}.")
    assert undone_merges(tried, both) == ({merge}, set())  # and that was all it brought
    # it took a commit back and that too, and later somebody takes the last of these back
    text_of = "This reverts commit {}.".format
    again = known() | {"2" * 40: Commit("2" * 40, ["1" * 40], "", undoes),
                       "a" * 40: Commit("a" * 40, ["2" * 40], "", text_of("2" * 40)),
                       merge: Commit(merge, ["0" * 40, "a" * 40], "", "Merge")}  # fmt: skip
    assert undone_merges(again, both) == (set(), set())
    again["b" * 40] = Commit("b" * 40, ["4" * 40], "", text_of("a" * 40))
    assert undone_merges(again, both) == ({merge}, set())
    said = text("x/y", [entry(ext_id="github:x/y#12")], partly={merge})
    assert "2026-12-29, partly taken back later)" in said and "Closes" not in said


@pytest.mark.parametrize("text,gone", [
    ("http://for\u200bgejo:3000/x", "3000"), ("gh\u200bp_0123456789abcdef", "0123"),
    ("https://me:hunter2pw@h.example/x.git", "hunter2pw"), ("http://openbao:8200/v1", "8200"),
    ("http://192.168.1.7:3000/x", "192"), ("http://10.0.0.7/x", "10.0"),
    ("postgres:5432", "5432"), ("nats://nats/x", "nats"), ("172.18.0.3", "172"),
    ("http://forgejo.swarm.svc/x", "forgejo"), ("//postgres-0.db.local", "postgres"),
    ("valkey://valkey-primary:6379", "valkey"), ("http://nats.internal/", "nats"),
    ("sk-ant-0123456789", "0123"), ("AKIA0123456789ABCDEF", "AKIA"), ("hvs.CAESIJ01234567", "CAES"),
])  # fmt: skip
def test_what_does_not_leave(text, gone):
    from scripts.plain_text import outside

    assert gone not in outside(f"see {text} there") and "there" in outside(f"see {text} there")
    for kept in ("version 10.2, task-12 of 1.2.3.4 in 2026", "Upgrade next to 10.2.3",
                 "Bump postgres:16 to postgres:17 in compose", "Pin nats:2.10 and valkey:8",
                 "Move db/postgres/init.sql", "Rename src/ollama/client.py",
                 "Bump redis@10.1.0", "See https://nats.io/docs/ for the client",
                 "Link to https://ollama.com/library/llama3", "//postgres-exporter/x",
                 "https://nats.locality.example", "https://ollama.com:443/x"):  # fmt: skip
        assert outside(kept) == kept


async def test_only_what_is_new_there_is_listed(monkeypatch, capsys):
    import io

    from scripts import swarm_publish

    m2, m3, m4, theirs, early = (str(n) * 40 for n in (2, 3, 4, 8, 9))
    pulls = [entry(n)[0] for n in (1, 2, 3, 4)]  # the list does not say who merged them
    # a branch that is deleted: Forgejo names it in the label alone
    pulls[1]["head"] = {"ref": "refs/pull/2/head", "label": "feature/2"}
    pulls[2]["head"] = {"ref": "refs/pull/3/head", "label": "sync/integration"}
    rows = {"feature/2": entry(2)[1]}

    class Conn:
        async def fetchrow(self, sql, ref):
            return rows.get(ref)

        async def close(self):
            pass

    class Forgejo:
        def get(self, path):
            if path == "/pulls/4":
                return pulls[3] | {"merged_by": {"login": "swarm-checker"}}
            if path == "/pulls/4/reviews":
                return []
            assert path == "/pulls/2/reviews"
            checker = {"user": {"login": "swarm-checker"}, "state": "APPROVED"}
            return [checker | {"id": 5, "body": "gates green (x)\nmore"},
                    checker | {"id": 1, "state": "REQUEST_CHANGES", "body": "gates red"},
                    checker | {"id": 6, "body": "taken back", "dismissed": True},
                    checker | {"id": 8, "state": "COMMENT", "body": "by the way"},
                    {"id": 7, "user": {"login": "jo"}, "state": "APPROVED",
                     "body": "fine for customer Acme"}]  # fmt: skip

    async def connect(_):
        return Conn()

    monkeypatch.setattr(swarm_publish, "Forgejo", Forgejo)
    monkeypatch.setattr(swarm_publish, "merged_pulls", lambda _: pulls)
    monkeypatch.setattr(swarm_publish.asyncpg, "connect", connect)
    jo, ours = "jo@h.example", "swarm-bot@swarm"
    commits = [
        f"{m2} {early} {theirs}\x1f{jo}\x1fMerge",
        f"{m4} {m3}\x1fswarm-admin@swarm.local\x1f",
        f"{m3} {m2}\x1fswarm-admin@swarm.local\x1f",
        f"{theirs} \x1f{ours}\x1ffixes #8 \xff",
        f"{early} \x1f{jo}\x1fFixes #9",
    ]
    lists = [f"{early}\n{m2}\n", f"{early}\n", "", "".join(f"{c}\n\0" for c in commits)]
    given = "\x1d".join(lists)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(buffer=io.BytesIO(given.encode("latin-1"))))
    assert await swarm_publish.main("phc/app") == 0
    said = capsys.readouterr().out
    # a commit from before that merge, by somebody else; what the merge brought is the swarm's
    assert said.split("\n")[:3] == ["1", f"{early[:9]} Fixes #\u200b9",
                                    "The swarm's merged work: 1 task"]  # fmt: skip
    assert said.count("- **") == 2 and "gates green (x); in the agent" in said
    assert "(no task, merged by the local check, 2026-12-29)" in said
    assert "(task 0a1b2c3d" in said and f"- in the message of {theirs[:9]}: fixes" in said
    assert "of customer Acme" not in said and f"in the message of {early[:9]}" not in said
