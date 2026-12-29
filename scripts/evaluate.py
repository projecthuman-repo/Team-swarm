#!/usr/bin/env python3
"""One command for the baseline, one per comparison (code-quality round Q13).

    evaluate.py baseline --pack <name> [--runs 3]
    evaluate.py compare --pack <name> --a "K=V,…" --b "K=V,…" [--name N] [--runs 3]
    evaluate.py compare-all --pack <name> [--runs 3] [--dry-run]

`baseline` records the environment the numbers come from — the capacity
probe, each model's `ollama show` (template, parameters, quantization) or
the vLLM service's arguments, every engine's version, the settings — in
eval/reports/<pack>/environment.json, and runs the pack under the current
defaults: label `default`, which is side A of every comparison, so it runs
once. On the smoke pack (`--pack smoke`, eval/golden) it is the smoke
runner's `--single baseline`.

`compare` runs one paired comparison: each side in its own process with its
settings over the current environment (the agent reads its settings at
import) — an engine that runs commands the model writes in its sealed
image — resumable (scripts/pack_eval.py's run files), then Q10's paired
comparison (agent/eval_stats.py). It writes eval/reports/<pack>/<name>.md
and one row (A, B, tasks, difference, interval, verdict) in
eval/reports/DECISIONS.md — a rerun replaces that comparison's row. A
default changes only on ADOPT (conventions/evaluation.md). A reviewer
comparison adopts only when B catches more seeded defects, passes no fewer
clean changes and its reviewer never errored.

`compare-all` runs the eleven comparisons in order, each resumable (a
comparison with a report is done), with a time estimate from the baseline
before it starts; `--dry-run` lists them with their settings and runs
nothing. Comparisons 6 and 10 (the context pack, lessons) need the
database at DATABASE_URL and are skipped where it is not reachable.

EVAL_Q16=0 restores the Q13 behaviour these Q16 fixes changed (D-081).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
import urllib.parse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import pack_eval  # noqa: E402
import review_eval  # noqa: E402

from agent import eval_stats  # noqa: E402

PACKS = os.path.join(ROOT, "eval", "packs")
RUNS = os.path.join(ROOT, "eval", "runs")
REPORTS = os.path.join(ROOT, "eval", "reports")
SMOKE = "smoke"
DEFAULT = "default"
# The model tags per capacity tier (Makefile: models, models-35b, models-bf16)
TIER_MODELS = {
    "9b-q4": "ollama/maxwell1500/ornith-9b:Q4_K_M",
    "9b-bf16": "ollama/maxwell1500/ornith-9b:bf16",
    "35b-q4": "ollama/maxwell1500/ornith-35b:Q4_K_M",
}
# An engine that is not aider runs in its own image (Codex's lane, Q12's sealed image)
SIDE_IMAGES = {"codex": "swarm-codex:dev", "mini-swe-agent": "swarm-engine-mini:dev"}
DECISIONS_HEAD = (
    "# Evaluation decisions\n\n"
    "One row per comparison (`make compare`, `make compare-all`). B − A is the\n"
    "difference in the resolved rate, paired by task (Q10). **A default changes\n"
    "only on ADOPT**, one commit per ADOPT (conventions/evaluation.md).\n\n"
    "| date | pack | comparison | A | B | tasks | difference (B − A) | 95 % interval "
    "| verdict |\n|---|---|---|---|---|---:|---:|---|---|\n"
)


# --- settings and labels ---------------------------------------------------------


def parse_settings(text: str) -> dict[str, str]:
    """ "K=V,K2=V2" (an empty value is kept: SWARM_GUIDANCE_FILES= turns guidance off)."""
    out = {}
    for part in (p.strip() for p in (text or "").split(",")):
        if not part:
            continue
        key, sep, value = part.partition("=")
        if not sep or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ValueError(f"not a setting: {part!r} (K=V)")
        out[key] = value
    return out


def show(settings: dict[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in settings.items()) or "(defaults)"


def label_for(settings: dict[str, str], hard_only: bool = False) -> str:
    """The run file's name: `default`, or the settings, filename-safe."""
    base = "+".join(f"{k}={v or 'empty'}" for k, v in sorted(settings.items())) or DEFAULT
    base = re.sub(r"[^A-Za-z0-9._=+-]", "_", base)
    return base + ("@swarm-hard" if hard_only else "")


# --- the comparisons ------------------------------------------------------------------


def runtime() -> str:
    return (os.environ.get("RUNTIME") or shutil.which("podman") or shutil.which("docker")
            or "docker")  # fmt: skip


def on_the_target_image(image: str) -> bool:
    """`image` stands on the target image deploy/.env names (`make eval-images`): it
    then has the tools the pack's tests need, as this host has them for the other side."""
    script = os.path.join(ROOT, "scripts", "dotenv_value.sh")
    layers = []
    try:
        base = os.environ.get("AGENT_IMAGE") or subprocess.run(
            [script, "AGENT_IMAGE"], capture_output=True, text=True).stdout  # fmt: skip
        if not base or base == "swarm-agent:dev":
            return False
        for name in (base, image):
            ask = [runtime(), "image", "inspect", "--format", "{{json .RootFS.Layers}}", name]
            proc = subprocess.run(ask, capture_output=True, text=True)
            if proc.returncode != 0:
                return False
            layers.append(json.loads(proc.stdout))
    except OSError:  # no container runtime here
        return False
    return layers[1][: len(layers[0])] == layers[0]


def capacity() -> dict:
    from agent import capacity as cap

    free = cap.probe_gpu()
    ram, cpus = cap.probe_host()
    spill = cap.detect_ollama_spill()
    return {
        "free_vram_mb": free,
        "ram_mb": ram,
        "cpus": cpus,
        "ollama_spill": spill,
        "can_serve": cap.compute_tiers(free, spill),
        # Q16 (C22): comparisons 6 and 10 run only where the database is reachable
        "database": pack_eval.database_reachable(),
        # what comparisons 6 and 7 stand on
        "signatures": pack_eval.indexed_signatures(),
        "target_images": [e for e, i in SIDE_IMAGES.items() if on_the_target_image(i)],
    }


def comparisons(env: dict | None = None, caps: dict | None = None) -> list[dict]:
    """The eleven comparisons of compare-all, in order. A = today's defaults
    unless said; B = the candidate. `skip` names why a row cannot run here
    (caps["database"] False: 6 and 10, which read and write the database;
    "signatures" 0: 6, whose pack would be empty; an engine not in
    "target_images": 7, whose image has not the tools the pack's tests need)."""
    from agent import engines

    env = os.environ if env is None else env
    caps = capacity() if caps is None else caps
    other = env.get("EVAL_REVIEW_MODEL", "")
    maker = env.get("EVAL_MAKER_MODEL", "")
    rows = [
        {
            "n": "1",
            "name": "sampling",
            "title": "the maker's sampling vs aider's fallback",
            "a": {},
            "b": {"SWARM_MODEL_SETTINGS": "0"},
        },
        {
            "n": "2",
            "name": "guidance",
            "title": "guidance on vs off",
            "a": {},
            "b": {"SWARM_GUIDANCE_FILES": ""},
        },
        {
            "n": "3",
            "name": "protection",
            "title": "test protection and fail-to-pass on vs off",
            "a": {},
            "b": {"PROTECT_TESTS": "0", "REPRO_ENFORCE": "0"},
        },
        {
            "n": "4",
            "name": "edit-format",
            "title": "edit format whole vs diff (the editor's)",
            "a": {},
            "b": {"AIDER_EDITOR_EDIT_FORMAT": "editor-diff"},
        },
        {
            "n": "5",
            "name": "architect",
            "title": "architect mode on vs off",
            "a": {},
            "b": {"SWARM_ARCHITECT": "0"},
        },
        {
            "n": "6",
            "name": "context-pack",
            "title": "context pack off vs on",
            "a": {},
            "b": {"CONTEXT_PACK": "1"},
        },
    ]
    for i, engine in enumerate(("codex", engines.MINI, engines.OPENHANDS)):
        row = {
            "n": f"7{'abc'[i]}",
            "name": f"engine-{engine}",
            "a": {},
            "title": f"aider vs {engine}",
            "b": {"AGENT_ENGINE": engine},
        }
        if engine in engines.NOT_EVALUABLE:
            row["skip"] = "not evaluable: " + engines.NOT_EVALUABLE[engine]
        elif engine not in caps.get("target_images", [engine]):
            row["skip"] = (
                f"{SIDE_IMAGES[engine]} does not stand on the pack's target image, so its "
                "tests would fail whatever the engine does: make eval-images"
            )
        rows.append(row)
    tiers = [t for t in caps.get("can_serve", []) if t in TIER_MODELS and t != "9b-q4"]
    eight = [
        {
            "name": f"model-{tier}",
            "a": {},
            "title": f"the default model vs the {tier} tier",
            "b": {"AIDER_MODEL": TIER_MODELS[tier]},
        }
        for tier in tiers
    ]
    if not tiers:
        served = ", ".join(caps.get("can_serve", []))
        eight.append(
            {
                "name": "model-tiers",
                "a": {},
                "b": {},
                "title": "each model tier and precision the host can serve",
                "skip": f"the capacity probe serves no other tier here ({served})",
            }
        )
    eight.append(
        {
            "name": "model-maker-gguf",
            "a": {},
            "b": {"AIDER_MODEL": maker} if maker else {},
            "title": "the community tag vs the maker's own GGUF",
        }
    )
    if not maker:
        eight[-1]["skip"] = "set EVAL_MAKER_MODEL to the maker's GGUF tag where it exists"
    rows += [{"n": f"8{chr(ord('a') + i)}", **row} for i, row in enumerate(eight)]
    rows += [
        {
            "n": "9",
            "name": "candidates",
            "title": "one candidate vs three, swarm-hard tasks (Q14)",
            "a": {},
            "b": {"SPECULATIVE_CANDIDATES": "3"},
            "hard_only": True,
        },
        {
            "n": "10",
            "name": "lessons",
            "title": "lessons from outcomes off vs on (Q15)",
            "a": {},
            "b": {"LESSONS_FROM_OUTCOMES": "1"},
        }
        if not pack_eval.q16_on()
        else {  # Q16 (C22): lessons reach an engine only through the context pack
            "n": "10",
            "name": "lessons",
            "title": "lessons from outcomes off vs on, with the context pack (Q15)",
            "a": {"CONTEXT_PACK": "1"},
            "b": {"CONTEXT_PACK": "1", "LESSONS_FROM_OUTCOMES": "1"},
        },
        {
            "n": "11a",
            "name": "reviewer-catch",
            "kind": "review",
            "title": "reviewers by catch rate (Q11): the author's model vs another family",
            "a": {},
            "b": {"VERIFIER_MODEL": other} if other else {},
        },
        {
            "n": "11b",
            "name": "review-author",
            "title": "no pre-push review vs the author's model",
            "a": {},
            "b": {"RUBRIC_ENABLED": "1"},
        },
        {
            "n": "11c",
            "name": "review-other",
            "title": "pre-push review: the author's model vs another family",
            "a": {"RUBRIC_ENABLED": "1"},
            "b": {"RUBRIC_ENABLED": "1", "VERIFIER_MODEL": other} if other else {},
        },
    ]
    for row in rows:
        if row["name"] in ("reviewer-catch", "review-other") and not other:
            row["skip"] = (
                "set EVAL_REVIEW_MODEL to a model of another family (make models "
                "REVIEW_MODEL=<tag>)"
            )
        if row["name"] in ("context-pack", "lessons") and caps.get("database") is False:
            if pack_eval.q16_on():  # C22: never a B that runs as A
                row["skip"] = (
                    "the database at DATABASE_URL is not reachable: the context pack and "
                    "lessons are read from it and written to it"
                )
        elif row["name"] == "context-pack" and caps.get("signatures") == 0:
            row["skip"] = "the context pack is empty, B would run as A: make index-repo first"
    return rows


# --- running a side -----------------------------------------------------------------------


def side_command(
    pack: str, settings: dict, runs: int, args, kind: str = "pack", hard_only: bool = False
) -> tuple[list[str], dict]:
    """(command, environment) for one side. An engine with its own image runs
    there, on the spine's internal network, with eval/ mounted — and (Q16) each
    task's base alone (side_bases, which run_side writes), never the mirror."""
    label = label_for(settings, hard_only)
    if kind == "review":
        return (
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "review_eval.py"),
                "--runs",
                str(runs),
                "--label",
                label,
            ],
            {**os.environ, **settings},
        )
    tail = ["--pack", pack, "--label", label, "--runs", str(runs)]
    if hard_only:
        tail.append("--hard-only")
    image = SIDE_IMAGES.get(settings.get("AGENT_ENGINE", ""))
    if image:
        network = os.environ.get("EVAL_NETWORK", "deploy_swarm-internal")
        cmd = [
            runtime(),
            "run",
            "--rm",
            "--network",
            network,
            *as_the_caller(),
            *as_this_host(pack, args),
            "-v",
            f"{os.path.join(ROOT, 'eval')}:/app/eval",
            "-e",
            "OLLAMA_API_BASE=http://ollama:11434",
            "-e",  # what Codex reads instead (deploy/compose.yaml, its lane)
            "CODEX_OSS_BASE_URL=http://ollama:11434/v1",
        ]
        mirror, env = args.mirror, dict(os.environ)
        if pack_eval.q16_on():
            # C29: the host's agent settings reach the image (their values from
            # podman's environment, never this command line); the row's own win
            for name in agent_setting_names():
                if name in os.environ and name not in settings:
                    cmd += ["-e", name]
            if "DATABASE_URL" not in settings:  # the database the side's lessons need
                env["DATABASE_URL"] = network_database_url()
                cmd += ["-e", "DATABASE_URL"]
            # the engine runs in this container: it gets each task's base alone
            if not mirror:
                pack_repository(pack, args)  # stop before the side: no source to write them
            cmd += ["-v", f"{os.path.abspath(side_bases(pack, label, args))}:/bases:ro"]
            tail += ["--bases", "/bases"]
        elif mirror:
            cmd += ["-v", f"{os.path.abspath(mirror)}:/mirror:ro"]
            tail += ["--mirror", "/mirror"]
        for key, value in settings.items():
            cmd += ["-e", f"{key}={value}"]
        return [*cmd, image, "python", "/app/scripts/shadow_eval.py", *tail], env
    tail += ["--packs-dir", args.packs_dir, "--runs-dir", args.runs_dir]
    if args.mirror:
        tail += ["--mirror", args.mirror]
    script = os.path.join(ROOT, "scripts", "shadow_eval.py")
    return [sys.executable, script, *tail], {**os.environ, **settings}


def as_the_caller() -> list[str]:
    """The flags that let a side write its results into eval/ and read its bases:
    git refuses a repository of another user, and the image's own user is one."""
    ids = f"{os.getuid()}:{os.getgid()}"
    keep = ["--userns=keep-id"] if "podman" in runtime() and os.getuid() else []
    return [*keep, "--user", ids, "-e", "HOME=/home/swarm"]


def target_venv(pack: str, args) -> str | None:
    """Where the target image of the pack's repository keeps its Python environment;
    None: it has none (another toolchain), or the repository is not here."""
    try:
        source = args.mirror or pack_repository(pack, args)
        with open(os.path.join(source, "uv.lock"), "rb") as f:
            return f"/opt/swarm-deps/{hashlib.sha256(f.read()).hexdigest()}/venv"
    except (OSError, SystemExit):
        return None


def as_this_host(pack: str, args) -> list[str]:
    """The flags that give a side the environment the other one has here: today's of
    the repository, for every task. By itself a target image looks for the environment
    of each task's own lockfile, and holds today's only."""
    venv = target_venv(pack, args)
    if venv is None:
        return []
    path = f"{venv}/bin:/opt/venv/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin"
    return ["-e", "SWARM_DEPS_ROOT=", "-e", f"PATH={path}"]


def lacks_the_environment(engine: str, pack: str, args) -> bool:
    """The engine's image stands on a target image, but on another repository's."""
    venv = target_venv(pack, args)
    if venv is None:
        return False
    look = [runtime(), "run", "--rm", "--network", "none", SIDE_IMAGES[engine], "test", "-d", venv]
    try:
        return subprocess.run(look, capture_output=True).returncode != 0
    except OSError:
        return True


def side_bases(pack: str, label: str, args) -> str:
    """Where run_side writes the bases a side in an image is given (Q16)."""
    return os.path.join(args.runs_dir, pack, f"{label}.bases")


def network_database_url() -> str:
    """DATABASE_URL as a side in an image reaches it: on the spine's internal
    network a database on this host is the `postgres` service (as
    OLLAMA_API_BASE is `ollama`)."""
    url = urllib.parse.urlsplit(pack_eval.database_url())
    if url.hostname in ("localhost", "127.0.0.1", "::1"):
        user = url.netloc.rpartition("@")[0]
        url = url._replace(netloc=f"{user}@postgres:5432" if user else "postgres:5432")
    return urllib.parse.urlunsplit(url)


def agent_setting_names() -> list[str]:
    """The documented agent settings (deploy/agent-settings.toml), and EVAL_Q16."""
    with open(os.path.join(ROOT, "deploy", "agent-settings.toml"), "rb") as f:
        return [s["name"] for s in tomllib.load(f)["setting"]] + ["EVAL_Q16"]


def pack_repository(pack: str, args) -> str:
    """The pack's repository when it is a local checkout (the source of the
    bases of a side in an image), else stop: that side needs MIRROR=."""
    from mine_pack import load_pack

    try:
        repos = {i["repository"] for i in load_pack(os.path.join(args.packs_dir, pack))}
    except (OSError, ValueError, KeyError):
        repos = set()
    if len(repos) == 1 and os.path.isdir(next(iter(repos))):
        return next(iter(repos))
    raise SystemExit(
        f"an engine in its own image cannot reach the pack's repository ({', '.join(repos)}): "
        "give a local checkout of it with MIRROR= (--mirror)"
    )


def run_side(pack, settings, runs, args, kind="pack", hard_only=False) -> list[dict]:
    cmd, env = side_command(pack, settings, runs, args, kind, hard_only)
    print(f"  side {show(settings)}: {shlex.join(cmd)}", flush=True)
    bases = side_bases(pack, label_for(settings, hard_only), args) if "--bases" in cmd else None
    if bases:  # each task's base alone, for the side in an image (Q16)
        from mine_pack import load_pack

        shutil.rmtree(bases, ignore_errors=True)
        source = args.mirror or pack_repository(pack, args)
        pack_eval.write_bases(load_pack(os.path.join(args.packs_dir, pack)), source, bases)
    try:
        proc = subprocess.run(cmd, env=env, cwd=ROOT)
    finally:
        if bases:
            shutil.rmtree(bases, ignore_errors=True)
    if proc.returncode != 0:
        raise SystemExit(
            f"the side {show(settings)} failed (exit {proc.returncode}); "
            "rerun the same command to resume"
        )
    results = load_side(pack, settings, args, kind, hard_only)
    refuse_unanswered(results, side_path(pack, settings, args, kind, hard_only), kind)
    return results


class NoResult(SystemExit):
    """A side that ran and says nothing: its comparison has no report (D-102)."""


def refuse_unanswered(results: list[dict], path: str, kind: str = "pack") -> None:
    """D-102: a side in which every run hit the time limit, or no reviewer ever
    answered (an error blocks, so it "catches" every defect), is no result: no
    report, no row in DECISIONS.md."""
    if not (results and pack_eval.q16_on()):
        return
    if kind == "review":
        if all(set(r.get("findings", {}).values()) == {"ERROR"} for r in results):
            raise NoResult(f"no reviewer answered in any of {len(results)} run(s); that is no "
                             f"result. Remove {path} to run them again.")  # fmt: skip
    elif all(r.get("timed_out") for r in results):
        raise NoResult(f"{pack_eval.ONLY_TIMEOUTS.format(len(results))} "
                         f"Remove {path} to run them again.")  # fmt: skip


def side_path(pack, settings, args, kind="pack", hard_only=False) -> str:
    label = label_for(settings, hard_only)
    if kind == "review":
        return review_eval.results_path(label)
    return os.path.join(args.runs_dir, pack, f"{label}.jsonl")


def load_side(pack, settings, args, kind="pack", hard_only=False) -> list[dict]:
    path = side_path(pack, settings, args, kind, hard_only)
    loader = review_eval.load_results if kind == "review" else pack_eval.load_results
    return loader(path)


# --- the environment --------------------------------------------------------------------


def _get(url: str, payload: dict | None = None) -> dict:
    import requests

    try:
        resp = (
            requests.post(url, json=payload, timeout=10)
            if payload is not None
            else requests.get(url, timeout=10)
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as err:  # noqa: BLE001 - recorded, never fatal: a probe of the host
        return {"error": f"{type(err).__name__}: {err}"}


def ollama_show(model: str) -> dict:
    """Ollama's `show` for a model: template, parameters, quantization."""
    name = model.split("/", 1)[1] if model.split("/", 1)[0] in ("ollama", "ollama_chat") else model
    base = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    out = _get(f"{base}/api/show", {"model": name})
    if "error" in out:
        return out
    details = out.get("details") or {}
    return {
        "template": out.get("template"),
        "parameters": out.get("parameters"),
        "quantization": details.get("quantization_level"),
        "parameter_size": details.get("parameter_size"),
        "family": details.get("family"),
    }


def vllm_service() -> dict:
    """The vLLM arguments the compose service runs, and what the server lists."""
    import yaml

    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        service = yaml.safe_load(f)["services"].get("vllm", {})
    base = os.environ.get("OPENAI_API_BASE", "http://localhost:8000/v1").rstrip("/")
    return {
        "command": service.get("command"),
        "image": service.get("image"),
        "served": _get(f"{base}/models"),
    }


def _version(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as err:
        return f"not available: {err}"
    out = (proc.stdout + proc.stderr).strip().splitlines()
    return out[-1] if proc.returncode == 0 and out else f"not available (exit {proc.returncode})"


def engine_versions() -> dict:
    from agent import engines

    with open(os.path.join(ROOT, "uv.lock"), "rb") as f:
        locked = {p["name"]: p.get("version") for p in tomllib.load(f)["package"]}
    home = engines.home()
    return {
        "aider": {
            "locked": locked.get("aider-chat"),
            "installed": _version(["aider", "--version"]),
        },
        "codex": {"installed": _version(["codex", "--version"])},
        "mini-swe-agent": {
            "locked": locked.get("mini-swe-agent"),
            "installed": _version(
                [
                    os.path.join(home, "mini", "bin", "python"),
                    "-c",
                    "import minisweagent; print(minisweagent.__version__)",
                ]
            ),
        },
        "openhands": {
            "locked": locked.get("openhands-sdk"),
            "evaluable": False,
            "why": engines.NOT_EVALUABLE.get(engines.OPENHANDS),
        },
    }


def environment() -> dict:
    from agent import verifier

    models = dict.fromkeys(
        m
        for m in (
            os.environ.get("AIDER_MODEL") or verifier.AGENT_MODEL_DEFAULT,
            os.environ.get("AIDER_EDITOR_MODEL"),
            os.environ.get("VERIFIER_MODEL"),
            os.environ.get("EVAL_REVIEW_MODEL"),
            os.environ.get("EVAL_MAKER_MODEL"),
        )
        if m
    )
    with open(os.path.join(ROOT, "deploy", "agent-settings.toml"), "rb") as f:
        names = [s["name"] for s in tomllib.load(f)["setting"]]
    return {
        "recorded": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "host": {"system": platform.platform(), "python": platform.python_version()},
        "capacity": capacity(),
        "models": {
            m: ollama_show(m) if not m.startswith("openai/") else {"served_by": "vLLM"}
            for m in models
        },
        "vllm": vllm_service(),
        "engines": engine_versions(),
        "settings": {n: os.environ[n] for n in names if n in os.environ},
    }


# --- the commands -----------------------------------------------------------------------------


def baseline(args) -> int:
    out_dir = os.path.join(args.reports_dir, args.pack)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "environment.json"), "w") as f:
        json.dump(environment(), f, indent=2)
        f.write("\n")  # it is committed: the hooks want a last line's end
    print(f"baseline: environment -> {os.path.join(out_dir, 'environment.json')}")
    if args.pack == SMOKE:  # the smoke pack (eval/golden): its own runner, one run
        cmd = [
            sys.executable,
            os.path.join(ROOT, "scripts", "shadow_eval.py"),
            "--single",
            "baseline",
        ]
        print(f"  {shlex.join(cmd)}", flush=True)
        return subprocess.run(cmd, cwd=ROOT).returncode
    results = run_side(args.pack, {}, args.runs, args)
    text, _ = pack_eval.report(DEFAULT, results)
    path = os.path.join(out_dir, "baseline.md")
    with open(path, "w") as f:
        f.write(f"{text}\n\nEnvironment: environment.json. Runs per task: {args.runs}.\n")
    print(f"baseline: {len(results)} run(s) -> {path}")
    return 0


def estimate_s(pack: str, sides: list[tuple[dict, bool]], runs: int, args) -> float | None:
    """Seconds still to run for these sides, from the baseline's mean wall time."""
    base = pack_eval.load_results(side_path(pack, {}, args))
    if not base:
        return None
    per_run = eval_stats.mean([r["wall_s"] for r in base])
    tasks = len({r["task"] for r in base})
    hard_tasks = tasks
    if pack_eval.q16_on() and any(hard for _, hard in sides):  # C31: only swarm-hard tasks run
        from mine_pack import load_pack

        instances = load_pack(os.path.join(args.packs_dir, pack))
        hard_tasks = sum(1 for i in instances if pack_eval.is_hard(i))
    total = 0.0
    for settings, hard in sides:
        done = len(load_side(pack, settings, args, "pack", hard))
        total += max((hard_tasks if hard else tasks) * runs - done, 0) * per_run
    return total


def _minutes(seconds: float | None) -> str:
    return (
        "unknown (no baseline yet: make baseline PACK=…)"
        if seconds is None
        else f"~{seconds / 60:.0f} min"
    )


def compare(args, row: dict | None = None) -> int:
    row = row or {
        "n": "-",
        "name": args.name or label_for(parse_settings(args.b)),
        "title": "",
        "a": parse_settings(args.a),
        "b": parse_settings(args.b),
    }
    kind, hard = row.get("kind", "pack"), row.get("hard_only", False)
    a_s, b_s = row["a"], row["b"]
    print(f"compare {row['n']} {row['name']}: A {show(a_s)} | B {show(b_s)}", flush=True)
    a = run_side(args.pack, a_s, args.runs, args, kind, hard)
    b = run_side(args.pack, b_s, args.runs, args, kind, hard)
    if not (a and b) and pack_eval.q16_on():
        raise NoResult("a side has no run: nothing was compared")
    verdict = None
    if kind == "review":
        text = review_eval.report("A", a, "B", b)
        comparison = review_eval.paired(a, b, seeded=True)
        if pack_eval.q16_on():  # C23: catch, pass on clean and B's errors decide together
            verdict = review_eval.verdict(a, b)
            text += f"\n\n**Verdict: {verdict}**"
    else:
        text, comparison = pack_eval.report("A", a, "B", b)
    out_dir = os.path.join(args.reports_dir, args.pack)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{row['name']}.md")
    with open(path, "w") as f:
        f.write(
            f"# {row['n']} {row['name']} — {row['title']}\n\nA: {show(a_s)}  \n"
            f"B: {show(b_s)}  \nruns per task: {args.runs}"
            f"{'; swarm-hard tasks only' if hard else ''}\n\n{text}\n"
        )
    decisions = os.path.join(args.reports_dir, "DECISIONS.md")
    if not os.path.exists(decisions):
        with open(decisions, "w") as f:
            f.write(DECISIONS_HEAD)
    today = datetime.date.today().isoformat()
    line = (
        f"| {today} | {args.pack} | {row['n']} {row['name']} | {show(a_s)} | "
        f"{show(b_s)} | {comparison.tasks} | {comparison.mean:+.3f} | "
        f"[{comparison.low:+.3f}, {comparison.high:+.3f}] | {verdict or comparison.verdict} |\n"
    )
    if pack_eval.q16_on():  # C30: one row per comparison — a rerun replaces it
        with open(decisions) as f:
            kept = [
                old
                for old in f.readlines()
                if old.split(" | ")[1:3] != [args.pack, f"{row['n']} {row['name']}"]
            ]
        with open(decisions, "w") as f:
            f.writelines([*kept, line])
    else:
        with open(decisions, "a") as f:
            f.write(line)
    print(f"  {comparison.row()} -> {path}")
    return 0


def pack_instances(args) -> list[dict]:
    from mine_pack import load_pack

    try:
        return load_pack(os.path.join(args.packs_dir, args.pack))
    except OSError:  # `smoke`, or no such pack: the plan is printed all the same
        return []


def check_named_models() -> None:
    """D-102: a second model that was never pulled makes its side red (a reviewer
    that does not answer blocks), and the comparison would call that a result."""
    if not pack_eval.q16_on():
        return
    for name in ("EVAL_REVIEW_MODEL", "EVAL_MAKER_MODEL", "AIDER_EDITOR_MODEL"):
        model = os.environ.get(name, "")
        if name == "EVAL_REVIEW_MODEL" and os.environ.get("VERIFIER_API_BASE"):
            continue  # the reviewers have a server of their own
        if (
            model
            and not model.startswith("openai/")
            and "404" in ollama_show(model).get("error", "")
        ):
            raise SystemExit(f"{name}={model}: the model server does not have it (make models); "
                             "nothing run")  # fmt: skip


def compare_all(args) -> int:
    rows = comparisons()
    for row in rows if pack_eval.q16_on() else []:
        engine, model = row["b"].get("AGENT_ENGINE"), row["b"].get("AIDER_MODEL")
        if row.get("skip"):
            continue
        if row.get("hard_only") and not any(pack_eval.is_hard(i) for i in pack_instances(args)):
            row["skip"] = "the pack has no swarm-hard task"
        elif engine in SIDE_IMAGES and lacks_the_environment(engine, args.pack, args):
            row["skip"] = (f"{SIDE_IMAGES[engine]} stands on another repository's target image: "
                           "make eval-images AGENT_IMAGE=<this one's>")  # fmt: skip
        elif model in TIER_MODELS.values() and "404" in ollama_show(model).get("error", ""):
            row["skip"] = f"{model} is not pulled: make models-bf16, make models-35b"
    runnable = [r for r in rows if not r.get("skip")]
    sides: dict = {}  # every pack side still to run, once (a side shared by two rows runs once)
    for r in runnable:
        if r.get("kind") != "review":
            for settings in (r["a"], r["b"]):
                hard = r.get("hard_only", False)
                sides.setdefault((tuple(sorted(settings.items())), hard), (settings, hard))
    total = estimate_s(args.pack, list(sides.values()), args.runs, args)
    print(f"compare-all on {args.pack}, {args.runs} run(s) per task; estimate {_minutes(total)}")
    for row in rows:
        line = f"{row['n']:>4}  {row['name']:18} {row['title']}"
        if row.get("skip") and pack_eval.q16_on() and row["b"]:  # what would run, and why not
            print(f"{line}\n        A: {show(row['a'])}\n        B: {show(row['b'])}"
                  f"{'  (swarm-hard tasks only)' if row.get('hard_only') else ''}"
                  f"\n        skipped: {row['skip']}")  # fmt: skip
            continue
        if row.get("skip"):
            print(f"{line}\n        skipped: {row['skip']}")
            continue
        print(
            f"{line}\n        A: {show(row['a'])}\n        B: {show(row['b'])}"
            f"{'  (swarm-hard tasks only)' if row.get('hard_only') else ''}"
            f"{'  (the review pack, eval/review)' if row.get('kind') == 'review' else ''}"
        )
    if args.dry_run:
        return 0
    if not pack_eval.load_results(side_path(args.pack, {}, args)):
        print(
            "compare-all: no baseline for this pack — run `make baseline PACK=…` first",
            file=sys.stderr,
        )
        return 2
    check_named_models()
    without = []
    for row in runnable:
        if os.path.exists(os.path.join(args.reports_dir, args.pack, f"{row['name']}.md")):
            print(f"{row['n']} {row['name']}: done (its report exists)")
            continue
        if row.get("kind") != "review":
            hard = row.get("hard_only", False)
            left = estimate_s(args.pack, [(row["a"], hard), (row["b"], hard)], args.runs, args)
            print(f"{row['n']} {row['name']}: estimate {_minutes(left)}", flush=True)
        try:
            compare(args, row)
        except SystemExit as err:  # NoResult, or a side that failed: the others go on
            print(f"{row['n']} {row['name']}: NO RESULT: {err}", file=sys.stderr)
            without.append(row["n"])
    if without:
        print(f"compare-all: no result for {', '.join(map(str, without))}", file=sys.stderr)
    return 1 if without else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("command", choices=["baseline", "compare", "compare-all"])
    p.add_argument("--pack", required=True, help="a mined pack (eval/packs/NAME) or `smoke`")
    p.add_argument("--runs", type=int, default=3, help="runs per task (default 3)")
    p.add_argument("--a", default="", help="compare: side A's settings, K=V,… (default: none)")
    p.add_argument("--b", default="", help="compare: side B's settings, K=V,…")
    p.add_argument("--name", help="compare: the report's name (default: from B)")
    p.add_argument("--mirror", help="a local checkout of the pack's repository")
    p.add_argument("--dry-run", action="store_true", help="compare-all: list, run nothing")
    p.add_argument("--packs-dir", default=PACKS)
    p.add_argument("--runs-dir", default=RUNS)
    p.add_argument("--reports-dir", default=REPORTS)
    args = p.parse_args(argv)
    if args.command == "baseline":
        return baseline(args)
    if args.command == "compare":
        if not args.b:
            p.error("compare needs --b (and optionally --a)")
        return compare(args)
    return compare_all(args)


if __name__ == "__main__":
    sys.exit(main())
