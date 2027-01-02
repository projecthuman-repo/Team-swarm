from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from fastapi import FastAPI
from pydantic import PostgresDsn

from notesearch.app import create_app
from notesearch.migrate import migrate
from notesearch.settings import Settings


@asynccontextmanager
async def new_database() -> AsyncIterator[str]:
    """One of the tests' own, on the server the settings name: a developer's notes stay."""
    server = str(Settings().database_url)
    name = f"notesearch_test_{uuid4().hex}"
    connection = await asyncpg.connect(server)
    try:
        await connection.execute(f"CREATE DATABASE {name}")
        yield urlsplit(server)._replace(path=f"/{name}").geturl()
        await connection.execute(f"DROP DATABASE {name} WITH (FORCE)")
    finally:
        await connection.close()


@pytest.fixture
async def empty_database() -> AsyncIterator[str]:
    async with new_database() as url:
        yield url


@pytest.fixture(scope="session")
async def database() -> AsyncIterator[str]:
    async with new_database() as url:
        await migrate(url)
        yield url


@pytest.fixture(scope="session")
async def app(database: str) -> AsyncIterator[FastAPI]:
    app = create_app(Settings(database_url=PostgresDsn(database)))
    async with app.router.lifespan_context(app):  # httpx sends requests only
        yield app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A tenant without any notes, in a database without any."""
    await app.state.pool.execute("TRUNCATE notes")
    transport = httpx.ASGITransport(app=app)
    headers = {"X-Tenant-ID": str(uuid4())}
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers=headers
    ) as client:
        yield client
