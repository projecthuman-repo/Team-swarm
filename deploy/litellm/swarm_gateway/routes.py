"""The hosted routes as data (../routes.toml), and which of them are on."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

USES = ("api", "review")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_FIELDS = {"name", "provider", "model", "api_base", "uses", "input_usd_per_mtok",
           "output_usd_per_mtok", "max_input_bytes", "max_output_tokens"}  # fmt: skip


class Unreadable(ValueError):
    """routes.toml or HOSTED_ROUTE_CAPS says something that cannot be meant."""


@dataclass(frozen=True)
class Route:
    name: str
    provider: str
    model: str
    uses: tuple[str, ...]
    input_usd_per_mtok: Decimal
    output_usd_per_mtok: Decimal
    max_input_bytes: int
    max_output_tokens: int
    api_base: str = ""

    @property
    def secret(self) -> str:
        """Where its key is: secret/data/swarm/<this>, field `api_key`."""
        return f"hosted-{self.provider}"

    def cost(self, tokens_in: int, tokens_out: int) -> Decimal:
        """US dollars, rounded up to what the ledger keeps."""
        exact = (
            tokens_in * self.input_usd_per_mtok + tokens_out * self.output_usd_per_mtok
        ) / 10**6
        return exact.quantize(Decimal("0.000001"), rounding="ROUND_CEILING")


@dataclass(frozen=True)
class State:
    """A route as the gateway started with it. The key is in this process's memory only,
    and in no text made of the state."""

    route: Route
    cap_usd: Decimal
    key: str
    why: str  # why it is off; "" = on

    @property
    def live(self) -> bool:
        return not self.why

    def __repr__(self) -> str:
        return f"State({self.route.name}, {'on' if self.live else 'off: ' + self.why})"

    __str__ = __repr__


def load(path: str) -> list[Route]:
    """Whatever is wrong with the file is `Unreadable`: the local route starts without it."""
    try:
        with open(path, "rb") as f:
            tables = tomllib.load(f, parse_float=Decimal).get("route", [])
        routes = [_route(table) for table in tables]
    except Unreadable:
        raise
    except (OSError, ValueError, TypeError, AttributeError, ArithmeticError) as err:
        raise Unreadable(f"routes.toml: {type(err).__name__}: {err}") from err
    names = [r.name for r in routes]
    if len(set(names)) != len(names):
        raise Unreadable("routes.toml: two routes have one name")
    return routes


def _route(table: dict) -> Route:
    name = table.get("name", "")
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name.startswith("swarm-"):
        raise Unreadable(f"routes.toml: {name!r} is not a route's name (a-z, 0-9 and -, "
                         "and not swarm-…)")  # fmt: skip
    missing = _FIELDS - {"api_base"} - set(table)
    unknown = set(table) - _FIELDS
    if missing or unknown:
        raise Unreadable(f"routes.toml: route {name}: missing {sorted(missing)}, "
                         f"unknown {sorted(unknown)}")  # fmt: skip
    if not _NAME.fullmatch(str(table["provider"])):
        raise Unreadable(f"routes.toml: route {name}: provider {table['provider']!r}")
    uses = tuple(table["uses"])
    if not uses or not set(uses) <= set(USES):
        raise Unreadable(f"routes.toml: route {name}: uses are {USES}, not {list(uses)}")
    for field in ("input_usd_per_mtok", "output_usd_per_mtok", "max_input_bytes",
                  "max_output_tokens"):  # fmt: skip
        value = table[field]
        # a bool is an int to Python
        if (isinstance(value, bool) or not isinstance(value, int | Decimal)
                or not 0 < value < 10**9):  # fmt: skip
            raise Unreadable(f"routes.toml: route {name}: {field} must be above zero")
    return Route(
        name=name, provider=table["provider"], model=str(table["model"]), uses=uses,
        input_usd_per_mtok=Decimal(table["input_usd_per_mtok"]),
        output_usd_per_mtok=Decimal(table["output_usd_per_mtok"]),
        max_input_bytes=int(table["max_input_bytes"]),
        max_output_tokens=int(table["max_output_tokens"]),
        api_base=str(table.get("api_base", "")),
    )  # fmt: skip


def caps(text: str, routes: list[Route]) -> dict[str, Decimal]:
    """HOSTED_ROUTE_CAPS, `anthropic=5,openai=2.50`. One entry that cannot be read makes
    all of it unreadable: half a budget is not what was asked for."""
    known = {r.name for r in routes}
    found: dict[str, Decimal] = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        name, _, amount = (p.strip() for p in part.partition("="))
        if name not in known:
            raise Unreadable(f"HOSTED_ROUTE_CAPS: there is no route {name!r} in routes.toml")
        if name in found:
            raise Unreadable(f"HOSTED_ROUTE_CAPS names {name} twice")
        try:
            value = Decimal(amount)
        except InvalidOperation:
            value = Decimal("NaN")
        if not value.is_finite() or value < 0 or value >= 10**6:
            raise Unreadable(f"HOSTED_ROUTE_CAPS: {name}={amount} is not an amount in US dollars")
        found[name] = value
    return found


def decide(routes: list[Route], caps_text: str, lease: Callable[[str], str]) -> list[State]:
    """Every route with its state, in the declared order. `lease` gives the key at a
    secret's name, "" when there is none there, and raises OSError when OpenBao does not
    answer: then every route is off."""
    try:
        allowed = caps(caps_text, routes)
    except Unreadable as err:
        return [State(r, Decimal(0), "", str(err)) for r in routes]
    states, silent = [], ""
    for route in routes:
        cap = allowed.get(route.name, Decimal(0))
        key, why = "", silent
        if not cap:
            why = f"no cap (HOSTED_ROUTE_CAPS={route.name}=<US dollars>)"
        elif not silent:
            try:
                key = lease(route.secret)
                why = "" if key else f"no key in OpenBao at swarm/{route.secret}"
            except OSError as err:
                why = silent = f"OpenBao does not answer ({type(err).__name__})"
        states.append(State(route, cap, key, why))
    if silent:  # one that answered before it fell silent goes off too
        states = [State(s.route, s.cap_usd, "", s.why or silent) for s in states]
    return states


def groups(states: list[State]) -> dict[str, list[State]]:
    """The model names a client may ask for -> the routes behind each, in order."""
    live = [s for s in states if s.live]
    found = {f"swarm-{use}": [s for s in live if use in s.route.uses] for use in USES}
    # REVIEW_ROUTE may name one route
    found |= {s.route.name: [s] for s in live if "review" in s.route.uses}
    return {name: behind for name, behind in found.items() if behind}


def line(state: State) -> str:
    """What the gateway prints at its start."""
    if not state.live:
        return f"hosted route {state.route.name}: off, {state.why}"
    full = state.route.cost(0, state.route.max_output_tokens)
    return (f"hosted route {state.route.name}: on, {state.route.model}, cap ${state.cap_usd} in "
            f"all; a request that names no limit holds ${full:.2f} and its input")  # fmt: skip
