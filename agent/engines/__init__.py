"""Two more engines to compare, sealed (code-quality round Q12).

`AGENT_ENGINE=mini-swe-agent` and `AGENT_ENGINE=openhands` sit beside aider,
Codex and a custom command. Both run commands the model writes, so neither
runs outside the sealed engine container (deploy/Containerfile.engine; a
compose profile on swarm-internal only) unless ENGINE_ON_HOST=1 says the host
is meant to. Each is locked in its own dependency group and installed in its
own environment, SWARM_ENGINE_HOME/<name> (/opt/engines in the image), and
runs with an in-process workspace: the task's clone, no container of its own.

What each adapter gives its engine, from the tool's own source at the pinned
version:

  model      the agent's model under its litellm name (AIDER_MODEL) — both
             engines call litellm, as aider does — on the endpoint the
             agent's environment carries (OLLAMA_API_BASE / OPENAI_API_BASE)
  limits     steps = the task's token budget / ENGINE_STEP_TOKENS (at least
             one); wall time = TASK_TIMEOUT_S less ENGINE_TIME_MARGIN_S (Q16,
             C35: the engine stops itself before the sandbox kills it)
  sampling   Q2's: the maker's values for an Ornith model, unless
             SWARM_MODEL_SETTINGS=0
  guidance   Q2's files plus the target's own AGENTS.md, within the same
             bound, in the form the engine takes instructions
  tokens     a parser for what the engine leaves behind

mini-swe-agent 2.4.6 (MIT, `mini`): `-y --exit-immediately -t <task>`, the
built-in `mini.yaml` — by its absolute path in the engine environment (Q16,
C32: a bare name is looked up in the task's clone first) — merged with the
swarm's config file (`-c`, JSON — which is YAML): `agent.system_template`
(mini.yaml's own, then the guidance, verbatim to Jinja — an `{% endraw %}` in
it too, Q16 C34), `agent.step_limit`, `agent.wall_time_limit_seconds`,
`model.model_name`, `model.model_kwargs`, `model.cost_tracking`; `-l 0`
(no cost limit: a local model has no price); the trajectory (`-o`) carries
each response's usage, which is the token count. MSWEA_CONFIGURED skips the
first-run questions, MSWEA_GLOBAL_CONFIG_DIR keeps its state in the task's
scratch directory.

Both engines import litellm, which fetches its model cost map from GitHub at
start unless LITELLM_LOCAL_MODEL_COST_MAP=True (Q16, C49: NO_EGRESS_ENV, set
by the sandbox for either engine and in the engine image).

OpenHands SDK 1.65.0 (MIT; the `openhands` CLI has no headless mode at this
version): agent/engines/openhands_run.py, run by the engine environment's
Python — the terminal (subprocess backend), file editor and task tracker
tools, no browser, the guidance as the system message suffix,
`max_iteration_per_run` = steps; at its wall time it asks the conversation
to stop (the SDK's own interrupt; Q16, C35) and exits 124; it prints the
conversation's accumulated token usage. The Zone C license gate refuses its
closure, so no image is built for it (NOT_EVALUABLE; docs/loop/OWNER_STOP.md).
"""

from __future__ import annotations

import glob
import json
import os
import re

MINI = "mini-swe-agent"
OPENHANDS = "openhands"
SEALED = (MINI, OPENHANDS)
# The engine image marks itself; nothing else creates this file.
SEALED_MARKER = "/etc/swarm/engine-sealed"
# Why an engine is built into no image (Q12: kept with its group and adapter).
NOT_EVALUABLE = {
    OPENHANDS: (
        "the Zone C license gate refuses its closure: func-timeout 4.3.5 (LGPL, via "
        "openhands-tools), lmnr-claude-code-proxy 0.2.0 (LicenseRef-Proprietary, via lmnr), "
        "and no license metadata for openhands-sdk, openhands-tools, agent-client-protocol, "
        "lupa and uritemplate"
    ),
}
# Q16 (C49): litellm (both engines) fetches its model cost map from GitHub at
# import unless told to use the copy it ships; aider sets this for itself
NO_EGRESS_ENV = {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}
# Q16 (C34): what Jinja takes for the end of a raw block (jinja2 3.1 lexer)
RAW_END = re.compile(r"\{%[-+]?\s*endraw\s*[-+]?%\}")
# mini.yaml's own system_template at 2.4.6 (minisweagent/config/mini.yaml)
MINI_SYSTEM_TEMPLATE = "You are a helpful assistant that can interact with a computer.\n"
OPENHANDS_RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openhands_run.py")
OPENHANDS_TOKENS = re.compile(r"^openhands tokens: prompt=(\d+) completion=(\d+)$", re.M)


class EngineRefused(Exception):
    """A sealed engine asked to run where it is not sealed."""


def home() -> str:
    return os.environ.get("SWARM_ENGINE_HOME", "/opt/engines")


def binary(engine: str) -> str:
    if engine == MINI:
        return os.path.join(home(), "mini", "bin", "mini")
    return os.path.join(home(), "openhands", "bin", "python")


def mini_builtin_config() -> str:
    """mini's own mini.yaml by its absolute path in the engine environment (Q16,
    C32): mini looks a bare `mini.yaml` up in its working directory — the
    task's clone — first, so a target's mini.yaml would replace it. Not
    installed: the path the image's Python (3.12) gives, which mini then
    refuses as missing — never a file in the clone."""
    lib = os.path.join(home(), "mini", "lib")
    tail = ("site-packages", "minisweagent", "config", "mini.yaml")
    found = sorted(glob.glob(os.path.join(lib, "python3*", *tail)))
    return found[-1] if found else os.path.join(lib, "python3.12", *tail)


def sealed_here() -> bool:
    return os.path.exists(SEALED_MARKER) or os.environ.get("ENGINE_ON_HOST", "0") == "1"


def check_host(engine: str) -> None:
    """Refuse a sealed engine outside its container (ENGINE_ON_HOST=1 allows it)."""
    if engine in SEALED and not sealed_here():
        raise EngineRefused(
            f"AGENT_ENGINE={engine} runs commands the model writes: it runs only in the "
            "sealed engine container (make engine-image; the `engines` compose profile). "
            "Set ENGINE_ON_HOST=1 to run it on this host anyway."
        )


def step_tokens() -> int:
    return max(int(os.environ.get("ENGINE_STEP_TOKENS", "8000")), 1)


def wall_time(timeout_s: int) -> int:
    """The engine's own wall time inside the sandbox's TASK_TIMEOUT_S (Q16, C35):
    ENGINE_TIME_MARGIN_S less, so mini's limit and the OpenHands runner's stop
    take effect (and the tokens are counted) before the sandbox kills the
    process; at least half of it. ENGINE_TIME_MARGIN_S=0: the same, as Q12."""
    margin = max(int(os.environ.get("ENGINE_TIME_MARGIN_S", "120")), 0)
    return max(timeout_s - margin, timeout_s // 2, 1)


def limits(budget_tokens: int, timeout_s: int) -> tuple[int, int]:
    """(steps, wall seconds) for one engine run."""
    return max(budget_tokens // step_tokens(), 1), timeout_s


def sampling(model: str) -> dict:
    """Q2's sampling for `model` as litellm keyword arguments ({} = the engine's own)."""
    from agent.sandbox import model_settings, model_settings_on

    entries = model_settings([model]) if model_settings_on() else []
    if not entries:
        return {}
    known = {"temperature": entries[0].get("use_temperature")}
    return {**{k: v for k, v in known.items() if v is not None}, **entries[0]["extra_params"]}


def mini_config(guidance: str, steps: int, seconds: int, model: str) -> dict:
    template = MINI_SYSTEM_TEMPLATE
    if guidance:  # verbatim: the system template is rendered with Jinja
        # Q16 (C34): an endraw in the text would close the block; it is given back
        # as a string between two raw blocks (it holds no quote or backslash)
        guidance = RAW_END.sub(lambda m: "{% endraw %}{{ '" + m[0] + "' }}{% raw %}", guidance)
        template += "\n{% raw %}" + guidance + "{% endraw %}\n"
    return {
        "agent": {
            "system_template": template,
            "step_limit": steps,
            "wall_time_limit_seconds": seconds,
        },
        "model": {
            "model_name": model,
            "model_kwargs": sampling(model),
            "cost_tracking": "ignore_errors",
        },
    }


def mini_env(workdir: str) -> dict:
    return {
        "MSWEA_CONFIGURED": "1",
        "MSWEA_SILENT_STARTUP": "1",
        "MSWEA_COST_TRACKING": "ignore_errors",
        "MSWEA_GLOBAL_CONFIG_DIR": os.path.join(workdir, "mini-home"),
    }


def setup(
    engine: str, workdir: str, guidance: str, budget_tokens: int, timeout_s: int, model: str
) -> list[str]:
    """Write the engine's configuration into the task's scratch directory and
    return the arguments engine_cmd() adds."""
    steps, seconds = limits(budget_tokens, timeout_s)
    if engine == MINI:
        path = os.path.join(workdir, "mini-swarm.yaml")
        with open(path, "w") as f:
            json.dump(mini_config(guidance, steps, seconds, model), f, indent=2)
        trajectory = os.path.join(workdir, "mini.traj.json")
        return ["-c", mini_builtin_config(), "-c", path, "-o", trajectory]
    args = ["--model", model, "--max-iterations", str(steps), "--timeout", str(seconds)]
    for key, value in sampling(model).items():
        if key == "num_ctx":  # F-10: the runner has no such option; the server's is the same
            continue
        if key == "extra_body":
            value = value.get("top_k")
            key = "top_k"
        args += [f"--{key.replace('_', '-')}", str(value)]
    if guidance:
        path = os.path.join(workdir, "openhands-guidance.md")
        with open(path, "w") as f:
            f.write(guidance)
        args += ["--guidance-file", path]
    return args


def command(engine: str, message: str, extra: list[str]) -> list[str]:
    """The engine's non-interactive invocation (the model is in its config)."""
    if engine == MINI:
        return [binary(MINI), "-y", "--exit-immediately", "-l", "0", *extra, "-t", message]
    return [binary(OPENHANDS), OPENHANDS_RUNNER, *extra, "--task", message]


def tokens(engine: str, output: str, extra: list[str]) -> int:
    """Tokens one run spent: mini's trajectory, or the OpenHands runner's line."""
    if engine == OPENHANDS:
        found = OPENHANDS_TOKENS.findall(output)
        return sum(int(p) + int(c) for p, c in found[-1:])
    try:
        with open(extra[extra.index("-o") + 1]) as f:
            trajectory = json.load(f)
    except (OSError, ValueError, IndexError):
        return 0
    total = 0
    for message in trajectory.get("messages", []):
        usage = ((message.get("extra") or {}).get("response") or {}).get("usage") or {}
        total += int(usage.get("total_tokens") or 0) or (
            int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
        )
    return total
