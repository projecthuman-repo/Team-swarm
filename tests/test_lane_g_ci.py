"""Lane G: `make ci-local` in a terminal whose $BROWSER waits for somebody to click."""

import os
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_no_gate_waits_for_a_browser(tmp_path):
    text = open(f"{ROOT}/scripts/ci_local.sh").read()
    head = text[: text.index("\nstep ")].replace('cd "$(dirname "$0")/.."', "")
    ask = "timeout 5 python3 -c \"import webbrowser; print(webbrowser.open('http://localhost:9'))\""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "BROWSER": "sleep 60 #"}
    r = subprocess.run(["bash", "-c", f"{head}\n{ask}"], env=env, text=True, capture_output=True)
    assert r.returncode == 0 and r.stdout.strip() == "True", r.stderr
