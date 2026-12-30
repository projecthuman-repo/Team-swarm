"""The HTTP interface: `uvicorn --factory notesearch.app:create_app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pgvector.asyncpg import register_vector

from notesearch.embedding import NothingToEmbed
from notesearch.models import Hit, NewNote, Note
from notesearch.settings import Settings
from notesearch.store import Notes

router = APIRouter()


def notes_of_caller(request: Request, x_tenant_id: Annotated[UUID, Header()]) -> Notes:
    """The gateway in front has checked who calls, and sets the header itself."""
    return Notes(request.app.state.pool, x_tenant_id)


CallersNotes = Annotated[Notes, Depends(notes_of_caller)]


def found(note: Note | None) -> Note:
    """Another tenant's note is as absent as one that never was."""
    if note is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such note")
    return note


@router.post("/notes", status_code=status.HTTP_201_CREATED)
async def add_note(new: NewNote, notes: CallersNotes) -> Note:
    return await notes.add(new)


@router.get("/notes/{note_id}")
async def read_note(note_id: UUID, notes: CallersNotes) -> Note:
    return found(await notes.get(note_id))


@router.put("/notes/{note_id}")
async def replace_note(note_id: UUID, new: NewNote, notes: CallersNotes) -> Note:
    return found(await notes.replace(note_id, new))


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(note_id: UUID, notes: CallersNotes) -> None:
    if not await notes.delete(note_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such note")


@router.get("/search")
async def search(
    notes: CallersNotes,
    q: Annotated[str, Query(min_length=1, max_length=1000)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[Hit]:
    return await notes.search(q, limit)


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, str]:
    await request.app.state.pool.fetchval("SELECT 1")
    return {"status": "ok"}


async def nothing_to_embed(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status.HTTP_422_UNPROCESSABLE_CONTENT)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with asyncpg.create_pool(
            str(config.database_url), init=register_vector, min_size=1, max_size=config.pool_size
        ) as pool:
            app.state.pool = pool
            yield

    app = FastAPI(title="notesearch", lifespan=lifespan)
    app.include_router(router)
    app.add_exception_handler(NothingToEmbed, nothing_to_embed)
    return app
