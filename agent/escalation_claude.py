"""Claude Code / Agent SDK escalation on the API-fallback lane (v4.2 T7.7).

The hard ~5% of tasks the local Ornith tier fails can be escalated to
Claude Opus 4.8 via the Claude Agent SDK. This is DELIBERATELY confined to
the API-fallback lane (DR-3 / T4.3):

  - it is Claude-model-only and needs Anthropic egress, so it CANNOT run
    in the sealed agent container (Hard Rule 1);
  - it only runs behind ROUTE_API_FALLBACK=1 (explicit opt-in);
  - the Anthropic key is an OpenBao lease (Hard Rule 7), never in env;
  - the returned patch goes back through the SAME green-build gate (T2.1)
    as any other engine before a PR — escalation buys a better attempt,
    not a bypass.

claude-agent-sdk is optional (opt-in requirements); absent, this raises a
clear SystemExit rather than an ImportError, and the task simply stays on
the normal local retry/failure path.

    ROUTE_API_FALLBACK=1 python -m agent.escalation_claude <task_id>
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os

log = logging.getLogger("escalation-claude")

ROUTE_API_FALLBACK = os.environ.get("ROUTE_API_FALLBACK", "0") == "1"
# what one call may cost, and take: the SDK and this process end it there (lane G, A-7)
MAX_USD = float(os.environ.get("ESCALATION_MAX_USD") or 1)
TIMEOUT_S = float(os.environ.get("ESCALATION_CALL_TIMEOUT_S") or 900)
CLAUDE_MODEL = os.environ.get("ESCALATION_MODEL", "claude-opus-4-8")
CLAUDE_SECRET = os.environ.get("ESCALATION_SECRET_NAME", "claude")


class EscalationUnavailable(RuntimeError):
    """Raised when escalation is disabled or its optional dep is absent."""


def _load_sdk():
    try:
        import claude_agent_sdk  # noqa: F401

        return claude_agent_sdk
    except ImportError as err:
        raise EscalationUnavailable(
            "claude-agent-sdk not installed (optional extra `escalation`: "
            "`uv sync --extra escalation`). Task stays on the local retry path."
        ) from err


def escalation_enabled() -> bool:
    """Structural gate: escalation exists ONLY behind the opt-in flag."""
    return ROUTE_API_FALLBACK


def build_prompt(spec: str, failing_diff: str, check_output: str) -> str:
    from agent.sandbox import lane_rules  # Q16 (C11): the worker's rules, by its switches

    rules = lane_rules(spec)
    return (
        "A local coding agent failed this task after its repair budget. "
        "Produce a corrected unified diff. Address the failing checks "
        "exactly; keep the change surgical.\n\n"
        f"# Task spec\n{spec}\n\n"
        + (f"# Rules\n{rules}\n\n" if rules else "")
        + f"# Last (failing) attempt\n{failing_diff}\n\n"
        f"# Failing check output\n{check_output[-3000:]}\n"
    )


async def _within(messages, seconds: float):
    """The messages, until `seconds` after the first was asked for."""
    end, one = asyncio.get_running_loop().time() + seconds, aiter(messages)
    try:
        while True:
            left = end - asyncio.get_running_loop().time()
            try:
                yield await asyncio.wait_for(anext(one), max(left, 0.001))
            except StopAsyncIteration:
                return
            except TimeoutError:
                raise EscalationUnavailable(
                    f"Claude did not end within {seconds:.0f} s (ESCALATION_CALL_TIMEOUT_S)"
                ) from None
    finally:
        close = getattr(messages, "aclose", None)
        if close:
            await close()


async def escalate(spec: str, failing_diff: str, check_output: str) -> str:
    """Run the SDK query() against Claude; return the proposed patch text.

    The result is NOT applied here — the caller feeds it back through the
    green-build gate (run_sandboxed_aider-equivalent) before any PR.
    """
    if not escalation_enabled():
        raise EscalationUnavailable(
            "ROUTE_API_FALLBACK=0: escalation is off; fail closed to local retry."
        )
    sdk = _load_sdk()

    # Key as an OpenBao lease (Hard Rule 7). It goes to the SDK's CLI process
    # only (options.env) — never into this process's environment, which the
    # lane's gate subprocesses inherit.
    from agent.openbao import lease_secret

    try:
        # a blocking HTTP call, off the event loop: the lane's heartbeat runs on it (R12)
        key = await asyncio.to_thread(lease_secret, CLAUDE_SECRET, field="api_key")
    except Exception as err:  # noqa: BLE001 - lease failure must be explicit
        raise EscalationUnavailable(f"could not lease Claude key: {err}") from err
    key = key.strip()
    if not key:  # the CLI would then use the login of this machine's user, unasked
        raise EscalationUnavailable("the leased Claude key is blank")

    prompt = build_prompt(spec, failing_diff, check_output)
    chunks: list[str] = []
    # claude-agent-sdk 0.2.x: async query(prompt=, options=); ClaudeAgentOptions
    # carries the model, `tools=[]` (no built-in tools: the lane wants a patch
    # as text, not edits or commands on this host) and the CLI's environment;
    # `setting_sources=[]`: neither this user's settings, hooks and CLAUDE.md nor
    # this checkout's AGENTS.md, which is written for another agent.
    options = sdk.ClaudeAgentOptions(
        model=CLAUDE_MODEL,
        tools=[],
        setting_sources=[],
        env={"ANTHROPIC_API_KEY": key},
        max_budget_usd=MAX_USD,
    )
    try:
        async for message in _within(sdk.query(prompt=prompt, options=options), TIMEOUT_S):
            data = getattr(message, "data", None)
            if isinstance(data, dict) and "apiKeySource" in data:
                log.info("claude: model %s, key from %s", data.get("model"), data["apiKeySource"])
            if getattr(message, "total_cost_usd", None) is not None:
                log.info("claude: cost %.4f USD", message.total_cost_usd)
            if getattr(message, "is_error", False):
                why = getattr(message, "result", None) or getattr(message, "subtype", None)
                raise EscalationUnavailable(f"Claude run failed: {why or 'no detail'}")
            text = getattr(message, "result", None) or getattr(message, "text", None)
            if text:
                chunks.append(str(text))
    except EscalationUnavailable:
        raise
    except Exception as err:  # noqa: BLE001 - the SDK's own errors (CLI not found,
        # connection, process, JSON decode) are all "no escalation happened"
        raise EscalationUnavailable(f"Claude Agent SDK error: {type(err).__name__}: {err}") from err
    return "\n".join(chunks)


def main() -> None:
    logging.basicConfig(level="INFO")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spec", default="")
    p.add_argument("--diff", default="")
    p.add_argument("--checks", default="")
    args = p.parse_args()
    try:
        patch = asyncio.run(escalate(args.spec, args.diff, args.checks))
    except EscalationUnavailable as err:
        raise SystemExit(str(err)) from err
    print(patch)


if __name__ == "__main__":
    main()
