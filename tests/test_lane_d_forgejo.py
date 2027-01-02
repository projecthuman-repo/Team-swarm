"""A supported Forgejo (PHC-fit round, lane D, D5): what happens to the data when another
series starts, the setting, and what the scripts tell it. Both versions at work, with
accounts, a pull request and the runner: scripts/lane_d_proofs.sh carried|eleven."""

import json
import os
import re
import subprocess
import sys
import types

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "deploy", "forgejo", "series.sh")


def read(path):
    with open(os.path.join(ROOT, path)) as f:
        return f.read()


class Server:
    """series.sh on two folders; what it starts writes that it ran, as a Forgejo would."""

    def __init__(self, tmp):
        self.data, self.kept = tmp / "data", tmp / "kept"
        self.data.mkdir()
        self.kept.mkdir()

    def start(self, series, path="", code=0):
        env = {"PATH": f"{path}:/usr/bin:/bin", "SERIES": series, "DATA": str(self.data),
               "KEPT": str(self.kept)}  # fmt: skip
        done = subprocess.run(["sh", SCRIPT, "sh", "-c", 'echo "started $SERIES"'], env=env,
                              capture_output=True, text=True)  # fmt: skip
        assert done.returncode == code, done.stderr + done.stdout
        assert ("started" in done.stdout) is (code == 0)
        return done.stdout + done.stderr

    def write(self, text):
        (self.data / "gitea").mkdir(exist_ok=True)
        (self.data / "gitea/gitea.db").write_text(text)
        (self.data / ".hidden").write_text(text)

    def has(self, folder=None):
        file = (folder or self.data) / "gitea/gitea.db"
        return file.read_text() if file.exists() else None


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


def test_a_new_server_and_the_same_one_again(server):
    server.start("15")
    server.write("a")
    server.start("15")
    assert server.has() == "a" and (server.data / ".series").read_text() == "15\n"
    assert not list(server.kept.iterdir())


def test_data_of_before_this_script_are_11s_and_go_on(server):
    server.write("made on 11")
    server.start("15")
    assert server.has() == "made on 11" == server.has(server.kept / "11")
    server.write("gone on")
    server.start("15")
    assert server.has() == "gone on" and server.has(server.kept / "11") == "made on 11"


def test_each_series_has_its_own_data_and_goes_on_with_it(server):
    """To and fro as often as one likes: nothing made on either is ever gone."""
    server.write("made on 11")
    said = server.start("15")
    assert "15 is new here: it begins with the data of 11" in said
    made = {"11": "made on 11", "15": "made on 11"}
    for turn, series in enumerate(("11", "15", "11", "15", "11")):
        left = "15" if series == "11" else "11"
        made[left] = f"{left} in turn {turn}"
        server.write(made[left])
        (server.data / f".new-{turn}").write_text("x")
        said = server.start(series)
        assert f"Forgejo {series} goes on with its own data" in said
        assert f"the data of {left} are kept" in said
        assert server.has() == made[series] == (server.data / ".hidden").read_text()
        assert server.has(server.kept / left) == made[left]
        assert not (server.data / f".new-{turn}").exists()
        assert (server.kept / left / f".new-{turn}").exists()
        assert (server.data / ".series").read_text() == f"{series}\n"
    assert sorted(p.name for p in server.kept.iterdir()) == ["11", "15"]
    assert (server.data / ".new-1").exists() and (server.data / ".new-3").exists()


def test_a_copy_has_the_files_as_they_were(server):
    server.write("made on 11")
    file = server.data / "gitea/gitea.db"
    file.chmod(0o600)
    os.utime(file, (1_000_000_000, 1_000_000_000))
    (server.data / "link").symlink_to("gitea/gitea.db")
    if os.geteuid() == 0:
        os.chown(file, 1000, 1000)
    was = file.stat()

    def same(path):
        now = (path / "gitea/gitea.db").stat()
        assert (now.st_mode, now.st_mtime, now.st_uid, now.st_gid) == (
            was.st_mode, was.st_mtime, was.st_uid, was.st_gid)  # fmt: skip
        assert os.readlink(path / "link") == "gitea/gitea.db"

    server.start("15")
    same(server.kept / "11")
    server.start("11")
    same(server.data)


@pytest.mark.parametrize("said", ["", "\n", "fifteen\n"])
def test_data_that_do_not_say_whose_they_are_are_left_alone(server, said):
    """A machine that lost its power: read as 11's they would replace what 11 had."""
    server.write("made on 11")
    server.start("15")
    server.write("on 15")
    (server.data / ".series").write_text(said)
    for series in ("15", "11"):
        assert "does not say which series" in server.start(series, code=1)
    assert server.has() == "on 15" and server.has(server.kept / "11") == "made on 11"


def test_without_room_for_the_copy_nothing_is_touched(server, tmp_path):
    server.write("made on 11")
    (tmp_path / "df").write_text(
        "#!/bin/sh\necho Filesystem kB Used Available\necho /dev/x 100 99 1 99% /kept\n"
    )
    (tmp_path / "df").chmod(0o755)
    assert "no room to keep the data of 11" in server.start("15", path=str(tmp_path), code=1)
    assert server.has() == "made on 11" and not list(server.kept.iterdir())
    # the way back needs room too: what is kept is as large as what runs
    (tmp_path / "df").write_text((tmp_path / "df").read_text().replace(" 1 99%", " 100 99%"))
    (tmp_path / "du").write_text("#!/bin/sh\necho 60 $2\n")
    (tmp_path / "du").chmod(0o755)
    (server.kept / "15").mkdir()
    assert "120 kB, and 100 are free" in server.start("15", path=str(tmp_path), code=1)
    (server.kept / "15").rmdir()
    # and a copy that ended half way does not stay on a full disk
    (tmp_path / "df").unlink()
    (tmp_path / "cp").write_text(f"#!/bin/sh\n{HALF['cp']}\nexit 1\n")
    (tmp_path / "cp").chmod(0o755)
    assert "could not be kept" in server.start("15", path=str(tmp_path), code=1)
    assert server.has() == "made on 11" and not list(server.kept.iterdir())
    (server.kept / ".new").mkdir()
    server.write("still 11")
    server.start("11")
    assert not (server.kept / ".new").exists()


def test_11_on_a_server_that_never_had_it_is_an_empty_one(server):
    server.start("15")
    server.write("on 15")
    assert "11 was never here: it begins empty" in server.start("11")
    assert server.has() is None and (server.data / ".series").read_text() == "11\n"
    assert server.has(server.kept / "15") == "on 15"


@pytest.mark.parametrize("series", ["", "latest", "15.0", "1 5"])
def test_what_is_no_series_starts_nothing(server, series):
    server.write("a")
    server.start(series, code=1)
    assert server.has() == "a" and not list(server.kept.iterdir())


def test_whose_data_they_are_is_written_as_a_whole(server, tmp_path):
    """Written in place it could be empty after a loss of power."""
    server.start("15")
    (tmp_path / "log").touch()
    for command in ("sync", "mv"):
        (tmp_path / command).write_text(
            f'#!/bin/sh\necho {command} "$(cat {server.data}/.series)" >> {tmp_path}/log\n'
            f'exec /usr/bin/env PATH=/usr/bin:/bin {command} "$@"\n'
        )
        (tmp_path / command).chmod(0o755)
    server.write("a")
    server.start("16", path=str(tmp_path))
    # the copy: sync, mv; then the word: sync, mv, and 15 is there until the last
    assert (tmp_path / "log").read_text().split("\n")[:-1] == ["sync 15", "mv 15"] * 2
    assert (server.data / ".series").read_text() == "16\n"


@pytest.mark.parametrize("to", ["15", "11"])
def test_whatever_is_interrupted_is_done_again(tmp_path, to):
    """A full disk, a machine that stops: each command of the switch fails once, and the next
    start has the same result as one that was never interrupted."""

    def made(name):
        folder = tmp_path / name
        folder.mkdir()
        server = Server(folder)
        server.write("made on 11")
        if to == "11":
            server.start("15")
            server.write("later")
        return server

    def state(server):
        out = {}
        for top in (server.data, server.kept):
            for path in sorted(top.rglob("*")):
                if path.is_file():
                    out[f"{top.name}/{path.relative_to(top)}"] = path.read_text()
        return out

    whole = made("whole")
    whole.start(to)
    broken = 0
    for command in ("cp", "mv", "rm", "find", "sync"):
        for nth in (1, 2):
            folder = tmp_path / f"{command}-{nth}"
            server = made(folder.name)
            stubs = folder / "stubs"
            stubs.mkdir()
            # half of its work, then an error: cp leaves what it copied
            (stubs / command).write_text(
                f'#!/bin/sh\necho x >> {folder}/count\n'
                f'[ "$(grep -c x {folder}/count)" != {nth} ] ||'
                f" {{ {HALF.get(command, ':')}; exit 1; }}\n"
                f'exec /usr/bin/env -u X PATH=/usr/bin:/bin {command} "$@"\n'
            )  # fmt: skip
            (stubs / command).chmod(0o755)
            env = {"PATH": f"{stubs}:/usr/bin:/bin", "SERIES": to, "DATA": str(server.data),
                   "KEPT": str(server.kept)}  # fmt: skip
            done = subprocess.run(["sh", SCRIPT, "true"], env=env, capture_output=True)
            broken += done.returncode != 0
            server.start(to)
            assert state(server) == state(whole), (command, nth)
            assert not list(server.kept.glob(".*"))
    assert broken >= (3 if to == "15" else 6)


HALF = {"cp": 'for to; do :; done; mkdir -p "$to"; echo half > "$to/half"'}


def test_the_newer_series_is_the_one_that_starts_and_11_is_a_setting():
    image = re.compile(r"^data\.forgejo\.org/forgejo/forgejo:(\d+)\.\d+\.\d+@(sha256:\w{64})$")
    said = {}
    for path in ("deploy/compose.yaml", "deploy/forgejo/series-11.yaml"):
        it = yaml.safe_load(read(path))["services"]["forgejo"]
        series, digest = image.match(it["image"]).groups()
        assert it["environment"]["SERIES"] == series
        said[series] = digest
    assert list(said) == ["15", "11"]
    locked = re.findall(r"^data\.forgejo\.org/forgejo/forgejo:(\d+)\S*\t(\S+)$",
                        read("deploy/images.lock"), re.M)  # fmt: skip
    assert locked == list(said.items())  # the first is what doctor and finish-up look for
    base = yaml.safe_load(read("deploy/compose.yaml"))
    assert set(base["services"]["forgejo"]["volumes"]) >= {"forgejo-data:/data",
                                                         "forgejo-kept:/kept"}  # fmt: skip
    assert "forgejo-kept" in base["volumes"]
    # the script is what starts, over the image's own entry point and command
    assert "./forgejo/series.sh:/series.sh:ro" in base["services"]["forgejo"]["volumes"]
    assert base["services"]["forgejo"]["entrypoint"] == [
        "/bin/sh", "/series.sh", "/usr/bin/entrypoint"]  # fmt: skip
    assert base["services"]["forgejo"]["command"] == ["/usr/bin/s6-svscan", "/etc/s6"]


@pytest.mark.parametrize("value, there", [("", False), ("15", False), ("11", True)])
def test_the_setting_adds_the_file(value, there):
    run = {**os.environ, "SWARM_DOTENV_IGNORE": os.path.join(ROOT, "deploy", ".env"),
           "FORGEJO_SERIES": value}  # fmt: skip
    out = subprocess.run(["make", "-n", "compose", "ARGS=ps"], cwd=ROOT, env=run, check=True,
                         capture_output=True, text=True).stdout  # fmt: skip
    assert ("-f deploy/forgejo/series-11.yaml" in out) is there
    assert "deploy/forgejo/series-15.yaml" not in out


def test_the_setting_is_read_from_the_products_file_and_kept_there(tmp_path):
    """`FORGEJO_SERIES=11 make start` and then a plain `make start`: still 11."""
    assert re.search(r"^for name in [^;]*\bFORGEJO_SERIES; do$", read("scripts/start.sh"), re.M)
    files = "git ls-files -z -co --exclude-standard -- Makefile mk scripts deploy"
    subprocess.run(f"{files} | tar --null -T - -cf - | tar -xf - -C {tmp_path}",
                   shell=True, cwd=ROOT, check=True)  # fmt: skip
    (tmp_path / "deploy/.env").write_text("FORGEJO_SERIES=11 # make start\n")
    env = {
        k: v for k, v in os.environ.items() if k not in ("FORGEJO_SERIES", "SWARM_DOTENV_IGNORE")
    }
    out = subprocess.run(["make", "-n", "compose", "ARGS=ps"], cwd=tmp_path, env=env, check=True,
                         capture_output=True, text=True).stdout  # fmt: skip
    assert "-f deploy/forgejo/series-11.yaml" in out


def test_the_terminal_says_whose_data_a_new_server_has(tmp_path):
    text = read("scripts/forgejo_provision.sh")
    part = text[text.index("# lane D (D5): whose data") : text.index("# installed or not is what")]
    stub = tmp_path / "docker"
    stub.write_text("#!/bin/sh\necho 'forgejo-series: kept' >&2; echo other\n")
    stub.chmod(0o755)
    for container, said in (("a", 1), ("a", 0), ("b", 1), ("b", 0)):
        run = f"set -euo pipefail; RUNTIME={stub}; SECRETS={tmp_path}; container={container}\n"
        out = subprocess.run(["bash", "-c", f"{run}{part}echo end"], check=True,
                             capture_output=True, text=True)  # fmt: skip
        assert out.stdout == "forgejo-series: kept\n" * said + "end\n"
    # and `make start`, whose steps write into logs
    lines = read("scripts/start.sh").splitlines()
    step = max(i for i, x in enumerate(lines) if "./scripts/forgejo_provision.sh" in x)
    assert lines[step + 1] == "fi"  # each way to it has ended there
    assert lines[step + 2].startswith("grep '^forgejo-series: ' \"$LOGS/forgejo.log\" || true")


@pytest.fixture
def accounts(tmp_path):
    """The passwords' part of forgejo_provision.sh, on servers that are files. It can be ended
    before and after each step that changes something, or have one of its files not written."""
    text = read("scripts/forgejo_provision.sh")
    part = text[text.index('series="$(forgejo --version') : text.index("token() { #")]
    bin_, secrets = tmp_path / "bin", tmp_path / "secrets"
    bin_.mkdir()
    secrets.mkdir()
    (secrets / "swarm-admin.token").write_text("t")
    (bin_ / "curl").write_text(f"""#!{sys.executable}
import json, os, sys
open("{tmp_path}/args", "a").write(" ".join(sys.argv) + "\\n")
server, said = os.environ["SERVER"], sys.stdin.read()
if "PATCH" in sys.argv:
    open(server, "w").write(json.loads(said)["password"])
    sys.exit()
word = said.split(":", 1)[1].rstrip("\\n").removesuffix('"')
word = word.replace(chr(92) + '"', '"').replace(chr(92) * 2, chr(92))
print(os.environ.get("CODE") or (200 if open(server).read() == word else 401), end="")
""")
    (bin_ / "curl").chmod(0o755)
    head = f"""set -euo pipefail
SECRETS={secrets} FORGEJO_URL=http://f ADMIN=swarm-admin steps=0 writes=0
trap 'rm -f "$SECRETS"/new.*' EXIT
say() {{ echo "$*"; }}
header() {{ echo "a: b"; }}
step() {{ steps=$((steps + 1)); [ "$steps" != "${{STOP:-0}}" ] || kill -KILL $$; }}
create() {{
  printf 'made-on-%s' "${{SERVER##*/}}" > "$SERVER"
  [ "${{STOP:-0}}" != 100 ] || kill -KILL $$
  echo "generated random password is '$(cat "$SERVER")'"
}}
forgejo() {{
  case "$*" in
    --version) echo "Forgejo version ${{SERVER##*/}}.0.1+gitea-1.22.0 (release name x)" ;;
    *list)
      [ -z "${{LIST:-}}" ] || return 1
      echo "ID Username"; [ ! -e "$SERVER" ] || echo "1 swarm-admin" ;;
    *create*) create ;;
  esac
}}
write() {{
  writes=$((writes + 1))
  [ "$writes" != "${{FULL:-0}}" ] || return 1
  step; command "$@"; step
}}
mv() {{ write mv "$@"; }}
cp() {{ write cp "$@"; }}
"""

    def run(server, command="account swarm-admin; password swarm-admin", **env):
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}",
               "SERVER": str(tmp_path / server), **{k: str(v) for k, v in env.items()}}  # fmt: skip
        done = subprocess.run(["bash", "-c", f"{head}{part}{command}"], env=env,
                              capture_output=True, text=True)  # fmt: skip
        assert done.returncode == 0 or {"STOP", "FULL", "CODE", "LIST"} & set(env), done.stderr
        return done.stdout + done.stderr

    return types.SimpleNamespace(run=run, tmp=tmp_path, secrets=secrets,
                                 file=secrets / "swarm-admin.password")  # fmt: skip


def works(accounts, server):
    return accounts.file.read_text().rstrip("\n") == (accounts.tmp / server).read_text()


def test_a_saved_password_is_the_one_of_the_server_that_runs(accounts):
    """11 has its own swarm-admin; its new password took the place of 15's for good."""
    of15 = 'a"b\\c:15'
    (accounts.tmp / "15").write_text(of15)
    accounts.file.write_text(of15 + "\n")  # what 4.4 left
    assert accounts.run("15") == "" and works(accounts, "15")
    assert accounts.run("15") == "" and works(accounts, "15")
    assert accounts.run("11") == "created the account swarm-admin\n" and works(accounts, "11")
    assert accounts.run("11") == ""
    for server in ("15", "11", "15"):
        assert "is the one of this server again" in accounts.run(server)
        assert works(accounts, server) and (accounts.tmp / "15").read_text() == of15
        assert len(list(accounts.secrets.iterdir())) == 4
    assert 'a"b' not in (accounts.tmp / "args").read_text()  # never on a command line


def test_a_password_a_person_changed_is_written_down_by_the_person(accounts):
    accounts.run("15")
    accounts.run("11")
    (accounts.tmp / "15").write_text("changed by hand")
    assert "if swarm-admin has another one on this server, write it there" in accounts.run("15")
    accounts.file.write_text("changed by hand\n")
    assert accounts.run("15") == "" and works(accounts, "15")
    for server in ("11", "15", "11"):  # and it took nobody else's place
        accounts.run(server)
        assert works(accounts, server)
    # written down, and the other server came before anybody looked
    accounts.run("15")
    (accounts.tmp / "15").write_text("changed again")
    accounts.file.write_text("changed again")
    for server in ("11", "15", "11", "15"):
        accounts.run(server)
        assert works(accounts, server)
    assert (accounts.tmp / "15").read_text() == "changed again"


def test_a_password_that_two_servers_had_is_kept_for_the_other(accounts):
    """4.4 left one file and the data of 11, which 15 took over with its accounts."""
    for server in ("11", "15"):
        (accounts.tmp / server).write_text("of-4.4")
    accounts.file.write_text("of-4.4\n")
    accounts.run("15")
    (accounts.tmp / "15").write_text("changed by hand")
    accounts.file.write_text("changed by hand\n")
    for server in ("15", "11", "15", "11"):
        accounts.run(server)
        assert works(accounts, server)
    # the data of 11 carried over once more, and the 15 of before chosen again (STACKS.md)
    (accounts.tmp / "15").rename(accounts.tmp / "before")
    (accounts.tmp / "15").write_text("of-4.4")
    accounts.run("15")
    assert works(accounts, "15")
    (accounts.tmp / "before").rename(accounts.tmp / "15")
    accounts.run("15")
    assert works(accounts, "15") and (accounts.tmp / "15").read_text() == "changed by hand"


@pytest.mark.parametrize("how", ["STOP", "FULL"])
@pytest.mark.parametrize("begun", [False, True])
def test_a_run_that_ends_early_loses_no_password(accounts, begun, how):
    """At each step, on the first start of 11 or a later one; whichever server comes next."""
    kept = {}
    steps = range(1, 5) if how == "FULL" else range(1, 5 if begun else 9)
    for then in ("15", "11"):
        for at in steps if begun or how == "FULL" else [*steps, 100]:
            for path in (accounts.tmp / "11", *accounts.secrets.glob("*.password*")):
                path.unlink(missing_ok=True)
            (accounts.tmp / "15").write_text("of-15")
            accounts.file.write_text("of-15\n")
            accounts.run("15")
            if begun:
                accounts.run("11")
                accounts.run("15")
                kept = {"11": (accounts.tmp / "11").read_text()}
            accounts.run("11", **{how: at})
            for server in (then, "15", "11"):
                said = accounts.run(server)
                assert works(accounts, server), (at, then, server, said)
            assert (accounts.tmp / "15").read_text() == "of-15"  # nobody set it anew
            assert not kept or (accounts.tmp / "11").read_text() == kept["11"]


def test_a_server_that_does_not_answer_changes_no_password(accounts):
    """An error is no "wrong password"."""
    accounts.run("15")
    accounts.run("11")
    accounts.file.unlink()
    assert "answers a sign-in with 500" in accounts.run("15", CODE=500)
    assert (accounts.tmp / "15").read_text() == "made-on-15" and not accounts.file.exists()
    accounts.run("15")
    assert works(accounts, "15")
    accounts.run("15", LIST="fails")  # nor is it "there is no such account"
    accounts.run("15")
    assert works(accounts, "15") and (accounts.tmp / "15").read_text() == "made-on-15"


def test_without_the_secrets_a_new_one_is_set(accounts):
    (accounts.tmp / "15").write_text("nobody knows")
    assert "set a new password for swarm-admin" in accounts.run("15") and works(accounts, "15")
    assert accounts.run("15") == ""


def test_a_series_nobody_wrote_down_starts_nothing():
    run = {**os.environ, "SWARM_DOTENV_IGNORE": os.path.join(ROOT, "deploy", ".env"),
           "FORGEJO_SERIES": "12"}  # fmt: skip
    done = subprocess.run(["make", "compose", "ARGS=config -q"], cwd=ROOT, env=run,
                          capture_output=True, text=True)  # fmt: skip
    assert done.returncode and "series-12.yaml" in done.stderr + done.stdout


def test_the_runner_is_registered_for_its_repository_only():
    """Forgejo 15 takes a lone `-` after --secret-stdin for an argument of its own, and then
    ignores --scope: a runner for every repository."""
    text = read("scripts/forgejo_gates.sh")
    assert re.search(
        r"actions register --secret-stdin=true \\\n\s+--scope \"\$owner/\$repo\"", text
    )
    assert not re.search(r"--secret-stdin -(\s|$)", text)


def test_another_server_makes_the_runner_start_again(tmp_path):
    """Its registration is new; a runner that was refused once does not ask again."""
    text = read("scripts/forgejo_gates.sh")
    part = text[text.index("# another Forgejo refused") : text.index('[ -z "$checker" ] ||')]
    stub = tmp_path / "docker"
    stub.write_text(
        f'#!/bin/sh\ncase "$1 $3" in "inspect {{{{.Id}}}}") cat {tmp_path}/image ;; '
        "inspect*) echo the image ;; "
        f'*) echo "$*" >> {tmp_path}/log; [ ! -e {tmp_path}/no ] ;; esac\n'
    )
    stub.chmod(0o755)
    head = (f'set -euo pipefail; SECRETS={tmp_path}; repo=r; forgejo=f; RUNTIME={stub}; p=\n'
            "service() { echo the-runner; }\n")  # fmt: skip
    log = tmp_path / "log"
    for image, runner, restarts in (("a", "", 1), ("a", "", 1), ("b", "", 2), ("b", "changed", 3)):
        (tmp_path / "image").write_text(image)
        subprocess.run(["bash", "-c", f"{head}runner={runner}\n{part}"], check=True)
        assert log.read_text().count("restart the-runner") == restarts
    # a restart that failed is asked for again: the server is written down after it
    (tmp_path / "image").write_text("c")
    (tmp_path / "no").touch()
    assert subprocess.run(["bash", "-c", f"{head}runner=\n{part}"]).returncode
    assert (tmp_path / "runner-r.server").read_text() == "b\n"


def test_the_servers_container_is_this_projects():
    """Another product's container may have the name too, and one of an own project beside it."""
    text = read("scripts/forgejo_provision.sh")
    assert "name=forgejo" not in text and text.count("com.docker.compose.project=") == 1


JQ = """#!{python}
import json, sys
said = json.loads(sys.stdin.read() or "[]")
print("\\n".join([said["name"]] if sys.argv[2] == ".name" else said))
"""


@pytest.mark.parametrize("pages", [[["swarm-ready", "x"], ["role:backend"], []], [["x"]] * 9])
def test_the_labels_are_read_to_the_last_page_and_no_further(tmp_path, pages):
    """A page that came again and again held an older test for up to a minute (its server's
    stand-in knows one answer): it is the end too."""
    (tmp_path / "pages").write_text("".join(json.dumps(p) + "\n" for p in pages))
    curl = f"""#!/bin/sh
        cat > /dev/null
        echo "$3 $4" >> {tmp_path}/calls
        case "$4" in */labels\\?*) sed -n "${{4##*page=}}p" {tmp_path}/pages ;; esac"""
    for name, text in (("curl", curl), ("jq", JQ.format(python=sys.executable))):
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "FORGEJO_TOKEN": "t"}
    done = subprocess.run(["bash", os.path.join(ROOT, "scripts/forgejo_setup.sh")], env=env,
                          capture_output=True, text=True, timeout=30)  # fmt: skip
    assert done.returncode == 0, done.stderr
    asked = [c for c in (tmp_path / "calls").read_text().splitlines() if "page=" in c]
    made = [w for w in ("swarm-ready", "role:backend", "needs-human")
            if f"created the label {w}\n" in done.stdout]  # fmt: skip
    if pages[-1]:
        assert len(asked) == 2 and made == ["swarm-ready", "role:backend", "needs-human"]
    else:
        assert len(asked) == 3 and made == ["needs-human"]
