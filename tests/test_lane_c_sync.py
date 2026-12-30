"""Lane C, C2: a private address read with the developer's own login, and `make sync`.
The git part is real: the copy and the source are repositories, the source behind a
server that asks for a login (tests/git_host.py). What Forgejo itself does is played by
the stub; scripts/forgejo_sync.py has its own tests below, and the whole a proof on a
running swarm (docs/loop/lane-c/proofs/)."""

import json
import os
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from scripts.forgejo_admin import DEFINES
from tests import git_host
from tests.test_lane_c_commands import EXTRA, Several
from tests.test_p1_commands import DOCKER
from tests.test_p1_commands import SPINE as BARE

FORGEJO = r"""
  run*test\ -f\ scripts/*) ! grep -qx "images of 4.4" "$STUB/state"; exit ;;
  run*forgejo_sync.py*)
    while [ "${1##*/}" != forgejo_sync.py ]; do shift; done
    unset GIT_CONFIG_COUNT # it is no command of this shell's
    what="$2"; shift 2; read -r token; [ "$token" = s3cret-value ] || exit 9
    copy="$STUB/../forgejo/swarm/app.git"
    case "$what" in
      main) cat > "$STUB/main.text"; git -C "$copy" merge-base --is-ancestor main "$2" || exit 1
        git -C "$copy" update-ref refs/heads/main "$2"
        git -C "$copy" update-ref -d "refs/heads/$1" ;;
      offer) cat > "$STUB/offer.text"; ! grep -qx "no answer" "$STUB/state" || exit 1; echo 7 ;;
      wait) end="$(sed -n 1p "$STUB/ends" 2> /dev/null)"
        if [ -e "$STUB/ends" ]; then
          sed 1d "$STUB/ends" > "$STUB/e"; mv "$STUB/e" "$STUB/ends"; fi
        case "${end:=merged}" in
          merged) git -C "$copy" merge-base --is-ancestor integration "$2" || exit 1
            git -C "$copy" update-ref refs/heads/integration "$2"
            git -C "$copy" update-ref -d refs/heads/sync/integration ;;
          claimed) end=merged ;;
          moved*) "$STUB/moves" "$copy" ;;
        esac; echo "$end" ;;
      verdict) cat "$STUB/verdict" 2> /dev/null || echo none ;;
      quiet) ! grep -qx "never quiet" "$STUB/state"; exit ;;
      human) cat > "$STUB/issue.text"; echo 9 ;;
      images) grep -E '(uv.lock|checks.toml)$' || true ;;
    esac; exit 0 ;;
  run*new_task*) ;;
"""


GATES = ("actions-runner", "gate-checker", "gate-sandbox")
SPINE = BARE + "".join(f"up {part}\n" for part in GATES)


class Sourced(Several):
    """`app`, copied from `the source`: an address on the server that stands in for GitHub."""

    def __init__(self, tmp, host):
        super().__init__(tmp)
        for name in ("source_lib", "sync"):
            shutil.copy2(f"{ROOT}/scripts/{name}.sh", self.dir / "scripts")
        docker = DOCKER.replace('case "$*" in\n', 'case "$*" in' + FORGEJO + EXTRA, 1)
        (self.stub / "docker").write_text(docker)
        (self.dir / "scripts/target_build.sh").write_text(
            '#!/bin/bash\necho "build $TARGET_BRANCH $TARGET_COMMIT" >> "$STUB/calls"\n'
            'grep -qx "no build" "$STUB/state" && exit 1; exit 0\n')  # fmt: skip
        self.host, self.src = host, git_host.make(host.root, "phc/app")
        self.copy = git_host.make(str(tmp / "forgejo"), "swarm/app")
        with open(tmp / "gitconfig", "a") as f:
            f.write(f'[init]\ndefaultBranch = main\n[url "{tmp}/forgejo/"]\n'
                    "insteadOf = http://localhost:3000/\n")  # fmt: skip
        self.address = f"{host.url}/phc/app.git"
        self.work = self.repo("app")  # a developer's checkout
        self.git(self.work, "branch", "-M", "main")
        self.setting("FORGEJO_REPO=app # make start\nAGENT_IMAGE=swarm-target-app:dev\n")
        self.local("repos/app", self.address + "\n")
        self.state(SPINE)

    def commit(self, where, by="dev@example.invalid", **files):
        """Files by name (`__` is a slash, `_` a dot); None takes one away."""
        for name, text in files.items():
            path = where / name.replace("__", "/").replace("_", ".")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink() if text is None else path.write_text(text)
        self.git(where, "add", "-Af")
        self.git(where, "-c", f"user.email={by}", "commit", "-qm", "change " + " ".join(files),
                 "--allow-empty")  # fmt: skip
        return self.git(where, "rev-parse", "HEAD")

    def there(self, **more):
        """The copy as `make add-repo` makes it, and the source at the same commit."""
        self.git(self.work, "push", "-q", self.src, "main")
        self.git(self.work, "push", "-q", self.copy, "main")
        self.local("source-at/app", self.at("HEAD", str(self.work)) + "\n")
        self.swarm = self.tmp / "swarm-work"
        self.git(self.tmp, "clone", "-q", self.copy, str(self.swarm))
        self.git(self.swarm, "checkout", "-qb", "integration")
        self.merged(**{"_swarm__checks_toml": "# Proposed by the swarm from x\n",
                       "_forgejo__workflows__swarm-gates_yaml": "the check\n"}, **more)  # fmt: skip

    def merged(self, **files):
        """Work the swarm merged into integration."""
        self.git(self.swarm, "fetch", "-q")
        if self.at("integration"):
            self.git(self.swarm, "reset", "-q", "--hard", "origin/integration")
        sha = self.commit(self.swarm, by="swarm-bot@swarm", **files)
        self.git(self.swarm, "push", "-q", "origin", "HEAD:integration")
        return sha

    def source(self, **files):
        sha = self.commit(self.work, **files)
        self.git(self.work, "push", "-q", self.src, "HEAD:main")
        return sha

    def rewritten(self, onto, **files):
        """The source's history is written anew from <onto> on, and pushed by force."""
        self.git(self.work, "reset", "-q", "--hard", onto)
        sha = self.commit(self.work, **files) if files else self.at("HEAD", str(self.work))
        self.git(self.work, "push", "-qf", self.src, "HEAD:main")
        return sha

    def human(self, branch, **files):
        """What the issue says to do about a conflict: the commands it prints, in order."""
        text = (self.stub / "issue.text").read_text()
        lines = [x.strip() for x in text.splitlines() if x.startswith("    ")]
        assert "#" not in "".join(lines)  # zsh, a Mac's shell, takes it for a word
        clone, checkout, merge, push, _, again = lines
        where = self.tmp / f"by-hand-{len(list(self.tmp.iterdir()))}"
        where.mkdir()

        def run(command, folder):
            r = subprocess.run(["bash", "-c", command], cwd=folder, env=self.env, text=True,
                               capture_output=True)  # fmt: skip
            assert r.returncode == 0, r.stdout + r.stderr

        run(clone.split(" && ")[0], where)
        [repo] = where.iterdir()
        assert clone.split(" && ")[1] == f"cd {repo.name}"
        run(checkout, repo)
        run(f"{merge} || true", repo)
        sha = self.commit(repo, **files)
        run(push, repo)
        assert again == f"make sync REPO=app SETTLED={branch}:<commit>"
        return sha

    def at(self, ref, where=None):
        out = subprocess.run(["git", "-C", where or self.copy, "rev-parse", "-q", "--verify", ref],
                             env=self.env, capture_output=True, text=True)  # fmt: skip
        return out.stdout.strip()

    def branches(self):
        return self.git(
            self.copy, "for-each-ref", "--format=%(refname:strip=2)", "refs/heads"
        ).split()

    def text(self, ref, path):
        return self.git(self.copy, "show", f"{ref}:{path}")

    def has(self, ref, *commits):
        return all(subprocess.run(["git", "-C", self.copy, "merge-base", "--is-ancestor", c, ref],
                                  env=self.env).returncode == 0 for c in commits)  # fmt: skip

    def sync(self, *args, ok=True):
        r = self.make("sync", "REPO=app", *args)
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        assert "s3cret-value" not in self.calls() + r.stdout + r.stderr
        return r.stdout + r.stderr

    def moves(self, what=""):
        """What happens where the stub's `wait` says `moved`: integration goes on, or <what>."""
        path = self.stub / "moves"
        path.write_text("#!/bin/bash\n" + (what or (
            'git -C "$1" update-ref refs/heads/integration "$(git -C "$1" '
            'commit-tree -p integration -m more integration^{tree})"')) + "\n")  # fmt: skip
        path.chmod(0o755)

    def builds(self):
        return [c.split()[1:] for c in self.calls().splitlines() if c.startswith("build ")]

    def login(self, how="git"):
        """This machine's own login: a credential helper of git's, or gh's."""
        helper = self.tmp / "helper"
        helper.write_text(
            '#!/bin/bash\necho "$0 $*" >> "$STUB/logins"\n'
            '[ "${!#}" = get ] && printf "username=dev\\npassword=the-login\\n"\n'
        )
        helper.chmod(0o755)
        if how == "git":
            with open(self.tmp / "gitconfig", "a") as f:
                f.write(f'[credential "{self.host.url}"]\nhelper = {helper}\n')
        else:
            helper.rename(self.stub / "gh")


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def host(tmp_path):
    with git_host.Host(str(tmp_path / "github")) as running:
        yield running


@pytest.fixture
def tree(tmp_path, host):
    tree = Sourced(tmp_path, host)
    tree.there()
    tree.login()
    return tree


# --- the developer's own login ---------------------------------------------------------------


@pytest.mark.parametrize("how", ["git", "gh"])
def test_a_private_address_is_read_with_the_login_that_is_there(tmp_path, host, how):
    tree = Sourced(tmp_path, host)
    tree.git(tree.work, "push", "-q", tree.src, "main")
    said = tree.refused("add-repo", f"SRC={tree.address}", "NAME=new")
    assert "cannot read" in said and "gh auth login" in said and "Clone it yourself" in said
    tree.login(how)
    said = tree.refused("add-repo", f"SRC={tree.address}", "NAME=new")
    assert "no checks were found in new" in said  # it was read; the stub knows no checks
    asked = (tree.stub / "logins").read_text().splitlines()
    assert asked and all(line.split()[-1] in ("get", "store") for line in asked)
    if how == "gh":
        assert {" ".join(x.split()[1:3]) for x in asked} == {"auth git-credential"}
    # nothing of it stays: not in the swarm's folder, not in a call of the runtime
    found = subprocess.run(["grep", "-rl", "the-login", str(tree.dir), str(tree.stub / "calls")],
                           capture_output=True, text=True).stdout  # fmt: skip
    assert found == ""


def test_a_public_one_is_read_without_a_login(tmp_path, host):
    tree = Sourced(tmp_path, host)
    git_host.make(host.root, "phc/open", public=True)
    tree.git(tree.work, "push", "-q", f"{host.root}/phc/open.git", "main")
    tree.login()
    said = tree.refused("add-repo", f"SRC={host.url}/phc/open.git")
    assert "no checks were found in open" in said and not (tree.stub / "logins").exists()
    assert not any(login for _, _, login in host.seen)


def test_what_is_an_address(tree):
    for address in (
        "https://github.com/x/y",
        "http://h/x",
        "ssh://git@h/x",
        "git@github.com:x/y.git",
    ):
        tree.bash(f"is_address '{address}'")
    (tree.dir / "a@b:c").mkdir()
    for other in ("/tmp", "x", "file:///x", "git://h/x", "ext::sh -c x", "a@b:c"):
        assert tree.bash(f"is_address '{other}' || echo no").strip() == "no", other
    said = tree.refused("add-repo", "SRC=ssh://me:pw@example.invalid/x")
    assert "user or a password" in said


def test_ssh_never_asks(tree):
    NEVER = "-o BatchMode=yes -o ConnectTimeout=30"
    assert tree.bash("ssh_command").strip() == f"ssh {NEVER}"
    tree.git(tree.tmp, "config", "--global", "core.sshCommand", "/usr/bin/ssh -i ~/.ssh/work")
    assert tree.bash("ssh_command").strip() == f"/usr/bin/ssh -i ~/.ssh/work {NEVER}"
    tree.git(tree.tmp, "config", "--global", "core.sshCommand", "plink")
    assert tree.bash("ssh_command").strip() == "plink"


def test_a_folder_notes_the_branch_that_is_checked_out(tree):
    tree.git(tree.work, "checkout", "-qb", "trunk")
    tree.bash(f"note_source x '{tree.work}'")
    assert (tree.local("repos/x"), tree.local("branch/x")) == (f"{tree.work}\n", "trunk\n")
    tree.git(tree.work, "checkout", "-q", "main")
    tree.bash(f"note_source x '{tree.work}'")  # added again: it follows what it followed
    assert tree.local("branch/x") == "trunk\n"
    tree.bash(f"note_source y '{tree.address}'")
    assert tree.local("branch/y") is None


def test_the_login_of_gh_is_tried_without_gits_own(tmp_path, host):
    """One that git keeps and the server takes no more is asked first for ever otherwise."""
    tree = Sourced(tmp_path, host)
    tree.git(tree.work, "push", "-q", tree.src, "main")
    old = tmp_path / "old"
    old.write_text('#!/bin/bash\n[ "$1" = get ] && printf "username=dev\\npassword=old\\n"\n')
    old.chmod(0o755)
    tree.git(tree.tmp, "config", "--global", "credential.helper", str(old))
    tree.login("gh")
    assert "no checks were found in new" in tree.refused(
        "add-repo", f"SRC={tree.address}", "NAME=new")  # fmt: skip


def test_nobody_is_asked_and_no_server_is_waited_for_for_ever(tmp_path, host):
    tree = Sourced(tmp_path, host)
    asks = tmp_path / "asks"
    asks.write_text('#!/bin/bash\ntouch "$STUB/asked"\necho x\n')
    asks.chmod(0o755)
    tree.env |= {"GIT_ASKPASS": str(asks), "SSH_ASKPASS": str(asks)}
    assert "cannot read" in tree.refused("add-repo", f"SRC={tree.address}", "NAME=new")
    assert not (tree.stub / "asked").exists()
    show = "git() { env | grep ^GIT_HTTP; }; as_checkout() { git; }; own_git http://h/x"
    limits = {"GIT_HTTP_LOW_SPEED_LIMIT=1", "GIT_HTTP_LOW_SPEED_TIME=300"}
    assert limits <= set(tree.bash(show).split())


@pytest.mark.parametrize("said_in", ["a file", "the shell"])
def test_no_hook_or_signature_of_this_machine(tree, said_in):
    """core.hooksPath and commit.gpgsign of a developer, in what is done to the copy."""
    hooks = tree.tmp / "hooks"
    hooks.mkdir()
    for name in ("pre-push", "post-checkout", "pre-commit", "commit-msg", "post-merge",
                 "prepare-commit-msg", "pre-merge-commit", "reference-transaction"):  # fmt: skip
        (hooks / name).write_text('#!/bin/bash\necho "$0" >> "$STUB/hooks"\nexit 1\n')
        (hooks / name).chmod(0o755)
    tree.merged(b_txt="the swarm's\n")
    tree.source(a_txt="new\n")
    if said_in == "a file":
        tree.git(tree.tmp, "config", "--global", "core.hooksPath", str(hooks))
    for key, value in (("commit.gpgSign", "true"), ("gpg.program", "/bin/false"),
                       ("merge.verifySignatures", "true")):  # fmt: skip
        tree.git(tree.tmp, "config", "--global", key, value)
    for server in (tree.copy, tree.src):  # which are other machines, with settings of their own
        tree.git(server, "config", "core.hooksPath", f"{server}/hooks")
    if said_in == "the shell":
        tree.env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                     "GIT_CONFIG_VALUE_0": str(hooks)}  # fmt: skip
    tree.sync()
    assert "no checks were found in new" in tree.refused(
        "add-repo", f"SRC={tree.address}", "NAME=new")  # fmt: skip
    assert not (tree.stub / "hooks").exists()


def test_a_login_goes_where_the_source_is_read(tree, tmp_path):
    """A rule of git's that asks for the remotes sends add-repo's clone to the company's server,
    and `make sync` with it: gh's token for that one is given to no other."""
    (tmp_path / "corp").mkdir()
    with git_host.Host(str(tmp_path / "corp"), login="dev:corps") as corp:
        mirror = git_host.make(corp.root, "phc/app")
        there = tree.source(a_txt="new\n")
        tree.git(tree.work, "push", "-q", mirror, "HEAD:main")
        settings = tmp_path / "gitconfig"
        text = settings.read_text()
        settings.write_text(text[: text.index('[credential "')])
        tree.git(tree.tmp, "config", "--file", str(tmp_path / "rule"),
                 f"url.{corp.url}/.insteadOf", f"{tree.host.url}/")  # fmt: skip
        tree.git(tree.tmp, "config", "--global",
                 f"includeIf.hasconfig:remote.*.url:{tree.host.url}/**.path",
                 str(tmp_path / "rule"))  # fmt: skip
        (tree.stub / "gh").write_text(
            '#!/bin/bash\n[ "${!#}" = get ] && [ -n "$GH_ENTERPRISE_TOKEN" ] '
            '&& printf "username=dev\\npassword=corps\\n"\n')  # fmt: skip
        (tree.stub / "gh").chmod(0o755)
        tree.env |= {"GH_ENTERPRISE_TOKEN": "made-up", "GH_HOST": corp.url.partition("://")[2]}
        tree.sync("BRANCH=main")
        assert tree.has("main", there) and any(login for _, _, login in corp.seen)
        assert not tree.host.seen


# --- make sync ----------------------------------------------------------------------------------


def test_new_commits_arrive_and_the_swarms_work_stays(tree):
    mine = tree.merged(b_txt="the swarm's\n")
    theirs = tree.source(a_txt="new\n", c_txt="c\n")
    said = tree.sync()
    assert tree.at("main") == theirs and "main has the 1 new commit(s)" in said
    assert tree.has("integration", mine, theirs) and "merged into integration" in said
    assert tree.text("integration", "b.txt") == "the swarm's"
    assert tree.text("integration", "a.txt") == "new"
    # what was merged is what was checked: the commit that `wait` was given
    [waited] = [c for c in tree.calls().splitlines() if "forgejo_sync.py wait 7 " in c]
    assert waited.split()[-3] == tree.at("integration")
    assert tree.local("base/app") == f"green {tree.at('integration')}\n"
    assert "change a_txt c_txt" in (tree.stub / "offer.text").read_text()
    assert "build" not in tree.calls()  # its image stands on nothing that changed
    before = tree.at("integration")
    said = tree.sync()
    assert "main has every commit" in said and "nothing to do" in said
    assert tree.at("integration") == before
    assert "forgejo_sync.py settled sync-" in tree.calls()


def test_the_source_is_only_read(tree):
    tree.merged(b_txt="the swarm's\n")
    tree.source(a_txt="new\n")
    refs = tree.git(tree.src, "for-each-ref")
    tree.sync()
    assert tree.git(tree.src, "for-each-ref") == refs
    assert not any("receive-pack" in path for _, path, _ in tree.host.seen)


def test_a_conflict_stops_with_an_issue_and_goes_on_when_it_is_settled(tree):
    tree.merged(a_txt="the swarm's\n")
    before, theirs = tree.at("integration"), tree.source(a_txt="the source's\n")
    said = tree.sync(ok=False)
    assert "conflict with integration in: a.txt" in said and "issue #9 needs you" in said
    assert (tree.at("main"), tree.at("integration")) == (theirs, before)
    assert not tree.at("sync/integration") and "forgejo_sync.py wait" not in tree.calls()
    assert "- `a.txt`" in (tree.stub / "issue.text").read_text()
    # one issue for a conflict, whatever the commit
    assert "forgejo_sync.py human sync-integration-conflict " in tree.calls()
    # as the issue says; nothing of the source's home is asked for by it
    before = len(tree.host.seen)
    mine = tree.human("integration", a_txt="both\n")
    assert len(tree.host.seen) == before
    more = tree.merged(d_txt="merged meanwhile\n")
    assert "conflict with integration" in tree.sync(ok=False)  # it was not named: nobody's
    assert "merged into integration" in tree.sync(f"SETTLED=integration:{mine}")
    assert tree.text("integration", "a.txt") == "both"
    assert tree.has("integration", theirs, more, mine)
    assert not tree.git(tree.copy, "for-each-ref", "refs/heads/sync", "refs/heads/settle")


def test_a_branch_that_somebody_pushed_is_not_what_is_checked(tree):
    """The bot may push to the copy: a sync/integration that is not this very merge, with
    whatever its name, is written over."""
    theirs = tree.source(a_txt="new\n")
    tree.git(tree.swarm, "fetch", "-q")
    tree.git(tree.swarm, "checkout", "-qb", "evil", "origin/integration")
    evil = tree.commit(tree.swarm, evil_txt="x\n")
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:sync/integration", "HEAD:settle/integration")
    (tree.stub / "verdict").write_text("green\n")
    assert "did not put there" not in tree.sync()  # nothing to say: it has a branch
    assert tree.has("integration", theirs) and not tree.has("integration", evil)
    assert tree.at("settle/integration") == evil  # whose work is not in: left alone


def test_an_offer_whose_commits_came_another_way_is_tidied_up(tree):
    """The copy's own hook keeps the branch until what it has is where it was to go."""
    hook = os.path.join(tree.copy, "hooks", "reference-transaction")
    shutil.copy2(f"{ROOT}/deploy/forgejo/reference-transaction-swarm-human.sh", hook)
    os.chmod(hook, 0o755)
    theirs = tree.source(a_txt="new\n")
    (tree.stub / "ends").write_text("red gates red: full\n")
    tree.sync(ok=False)
    offered = tree.at("sync/integration")
    assert offered and not tree.has("integration", offered)
    tree.git(tree.swarm, "fetch", "-q")
    tree.git(tree.swarm, "checkout", "-q", "-B", "mine", "origin/integration")
    tree.git(tree.swarm, "merge", "-q", "--no-ff", "-m", "by hand", "origin/main")
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:integration")
    assert tree.has("integration", theirs)
    tree.sync()
    assert not tree.git(tree.copy, "for-each-ref", "refs/heads/sync")
    assert not tree.has("integration", offered)


def mended(tree, by="jo@h.example", offer="sync/integration"):
    """A human puts a commit on the branch of the open pull request."""
    tree.git(tree.swarm, "fetch", "-q")
    tree.git(tree.swarm, "checkout", "-q", "-B", "mend", f"origin/{offer}")
    mend = tree.commit(tree.swarm, by=by, b_txt="mended\n")
    tree.git(tree.swarm, "push", "-q", "origin", f"HEAD:{offer}")
    return mend


def red(tree, *args):
    (tree.stub / "ends").write_text("red gates red: full\n")
    return tree.sync(*args, ok=False)


STRANGE = "had 1 commit(s) that this command did not put there"


@pytest.mark.parametrize("by_hand", [True, False])
@pytest.mark.parametrize("by", ["jo@h.example", "swarm-admin@swarm.local"])
def test_a_humans_commit_on_an_offer_is_not_thrown_away(tree, by, by_hand):
    tree.source(a_txt="new\n")
    red(tree)
    mend = mended(tree, by)
    if by_hand:  # and the source's commits came to integration another way
        tree.git(tree.swarm, "checkout", "-q", "-B", "mine", "origin/integration")
        tree.git(tree.swarm, "merge", "-q", "--no-ff", "-m", "by hand", "origin/main")
        tree.git(tree.swarm, "push", "-q", "origin", "HEAD:integration")
    said = tree.sync()
    assert STRANGE in said and tree.at(f"settle/integration-{mend[:9]}") == mend
    assert not tree.at("sync/integration") and not tree.has("integration", mend)
    assert STRANGE not in tree.sync()  # said once
    # and what it says to run brings it in, though the source's commits are there already
    ((settled,),) = [re.findall(r"make sync REPO=app (SETTLED=\S+)", said)]
    assert "merged into integration" in tree.sync(settled)
    assert tree.has("integration", mend) and tree.branches() == ["integration", "main"]


def test_what_a_human_made_for_main_can_come_after_the_sources_commits(tree):
    tree.source(a_txt="new\n")
    tree.sync()
    mend = mended(tree, offer="main")  # a branch of theirs, made from main
    tree.git(tree.copy, "update-ref", "refs/heads/main", f"{mend}~1")
    tree.git(tree.swarm, "push", "-q", "origin", f"{mend}:refs/heads/settle/main-x")
    assert f"main has {mend[:9]} too" in tree.sync(f"SETTLED=main:{mend}")
    assert tree.has("main", mend) and tree.branches() == ["integration", "main"]


@pytest.mark.parametrize("branch", ["main", "integration"])
def test_a_commit_that_comes_late_and_conflicts_is_the_one_to_merge(tree, branch):
    """The source's commits are there: merging those once more, as an issue about them says,
    would bring nothing."""
    tree.git(tree.swarm, "fetch", "-q")
    tree.git(tree.swarm, "checkout", "-q", "-B", "mend", f"origin/{branch}")
    mend = tree.commit(tree.swarm, b_txt="mended\n", c_txt="more\n")
    tree.git(tree.swarm, "push", "-q", "origin", f"HEAD:settle/{branch}-x")
    tree.source(b_txt="new\n")
    tree.sync()
    said = tree.sync(f"SETTLED={branch}:{mend}", ok=False)
    assert f"commit {mend[:9]} conflicts with {branch} in: b.txt" in said
    both = tree.human(branch, b_txt="both\n")
    tree.sync(f"SETTLED={branch}:{both}")
    assert tree.has(branch, mend, both) and tree.text(branch, "c.txt") == "more"
    assert tree.branches() == ["integration", "main"]


def test_a_human_may_call_their_branch_settle(tree):
    tree.source(a_txt="new\n")
    red(tree)
    mend = mended(tree)
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:settle")
    assert "They are on its branch settle now" in tree.sync()
    assert tree.at("settle") == mend


def test_what_a_human_made_of_a_kept_commit_stays(tree):
    """They go on on the branch it was given, and name the commit that was printed."""
    tree.source(a_txt="new\n")
    red(tree)
    mend = mended(tree)
    tree.sync()
    kept = f"settle/integration-{mend[:9]}"
    tree.git(tree.swarm, "checkout", "-q", "-B", "again", f"{mend}~1")
    better = tree.commit(tree.swarm, b_txt="better\n")
    tree.git(tree.swarm, "push", "-qf", "origin", f"HEAD:{kept}")
    red(tree, f"SETTLED=integration:{mend}")
    assert tree.at(kept) == better and tree.at(f"{kept}-2") == mend
    tree.sync(f"SETTLED=integration:{mend}")
    assert tree.has("integration", mend) and tree.at(kept) == better
    assert tree.branches() == ["integration", "main", kept]


def test_a_humans_commit_that_was_named_once_is_not_lost_after_a_red_check(tree):
    tree.source(a_txt="new\n")
    red(tree)
    mend = mended(tree)
    assert STRANGE not in red(tree, f"SETTLED=integration:{mend}")
    tree.source(c_txt="more\n")
    tree.sync()
    assert not tree.has("integration", mend)
    assert tree.at(f"settle/integration-{mend[:9]}") == mend


def test_a_commit_that_comes_to_an_offer_meanwhile_is_not_written_over(tree):
    tree.source(a_txt="new\n")
    red(tree)
    mend = mended(tree)
    tree.git(tree.copy, "update-ref", "refs/heads/sync/integration", f"{mend}~1")
    build = tree.dir / "scripts/target_build.sh"
    push = f"git -C {tree.copy} update-ref refs/heads/sync/integration {mend}"
    build.write_text(build.read_text().replace("\n", f"\n{push}\n", 1))
    tree.state(SPINE)
    tree.source(uv_lock="version = 2\n")
    said = tree.sync()
    assert "its image first" in said and STRANGE in said
    assert tree.at(f"settle/integration-{mend[:9]}") == mend and "merged into" in said


@pytest.mark.parametrize("asked", [False, True])
def test_what_was_offered_once_is_nobody_elses(tree, asked):
    """Neither what the source has taken back since, nor what a human was asked for and has
    taken back."""
    before = tree.at("HEAD", str(tree.work))
    tree.git(tree.swarm, "checkout", "-q", "-B", "hotfix", "origin/main")
    tree.commit(tree.swarm, a_txt="mended in main\n")  # so that main does not take it at once
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:main")
    wrong = tree.source(a_txt="wrong\n")
    red(tree)
    assert tree.has("sync/integration", wrong) and not tree.has("main", wrong)
    if asked:
        red(tree, f"SETTLED=integration:{mended(tree, offer='sync/integration')}")
        for one in tree.branches():
            if one.startswith("settle/"):
                tree.git(tree.copy, "update-ref", "-d", f"refs/heads/{one}")
    tree.rewritten(before)
    assert "did not put there" not in tree.sync()
    assert tree.branches() == ["integration", "main"]


def test_only_a_commit_in_full_settles_something(tree):
    for wrong in ("integration", "integration:abc", f"feature:{'a' * 40}", f"main:{'A' * 40}"):
        assert "the commit in full" in tree.sync(f"SETTLED={wrong}", ok=False)
    assert "the copy has no commit" in tree.sync(f"SETTLED=main:{'a' * 40}", ok=False)


def test_a_human_settles_main_and_what_defines_the_check_stays(tree):
    """A merge by hand takes the source's deletion of the check's workflow with it."""
    tree.git(tree.work, "pull", "-q", "--no-rebase", tree.copy, "integration")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:main")
    tree.sync()
    tree.source(**{"_forgejo__workflows__swarm-gates_yaml": None, "_swarm__checks_toml": None})
    tree.source(a_txt="the source's\n")
    tree.merged(a_txt="the swarm's\n")
    assert "conflict with integration in: a.txt" in tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    assert "swarm-gates" not in tree.git(tree.copy, "ls-tree", "-r", "--name-only", mine)
    tree.sync(f"SETTLED=integration:{mine}")
    files = tree.git(tree.copy, "ls-tree", "-r", "--name-only", "integration").split()
    assert {".forgejo/workflows/swarm-gates.yaml", ".swarm/checks.toml"} <= set(files)
    assert tree.text("integration", "a.txt") == "both"


def test_a_history_that_was_written_anew_stops_before_anything_is_done(tree):
    old = tree.at("HEAD", str(tree.work))
    leak = tree.source(leak_txt="AKIA\n")
    tree.sync()
    fresh = tree.rewritten(old, good_txt="1\n")
    was = tree.at("main"), tree.at("integration")
    said = tree.sync(ok=False)
    assert "1 commit(s) that the source does not have any more" in said
    assert "issue #9 needs you" in said
    text = (tree.stub / "issue.text").read_text()
    assert "change leak_txt" in text and f"make sync REPO=app REWRITTEN={fresh}" in text
    assert "NAME=<another name>" in text and (tree.at("main"), tree.at("integration")) == was
    tree.sync("BRANCH=main", ok=False)  # the printed command needs all that this one was told
    said = (tree.stub / "issue.text").read_text()
    assert f"make sync REPO=app BRANCH=main REWRITTEN={fresh}" in said
    assert "the source is at" in tree.sync(f"REWRITTEN={leak}", ok=False)
    tree.sync(f"REWRITTEN={fresh}")
    assert tree.has("main", leak, fresh) and tree.has("integration", leak, fresh)
    # and back to where it was: no "main has every commit", which would hide it
    tree.rewritten(old)
    assert "does not have any more" in tree.sync(ok=False)


def test_the_profile_that_a_human_mended_here_stays(tree):
    """The source has taken the swarm's proposal; somebody added a check to it here."""
    head = "# Proposed by the swarm from x\n[[full]]\nrun = ['pytest']\n"
    tree.merged(_swarm__checks_toml=head)
    tree.git(tree.work, "pull", "-q", "--no-rebase", tree.copy, "integration")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:main")
    tree.sync()
    tree.merged(_swarm__checks_toml=head + "[[types]]\nrun = ['mypy']\n")
    tree.source(z_txt="unrelated\n")
    tree.sync()
    assert "mypy" in tree.text("integration", ".swarm/checks.toml")
    # nor does it give way where the source changes that file too: a human joins the two
    theirs = tree.source(_swarm__checks_toml=head + "[[fast]]\nrun = ['ruff']\n")
    assert "conflict with integration in: .swarm/checks.toml" in tree.sync(ok=False)
    assert "mypy" in tree.text("integration", ".swarm/checks.toml")
    assert not tree.has("integration", theirs)


def test_a_proposed_profile_gives_way_to_the_sources_own(tree):
    head = "# Proposed by the swarm from x\n[[full]]\nrun = ['pytest']\n"
    tree.source(_swarm__checks_toml=head + "[[fast]]\nrun = ['ruff']\n")  # another first one
    tree.sync()
    assert "ruff" in tree.text("integration", ".swarm/checks.toml")


def test_the_settings_of_this_machine_and_of_the_files_change_nothing(tree):
    tree.git(tree.tmp, "config", "--global", "clone.defaultRemoteName", "upstream")
    tree.git(tree.tmp, "config", "--global", "core.autocrlf", "true")
    (tree.work / "run.bat").write_bytes(b"echo a\r\necho b\r\n")
    tree.git(tree.work, "-c", "core.autocrlf=false", "add", "-A")
    tree.git(tree.work, "commit", "-qm", "bat")
    tree.source(_gitattributes="*.bat text eol=crlf\n*.bin filter=lfs\n")
    tree.sync()
    (tree.work / "run.bat").write_bytes(b"echo a\r\necho c\r\n")
    tree.git(tree.work, "-c", "core.autocrlf=false", "add", "-A")
    tree.git(tree.work, "commit", "-qm", "edit bat")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:main")
    tree.sync()
    [diff] = tree.git(tree.copy, "diff", "--name-status", "main", "integration").splitlines()[:1]
    assert diff.startswith("A\t") and "run.bat" not in tree.git(
        tree.copy, "diff", "--name-only", "main", "integration")  # fmt: skip


def test_names_that_are_odd(tree):
    for name in ("-dash.txt", "sp ace.txt", "é.txt"):
        (tree.work / name).write_text("1\n")
    os.symlink("/etc/passwd", tree.work / "link")
    tree.git(tree.work, "add", "-A")
    tree.git(tree.work, "commit", "-qm", "odd")
    tip = tree.at("HEAD", str(tree.work))
    tree.git(tree.work, "update-index", "--add", "--cacheinfo", f"160000,{tip},sub")
    tree.git(tree.work, "commit", "-qm", "a submodule")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:main")
    tree.sync()
    there = tree.git(tree.copy, "-c", "core.quotePath=false", "ls-tree", "-r", "integration")
    for name in ("-dash.txt", "sp ace.txt", "é.txt", "link", "sub"):
        assert f"\t{name}" in there, name
    tree.merged(**{"é_txt": "the swarm's\n"})
    (tree.work / "é.txt").write_text("the source's\n")
    tree.git(tree.work, "commit", "-qam", "the same line")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:main")
    assert "in: é.txt" in tree.sync(ok=False)
    assert "- `é.txt`" in (tree.stub / "issue.text").read_text()


def test_work_a_human_merged_into_main_is_not_lost(tree):
    mine = tree.merged(b_txt="the swarm's\n")
    tree.git(tree.copy, "update-ref", "refs/heads/main", "integration")
    assert "every commit" in tree.sync()
    theirs = tree.source(a_txt="new\n")
    tree.sync()
    for branch in ("main", "integration"):
        assert tree.has(branch, mine, theirs), branch
        assert tree.text(branch, "a.txt") == "new", branch


def test_a_conflict_with_main_leaves_main_and_does_not_hold_integration(tree):
    tree.git(tree.swarm, "checkout", "-qB", "main", "origin/main")
    tree.commit(tree.swarm, a_txt="typed into the copy's main\n")
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:main")
    before, theirs = tree.at("main"), tree.source(a_txt="new\n")
    said = tree.sync(ok=False)
    assert "conflict with main in: a.txt" in said and tree.at("main") == before
    assert tree.has("integration", theirs) and "settled" not in tree.calls()


def test_what_is_the_swarms_in_the_repository(tree):
    """Its check's workflow stays whatever the source does; the profile it proposed gives
    way to the source's own."""
    workflow, profile = ".forgejo/workflows/swarm-gates.yaml", ".swarm/checks.toml"
    # the source takes the swarm's work, then deletes what it does not need
    tree.git(tree.work, "pull", "-q", "--no-rebase", tree.copy, "integration")
    tree.source(**{"_forgejo__workflows__swarm-gates_yaml": None, "_swarm__checks_toml": None})
    tree.sync()
    assert tree.text("integration", workflow) == "the check"
    assert tree.text("integration", profile) == "# Proposed by the swarm from x"
    tree.state(SPINE)
    tree.source(**{"_swarm__checks_toml": "mine\n", "_forgejo__workflows__swarm-gates_yaml": "x\n"})
    assert "its image first" in tree.sync() and "build sync/image" in tree.calls()
    assert tree.text("integration", workflow) == "the check"
    assert tree.text("integration", profile) == "mine"


def test_a_red_check_leaves_integration_and_asks_for_a_human(tree):
    before = tree.at("integration")
    tree.source(a_txt="new\n", uv_lock="1\n")
    (tree.stub / "ends").write_text("red gates red in the stage full\n")
    said = tree.sync(ok=False)
    assert "the check is red: gates red in the stage full" in said and "issue #9" in said
    assert tree.at("integration") == before
    builds = [c for c in tree.calls().splitlines() if c.startswith("build")]
    # the image is as it was
    assert [c.split()[1] for c in builds] == ["sync/image", "integration"]
    assert builds[0].split()[2] == tree.at("sync/integration")  # and was of what is checked
    assert tree.local("image-of/app") is None
    assert "forgejo_sync.py human sync-integration-red " in tree.calls()
    # it is mended there, as the issue says; a red commit is not asked about again
    mine = tree.human("integration", a_txt="mended\n")
    tree.sync(f"SETTLED=integration:{mine}")
    assert tree.text("integration", "a.txt") == "mended"


def test_a_red_check_is_made_again_when_it_is_asked_for(tree):
    tree.source(a_txt="new\n")
    (tree.stub / "ends").write_text("broken the job failed\nred gates red: full\nmerged\n")
    assert "did not come to an end, the job failed" in tree.sync(ok=False)
    assert "needs you" not in tree.sync(ok=False).split("the check is red")[0]
    (tree.stub / "verdict").write_text("red gates red: full\n")
    tree.sync()
    asked = [c.split()[-3] for c in tree.calls().splitlines() if "forgejo_sync.py wait" in c]
    assert len(set(asked)) == 3  # a commit of its own each time: a verdict is of one commit


def test_a_pull_request_that_is_not_taken(tree):
    tree.source(a_txt="new\n", uv_lock="1\n")
    (tree.stub / "ends").write_text("refused somebody closed the pull request\n")
    said = tree.sync(ok=False)
    assert "was not merged: somebody closed the pull request" in said
    assert "the image of app is the one for the new commits now" in said
    # merged behind this command's back: what stands on integration goes on
    tree.git(tree.copy, "update-ref", "refs/heads/integration", "refs/heads/sync/integration")
    with open(tree.dir / "scripts/product_lib.sh", "a") as f:
        f.write('check_base() { green=green base="$(g rev-parse origin/integration)"; }\n')
    said = tree.sync()
    assert "nothing to do" in said and tree.local("image-of/app") is None
    assert "--no-deps agent-backend agent-frontend agent-review agent-triage" in tree.calls()
    # by which rules nobody knows: its checks run here
    assert tree.local("base/app") == f"green {tree.at('integration')}\n"
    assert len([c for c in tree.calls().splitlines() if c.startswith("build")]) == 1


def test_an_image_of_an_earlier_try_that_somebody_merged_with_more(tree):
    """The image is noted for the try before the one that was merged on its page."""
    with open(tree.dir / "scripts/product_lib.sh", "a") as f:
        f.write('check_base() { green=green base="$(g rev-parse origin/integration)"; }\n')
    tree.source(uv_lock="1\n")
    (tree.stub / "ends").write_text("waiting for swarm-gates\n" * 2)
    tree.sync(ok=False)
    tree.source(b_txt="more\n")
    tree.sync(ok=False)
    assert tree.builds() == [["sync/image", tree.local("image-of/app").split()[0]]]
    tree.git(tree.copy, "update-ref", "refs/heads/integration", "refs/heads/sync/integration")
    tree.state(SPINE)
    assert "nothing to do" in tree.sync()
    assert "--no-deps agent-backend agent-frontend agent-review agent-triage" in tree.calls()
    assert tree.local("image-of/app") is None


def test_an_image_for_new_lockfiles_comes_before_the_check(tree):
    tree.source(uv_lock="1\n")
    tree.state(SPINE + "busy app\n")
    said = tree.sync(ok=False)
    assert "2 task(s) on app have not ended" in said and "uv.lock" in said
    assert "build" not in tree.calls() and not tree.at("sync/integration")
    tree.state(SPINE + "no build\n")
    build = tree.dir / "scripts/target_build.sh"
    text = build.read_text()
    logs = "mkdir -p deploy/.local/logs; cd deploy/.local/logs"
    build.write_text(f'#!/bin/bash\n({logs}; echo "of $TARGET_BRANCH" > build-target.log)\n{text}')
    said = tree.sync(ok=False)
    assert "no image could be made for the new commits: deploy/.local/logs/build-sync.log" in said
    assert tree.local("logs/build-sync.log") == "of sync/image\n"  # not the one after it
    build.write_text(text)
    assert not tree.at("sync/integration")  # no check on the wrong image
    tree.state(SPINE + "up gate-sandbox\n")
    tree.sync()
    calls = tree.calls()
    order = ["build sync/image", "forgejo_sync.py quiet", "--no-deps gate-sandbox",
             "forgejo_sync.py wait",
             "--no-deps agent-backend agent-frontend agent-review agent-triage"]  # fmt: skip
    assert sorted(order, key=calls.index) == order
    assert tree.local("image-of/app") is None and not tree.at("sync/image")
    tree.source(uv_lock="2\n")  # the sandbox of a check that runs is not taken away
    tree.state(SPINE + "up gate-sandbox\nnever quiet\n")
    assert "the checks of other pull requests do not end" in tree.sync(ok=False)
    assert "--no-deps gate-sandbox" not in tree.calls()


def test_an_image_of_the_developers_own_is_left_alone(tree):
    tree.setting("FORGEJO_REPO=app # make start\nAGENT_IMAGE=my-own:1\n")
    theirs = tree.source(uv_lock="1\n")
    said = tree.sync()
    assert "uv.lock" in said and "my-own:1, is not made from them" in said
    assert tree.has("integration", theirs) and "build" not in tree.calls()
    assert tree.local("image-of/app") is None


def test_integration_moves_while_the_pull_request_is_checked(tree):
    theirs = tree.source(a_txt="new\n")
    tree.moves()
    (tree.stub / "ends").write_text("moved integration is at 1\nmoved again\nmerged\n")
    assert tree.sync().count("once more") == 2
    assert tree.has("integration", theirs)
    assert len([c for c in tree.calls().splitlines() if "forgejo_sync.py wait" in c]) == 3
    tree.source(a_txt="newer\n")
    (tree.stub / "ends").write_text("moved\n" * 9)
    assert "moved 5 times" in tree.sync(ok=False)


def test_a_check_that_takes_too_long_is_merged_by_the_next_one(tree):
    theirs = tree.source(a_txt="new\n")
    (tree.stub / "ends").write_text("waiting for swarm-gates\n")
    assert "not merged yet, waiting for swarm-gates" in tree.sync(ok=False)
    first = tree.at("sync/integration")
    (tree.stub / "verdict").write_text("waiting for swarm-gates\n")
    tree.sync()
    assert tree.at("integration") == first and tree.has("integration", theirs)  # the same commit


def test_the_branch_that_is_followed(tree):
    tree.git(tree.work, "checkout", "-qb", "next")
    tip = tree.commit(tree.work, a_txt="next\n")
    tree.git(tree.work, "push", "-q", tree.src, "next")
    tree.sync()
    assert not tree.has("main", tip)
    assert "(branch next)" in tree.sync("BRANCH=next")
    assert tree.at("main") == tip and tree.local("branch/app") == "next\n"
    assert "cannot read the branch none of" in tree.sync("BRANCH=none", ok=False)
    assert "no name of a branch" in tree.sync("BRANCH=a..b", ok=False)
    assert tree.local("branch/app") == "next\n"
    # another line of work is no history written anew, not even when the first run fails
    tree.git(tree.work, "checkout", "-qb", "third", "HEAD~1")
    tree.commit(tree.work, a_txt="third\n")
    tree.git(tree.work, "push", "-q", tree.src, "third")
    assert "conflict with main" in tree.sync("BRANCH=third", ok=False)
    assert "conflict with main" in tree.sync(ok=False)
    # a source that becomes an address is followed on the default branch there
    tree.bash(f"note_source app '{tree.work}'")
    assert tree.local("branch/app") == "third\n" and tree.local("source-at/app") is None
    tree.bash(f"note_source app '{tree.address}'")
    assert tree.local("branch/app") is None


def test_a_folder_is_followed_on_its_own_branch(tree):
    tree.local("repos/app", f"{tree.work}\n")  # as 4.4 left it: no note of the branch
    theirs = tree.commit(tree.work, a_txt="new\n")
    tree.git(tree.work, "checkout", "-q", "main")
    tree.sync()
    assert tree.at("main") == theirs and tree.local("branch/app") == "main\n"
    tree.git(tree.work, "checkout", "-qb", "a-try")
    tree.commit(tree.work, a_txt="a try\n")
    assert "nothing to do" in tree.sync()


def test_it_refuses(tree):
    other = tree.repo("other")
    tree.git(other, "commit", "-q", "--amend", "-m", "another history")
    tree.git(tree.src, "update-ref", "-d", "refs/heads/main")
    tree.git(other, "push", "-q", tree.src, "HEAD:refs/heads/main")
    assert "shares no commit with the copy" in tree.sync(ok=False)
    tree.host.login = "dev:changed"
    assert "with this machine's own git or gh login" in tree.sync(ok=False)
    for part in GATES:  # nobody would judge what it brings in
        tree.state(SPINE.replace(f"up {part}\n", ""))
        assert "its local check does not run" in tree.sync(ok=False)
    tree.state(SPINE)
    (tree.dir / "deploy/.local/repos/app").unlink()
    assert "the swarm's own sample" in tree.sync(ok=False)


def test_after_rewritten_the_commands_of_the_issues_go_on(tree):
    """A commit written anew on a line that both branches have."""
    base = tree.at("HEAD", str(tree.work))
    tree.source(a_txt="v1\n")
    tree.sync()
    fresh = tree.rewritten(base, a_txt="v2\n")
    assert "does not have any more" in tree.sync(ok=False)
    said = tree.sync(f"REWRITTEN={fresh}", ok=False)
    assert "conflict with main" in said and "conflict with integration" in said
    text = (tree.stub / "issue.text").read_text()
    mine = tree.human("integration", a_txt="v2\n")
    (tree.stub / "issue.text").write_text(text.replace("integration", "main"))
    main = tree.human("main", a_txt="v2\n")
    # each as its issue says, one after the other
    assert "merged into integration" in tree.sync(f"SETTLED=integration:{mine}", ok=False)
    both = f'make sync REPO=app SETTLED="integration:{mine} main:<commit>"\n'
    assert both in (tree.stub / "issue.text").read_text()
    tree.sync(f"SETTLED=main:{main}")
    assert tree.has("main", fresh) and tree.has("integration", fresh)


@pytest.mark.parametrize("end, told", [
    ("waiting for swarm-gates", "later {} merges"),
    ("broken the job failed", "make status, and {},"),
    ("red gates red: full", "Then run\n{} again"),
])  # fmt: skip
def test_what_was_settled_is_named_until_it_is_in(tree, end, told):
    tree.merged(a_txt="the swarm's\n")
    tree.source(a_txt="the source's\n")
    tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    (tree.stub / "ends").write_text(end + "\n")
    said = tree.sync(f"SETTLED=integration:{mine}", ok=False)
    again = f'make sync REPO=app SETTLED="integration:{mine}"'
    text = said + (tree.stub / "issue.text").read_text()
    assert told.format(again) in text
    r = subprocess.run(["bash", "-c", again], cwd=tree.dir, env=tree.env, capture_output=True)
    assert r.returncode == 0 and tree.has("integration", mine)


def test_a_settled_commit_is_checked_as_another_one_each_time(tree):
    """The failure that Forgejo has of a commit stays there."""
    tree.merged(a_txt="the swarm's\n")
    tree.source(a_txt="the source's\n")
    tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    (tree.stub / "verdict").write_text("red gates red: full\n")
    (tree.stub / "ends").write_text("red gates red: full\n" * 4)
    tree.state(SPINE)
    for _ in range(4):
        tree.sync(f"SETTLED=integration:{mine}", ok=False)
    asked = [c.split()[-3] for c in tree.calls().splitlines() if "forgejo_sync.py wait" in c]
    assert asked[0] == mine and len(set(asked)) == 4
    (tree.stub / "verdict").write_text("green\n")
    tree.sync(f"SETTLED=integration:{mine}")
    assert tree.at("integration") == asked[-1]  # what was green, and not one more


def test_a_commit_with_more_in_it_is_not_taken_for_an_empty_one(tree):
    """Somebody pushed two commits onto the settled one that undo each other."""
    tree.merged(a_txt="the swarm's\n")
    tree.source(a_txt="the source's\n")
    tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    tree.git(tree.swarm, "fetch", "-q", "origin")
    tree.git(tree.swarm, "checkout", "-q", "-B", "x", mine)
    leak = tree.commit(tree.swarm, leak_txt="AKIA\n")
    tree.commit(tree.swarm, leak_txt=None)
    tree.git(tree.swarm, "push", "-qf", "origin", "HEAD:sync/integration")
    (tree.stub / "verdict").write_text("green\n")
    tree.sync(f"SETTLED=integration:{mine}")
    assert tree.at("integration") == mine and not tree.has("integration", leak)


def test_a_second_conflict_has_a_branch_of_its_own(tree):
    tree.merged(a_txt="the swarm's\n")
    tree.source(a_txt="the source's\n")
    tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    tree.source(a_txt="the source's again\n")
    said = tree.sync(f"SETTLED=integration:{mine}", ok=False)
    assert "conflict with integration" in said
    again = tree.human("integration", a_txt="both again\n")  # its push is taken
    tree.sync(f"SETTLED=integration:{again}")
    assert tree.text("integration", "a.txt") == "both again"


@pytest.mark.parametrize("how", ["never noted", "stopped after main", "its branch is named",
                                 "a folder", "a folder, and its branch is named",
                                 "stopped before anything of the next one came"])  # fmt: skip
def test_a_history_written_anew_is_seen_without_a_note_too(tree, how):
    old, args = tree.at("HEAD", str(tree.work)), ()
    docker = tree.stub / "docker"
    text = docker.read_text()
    if how == "stopped after main":
        docker.write_text(text.replace('"refs/heads/$1" ;;', '"refs/heads/$1"; exit 1 ;;', 1))
        assert docker.read_text() != text
    leak = tree.source(leak_txt="AKIA\n")
    tree.sync(ok=how != "stopped after main")
    docker.write_text(text)
    assert tree.at("main") == leak
    if how.startswith("stopped before"):  # noted, and nowhere in the copy
        tree.local("source-at/app", tree.source(next_txt="1\n") + "\n")
    tree.rewritten(old, good_txt="1\n")
    if how.startswith(("never noted", "a folder")):  # as 4.4 left it
        (tree.dir / "deploy/.local/source-at/app").unlink()
    if how.startswith("a folder"):
        tree.local("repos/app", f"{tree.work}\n")
    if how == "a folder, and its branch is named":
        tree.git(tree.work, "checkout", "-qb", "a-try")
        assert "BRANCH=<branch>" in tree.sync(ok=False)
    if "its branch is named" in how:
        args = ("BRANCH=main",)
    was = tree.at("main"), tree.at("integration")
    assert "1 commit(s) that the source does not have any more" in tree.sync(*args, ok=False)
    assert "change leak_txt" in (tree.stub / "issue.text").read_text()
    assert (tree.at("main"), tree.at("integration")) == was


def test_what_never_arrived_was_not_dropped(tree):
    """The source mends its own commit while that one waits in a conflict."""
    base = tree.at("HEAD", str(tree.work))
    tree.git(tree.swarm, "checkout", "-qB", "main", "origin/main")
    tree.commit(tree.swarm, a_txt="here\n")
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:main", "HEAD:refs/heads/integration", "-f")
    tree.source(a_txt="there\n")
    assert "conflict with main" in tree.sync(ok=False)
    tree.rewritten(base, b_txt="there\n")
    assert "does not have any more" not in tree.sync()


def test_a_promotion_of_this_forgejos_accounts_is_no_dropped_commit(tree):
    (tree.dir / "deploy/.local/source-at/app").unlink()
    mine = tree.merged(b_txt="the swarm's\n")
    tree.git(tree.copy, "update-ref", "refs/heads/main", "integration")
    tree.source(a_txt="new\n")
    tree.sync()
    assert tree.has("main", mine)


def test_add_repo_notes_the_commit_and_no_image_of_a_sync(tree):
    """Also where a first try had pushed the copy and then failed."""
    tree.adds()
    main = tree.at("main")
    tree.source(uv_lock="1\n")
    (tree.stub / "sha").write_text(main)
    for name, first in (("app", "app"), ("app", "other")):  # in the first place, and further
        tree.setting(f"FORGEJO_REPO={first} # make start\n")
        for note in ("first-repo", "registry/app"):
            (tree.dir / "deploy/.local" / note).unlink(missing_ok=True)
        tree.local("source-at/app", "")
        (tree.dir / "deploy/.local/source-at/app").unlink()
        tree.local("image-of/app", "1 2 ready\n")
        tree.state(SPINE + "there\n")
        r = tree.make("add-repo", f"SRC={tree.address}", f"NAME={name}")
        assert r.returncode == 0, r.stdout + r.stderr
        assert tree.local("source-at/app") == f"{main}\n" and tree.local("image-of/app") is None


def test_the_makefile_in_a_hook_of_the_source_leaves_the_source_alone(tree):
    """git tells what it calls which repository it is in."""
    tree.source(a_txt="new\n")
    before = tree.git(tree.work, "for-each-ref"), tree.git(tree.work, "status", "--porcelain")
    tree.env |= {"GIT_DIR": str(tree.work / ".git"), "GIT_WORK_TREE": str(tree.work),
                 "GIT_INDEX_FILE": str(tree.work / ".git/index")}  # fmt: skip
    r = tree.make("sync", "REPO=app")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        del tree.env[name]
    assert r.returncode == 0, r.stdout + r.stderr
    now = tree.git(tree.work, "for-each-ref"), tree.git(tree.work, "status", "--porcelain")
    assert now == before


def test_the_engines_go_onto_the_new_image_too(tree):
    tree.source(uv_lock="1\n")
    tree.state(SPINE + "up mini-engine\n")
    tree.sync()
    calls = tree.calls()
    assert "--profile engines up -d --build mini-engine" in calls
    assert calls.index("agent-triage") < calls.index("--profile engines")


def test_a_token_that_insteadof_puts_into_the_address_is_not_shown(tmp_path, host):
    tree = Sourced(tmp_path, host)
    tree.there()
    server = tree.host.url.split("//")[1]
    with open(tree.tmp / "gitconfig", "a") as f:
        f.write(f'[url "http://ghp_SECRET@{server}/"]\ninsteadOf = {tree.host.url}/\n')
    said = tree.sync(ok=False) + tree.refused("add-repo", f"SRC={tree.address}", "NAME=new")
    assert "ghp_SECRET" not in said and "cannot read" in said and server in said


def test_the_workers_go_on_while_main_waits_for_a_human(tree):
    """The pull request was merged by somebody else, and main is in conflict."""
    tree.git(tree.swarm, "checkout", "-qB", "main", "origin/main")
    tree.commit(tree.swarm, a_txt="typed into the copy's main\n")
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:main")
    tree.source(a_txt="new\n", uv_lock="1\n")
    (tree.stub / "ends").write_text("refused somebody closed the pull request\n")
    tree.sync(ok=False)
    tree.git(tree.copy, "update-ref", "refs/heads/integration", "refs/heads/sync/integration")
    with open(tree.dir / "scripts/product_lib.sh", "a") as f:
        f.write('check_base() { green=green base="$(g rev-parse origin/integration)"; }\n')
    tree.state(SPINE)
    tree.sync(ok=False)
    assert "--no-deps agent-backend" in tree.calls() and tree.local("image-of/app") is None
    assert "forgejo_sync.py settled" not in tree.calls()


def test_what_nobody_promoted_does_not_go_to_main_by_a_mix_up(tree):
    work = tree.merged(b_txt="the swarm's, promoted by nobody\n")
    tree.merged(a_txt="the swarm's\n")
    tree.git(tree.swarm, "checkout", "-qB", "main", "origin/main")
    tree.commit(tree.swarm, a_txt="typed into the copy's main\n")
    tree.git(tree.swarm, "push", "-q", "origin", "HEAD:main")
    tree.source(a_txt="the source's\n")
    tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    said = tree.sync(f"SETTLED=main:{mine}", ok=False)
    assert "that nobody has promoted: is it the one you made for integration?" in said
    assert not tree.has("main", work)
    text = (tree.stub / "issue.text").read_text()
    assert "It has to pass the same check" in text
    said = tree.bash("SETTLED= source=0123456789 name=app; g() { echo abc; }; "
                     + "eval \"$(sed -n '/^by_hand()/,/^}/p' scripts/sync.sh)\"; "
                     + "by_hand main origin/main 'git merge x' ''")  # fmt: skip
    assert "No check runs there" in said and "the same check" not in said


def test_a_folder_with_a_try_checked_out_is_asked_about(tree):
    """As 4.4 left it: no note of the branch it was added from."""
    tree.local("repos/app", f"{tree.work}\n")
    tree.git(tree.work, "checkout", "-qb", "a-try")
    tree.commit(tree.work, a_txt="half\n")
    before = tree.at("main")
    said = tree.sync(ok=False)
    assert "The one checked out there is a-try: make sync REPO=app BRANCH=<branch>" in said
    assert tree.at("main") == before and tree.local("branch/app") is None
    tree.git(tree.work, "update-ref", "refs/remotes/origin/a-try", "HEAD")
    tree.git(tree.work, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/a-try")
    tree.sync()  # the default one of its own home
    assert tree.local("branch/app") == "a-try\n"


def test_a_folder_without_a_branch_is_asked_about_too(tree):
    """Whatever is checked out there later is not what somebody meant to have followed."""
    tree.git(tree.work, "checkout", "-q", "--detach")
    tree.bash(f". scripts/source_lib.sh; note_source app '{tree.work}'")
    assert tree.local("branch/app") is None
    tree.git(tree.work, "checkout", "-qb", "a-try")
    tree.commit(tree.work, a_txt="a try\n")
    assert "which branch of" in tree.sync(ok=False)
    tree.git(tree.work, "checkout", "-q", "--detach")  # as it stands during a rebase
    assert "no branch is checked out in" in tree.sync(ok=False)
    assert tree.text("main", "a.txt") == "a"


def test_what_a_human_settled_is_noted_whoever_merges_it(tree):
    tree.merged(a_txt="the swarm's\n")
    tree.source(a_txt="the source's\n")
    tree.sync(ok=False)
    mine = tree.human("integration", a_txt="both\n")
    tree.also("no answer")  # it was offered, and this command does not hear of it any more
    tree.sync(f"SETTLED=integration:{mine}", ok=False)
    assert tree.local("settled/app") == f"{mine}\n"
    tree.state(SPINE)
    (tree.stub / "ends").write_text("waiting for swarm-gates\n" * 2)
    for _ in range(2):
        tree.sync(f"SETTLED=integration:{mine}", ok=False)
    assert tree.local("settled/app") == f"{mine}\n"  # once
    tree.git(tree.copy, "update-ref", "refs/heads/integration", "refs/heads/sync/integration")
    assert "nothing to do" in tree.sync(f"SETTLED=integration:{mine}")
    # and is not taken for a commit that the source dropped, where the note of that is gone
    tree.git(tree.copy, "update-ref", "refs/heads/main", "integration")
    (tree.dir / "deploy/.local/source-at/app").unlink()
    tree.sync()


@pytest.mark.parametrize("name", ["settle", "sync", "sync/dark-mode"])
def test_somebodys_branch_with_such_a_name_stays(tree, name):
    tree.git(tree.swarm, "checkout", "-qb", "x")
    mine = tree.commit(tree.swarm, x_txt="mine\n")
    tree.git(tree.swarm, "push", "-q", "origin", f"HEAD:refs/heads/{name}")
    tree.sync()
    assert tree.at(name) == mine


def test_a_branch_that_is_in_the_way_is_named(tree):
    tree.source(a_txt="new\n")
    tree.git(tree.copy, "update-ref", "refs/heads/sync", "main")
    said = tree.sync(ok=False)
    assert "the copy has a branch called sync, and git keeps no sync/main beside it" in said


def test_it_stays_with_the_repository_it_began_with(tree):
    """SWARM_REPOS_AT_ONCE=0, and `make add-repo` switches while the check runs."""
    tree.setting("FORGEJO_REPO=app # make start\nSWARM_REPOS_AT_ONCE=0\n")
    theirs = tree.source(a_txt="new\n")
    tree.moves(f"sed -i s/=app/=other/ '{tree.dir}/deploy/.env'")
    (tree.stub / "ends").write_text("moved integration is at 1\nmerged\n")
    r = tree.make("sync")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FORGEJO_REPO=other" in (tree.dir / "deploy/.env").read_text()
    assert tree.has("integration", theirs) and tree.local("base/app")


def test_the_images_of_an_earlier_version_are_said_so(tree):
    tree.source(a_txt="new\n")
    tree.also("images of 4.4")
    assert "of an earlier version: make start" in tree.sync(ok=False)
    assert not tree.at("sync/main")


def test_a_new_profile_is_not_green_by_the_check_of_the_old_one(tree):
    """The check of a pull request runs by the profile that integration has."""
    with open(tree.dir / "scripts/product_lib.sh", "a") as f:
        f.write('check_base() { green=red gate="the new stage fails" base=0123456789; }\n')
    tree.source(_swarm__checks_toml="mine\n")
    said = tree.sync()
    assert "with the checks profile it has now, integration is red: the new stage fails" in said
    assert tree.local("base/app") == "red 0123456789\n"


def test_an_image_is_made_once_for_what_it_stands_on(tree):
    was = tree.at("integration")
    tree.source(uv_lock="1\n")
    (tree.stub / "ends").write_text("waiting for it\n" * 9)
    tree.sync(ok=False)
    first = tree.at("sync/integration")
    assert tree.builds() == [["sync/image", first]]
    assert tree.local("image-of/app") == f"{first} {was} ready\n"
    (tree.stub / "verdict").write_text("waiting for it\n")
    tree.sync(ok=False)
    assert len(tree.builds()) == 1  # nothing of it has changed
    tree.source(a_txt="new\n")
    tree.sync(ok=False)
    assert len(tree.builds()) == 1
    tree.source(uv_lock="2\n")
    tree.sync(ok=False)
    assert len(tree.builds()) == 2  # the new commits' lockfiles
    now = tree.merged(sub__uv_lock="1\n")
    tree.sync(ok=False)
    assert len(tree.builds()) == 3  # integration's
    assert tree.local("image-of/app") == f"{tree.at('sync/integration')} {now} ready\n"
    # a sync that never went on: `make start` makes the image of integration again
    tree.bash("on_repo app; repos_start")
    assert tree.builds()[3][0] == "integration" and tree.local("image-of/app") is None


def test_no_image_of_a_failed_build_stays(tree):
    tree.source(uv_lock="1\n")
    tree.also("no build")
    assert "no image could be made" in tree.sync(ok=False)
    assert [b[0] for b in tree.builds()] == ["sync/image", "integration"]


def test_tasks_that_began_meanwhile_do_not_stop_a_later_round(tree):
    tree.source(uv_lock="1\n")
    tree.moves(f"""echo "busy app" >> "$STUB/state"
cd '{tree.swarm}' && git fetch -q && git reset -q --hard origin/integration && mkdir sub
echo 1 > sub/uv.lock && git add -f sub && git commit -qm more
git push -q origin HEAD:integration""")
    (tree.stub / "ends").write_text("moved integration is at 1\nmerged\n")
    said = tree.sync()
    assert "2 task(s) under way begin again" in said and len(tree.builds()) == 2


def test_what_forgejo_claims_is_looked_at(tree):
    theirs = tree.source(a_txt="new\n")
    (tree.stub / "ends").write_text("claimed\n")
    assert "is merged, and integration does not have" in tree.sync(ok=False)
    assert not tree.has("integration", theirs) and tree.local("base/app") is None


def test_a_commit_with_the_same_files_and_another_history_is_not_this_one(tree):
    tree.source(a_txt="new\n")
    (tree.stub / "ends").write_text("waiting for it\n")
    tree.sync(ok=False)
    first = tree.at("sync/integration")
    evil = tree.git(
        tree.copy, "commit-tree", "-p", first, "-p", "main", "-m", "x", f"{first}^{{tree}}"
    )
    tree.git(tree.copy, "update-ref", "refs/heads/sync/integration", evil)
    (tree.stub / "verdict").write_text("green\n")
    tree.sync()
    assert not tree.has("integration", evil)


def test_the_issues_that_a_message_names_are_told(tree):
    tree.git(tree.work, "commit", "-q", "--allow-empty", "-m", "One more\n\nfixes #7, closes !12")
    tip = tree.source(a_txt="new\n")
    tree.sync()
    assert f"forgejo_sync.py main sync/main {tip} 7 12\n" in tree.calls()


def test_a_profile_that_was_changed_here_outlives_the_sources_deletion(tree):
    head = "# Proposed by the swarm from x\n"
    tree.git(tree.work, "pull", "-q", "--no-rebase", tree.copy, "integration")
    tree.git(tree.work, "push", "-q", tree.src, "HEAD:main")
    tree.sync()
    tree.merged(_swarm__checks_toml=head + "[[types]]\n")
    tree.source(_swarm__checks_toml=None)
    tree.sync()
    assert "[[types]]" in tree.text("integration", ".swarm/checks.toml")


def test_tasks_that_cannot_be_counted_are_not_none(tree):
    tree.source(uv_lock="1\n")
    docker = tree.stub / "docker"
    asked = '*psql*"SELECT count"*)\n'
    docker.write_text(docker.read_text().replace(asked, asked + "    exit 1\n", 1))
    said = tree.sync(ok=False)
    assert "could not be counted, and its image is about to change" in said
    assert "build" not in tree.calls()


# --- `make sync` was 4.4's `uv sync` ---------------------------------------------------------


def test_each_half_of_sync_runs_when_it_is_meant(tree):
    uv = tree.stub / "uv"
    uv.write_text('#!/bin/bash\necho "uv $*" >> "$STUB/calls"\n')
    uv.chmod(0o755)

    def ran(*args, **env):
        tree.state((tree.stub / "state").read_text())
        r = tree.make("sync", *args, **env)
        assert r.returncode == 0, r.stderr
        calls = tree.calls()
        both = ("uv sync --frozen --group agent" in calls, "forgejo_sync.py" in calls)
        return ["-", "source", "python", "both"][2 * both[0] + both[1]]

    assert ran() == "source"  # a swarm runs, and nobody develops it here
    assert 'that is make sync GROUPS="agent dev"' in tree.make("sync").stdout
    (tree.dir / ".venv").mkdir()
    assert ran() == "both"
    assert ran("REPO=app") == "source"
    assert ran("GROUPS=agent") == ran("EXTRAS=embeddings") == ran(EXTRAS="x") == "python"
    assert ran(REPO="x", BRANCH="y", SETTLED="z", REWRITTEN="z") == "both"  # somebody's shell
    for word in ("SETTLED=main:x", "REWRITTEN=x"):
        tree.state((tree.stub / "state").read_text())
        r = tree.make("sync", word)
        assert r.returncode and "uv sync" not in tree.calls(), r.stdout
    tree.setting("")  # the sample has no source
    assert ran() == "python"
    tree.state("")  # no swarm: 4.4 to the letter
    (tree.dir / ".venv").rmdir()
    assert ran() == "python"


# --- scripts/forgejo_sync.py ----------------------------------------------------------------


CONTEXT = "swarm-gates / gates (x)"
LATER = '{"message":"Please try again later"}'


def review(**kw):
    return {"id": 1, "user": {"login": "swarm-checker"}, "commit_id": "tip", "state": "APPROVED",
            "body": "gates green", "official": True, "dismissed": False} | kw  # fmt: skip


def status(state="success", **kw):
    return {"id": 1, "context": CONTEXT, "status": state, "creator": None} | kw


def rejects(who="swarm-checker", **kw):
    return review(
        id=2, user={"login": who}, state="REQUEST_CHANGES", body="gates red: full\nx", **kw
    )


class Api:
    """Forgejo, as far as it is asked: the state in a dictionary, what was sent in `sent`."""

    def __init__(self, **state):
        self.sent, self.merges = [], []
        self.state = dict(
            pull={"number": 7, "merged": False, "state": "open", "head": {"sha": "tip"}}, files=[],
            rule={"enable_status_check": True, "status_check_contexts": [CONTEXT],
                  "required_approvals": 1, "protected_file_patterns": DEFINES},
            reviews=[review()], statuses=[status()], labels=[{"id": 5, "name": "needs-human"}],
            answers=[(200, "")], issues=[], main="tip", integration="base", repo={}, pulls=[],
            numbered={}, after=lambda: None) | state  # fmt: skip
        self.state["pull"] = {"base": {"ref": "integration"}} | self.state["pull"]
        self.session = SimpleNamespace(post=self.post)

    def post(self, url, json, timeout):
        self.merges.append(json)
        answers = self.state["answers"]
        code, text = answers.pop(0) if len(answers) > 1 else answers[0]
        self.state["after"]()
        return SimpleNamespace(status_code=code, text=text)

    def __call__(self, method, path, missing_ok=False, **kw):
        if path == "/user":
            return {"login": "swarm-admin"}
        if method != "GET":
            self.sent.append((method, path.split("/app", 1)[1], kw.get("json")))
            return {"number": 7, "head": {"sha": "tip"}}
        page = int(path.partition("page=")[2] or 1)
        path = path.split("?")[0]
        for key in ("files", "reviews", "labels", "issues", "pulls", "statuses"):
            if path.endswith("/" + key):
                return self.state[key][50 * (page - 1) : 50 * page]
        if "/branch_protections/" in path:
            return self.state["rule"]
        if "/branches/" in path:
            return {"commit": {"id": self.state[path.rsplit("/", 1)[1]]}}
        if "/issues/" in path:
            return self.state["numbered"].get(path.rsplit("/", 1)[1])
        return self.state["pull"] if "/pulls/" in path else self.state["repo"]


@pytest.fixture
def side(monkeypatch):
    monkeypatch.setenv("FORGEJO_REPO", "app")
    from scripts import forgejo_sync

    monkeypatch.setattr(forgejo_sync, "REPO", "/repos/swarm/app")
    monkeypatch.setattr(forgejo_sync, "RULE", "/repos/swarm/app/branch_protections/integration")
    clock = SimpleNamespace(now=0.0, then=lambda: None)

    def sleep(seconds):
        clock.now += seconds
        clock.then()

    monkeypatch.setattr(
        forgejo_sync, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep)
    )
    monkeypatch.setattr("sys.stdin", SimpleNamespace(read=lambda: "the text"))
    forgejo_sync.clock = clock
    return forgejo_sync


def waited(side, api):
    return side.wait(api, 7, "tip", "base", 100)


def test_green_is_merged_as_a_fast_forward_of_what_was_checked(side):
    api = Api()
    assert waited(side, api) == "merged"
    assert api.merges == [{"Do": "fast-forward-only", "head_commit_id": "tip",
                           "delete_branch_after_merge": True}]  # fmt: skip


BOT = {"login": "swarm-bot"}


@pytest.mark.parametrize("state,end", [
    ({"reviews": []}, "waiting for the approval of swarm-checker"),
    ({"reviews": [review(commit_id="older")]}, "waiting for the approval of swarm-checker"),
    ({"reviews": [review(dismissed=True)]}, "waiting for the approval of swarm-checker"),
    ({"reviews": [review(official=False)]}, "waiting for the approval of swarm-checker"),
    ({"reviews": [review(user=BOT)]}, "waiting for the approval of swarm-checker"),
    ({"reviews": [review(), rejects()]}, "red gates red: full"),
    ({"reviews": [rejects(), review(id=3)]}, "merged"),
    ({"reviews": [review(id=3), rejects(commit_id="older")]}, "merged"),
    # a human's no holds until they take it back, whatever commit it was said of
    ({"reviews": [review(id=3), rejects("jo", commit_id="older")]}, "red jo asks for changes"),
    ({"reviews": [review(id=3), rejects("jo", dismissed=True)]}, "merged"),
    ({"reviews": [review(id=3), rejects("jo"), review(id=4, user={"login": "jo"})]}, "merged"),
    ({"statuses": []}, "waiting for swarm-gates"),
    ({"statuses": [status(context="gates")]}, "waiting for swarm-gates"),
    ({"statuses": [status("pending", id=2), status()]}, "waiting for swarm-gates"),
    ({"statuses": [status(), status("success", id=2, creator=BOT)]}, "merged"),
    # the bot's token may set a status for any commit
    ({"statuses": [status(creator=BOT)]}, "waiting for swarm-gates"),
    ({"statuses": [status("pending"), status(id=2, creator=BOT)]}, "waiting for swarm-gates"),
    # the job ended and nobody has said what is wrong with the code
    ({"statuses": [status("failure")]}, "broken the job swarm-gates / gates (x) failed"),
    ({"statuses": [status("failure")], "reviews": []}, "broken the job"),
    ({"statuses": [status("failure")], "reviews": [rejects()]}, "red gates red: full"),
    ({"pull": {"merged": False, "state": "closed", "head": {"sha": "tip"}}},
     "refused somebody closed"),
    ({"pull": {"merged": False, "state": "open", "head": {"sha": "x"}}}, "moved somebody pushed"),
    ({"pull": {"merged": True, "state": "closed", "head": {"sha": "tip"}}}, "merged"),
    ({"integration": "newer"}, "moved integration is at newer"),
    ({"integration": "newer", "reviews": []}, "moved integration is at newer"),
    # the checker found the conflict with what was merged a moment ago
    ({"integration": "newer", "reviews": [rejects()]}, "moved integration is at newer"),
    ({"integration": "newer", "statuses": [status("failure")]}, "moved integration is at newer"),
    ({"pull": {"number": 7, "merged": False, "state": "open", "head": {"sha": "tip"},
               "base": {"ref": "main"}}}, "refused somebody has turned the pull request to main"),
    # an older commit's red, or a human's yes to it, is none of this one; nor is a page the last
    ({"reviews": [rejects(commit_id="older")], "statuses": [status("pending")]}, "waiting for"),
    ({"rule": {"required_approvals": 2},
      "reviews": [review(), review(id=2, user={"login": "jo"}, commit_id="older")]},
     "waiting for 1 more approval(s)"),
    ({"statuses": [status("failure"), status(id=2)]}, "merged"),
    ({"reviews": [review(id=3), rejects()]}, "merged"),
    ({"statuses": [status(id=n, context="docs") for n in range(50)] + [status(id=99)]}, "merged"),
    ({"rule": {"required_approvals": 1, "block_on_official_review_requests": True},
      "reviews": [review(), review(id=2, user={"login": "jo"}, state="REQUEST_REVIEW")]},
     "waiting for the review of jo"),
    ({"rule": {"required_approvals": 1, "block_on_official_review_requests": True},
      "reviews": [review(), review(id=2, user=None, team={"name": "ops"}, state="REQUEST_REVIEW")]},
     "waiting for the review of ops"),
    ({"reviews": [review(), review(id=2, user={"login": "jo"}, state="REQUEST_REVIEW")]}, "merged"),
    ({"answers": [(409, "why")]}, "refused Forgejo does not take it, though it is green: HTTP 409"),
    ({"answers": [(405, "not allowed")]}, "refused Forgejo does not take it"),
    ({"answers": [(405, LATER)]}, "refused Forgejo does not take it"),
    ({"answers": [(405, LATER), (405, LATER), (200, "")]}, "merged"),
    # a runner elsewhere (SWARM_LOCAL_CI=0): its status is enough, for that is the rule
    ({"reviews": [],
      "rule": {"enable_status_check": True, "status_check_contexts": ["ci / gates (*)"]},
      "statuses": [status(context="ci / gates (push)")]}, "merged"),
    ({"reviews": [],
      "rule": {"enable_status_check": True, "status_check_contexts": ["ci / gates (*)"]},
      "statuses": [status("failure", context="ci / gates (push)")]}, "red the job ci / gates"),
    ({"reviews": [], "rule": {}}, "waiting for a check: integration has no rule"),
    # a rule that somebody made stricter, which `force` would go past
    ({"rule": {"required_approvals": 2}}, "waiting for 1 more approval(s)"),
    ({"rule": {"required_approvals": 2}, "reviews": [review(), review(id=2, user=BOT)]},
     "waiting for 1 more approval(s)"),
    ({"rule": {"required_approvals": 2}, "reviews": [review(), review(id=2, user={"login": "jo"})]},
     "merged"),
])  # fmt: skip
def test_nothing_else_is_merged(side, state, end):
    api = Api(**state)
    assert waited(side, api).startswith(end)
    if not end.startswith(("merged", "refused Forgejo")):
        assert api.merges == []


def test_what_happens_while_the_merge_is_asked_for(side):
    """Each try stands on what holds then, and the end says what happened."""
    for change, end in (
        ({"reviews": [review(), rejects("jo")]}, "red jo asks for changes"),
        ({"integration": "newer"}, "moved integration went on"),
        (
            {
                "pull": {
                    "merged": False,
                    "state": "open",
                    "head": {"sha": "tip"},
                    "base": {"ref": "main"},
                }
            },
            "refused somebody has turned",
        ),
        ({"pull": {"merged": True, "state": "closed", "head": {"sha": "tip"}}}, "merged"),
    ):
        api = Api(answers=[(405, LATER)])
        api.state["after"] = lambda api=api, change=change: api.state.update(change)
        side.clock.now = 0.0
        assert waited(side, api).startswith(end), end
        assert len(api.merges) == 1, end


def test_only_a_change_of_what_defines_the_checks_is_forced_and_only_when_it_is_green(side, capsys):
    changed = [{"filename": "a.py"}, {"filename": ".github/workflows/ci.yml"}]

    def forced(files, **state):
        api = Api(files=files, **state)
        assert waited(side, api) == "merged"
        assert api.merges[0]["head_commit_id"] == "tip"
        return "force_merge" in api.merges[0]

    assert forced(changed) and ".github/workflows/ci.yml" in capsys.readouterr().err
    assert forced([{"filename": "a.py", "previous_filename": ".swarm/checks.toml"}])
    assert forced([{"filename": ".Swarm/checks.toml"}])
    assert not forced([{"filename": "x/.github/a"}, {"filename": ".githubx"}])
    # what the rule protects now, not what the swarm once wrote there
    rule = {"required_approvals": 1, "protected_file_patterns": "docs/*.md; LICENSE"}
    assert not forced(changed, rule=rule) and forced([{"filename": "license"}], rule=rule)
    assert forced([{"filename": "docs/a.md"}], rule=rule)
    assert not forced([{"filename": "docs/a/b.md"}], rule=rule)
    for no in (rejects(), rejects("jo")):
        api = Api(files=changed, reviews=[review(), no])
        assert waited(side, api).startswith("red ") and api.merges == []


def test_main_follows_by_a_pull_request_of_its_own(side):
    into = {"number": 7, "head": {"sha": "tip"}, "base": {"ref": "main"}}
    api = Api(repo={"allow_fast_forward_only_merge": False}, pull=into)
    side.follow(api, "sync/main", "tip", [])
    assert api.sent[0][:2] == ("POST", "/pulls") and api.sent[0][2]["base"] == "main"
    assert ("PATCH", "", {"allow_fast_forward_only_merge": True}) in api.sent
    assert api.merges[0]["Do"] == "fast-forward-only" and side.clock.now == 0
    with pytest.raises(SystemExit, match="main did not follow, it is at old"):
        side.follow(Api(main="old", answers=[(409, "")], pull=into), "sync/main", "tip", [])
    api = Api(main="old", pull=into | {"base": {"ref": "integration"}})
    with pytest.raises(SystemExit, match="main did not follow"):
        side.follow(api, "sync/main", "tip", [])
    assert api.merges == []  # turned to another branch, where nobody has checked it
    with pytest.raises(SystemExit, match="is at tip, not at other"):
        side.follow(Api(), "sync/main", "other", [])


def test_an_issue_that_the_sources_message_changed_is_put_back(side):
    """`Fixes #3` means the source's issue 3; the copy's number 3 is another."""
    there = {n: {"state": s, "pull_request": p} for n, s, p in (
        ("3", "open", None), ("4", "closed", None), ("5", "open", {"merged": False}),
        ("6", "open", None))}  # fmt: skip
    api = Api(numbered=there, pull={"number": 7, "base": {"ref": "main"}})

    def then():
        if side.clock.now == 2:
            there["3"].update(state="closed")
            there["4"].update(state="open")
            there["5"].update(state="closed")

    side.clock.then = then
    side.follow(api, "sync/main", "tip", ["3", "4", "5", "6", "77"])
    assert [x[:2] for x in api.sent[1:]] == [
        ("PATCH", "/issues/3"), ("POST", "/issues/3/comments"),
        ("PATCH", "/issues/4"), ("POST", "/issues/4/comments")]  # fmt: skip
    assert [api.sent[n][2] for n in (1, 3)] == [{"state": "open"}, {"state": "closed"}]
    assert api.sent[4][2]["body"].startswith("Opened again by") and 14 <= side.clock.now <= 16


def test_a_pull_request_that_is_there_is_used_again(side):
    there = {"number": 3, "head": {"ref": "sync/integration", "sha": "tip"}, "title": "old",
             "base": {"ref": "integration"}, "body": "",
             "user": {"login": "swarm-admin"}}  # fmt: skip
    api = Api(pulls=[there | {"number": 2, "head": {"ref": "feature/x"}}, there])
    side.put(api, "sync/integration", "integration", "new", "text\n- abc Fixes #7 @jo")
    assert [x[:2] for x in api.sent] == [("PATCH", "/pulls/3")] and api.sent[0][2]["title"] == "new"
    assert api.sent[0][2]["body"] == "text\n- abc Fixes #\u200b7 @\u200bjo"
    # one that was turned to another branch is closed, whoever turned it
    api = Api(pulls=[there | {"base": {"ref": "main"}}])
    side.put(api, "sync/integration", "integration", "new", "text")
    assert [x[:2] for x in api.sent] == [("PATCH", "/pulls/3"), ("POST", "/pulls")]
    # one that somebody else opened for that branch carries their words and is not used
    api = Api(pulls=[there | {"user": BOT}])
    side.put(api, "sync/integration", "integration", "new", "text")
    assert [x[:2] for x in api.sent] == [("PATCH", "/pulls/3"), ("POST", "/pulls")]
    assert api.sent[0][2] == {"state": "closed"}


def test_what_is_said_of_a_commit_that_is_there(side):
    pull = {"number": 3, "head": {"ref": "sync/integration", "sha": "tip"},
            "base": {"ref": "integration"}, "user": {"login": "swarm-admin"}}  # fmt: skip
    assert side.verdict(Api(pulls=[pull]), "sync/integration", "tip") == "green"
    api = Api(pulls=[pull], reviews=[rejects()])
    assert side.verdict(api, "sync/integration", "tip") == "red gates red: full"
    for other in ({"user": BOT}, {"head": {"ref": "sync/integration", "sha": "x"}},
                  {"head": {"ref": "x", "sha": "tip"}}, {"base": {"ref": "main"}}):  # fmt: skip
        assert side.verdict(Api(pulls=[pull | other]), "sync/integration", "tip") == "none"


def test_no_check_is_under_way(side, capsys):
    pull = {"number": 3, "head": {"ref": "feature/x", "sha": "tip"}, "base": {"ref": "integration"}}
    assert side.quiet(Api(), 100) and side.quiet(Api(pulls=[pull]), 100)
    api = Api(pulls=[pull], statuses=[status("pending", creator=BOT)])
    assert not side.quiet(api, 100) and side.clock.now >= 100
    assert "waiting for the check of pull request #3" in capsys.readouterr().err
    side.clock.then = lambda: api.state.update(statuses=[status(), status("pending", id=0)])
    assert side.quiet(api, 100)
    # into another branch, or a job that the rule does not ask for
    assert side.quiet(Api(pulls=[pull | {"base": {"ref": "main"}}],
                          statuses=[status("pending")]), 0)  # fmt: skip
    assert side.quiet(Api(pulls=[pull], statuses=[status("pending", context="docs")]), 0)


def test_an_issue_for_a_human_is_opened_once_and_closed_when_settled(side, capsys):
    api = Api()
    assert side.human(api, "sync-main-conflict", "a conflict") == 7
    [(_, path, issue)] = api.sent
    assert path == "/issues" and issue["labels"] == [5]
    assert issue["body"].startswith("the text")
    assert "<!-- swarm-sync-main-conflict -->" in issue["body"]
    mine = issue | {"number": 4, "user": {"login": "swarm-admin"}}
    others = [{"number": 5, "body": None, "user": None}, mine | {"number": 6, "user": BOT}]
    api = Api(issues=[*others, mine])
    assert side.human(api, "sync-main-conflict", "a conflict") == 4 and api.sent == []
    side.settled(api, "sync-")
    assert [x[:2] for x in api.sent] == [("POST", "/issues/4/comments"), ("PATCH", "/issues/4")]
    assert json.dumps(api.sent[1][2]) == '{"state": "closed"}'
    api = Api(issues=[mine | {"body": issue["body"].replace("the text", "of the last commit")}])
    assert side.human(api, "sync-main-conflict", "a conflict") == 4  # its text is the latest
    [(method, path, now)] = api.sent
    assert (method, path) == ("PATCH", "/issues/4") and now["body"] == issue["body"]


def test_the_titles_of_commits_are_nobodys_orders(side):
    text = side.shown(
        "From http://h/x\n\n- abc1234 Closes #7, thanks @jo <b> http://x (A)\n- `a@b`\n"
    )
    assert "#7" not in text and "@jo" not in text and "<b>" not in text and "http://x" not in text
    assert "From http://h/x\n" in text and "- `a@b`\n" in text and "Closes" in text


def test_what_an_image_is_made_from(side):
    paths = [
        "uv.lock",
        "web/package-lock.json",
        ".swarm/checks.toml",
        "a.py",
        "x/.swarm/checks.toml",
    ]
    assert side.images(paths) == paths[:3]
