"""OpenBao, as the gateway needs it (KV-v2, `secret/data/swarm/<name>`), with nothing but
the standard library. A key it gives stays in this process's memory."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request

FIELD = "api_key"
TIMEOUT_S = 5


class Bao:
    def __init__(self, address: str, token: str):
        self._address, self._token = address.rstrip("/"), token

    def _call(self, name: str, body: dict | None = None) -> dict:
        """OpenBao's answer. Whatever is no answer of it — no HTTP, one cut in the middle,
        no JSON, an address that is none — is an OSError, as no connection is."""
        # no proxy of this machine's is asked for a secret
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            request = urllib.request.Request(  # noqa: S310 - the swarm's own OpenBao
                f"{self._address}/v1/secret/data/swarm/{name}",
                data=None if body is None else json.dumps(body).encode(),
                headers={"X-Vault-Token": self._token, "Content-Type": "application/json"},
            )
            with opener.open(request, timeout=TIMEOUT_S) as answer:
                return json.load(answer)
        except (http.client.HTTPException, ValueError) as err:
            raise OSError(f"this is no answer of OpenBao's ({type(err).__name__})") from err

    def lease(self, name: str) -> str:
        """The key at `name`, "" when there is none. OSError when OpenBao does not answer
        or refuses this token."""
        try:
            value = self._call(name)["data"]["data"].get(FIELD)
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return ""
            raise
        except (KeyError, TypeError, AttributeError):
            return ""
        return value if isinstance(value, str) else ""

    def store(self, name: str, value: str) -> None:
        """Write a key of the gateway's own; the same value is not written again."""
        if self.lease(name) != value:
            self._call(name, {"data": {FIELD: value}})
