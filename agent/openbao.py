"""OpenBao secret leasing (Hard Rule 7): secrets are leased, short-TTL,
and never baked into images or env files.

Tier A: `openbao server -dev` from deploy/compose.yaml; seeded as
docs/RUNBOOK.md section 7 says.
Tier B: the openbao-k8s agent injector renders the secret into the pod
    (see deploy/k8s/agent-backend.yaml annotations); in that case we read
    the injected file instead of calling the API.
"""

from __future__ import annotations

import base64
import os
import urllib.parse

import requests

OPENBAO_ADDR = os.environ.get("OPENBAO_ADDR", "http://localhost:8200")


def _token() -> str:
    """OPENBAO_TOKEN; else, for a command on a developer's machine, the one `make up` made
    for those (scripts/openbao_access.sh, A5b). No image has that file."""
    given = os.environ.get("OPENBAO_TOKEN")
    if given is not None and given != "dev-root":  # 4.4's .env.example had that one
        return given
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(here, "deploy", ".secrets", "openbao", "host.env")) as f:
            return f.read().strip().removeprefix("OPENBAO_TOKEN=")
    except OSError:
        return "dev-root"  # a store somebody started with the token everybody knows


OPENBAO_TOKEN = _token()
INJECTED_DIR = os.environ.get("OPENBAO_INJECTED_DIR", "/bao/secrets")


def git_auth(env: dict, remote: str, secret: str, user: str = "") -> dict:
    """`env` for the one git command that talks to `remote` over HTTP: the token
    goes in as configuration from the environment (git 2.31 or later), bound to that
    server, so it is in no command line and in no .git/config. Configuration
    `env` already carries stays. A token the server refuses is a failure: git asks
    nobody else, and leaves the logins of this machine's user alone. With `user` it is
    a login of that name (lane B's lanes), without one Forgejo's own form of a token."""
    at = urllib.parse.urlsplit(remote)
    if not secret or at.scheme not in ("http", "https"):
        return env
    n = int(env.get("GIT_CONFIG_COUNT") or 0)
    login = f"token {secret}"
    if user:
        login = "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()
    server = f"{at.scheme}://{at.netloc.rpartition('@')[2]}/"
    return {
        **env,
        "GIT_CONFIG_COUNT": str(n + 2),
        f"GIT_CONFIG_KEY_{n}": f"http.{server}.extraHeader",
        f"GIT_CONFIG_VALUE_{n}": f"Authorization: {login}",
        f"GIT_CONFIG_KEY_{n + 1}": "credential.helper",
        f"GIT_CONFIG_VALUE_{n + 1}": "",
        "GIT_ASKPASS": "",
        "GIT_TERMINAL_PROMPT": "0",
    }


def lease_secret(name: str, field: str = "token") -> str:
    """Return the secret value for secret/data/swarm/<name>.

    Prefers the injector-rendered file (Tier B pods), falls back to the
    KV-v2 HTTP API (Tier A / dev). The value is returned to the caller and
    never written to disk by us.
    """
    injected = os.path.join(INJECTED_DIR, name)
    if os.path.exists(injected):
        with open(injected) as f:
            for line in f:
                # injector template renders: export FORGEJO_TOKEN="..."
                if "=" in line:
                    return line.split("=", 1)[1].strip().strip('"')

    resp = requests.get(
        f"{OPENBAO_ADDR}/v1/secret/data/swarm/{name}",
        headers={"X-Vault-Token": OPENBAO_TOKEN},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["data"]["data"][field]
