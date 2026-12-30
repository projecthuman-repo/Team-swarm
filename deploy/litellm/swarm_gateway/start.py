"""Start the gateway with the hosted routes that are on (../entrypoint.sh, HOSTED_ROUTES=1).

    python -m swarm_gateway.start --config <LiteLLM's configuration> <more for litellm>

Reads ../routes.toml and HOSTED_ROUTE_CAPS, leases the keys from OpenBao into this
process, writes each route's state to the ledger, prints one line per route, adds the
live ones to the configuration and becomes LiteLLM. The configuration file names no key.
With nothing on, the gateway is the local one.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from typing import Any

from swarm_gateway import routes
from swarm_gateway.bao import Bao
from swarm_gateway.ledger import Ledger

ROUTES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "routes.toml")
AGENTS_SECRET = "gateway-agents"  # where the agents lease their key, not a key  # nosec B105
LEDGER_S = 10  # one statement, its connection included
WAIT_S = 30  # after a reboot OpenBao and Postgres start at the same moment as the gateway


def say(text: str) -> None:
    print(f"litellm: {text}", flush=True)


def patient(lease: Callable[[str], str], wait_s: float) -> Callable[[str], str]:
    """`lease`, asked again while OpenBao does not answer, `wait_s` in all."""
    end = time.monotonic() + wait_s

    def ask(name: str) -> str:
        while True:
            try:
                return lease(name)
            except OSError:
                if time.monotonic() >= end:
                    raise
                time.sleep(1)

    return ask


def off(states: list[routes.State], why: str) -> list[routes.State]:
    return [routes.State(s.route, s.cap_usd, "", s.why or why) for s in states]


def postgres(url: str) -> Callable[..., Awaitable[Any]]:
    """One statement on a connection of its own: a hosted call takes seconds, and a
    connection that died overnight cannot fail the first request of the morning."""
    import psycopg

    async def first(sql: str, *args: Any) -> Any:
        async with (
            asyncio.timeout(LEDGER_S),
            await psycopg.AsyncConnection.connect(
                url, autocommit=True, cursor_factory=psycopg.AsyncRawCursor
            ) as conn,
        ):
            cursor = await conn.execute(sql, args)
            return await cursor.fetchone() if cursor.description else None

    return first


async def written(ledger: Ledger, states: list[routes.State]) -> list[routes.State]:
    """The states, written down for `make status`; all off when that is not possible."""
    try:
        await ledger.forget_all_but([s.route.name for s in states])
        for s in states:
            await ledger.register(s.route.name, s.live, s.why, s.cap_usd)
    except Exception as err:  # noqa: BLE001 - whatever is wrong with it, no hosted call
        kind = type(err).__name__
        if kind == "UndefinedTable":
            return off(states, "the ledger of the caps is missing: make migrate")
        return off(states, f"the ledger of the caps does not answer ({kind})")
    return states


def configured(config: dict, names: list[str]) -> dict:
    """LiteLLM's configuration with a deployment for every name clients may ask for."""
    from swarm_gateway import server

    for name in names:
        config["model_list"].append({
            "model_name": name,
            # no pause after a refusal: the next request may be smaller, or the cap higher
            "litellm_params": {"model": f"{server.PROVIDER}/{name}", "cooldown_time": 0},
        })  # fmt: skip
    config.setdefault("litellm_settings", {})["custom_provider_map"] = [
        {"provider": server.PROVIDER, "custom_handler": "swarm_gateway.server.hosted"}
    ]
    config.setdefault("general_settings", {})["custom_auth"] = "swarm_gateway.server.authorize"
    return config


def decided(env: dict[str, str]) -> tuple[list[routes.State], Ledger]:
    """Every route's state, printed and written down, and the agents' key in OpenBao."""
    bao = Bao(env.get("OPENBAO_ADDR", ""), env.get("OPENBAO_TOKEN", ""))
    ledger = Ledger(postgres(env.get("ROUTES_LEDGER_URL", "")))
    try:
        known = routes.load(ROUTES)
    except routes.Unreadable as err:
        say(f"no hosted route: {err}")
        return [], ledger
    states = routes.decide(known, env.get("HOSTED_ROUTE_CAPS", ""), patient(bao.lease, WAIT_S))
    if any(s.live for s in states):
        from swarm_gateway import server

        try:
            bao.store(AGENTS_SECRET, server.agents_key(env["LITELLM_MASTER_KEY"]))
        except OSError as err:
            states = off(states, f"the agents' key cannot be put in OpenBao ({type(err).__name__})")
    states = asyncio.run(written(ledger, states))
    for state in states:
        say(routes.line(state))
    return states, ledger


def main(argv: list[str]) -> None:
    """`argv` is the command line of `litellm`, which this process becomes."""
    # The image carries LiteLLM's enterprise package, whose licence is not one the swarm may
    # use, and `import litellm` loads it. So this comes before anything that imports litellm.
    sys.modules["litellm_enterprise"] = None  # type: ignore[assignment]
    if not os.environ.get("LITELLM_MASTER_KEY"):
        sys.exit("litellm: LITELLM_MASTER_KEY is empty: start the gateway with make litellm-routes")
    path = argv[argv.index("--config") + 1]
    states, ledger = decided(dict(os.environ))
    behind = routes.groups(states)
    if behind:
        with_routes(path, behind, ledger)
    else:
        say("no hosted route is on: local-only")
    from litellm_cli.main import proxy_server

    sys.argv = ["litellm", *argv]
    sys.exit(proxy_server())


def with_routes(path: str, behind: dict[str, list[routes.State]], ledger: Ledger) -> None:
    import yaml

    from swarm_gateway import server
    from swarm_gateway.ladder import Ladder

    server.ladder = Ladder(behind, ledger, server.call)
    with open(path) as f:
        config = configured(yaml.safe_load(f), list(behind))
    with open(path, "w") as f:
        yaml.safe_dump(config, f, sort_keys=False)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("litellm: %(message)s"))
    logger = logging.getLogger("swarm_gateway")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


if __name__ == "__main__":
    main(sys.argv[1:])
