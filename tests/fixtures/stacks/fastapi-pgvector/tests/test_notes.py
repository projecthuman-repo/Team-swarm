from uuid import uuid4

import httpx
import pytest

KEYS = {"title": "Key rotation", "body": "Rotate the signing keys every ninety days."}


async def added(client: httpx.AsyncClient, note: dict[str, str]) -> str:
    response = await client.post("/notes", json=note)
    assert response.status_code == 201, response.text
    return f"/notes/{response.json()['id']}"


async def test_a_note_is_kept_until_it_is_deleted(client: httpx.AsyncClient) -> None:
    path = await added(client, {**KEYS, "title": "  Key rotation "})
    note = (await client.get(path)).json()
    assert {"title": note["title"], "body": note["body"]} == KEYS

    assert (await client.delete(path)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert (await client.delete(path)).status_code == 404


async def test_another_tenants_note_is_not_there(client: httpx.AsyncClient) -> None:
    path = await added(client, KEYS)
    stranger = {"X-Tenant-ID": str(uuid4())}
    for method, body in (("GET", None), ("PUT", {"title": "mine now"}), ("DELETE", None)):
        response = await client.request(method, path, json=body, headers=stranger)
        assert response.status_code == 404, method
    assert (await client.get(path)).json()["title"] == "Key rotation"


@pytest.mark.parametrize(
    "note", [{}, {"title": "   "}, {"title": "x" * 201}, {"title": "?!", "body": "…"}]
)
async def test_what_is_no_note(client: httpx.AsyncClient, note: dict[str, str]) -> None:
    assert (await client.post("/notes", json=note)).status_code == 422


@pytest.mark.parametrize("tenant", ["", "acme"])
async def test_nobody_is_served_without_a_tenant(client: httpx.AsyncClient, tenant: str) -> None:
    response = await client.get("/search", params={"q": "keys"}, headers={"X-Tenant-ID": tenant})
    assert response.status_code == 422


async def test_healthz_asks_the_database(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
