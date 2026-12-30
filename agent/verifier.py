"""Independent verifier with no shared author context (v4.1 T2.3).

The verified finding: author-model verification preserves author biases —
so the verifier never sees the author's conversation. It reviews ONLY the
diff + task spec (delivered through the Valkey hand-off store, T1.7 /
L0.3) from a fresh perspective. Its model request goes to
VERIFIER_API_BASE, which defaults to the Headroom proxy when
HEADROOM_ENABLED=1 — so the bundle is compressed in flight.

Tasks labelled swarm-hard fan out three parallel lenses — Architect /
Security / QA — whose findings are aggregated; any BLOCK verdict blocks.

    python -m agent.verifier <task_id>            # bundle from the hand-off store
    python -m agent.verifier --diff d.patch --spec s.md
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import os

import requests

from agent import gateway  # lane B
from agent.shared_context import get_handoff

log = logging.getLogger("verifier")


AGENT_MODEL_DEFAULT = "ollama/maxwell1500/ornith-9b:Q4_K_M"  # agent/sandbox.py's MODEL
# aider's (litellm's) provider prefixes whose model name the server lists without it
_PROVIDERS = ("ollama", "ollama_chat", "openai", "hosted_vllm")


def agent_endpoint() -> tuple[str, str]:
    """(endpoint, model name) of the agent's own model (code-quality round Q1).

    The endpoint is the one the agent's model is served on — the Headroom
    proxy when enabled (compresses in flight), else Ollama's OpenAI API for an
    `ollama/<tag>` model and OPENAI_API_BASE for an `openai/<name>` one — and
    the name is the agent's model under that endpoint's naming: aider's
    provider prefix dropped (`ollama/<tag>` -> `<tag>`, as Ollama lists it;
    `openai/<name>` -> vLLM's served name)."""
    model = os.environ.get("AIDER_MODEL") or AGENT_MODEL_DEFAULT
    provider, _, rest = model.partition("/")
    name = rest if rest and provider in _PROVIDERS else model
    if os.environ.get("HEADROOM_ENABLED", "") == "1":
        return os.environ.get("HEADROOM_URL", "http://headroom:8787/v1"), name
    if provider in ("ollama", "ollama_chat"):
        ollama = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
        return ollama + "/v1", name
    return os.environ.get("OPENAI_API_BASE", "http://localhost:11434/v1"), name


def _default_api_base() -> str:
    """The agent's model endpoint (Headroom when enabled) — kept for callers."""
    return agent_endpoint()[0]


def api_key_header() -> dict:
    """OPENAI_API_KEY, when there is one: the model gateway asks for its key."""
    key = os.environ.get("OPENAI_API_KEY", "")
    return {"headers": {"Authorization": f"Bearer {key}"}} if key not in ("", "none") else {}


# Q1: empty is unset; unset follows the agent (it used to be a fixed
# "Ornith-1.0-9B" on localhost, which no container could reach — D-061)
OPENAI_BASE = os.environ.get("VERIFIER_API_BASE") or agent_endpoint()[0]
MODEL = os.environ.get("VERIFIER_MODEL") or agent_endpoint()[1]

LENSES = {
    "architect": (
        "You are an independent ARCHITECT reviewer. Judge the diff for "
        "design coherence, unnecessary complexity, and surgical scope "
        "(only files the task names)."
    ),
    "security": (
        "You are an independent SECURITY reviewer. Judge the diff for "
        "injection, secret handling, path traversal, and privilege issues."
    ),
    "qa": (
        "You are an independent QA reviewer. Judge the diff for missing "
        "tests, unverified success criteria, and silent behavior changes."
    ),
}
VERDICT_INSTRUCTIONS = (
    "End with exactly one line: VERDICT: PASS or VERDICT: BLOCK — <reason>. "
    "You have ONLY the spec and diff below; do not assume any other context."
)


def review_with_lens(lens: str, bundle: str) -> dict:
    """One lens review over the hand-off bundle. Returns {lens, verdict, notes}."""
    prompt = f"{LENSES[lens]}\n{VERDICT_INSTRUCTIONS}\n\n{bundle}"
    try:
        resp = gateway.reviewed(prompt) or requests.post(  # lane B: REVIEW_ROUTE
            f"{OPENAI_BASE.rstrip('/')}/chat/completions",
            **api_key_header(),
            json={
                "model": MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
            },
            timeout=600,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
    except requests.RequestException as err:
        return {"lens": lens, "verdict": "ERROR", "notes": str(err)}
    return {"lens": lens, "verdict": parse_verdict(text), "notes": text[-1500:]}


def parse_verdict(text: str) -> str:
    for line in reversed(text.strip().splitlines()):
        if line.strip().upper().startswith("VERDICT:"):
            return "PASS" if "PASS" in line.upper() else "BLOCK"
    return "BLOCK"  # fail-closed: no explicit verdict = block


def aggregate(findings: list[dict], advisory_errors: tuple[str, ...] = ()) -> dict:
    """Any BLOCK blocks; ERRORs block too (fail-closed).

    `advisory_errors` names reviewers whose ERROR (unavailable, unparseable)
    is recorded in `findings` but does not block — the optional Codex
    reviewer unless CODEX_REVIEW_REQUIRED=1 (review R11). Their BLOCK blocks.
    """
    blocking = [
        f
        for f in findings
        if f["verdict"] != "PASS" and not (f["verdict"] == "ERROR" and f["lens"] in advisory_errors)
    ]
    return {
        "verdict": "PASS" if not blocking else "BLOCK",
        "findings": findings,
        "blocking": blocking,
    }


# v4.2 T7.8 — rubric grading mirrors Claude Code's Performance-Outcomes
# pattern: a rubric grader scores the result and forces exactly ONE
# revision on a miss, then escalates rather than looping forever.
RUBRIC = os.environ.get("VERIFIER_RUBRIC") or (  # Q1: empty = the built-in rubric
    "1. The diff addresses the task spec. "
    "2. It includes or updates tests. "
    "3. Scope is surgical (only files the task names). "
    "4. No secrets, debug prints, or TODOs left behind."
)
RUBRIC_PASS_THRESHOLD = float(os.environ.get("RUBRIC_PASS_THRESHOLD", "0.75"))


def grade_rubric(bundle: str) -> dict:
    """Score the bundle against the rubric. Returns {score, verdict, notes}
    (and error: True when the request failed).

    verdict MISS (< threshold) triggers one forced revision upstream; a
    second MISS escalates (T7.8), never an unbounded loop.
    """
    prompt = (
        "You are a rubric grader. Score the diff against each numbered "
        "criterion as pass(1)/fail(0). Reply with the fraction passed as "
        "'SCORE: N/M' on the last line.\n\nRubric:\n"
        f"{RUBRIC}\n\n{bundle}"
    )
    try:
        resp = gateway.reviewed(prompt) or requests.post(  # lane B: REVIEW_ROUTE
            f"{OPENAI_BASE.rstrip('/')}/chat/completions",
            **api_key_header(),
            json={
                "model": MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
            },
            timeout=600,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
    except requests.RequestException as err:
        # a MISS for the gate, as before; `error` says the grader did not answer (Q16)
        return {"score": 0.0, "verdict": "MISS", "notes": str(err), "error": True}
    score = parse_rubric_score(text)
    return {
        "score": score,
        "verdict": "HIT" if score >= RUBRIC_PASS_THRESHOLD else "MISS",
        "notes": text[-800:],
    }


def parse_rubric_score(text: str) -> float:
    """Parse 'SCORE: N/M' (bottom-up); fail-closed to 0.0."""
    import re

    for line in reversed(text.strip().splitlines()):
        m = re.search(r"SCORE:\s*(\d+)\s*/\s*(\d+)", line, re.I)
        if m:
            num, den = int(m.group(1)), int(m.group(2))
            return num / den if den else 0.0
    return 0.0


def verify(bundle: str, lenses: list[str] | None = None) -> dict:
    lenses = lenses or list(LENSES)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(lenses)) as ex:
        findings = list(ex.map(lambda x: review_with_lens(x, bundle), lenses))
    return aggregate(findings)


def main() -> None:
    logging.basicConfig(level="INFO")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("task_id", nargs="?", help="fetch bundle from the hand-off store")
    p.add_argument("--diff", help="path to a diff file")
    p.add_argument("--spec", help="path to a spec file")
    p.add_argument("--lens", action="append", choices=list(LENSES))
    args = p.parse_args()

    if args.task_id:
        bundle = get_handoff(args.task_id)
        if bundle is None:
            raise SystemExit(f"no hand-off bundle for task {args.task_id}")
    else:
        diff = open(args.diff).read() if args.diff else ""
        spec = open(args.spec).read() if args.spec else ""
        bundle = f"# Task spec\n{spec}\n\n# Diff under review\n{diff}"

    result = verify(bundle, args.lens)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
