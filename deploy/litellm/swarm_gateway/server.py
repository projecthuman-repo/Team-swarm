"""What LiteLLM is given: a provider of our own, `swarm-route/<name>`, behind which the
ladder is, and the check of the two keys. Written against LiteLLM 1.115.1:

- `litellm_settings.custom_provider_map` calls `hosted.acompletion` / `.astreaming`
  (litellm/llms/custom_llm.py). It is the only code with a provider's key, and it holds
  the cost first: nothing else in the gateway can spend.
- `general_settings.custom_auth` calls `authorize` (litellm/proxy/auth/user_api_key_auth.py).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from collections import deque
from collections.abc import AsyncIterator
from typing import Any

import litellm
from litellm import CustomLLM
from litellm.proxy._types import LitellmUserRoles, ProxyException, UserAPIKeyAuth

from swarm_gateway.ladder import (
    OWN,
    SAMPLING,
    Answer,
    Ladder,
    Refusal,
    Request,
    request_of,
    text_only,
)
from swarm_gateway.routes import State

log = logging.getLogger("swarm_gateway")
PROVIDER = "swarm-route"
TIMEOUT_S = 600  # litellm_settings.request_timeout of config.yaml
AGENT_CALLS = {("POST", "/v1/chat/completions"), ("POST", "/chat/completions"),
               ("GET", "/v1/models"), ("GET", "/models")}  # fmt: skip
AGENT_FIELDS = {"model", "messages"} | (OWN - {"max_retries"}) | SAMPLING

# start.py sets it before LiteLLM starts; without it there is no hosted call
ladder: Ladder = None  # type: ignore[assignment]


def agents_key(master: str) -> str:
    """The second key, for the agents: hosted routes and nothing else. Made from the
    master key, so that it stays the same over restarts and tells nothing about it."""
    return "sk-agents-" + hmac.new(master.encode(), b"swarm agents", hashlib.sha256).hexdigest()


class Told:
    """What a provider streams, from where its answer begins: at the first text, or at an
    end that comes with the provider's own count (a refusal has no text). Before that there
    is no answer: LiteLLM closes an empty stream with a `stop` it made up itself."""

    def __init__(self, stream: Any):
        self._stream, self._read, self._begun = stream, deque[Any](), False

    def __aiter__(self) -> Told:
        return self

    async def __anext__(self) -> Any:
        ended = False
        while not self._begun:
            chunk = await anext(self._stream)
            self._read.append(chunk)
            choice = chunk.choices[0] if chunk.choices else None
            ended = ended or bool(choice and choice.finish_reason)
            text = bool(choice and choice.delta.content)
            self._begun = text or (ended and self.usage() is not None)
        return self._read.popleft() if self._read else await anext(self._stream)

    def usage(self) -> Any:
        """The count the provider reported, None without one. The `usage` of LiteLLM's own
        last chunk is no such count: it guesses one when the provider sent none."""
        return self._stream.final_usage()


async def call(state: State, request: Request, max_tokens: int) -> Any:
    """One request to one provider. No retry in here: every try has a hold of its own."""
    more: dict[str, Any] = {"api_base": state.route.api_base} if state.route.api_base else {}
    if request.stop:
        more["stop"] = request.stop
    if request.stream:
        more |= {"stream": True, "stream_options": {"include_usage": True}}
    answer = await litellm.acompletion(
        model=state.route.model, messages=request.messages, api_key=state.key,
        max_completion_tokens=max_tokens, timeout=TIMEOUT_S, num_retries=0, max_retries=0, **more,
    )  # fmt: skip
    return Told(answer) if request.stream else answer


def _raised(refusal: Refusal, model: str) -> Exception:
    """The refusal as LiteLLM passes one on, status and sentence."""
    kinds = {400: litellm.BadRequestError, 503: litellm.ServiceUnavailableError}
    if refusal.status in kinds:
        return kinds[refusal.status](message=refusal.text, model=model, llm_provider=PROVIDER)
    return litellm.APIError(status_code=refusal.status, message=refusal.text, model=model,
                            llm_provider=PROVIDER)  # fmt: skip


async def _settle(model: str, answer: Answer, usage: Any) -> None:
    """Without the provider's count the hold stays."""
    tokens_in = getattr(usage, "prompt_tokens", None)
    tokens_out = getattr(usage, "completion_tokens", None)
    route = answer.state.route
    if not tokens_in or tokens_out is None:
        log.warning("%s: %s gave no usage; what was held stays", model, route.name)
        ladder.over(answer)
        return
    await ladder.settle(answer, tokens_in, tokens_out)
    log.info("%s: answered by %s, %d tokens in, %d out, at most $%s", model, route.name,
             tokens_in, tokens_out, route.cost(tokens_in, tokens_out))  # fmt: skip


class Hosted(CustomLLM):
    async def acompletion(self, model, messages, optional_params, **_):  # type: ignore[override]
        try:
            request = request_of(messages, {**optional_params, "stream": False})
            answer = await ladder.ask(model, request)
        except Refusal as refusal:
            raise _raised(refusal, model) from None
        await _settle(model, answer, getattr(answer.value, "usage", None))
        return answer.value

    async def astreaming(self, model, messages, optional_params, **_):  # type: ignore[override]
        try:
            request = request_of(messages, {**optional_params, "stream": True})
            answer = await ladder.ask(model, request)
        except Refusal as refusal:
            raise _raised(refusal, model) from None
        async for chunk in self._chunks(model, answer):
            yield chunk

    async def _chunks(self, model: str, answer: Answer) -> AsyncIterator[Any]:
        """The provider's chunks. The one that ends the answer waits for the usage, which
        comes after it: LiteLLM reads nothing behind the end."""
        last = None
        chunk, name = answer.first, answer.state.route.name
        try:
            while chunk is not None:
                if last is None and chunk.choices and chunk.choices[0].finish_reason:
                    last = chunk
                elif last is None and chunk.choices:
                    yield chunk
                try:
                    chunk = await anext(answer.value, None)
                except Exception as err:  # noqa: BLE001 - whatever the provider's client raises
                    log.warning("%s: %s broke off (%s)", model, name, type(err).__name__)
                    chunk = None
            if last is None:  # half an answer is no answer; what was held for it stays
                raise _raised(
                    Refusal(424, f"the answer of the hosted route {name} broke off"), model
                )
            usage = answer.value.usage()
            await _settle(model, answer, usage)
        finally:  # also when the client went away in the middle
            ladder.over(answer)
        if usage is not None:
            last.usage = usage
        yield last


hosted = Hosted()


def _refuse(status: int, text: str) -> ProxyException:
    return ProxyException(message=text, type="auth_error", param=None, code=status)


async def authorize(request: Any, api_key: str) -> UserAPIKeyAuth:
    """The master key opens what it always opened. The agents' key opens a chat with a
    hosted route: a gateway with a way out must not carry an agent's request anywhere
    else, by a field, a header or another address."""
    master = os.environ["LITELLM_MASTER_KEY"]
    given = (api_key or "").removeprefix("Bearer ").encode()
    if hmac.compare_digest(given, master.encode()):
        return UserAPIKeyAuth(api_key="master", user_role=LitellmUserRoles.PROXY_ADMIN)
    if not hmac.compare_digest(given, agents_key(master).encode()):
        raise _refuse(401, "this is not a key of the gateway")
    path = request.url.path
    if (request.method, path) not in AGENT_CALLS or request.url.query:
        raise _refuse(403, "the agents' key opens /v1/chat/completions and /v1/models only")
    if any(name.lower().startswith("x-litellm") for name in request.headers):
        raise _refuse(403, "the agents' key takes no x-litellm-… header")
    if request.method == "POST":
        await _agents_chat(request)
    return UserAPIKeyAuth(api_key="agents", user_role=LitellmUserRoles.INTERNAL_USER)


async def _agents_chat(request: Any) -> None:
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise _refuse(400, "send application/json")
    try:
        body = await request.json()
        fields = set(body.keys())
    except (ValueError, AttributeError):
        raise _refuse(400, "the request is not a JSON object") from None
    if body.get("model") not in ladder.behind:
        on = ", ".join(sorted(ladder.behind))
        raise _refuse(
            403, f"no hosted route is on for {str(body.get('model'))[:80]!r}; on are: {on}"
        )
    if fields - AGENT_FIELDS:
        raise _refuse(400, "a hosted route does not take: "
                      + ", ".join(sorted(fields - AGENT_FIELDS))[:300])  # fmt: skip
    try:
        text_only(body.get("messages"))
    except Refusal as refusal:
        raise _refuse(refusal.status, refusal.text) from None
