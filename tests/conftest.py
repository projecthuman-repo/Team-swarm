"""Shared fixtures.

`pg` — a real Postgres connection inside a throwaway schema with
db/schema.sql applied (pgvector required). Skipped when no Postgres is
reachable at DATABASE_URL, so unit runs stay hermetic; `make
verify-integration` sets REQUIRE_POSTGRES=1, which turns the skip into a
failure — deferred is not skipped.
"""

import os
import subprocess
import uuid

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")


@pytest.fixture(autouse=True, scope="session")
def a_git_identity(tmp_path_factory):
    """F6: some tests commit under the machine's own git identity. Where there is
    none (the agent and target images) they get this one: a global configuration
    that reads the machine's own first."""
    home = tmp_path_factory.mktemp("git")  # outside any checkout, whose own identity is its own
    asked = subprocess.run(["git", "config", "user.email"], cwd=home, capture_output=True)
    if asked.returncode == 0 or "GIT_CONFIG_GLOBAL" in os.environ:
        yield
        return
    path = home / "config"
    xdg = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    path.write_text(
        f"[include]\n\tpath = {xdg}/git/config\n\tpath = ~/.gitconfig\n"
        "[user]\n\tname = suite\n\temail = suite@example.invalid\n"
    )
    os.environ["GIT_CONFIG_GLOBAL"] = str(path)
    yield
    del os.environ["GIT_CONFIG_GLOBAL"]


@pytest.fixture(autouse=True)
def opt_in_flags_off(monkeypatch):
    """Every test starts with the opt-in v4.2 flags off, whatever the caller's
    environment says (review of R11: `ROUTE_API_FALLBACK=1 make
    verify-integration` — the only way to run the real escalation step —
    must not change what the unit suite tests)."""
    for name in ("ROUTE_API_FALLBACK", "RUBRIC_ENABLED", "CODEX_REVIEW", "CODEX_REVIEW_REQUIRED"):
        monkeypatch.delenv(name, raising=False)
    # Code-quality round Q4 (D-064 (f)): the pull-request step is on by default
    # and calls Forgejo after the push. The tests written for the flow before it
    # run without it; tests/test_q4_pull_requests.py (and any test that wants
    # it) switches it back on.
    monkeypatch.setenv("SWARM_OPEN_PR", "0")
    # Finish loop F3: this machine's own settings in deploy/.env (a proxy for
    # the builds, where the model server runs) must not change what the suite
    # tests; a test that wants one sets it.
    for name in (
        "MODEL_SERVER",
        "MODEL_SERVER_HOST",
        "MODEL_SERVER_PORT",
        "OLLAMA_CONTEXT_LENGTH",
        "FETCH_PROXY",
        "FETCH_CA",
        "FETCH_NETWORK",
    ):
        monkeypatch.setenv(name, "")
    # F6: nor what only the file says (AGENT_IMAGE, the agents' limits), to the
    # Makefile and scripts, and to compose; a test's own tree keeps its deploy/.env
    monkeypatch.setenv("SWARM_DOTENV_IGNORE", os.path.join(ROOT, "deploy", ".env"))
    monkeypatch.setenv("COMPOSE_ENV_FILES", os.devnull)
    # Review R15: the escalation lane's gate is sealed in a container by
    # default. The R11 lane tests exercise the host-run gate, which stays
    # behind ESCALATION_GATE=host; tests/test_r15_sealed_gate.py sets
    # container mode itself (no runtime here: a fake one).
    monkeypatch.setenv("ESCALATION_GATE", "host")
    try:
        from agent import escalation_claude, review_gate
    except ImportError:  # an environment without the agent's dependencies
        return
    monkeypatch.setattr(escalation_claude, "ROUTE_API_FALLBACK", False)
    for name in ("RUBRIC_ENABLED", "CODEX_REVIEW", "CODEX_REVIEW_REQUIRED"):
        monkeypatch.setattr(review_gate, name, False)


@pytest.fixture
async def pg():
    asyncpg = pytest.importorskip("asyncpg")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    try:
        admin = await asyncpg.connect(DATABASE_URL, timeout=3)
    except (OSError, asyncpg.PostgresError, TimeoutError) as err:
        if os.environ.get("REQUIRE_POSTGRES") == "1":
            pytest.fail(f"REQUIRE_POSTGRES=1 but Postgres is not reachable: {err}")
        pytest.skip(f"Postgres not reachable at DATABASE_URL ({err}); runs in verify-integration")
    await admin.execute("CREATE EXTENSION IF NOT EXISTS vector")
    await admin.execute(f"CREATE SCHEMA {schema}")
    await admin.close()
    conn = await asyncpg.connect(
        DATABASE_URL, timeout=3, server_settings={"search_path": f"{schema}, public"}
    )
    with open(os.path.join(ROOT, "db", "schema.sql")) as f:
        await conn.execute(f.read())
    try:
        yield conn
    finally:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()
