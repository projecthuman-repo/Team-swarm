import hashlib
import os
import pathlib
import subprocess

import iniconfig

DEPS = pathlib.Path(os.environ["SWARM_DEPS_ROOT"])
HERE = pathlib.Path(__file__).resolve().parent


def kept(lockfile):
    return DEPS / hashlib.sha256(lockfile.read_bytes()).hexdigest() / "venv"


def test_the_project_with_uv_has_its_packages():
    assert pathlib.Path(iniconfig.__file__).is_relative_to(kept(HERE / "uv.lock"))


def test_the_one_with_a_requirements_file_has_its_own():
    say = "import iniconfig; print(iniconfig.__file__)"
    venv = kept(HERE.parent / "pip" / "requirements.txt")
    out = subprocess.run([venv / "bin" / "python", "-c", say], capture_output=True, text=True)
    assert pathlib.Path(out.stdout.strip()).is_relative_to(venv), out.stderr
