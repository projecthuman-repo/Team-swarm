"""The model gateway's hosted routes, as an agent uses them (lane B, row B6).

An agent has no way out; the gateway has one, and opens it only to the routes the
machine's owner turned on (deploy/litellm/routes.toml, `make litellm-routes`). It is asked
with a key of the agents' own, leased from OpenBao when it is needed: it opens a chat with
a hosted route and nothing else, and is in no environment, file or command line.

REVIEW_ROUTE gives the reviewers a hosted route (the review step itself is switched on by
RUBRIC_ENABLED or CODEX_REVIEW, agent/review_gate.py), so that a change written by the local
model is read by a model of another family: `swarm-review` for the routes that may review,
in their order, or one route's name. A reviewer that gets no answer — the route is off,
its cap is reached — is one that failed, as with the local model: it blocks.

    python -m agent.gateway     # the names of the hosted routes that are on
"""

from __future__ import annotations

import os
import sys

import requests

from agent import openbao

SECRET = "gateway-agents"  # where the gateway puts the agents' key  # nosec B105
TIMEOUT_S = 600  # as the reviewers wait for the local model
# The gateway holds what a request can cost at most, and three lenses ask together. A
# review is a few lines, but what the model thinks before it writes them counts here too.
REVIEW_TOKENS = 16000


def url() -> str:
    return os.environ.get("GATEWAY_URL", "http://localhost:4000/v1").rstrip("/")


def key() -> str:
    """The agents' key; a gateway started with routes puts it into OpenBao."""
    try:
        return openbao.lease_secret(SECRET, field="api_key")
    except (requests.RequestException, KeyError) as err:
        raise requests.RequestException(
            f"no key of the model gateway in OpenBao ({type(err).__name__}): make litellm-routes"
        ) from err


def _checked(resp: requests.Response) -> requests.Response:
    """The gateway's own sentence in the error, instead of a status alone."""
    if resp.ok:
        return resp
    try:
        text = resp.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        text = resp.reason
    raise requests.HTTPError(f"the model gateway: {text}", response=resp)


def names() -> list[str]:
    """The hosted names the gateway answers to now."""
    resp = _checked(
        requests.get(f"{url()}/models", headers={"Authorization": f"Bearer {key()}"}, timeout=10)
    )
    listed = [m["id"] for m in resp.json()["data"]]
    return [n for n in listed if not n.startswith("swarm-local")]


def review_route() -> str:
    """REVIEW_ROUTE, unless a reviewer's endpoint or model is set: those win."""
    if os.environ.get("VERIFIER_API_BASE") or os.environ.get("VERIFIER_MODEL"):
        return ""
    return os.environ.get("REVIEW_ROUTE", "")


def reviewed(prompt: str) -> requests.Response | None:
    """The hosted reviewer's answer; None when REVIEW_ROUTE is empty: the caller asks the
    local model as ever. Raises requests.RequestException when there is no answer, and
    never falls back to the local model: the reviewer that was asked for did not read it."""
    route = review_route()
    if not route:
        return None
    resp = _checked(
        requests.post(
            f"{url()}/chat/completions",
            headers={"Authorization": f"Bearer {key()}"},
            json={
                "model": route,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": REVIEW_TOKENS,
            },
            timeout=TIMEOUT_S,
        )
    )
    try:
        text = resp.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        text = None
    if not isinstance(text, str) or not text.strip():
        raise requests.RequestException(f"the hosted route {route} gave no text")
    return resp


def main() -> int:
    try:
        on = names()
    except requests.RequestException as err:
        print(err, file=sys.stderr)
        return 1
    print("\n".join(on))
    return 0


if __name__ == "__main__":
    sys.exit(main())
