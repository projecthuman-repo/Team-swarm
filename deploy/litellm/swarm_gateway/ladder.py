"""The ladder: a request goes to the first route that may take it and answers.

A route is passed over when the request does not fit it, when the request could pass its
cap, when its provider refuses or does not answer, and when the ledger does not answer
(no ledger, no hosted call). When the only thing in the way is what other calls hold, the
request waits for them. After the last route the caller gets one sentence that says what
each route said. Nothing here logs a prompt, an answer or a key.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from swarm_gateway.ledger import Ledger
from swarm_gateway.routes import State

log = logging.getLogger("swarm_gateway")

ROLES = ("system", "developer", "user", "assistant")
# the newest models of the providers refuse them, and an answer is as good without
SAMPLING = {"temperature", "top_p", "top_k", "presence_penalty", "frequency_penalty", "seed"}
# what LiteLLM adds, or this module sets itself
OWN = {"max_tokens", "max_completion_tokens", "stop", "stream", "stream_options", "n",
       "max_retries"}  # fmt: skip
# tokens a provider adds around the messages (roles, its own system text)
FRAME_TOKENS = 1000
QUOTE = 20  # so many characters in a row of the request are a quote of it
WAIT_S = 120  # for calls that are out; clients wait 600 s, the answer has the rest


class Refusal(Exception):
    """What the caller is told. The gateway's router tries a 503 again, and no other."""

    def __init__(self, status: int, text: str):
        super().__init__(text)
        self.status, self.text = status, text


@dataclass(frozen=True)
class Request:
    messages: list[dict]
    stream: bool = False
    max_tokens: int | None = None
    stop: Any = None

    @property
    def input_bytes(self) -> int:
        return len(json.dumps(self.messages, ensure_ascii=False).encode("utf-8", "surrogatepass"))


def text_only(messages: Any) -> list[dict]:
    """The messages with their text and nothing else. An image or a file is an address
    the gateway would fetch; a cache mark or a tool has a price of its own."""
    kept = []
    for message in messages if isinstance(messages, list) else [None]:
        if not isinstance(message, dict) or message.get("role") not in ROLES:
            raise Refusal(400, f"a hosted route takes messages of the roles {', '.join(ROLES)}")
        more = [k for k, v in message.items() if k not in ("role", "content") and v]
        content = message.get("content")
        if isinstance(content, list) and all(
            isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
            for p in content
        ):
            content = "".join(p["text"] for p in content)
        if more or not isinstance(content, str):
            raise Refusal(400, "a hosted route takes messages of text only"
                          + (f", without {', '.join(more)}" if more else ""))  # fmt: skip
        kept.append({"role": message["role"], "content": content})
    if not kept:
        raise Refusal(400, "a hosted route needs at least one message")
    return kept


def request_of(messages: Any, params: dict) -> Request:
    """What of a chat request goes to a provider. A parameter that is not known here is
    refused: it could cost what no reservation covers."""
    unknown = [k for k, v in params.items() if k not in SAMPLING | OWN and v]
    if unknown:
        raise Refusal(400, f"a hosted route does not take: {', '.join(sorted(unknown))}")
    if params.get("n") not in (None, 1):
        raise Refusal(400, "a hosted route gives one answer: n must be 1")
    limits = [params[k] for k in ("max_tokens", "max_completion_tokens")
              if params.get(k) is not None]  # fmt: skip
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in limits):
        raise Refusal(400, "max_tokens must be a whole number above zero")
    return Request(
        messages=text_only(messages), stream=bool(params.get("stream")),
        max_tokens=min(limits, default=None), stop=params.get("stop"),
    )  # fmt: skip


def output_limit(state: State, request: Request) -> int:
    most = state.route.max_output_tokens
    return min(request.max_tokens or most, most)


def bound(state: State, request: Request) -> Decimal:
    """The most this request can cost on this route: a token is at least a byte, and the
    provider stops at the limit it is given."""
    return state.route.cost(request.input_bytes + FRAME_TOKENS, output_limit(state, request))


class _Passed(Exception):
    """One route passed over. `transient`: worth trying again soon. `lost`: it may have
    been charged. `capped`: no room under its cap, and `busy`: only for now, because calls
    that are out hold it."""

    def __init__(self, text: str, transient: bool = False, lost: bool = False,
                 capped: bool = False, busy: bool = False):  # fmt: skip
        super().__init__(text)
        self.text, self.transient, self.lost = text, transient, lost
        self.capped, self.busy = capped, busy

    @property
    def kind(self) -> str:
        if self.capped:
            return "its cap is held by calls that are out" if self.busy else "its cap"
        return "lost" if self.lost else "try later" if self.transient else "refused"


@dataclass
class Answer:
    """What a route gave: the response, or for a stream its first chunk and the rest."""

    state: State
    hold: int
    value: Any
    first: Any = field(default=None)


# by name, httpx's and aiohttp's: no connection was made, so nothing had been sent (LiteLLM
# also makes a ConnectError of a call that was cancelled within it: that one proves nothing)
_NOT_SENT = {"ConnectError", "ConnectTimeout", "PoolTimeout", "ProxyError", "ProtocolError",
             "ClientConnectorError", "ClientProxyConnectionError", "ClientHttpProxyError",
             "ConnectionRefusedError", "gaierror"}  # fmt: skip
# the bases of the two: something had been sent, and nobody knows what became of it
_TRANSPORT = {"RequestError", "ClientError"}
# LiteLLM's word for an error of aiohttp's that it has no other for: the one below says more
_VAGUE = {"RequestError", "NetworkError"}
_LATER = (409, 425, 429, 503, 529)


def failure(err: BaseException) -> tuple[bool, bool, str]:
    """(may have been charged, worth trying again soon, in words) for a failed call.

    Surely free is what the provider itself refused (4xx, or 503 and 529: it is too busy)
    and what was never sent. The status LiteLLM reports is no proof of either: it makes a
    500 of an answer it cannot read, a 400 of one whose text sounds like a refusal, and a
    500 of a 529. So the errors are read from the last one down to what caused it, and the
    first that saw the connection decides; an older one below it is of an earlier try."""
    at: BaseException | None = err
    for _ in range(20):
        if at is None:
            break
        name, *bases = (c.__name__ for c in type(at).__mro__)
        if name in _NOT_SENT and not isinstance(at.__cause__, asyncio.CancelledError):
            return False, True, "cannot be reached"
        if name not in _VAGUE and _TRANSPORT.intersection(bases):
            break
        if name == "HTTPStatusError":  # httpx's: the provider's own status
            status = at.response.status_code  # type: ignore[attr-defined]
            if (400 <= status < 500 and status != 408) or status in (503, 529):
                return False, status in _LATER, f"answered {status}"
            return True, False, f"answered {status}; what it may cost stays held"
        at = at.__cause__ or at.__context__
    return True, False, f"did not answer ({type(err).__name__}); what it may cost stays held"


def said(err: BaseException, key: str, request: Request) -> str:
    """The provider's own words, shortened, without the key. LiteLLM logs what a refusal
    says, so words that quote the request are left out."""
    text = " ".join(str(getattr(err, "message", err)).split()).replace(key, "[key]")[:200]
    asked = [" ".join(m["content"].split()) for m in request.messages]
    runs = {text[i : i + QUOTE] for i in range(len(text) - QUOTE + 1)}
    if any(a and (a in text or any(run in a for run in runs)) for a in asked):
        return "its words quote the request and are left out"
    return text


class Ladder:
    """`call(state, request, max_tokens)` sends the request to one provider: it gives the
    response, or an async iterator of chunks when the request asks for a stream, which has
    no chunk at all when no answer came. Who gets an `Answer` ends it with `settle` or
    `over`: others may wait for what it holds."""

    def __init__(self, behind: dict[str, list[State]], ledger: Ledger,
                 call: Callable[[State, Request, int], Awaitable[Any]],
                 wait_s: float = WAIT_S):  # fmt: skip
        self.behind, self.ledger, self.call, self.wait_s = behind, ledger, call, wait_s
        # route -> what the calls that are out hold; the ledger cannot tell them from lost ones
        self._out: dict[str, dict[int, Decimal]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._moved = asyncio.Event()  # set, and made anew, when a call is over

    async def ask(self, name: str, request: Request) -> Answer:
        """The first route behind `name` that answers. For a stream that is the first
        chunk: from then on the route is chosen."""
        left = self.behind.get(name) or []
        if not left:
            raise Refusal(404, f"no hosted route is on for {name}: see `make status`")
        passed: dict[str, _Passed] = {}
        end = time.monotonic() + self.wait_s
        while left:
            moved = self._moved
            for state in left:
                route = state.route.name
                try:
                    return await self._try(state, request)
                except _Passed as why:
                    if route not in passed or passed[route].kind != why.kind:
                        log.info("%s: route %s passed over: %s", name, route, why.kind)
                    passed[route] = why
            # no route has room now, and these have some when the calls that are out are over
            left = [s for s in left if passed[s.route.name].busy]
            if left and not await self._over_by(moved, end):
                break
        whys = passed.values()
        # LiteLLM's router asks again after a 503, all the routes: not one that may cost anew
        again = any(p.transient for p in whys) and not any(p.lost or p.busy for p in whys)
        status = 503 if again else 402 if all(p.capped for p in whys) else 424
        raise Refusal(status, f"no hosted route is left for {name}. "
                      + " ".join(f"{route}: {p.text}." for route, p in passed.items()))  # fmt: skip

    @staticmethod
    async def _over_by(moved: asyncio.Event, end: float) -> bool:
        """Did a call end before `end`?"""
        rest = end - time.monotonic()
        if rest <= 0:
            return False
        try:
            await asyncio.wait_for(moved.wait(), rest)
        except TimeoutError:
            return False
        return True

    async def _hold(self, state: State, most: Decimal) -> int:
        """`most` held under the route's cap."""
        name, cap = state.route.name, state.cap_usd
        out = self._out.setdefault(name, {})
        try:
            # one at a time, so that a hold is in `out` before the next one looks there
            async with self._locks.setdefault(name, asyncio.Lock()):
                hold = await self.ledger.reserve(name, most, cap)
                if hold is not None:
                    out[hold] = most
                    return hold
                held = sum(out.values(), Decimal(0))
                busy = await self.ledger.used(name) - held + most <= cap
        except Exception as err:  # noqa: BLE001 - no ledger, no hosted call
            raise _Passed(f"the ledger of the caps does not answer ({type(err).__name__})",
                          transient=True) from None  # fmt: skip
        if busy:
            raise _Passed(f"its cap of ${cap} is not reached, but calls that are out hold "
                          f"${held:.2f} of it and this request may cost ${most:.2f}: try again "
                          "when they are over", capped=True, busy=True)  # fmt: skip
        raise _Passed(f"its cap of ${cap} leaves no room for this request, which may cost "
                      f"${most:.2f}; raise it in HOSTED_ROUTE_CAPS and run make litellm-routes",
                      capped=True)  # fmt: skip

    async def _try(self, state: State, request: Request) -> Answer:
        route = state.route
        if request.input_bytes > route.max_input_bytes:
            raise _Passed(f"the request has {request.input_bytes} bytes, more than the "
                          f"{route.max_input_bytes} it takes")  # fmt: skip
        hold = await self._hold(state, bound(state, request))
        answer = None
        try:
            answer = await self._answer(state, request, hold)
            return answer
        finally:
            if answer is None:
                self._back(route.name, hold)

    async def _answer(self, state: State, request: Request, hold: int) -> Answer:
        opened, first = False, None
        try:
            value = await self.call(state, request, output_limit(state, request))
            opened = True
            if request.stream:
                first = await anext(value, None)
        except Exception as err:  # noqa: BLE001 - whatever the provider's client raises
            lost, transient, words = failure(err)
            if opened:  # the provider had begun to answer
                lost, transient, words = True, False, "broke off; what it may cost stays held"
            if not lost:
                await self._quietly(self.ledger.release(hold))
            raise _Passed(f"{words} ({said(err, state.key, request)})", transient=transient,
                          lost=lost) from None  # fmt: skip
        if request.stream and first is None:
            raise _Passed("sent an empty answer; what it may cost stays held", lost=True)
        return Answer(state, hold, value, first)

    async def settle(self, answer: Answer, tokens_in: int, tokens_out: int) -> None:
        """What the call cost takes the place of what was held for it."""
        cost = answer.state.route.cost(tokens_in, tokens_out)
        try:
            await self._quietly(self.ledger.settle(answer.hold, cost, tokens_in, tokens_out))
        finally:
            self.over(answer)

    def over(self, answer: Answer) -> None:
        """The call is over. What it held and nobody settled stays in the ledger, and is
        not waited for. A second word changes nothing."""
        self._back(answer.state.route.name, answer.hold)

    def _back(self, route: str, hold: int) -> None:
        if self._out.get(route, {}).pop(hold, None) is not None:
            self._moved.set()
            self._moved = asyncio.Event()

    async def _quietly(self, write: Awaitable) -> None:
        """A write that fails leaves the hold as it was: more counted than spent."""
        try:
            await write
        except Exception as err:  # noqa: BLE001
            log.warning(
                "a hold stays as it was: the ledger does not answer (%s)", type(err).__name__
            )
