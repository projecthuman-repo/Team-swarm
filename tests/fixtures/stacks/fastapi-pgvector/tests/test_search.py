from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pgvector import Vector

from notesearch.embedding import embed
from notesearch.models import NewNote
from notesearch.store import SEARCH, Notes

BACKUPS = NewNote(title="Backups", body="The database is backed up every night, and kept a month.")
KEYS = NewNote(title="Key rotation", body="Rotate the signing keys every ninety days.")
LUNCH = NewNote(title="Lunch", body="On Friday there is soup in the kitchen on the third floor.")


@pytest.fixture
async def handbook(client: httpx.AsyncClient) -> httpx.AsyncClient:
    for note in (LUNCH, BACKUPS, KEYS):
        (await client.post("/notes", json=note.model_dump())).raise_for_status()
    return client


async def hits(client: httpx.AsyncClient, question: str, **more: Any) -> dict[str, float]:
    response = await client.get("/search", params={"q": question, **more})
    assert response.status_code == 200, response.text
    return {hit["note"]["title"]: hit["score"] for hit in response.json()}


@pytest.mark.parametrize(
    ("question", "nearest"),
    [
        ("how often are signing keys rotated?", "Key rotation"),
        ("database backup", "Backups"),
        ("which floor is the kitchen on", "Lunch"),
    ],
)
async def test_the_nearest_note_comes_first(
    handbook: httpx.AsyncClient, question: str, nearest: str
) -> None:
    found = await hits(handbook, question)
    assert len(found) == 3
    assert next(iter(found)) == nearest
    assert sorted(found.values(), reverse=True) == list(found.values())


async def test_the_score_is_the_cosine(handbook: httpx.AsyncClient) -> None:
    assert (await hits(handbook, KEYS.text, limit=1)) == {"Key rotation": pytest.approx(1.0)}
    expected = sum(a * b for a, b in zip(embed("signing"), embed(LUNCH.text), strict=True))
    assert (await hits(handbook, "signing"))["Lunch"] == pytest.approx(expected, abs=1e-6)


async def test_a_changed_note_is_found_by_what_it_says_now(handbook: httpx.AsyncClient) -> None:
    response = await handbook.get("/search", params={"q": LUNCH.text, "limit": 1})
    [hit] = response.json()
    note = {"title": "Lunch", "body": "Certificates expire in June."}
    (await handbook.put(f"/notes/{hit['note']['id']}", json=note)).raise_for_status()
    assert next(iter(await hits(handbook, "when do certificates expire"))) == "Lunch"
    assert (await hits(handbook, LUNCH.text))["Lunch"] < 0.9


async def test_only_the_callers_notes_are_found(handbook: httpx.AsyncClient) -> None:
    stranger = {"X-Tenant-ID": str(uuid4())}
    response = await handbook.get("/search", params={"q": KEYS.text}, headers=stranger)
    assert response.json() == []


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": "?!"}, {"q": "keys", "limit": "0"}])
async def test_what_is_no_question(client: httpx.AsyncClient, params: dict[str, str]) -> None:
    assert (await client.get("/search", params=params)).status_code == 422


async def test_the_index_answers_and_finds_a_small_tenants_notes(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    """The index knows no tenants: the nearest notes in it are all of the large one."""
    large, small = Notes(app.state.pool, uuid4()), UUID(client.headers["X-Tenant-ID"])
    for number in range(200):
        await large.add(NewNote(title=f"Key rotation {number}", body=KEYS.body))
    for note in (LUNCH, BACKUPS):
        await Notes(app.state.pool, small).add(note)

    async with app.state.pool.acquire() as connection, connection.transaction():
        # with so few rows it would rather sort them; with many it does not
        await connection.execute("SET LOCAL enable_sort = off")
        asked = (small, Vector(embed(KEYS.text)), 10)
        plan = await connection.fetch(f"EXPLAIN {SEARCH}", *asked)
        rows = await connection.fetch(SEARCH, *asked)
    assert "notes_embedding_idx" in "\n".join(row[0] for row in plan)
    assert {row["title"] for row in rows} == {"Lunch", "Backups"}
