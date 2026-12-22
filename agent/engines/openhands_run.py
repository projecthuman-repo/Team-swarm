#!/usr/bin/env python3
"""The OpenHands engine, non-interactive (code-quality round Q12).

Run by the OpenHands engine environment's Python (SWARM_ENGINE_HOME/openhands)
in the task's clone, which is the workspace — in process: the SDK's local
workspace, the terminal tool's subprocess backend, no container of its own.
Built from the SDK's own source at openhands-sdk / openhands-tools 1.65.0:
the default preset's tools without the browser (TerminalTool, FileEditorTool,
TaskTrackerTool), `AgentContext.system_message_suffix` for the guidance,
`Conversation(max_iteration_per_run=…)`, and the conversation's accumulated
token usage, printed last as

    openhands tokens: prompt=<n> completion=<n>

The model's endpoint comes from the environment (OLLAMA_API_BASE for an
`ollama/` model, else OPENAI_API_BASE), as does its key (OPENAI_API_KEY);
nothing secret is on the command line. `--dry-run` builds the agent and the
conversation and exits: the check that the SDK accepts every argument.

At `--timeout` seconds a timer thread interrupts the conversation — the SDK's
own stop, which takes effect between steps — and the runner exits 124 after
the tokens line (Q16, C35: a SIGALRM exception raised inside `run()` was
caught by the SDK and the run went on).
"""

from __future__ import annotations

import argparse
import os
import sys
import threading


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--model", required=True, help="the litellm model name (AIDER_MODEL)")
    p.add_argument("--max-iterations", type=int, required=True, help="steps for this run")
    p.add_argument("--timeout", type=int, required=True, help="wall time for this run, seconds")
    p.add_argument("--temperature", type=float)
    p.add_argument("--top-p", type=float)
    p.add_argument("--top-k", type=float)
    p.add_argument("--guidance-file", help="appended to the system message")
    p.add_argument("--task", required=True, help="the task message")
    p.add_argument("--dry-run", action="store_true", help="build the conversation and exit")
    return p.parse_args(argv)


def build(args: argparse.Namespace, workspace: str):
    from openhands.sdk import LLM, Agent, AgentContext, Conversation, Tool
    from openhands.tools.file_editor import FileEditorTool
    from openhands.tools.task_tracker import TaskTrackerTool
    from openhands.tools.terminal import TerminalTool
    from pydantic import SecretStr

    base = (
        os.environ.get("OLLAMA_API_BASE")
        if args.model.split("/", 1)[0] in ("ollama", "ollama_chat")
        else os.environ.get("OPENAI_API_BASE")
    )
    sampling = {
        k: v
        for k, v in (
            ("temperature", args.temperature),
            ("top_p", args.top_p),
            ("top_k", args.top_k),
        )
        if v is not None
    }
    llm = LLM(
        model=args.model,
        base_url=base,
        usage_id="agent",
        api_key=SecretStr(os.environ.get("OPENAI_API_KEY") or "none"),
        **sampling,
    )
    guidance = None
    if args.guidance_file:
        with open(args.guidance_file) as f:
            guidance = f.read()
    tools = [
        Tool(name=TerminalTool.name, params={"terminal_type": "subprocess"}),
        Tool(name=FileEditorTool.name),
        Tool(name=TaskTrackerTool.name),
    ]
    context = AgentContext(system_message_suffix=guidance, load_project_skills=False)
    agent = Agent(
        llm=llm, tools=tools, agent_context=context, system_prompt_kwargs={"cli_mode": True}
    )
    return Conversation(
        agent=agent, workspace=workspace, visualizer=None, max_iteration_per_run=args.max_iterations
    )


def tokens_line(conversation) -> str:
    usage = conversation.conversation_stats.get_combined_metrics().accumulated_token_usage
    prompt = usage.prompt_tokens if usage else 0
    completion = usage.completion_tokens if usage else 0
    return f"openhands tokens: prompt={prompt} completion={completion}"


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    conversation = build(args, os.getcwd())
    if args.dry_run:
        print(tokens_line(conversation))
        return 0

    timed_out = threading.Event()

    def out_of_time():
        timed_out.set()
        conversation.interrupt()  # callable from any thread; the run stops between steps

    timer = threading.Timer(args.timeout, out_of_time)
    timer.daemon = True
    try:
        conversation.send_message(args.task)
        timer.start()  # a stop before run() would be undone by its start
        conversation.run()
    except Exception:
        if not timed_out.is_set():  # the stop's own error, if any, is the timeout
            raise
    finally:
        timer.cancel()
        print(tokens_line(conversation), flush=True)
    if timed_out.is_set():
        print(f"the engine ran out of its {args.timeout} s", file=sys.stderr)
        return 124
    return 0


if __name__ == "__main__":
    sys.exit(main())
