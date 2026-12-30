#!/usr/bin/env python3
"""The workflow of the local check, from a repository's checks profile (P2).

    render_gates.py < .swarm/checks.toml     prints it; scripts/forgejo_admin.py
                                             commits it to `integration`

One job, `gates`, on pull requests into `integration`, defined by `integration`
(pull_request_target). Its one shell step asks the service `gate-checker`, which
runs the profile's stages in order on the merge result, in a container without
network or secrets, and prints what they said (agent/ci_checker.py). The runner
itself never holds a pull request's code.
"""

from __future__ import annotations

import os
import shlex
import sys

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from agent import checks_profile  # noqa: E402

NAME, JOB, EVENT = "swarm-gates", "gates", "pull_request_target"
CONTEXT = f"{NAME} / {JOB} ({EVENT})"  # what Forgejo calls the job's status
PATH = f".forgejo/workflows/{NAME}.yaml"

WORKFLOW = """\
# Written by the swarm (scripts/render_gates.py) from {profile}.
# A pull request into `integration` is merged when this job is green and the
# swarm's checker has approved the commit. Both are decided by the files on
# `integration`: a pull request that changes them does not change its own check,
# and waits for a human.
#
# The stages, in order, on the pull request's merge result:
{stages}
name: {name}
on:
  {event}:
    branches: [integration]
    types: [opened, synchronize, reopened]
jobs:
  {job}:
    runs-on: {name}
    steps:
      - name: the profile's stages, in a container without network or secrets
        env:
          NUMBER: ${{{{ github.event.pull_request.number }}}}
        run: |
          url="http://${{GATE_CHECKER:-gate-checker}}:8300/check/$NUMBER"
          wget -q -T 300 -O - "$url" | tee "$HOME/verdict"
          [ "$(tail -n 1 "$HOME/verdict")" = "verdict: green" ]
"""


def render(text: str | None) -> str:
    """`text`: the checks profile; None = the repository has none, and is judged by
    the gate of agent/sandbox.py without one."""
    if text is None:
        text = '[[full]]\nrun = ["ruff", "check", "."]\n[[full]]\nrun = ["pytest", "-q"]\n'
    profile = checks_profile.parse(text)
    stages = []
    for stage in checks_profile.STAGES:
        for one in getattr(profile, stage):
            on = f"   (the changed files of {' '.join(one.files)})" if one.files else ""
            stages.append(f"#   {stage}: {shlex.join(one.run)}{on}")
    # a profile's text cannot leave its comment
    stages = [line.replace("\r", " ").replace("\n", " ") for line in stages]
    return WORKFLOW.format(profile=checks_profile.PATH, stages="\n".join(stages) or "#   none",
                           name=NAME, job=JOB, event=EVENT)  # fmt: skip


def own_gates(name: str, text: str) -> tuple[str, str] | None:
    """(the status it posts, what it runs on) when the workflow file `name` is the
    repository's own and has a job `gates`."""
    flow = yaml.safe_load(text)
    if not isinstance(flow, dict) or flow.get("name") == NAME:
        return None
    job = flow["jobs"].get(JOB) if isinstance(flow.get("jobs"), dict) else None
    if not isinstance(job, dict):
        return None
    on = job.get("runs-on") or ""
    label = " ".join(map(str, on)) if isinstance(on, list) else str(on)
    return f"{flow.get('name') or name} / {job.get('name') or JOB} (*)", label


if __name__ == "__main__":
    sys.stdout.write(render(sys.stdin.read()))
