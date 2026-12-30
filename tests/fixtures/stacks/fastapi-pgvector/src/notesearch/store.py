"""The notes of one tenant. Every statement here names the tenant."""

from uuid import UUID

import asyncpg
from pgvector import Vector

from notesearch.embedding import embed
from notesearch.models import Hit, NewNote, Note

COLUMNS = "id, title, body, created_at"

INSERT = f"""
INSERT INTO notes (tenant_id, title, body, embedding) VALUES ($1, $2, $3, $4)
RETURNING {COLUMNS}
"""
SELECT = f"SELECT {COLUMNS} FROM notes WHERE tenant_id = $1 AND id = $2"
REPLACE = f"""
UPDATE notes SET title = $3, body = $4, embedding = $5 WHERE tenant_id = $1 AND id = $2
RETURNING {COLUMNS}
"""
DELETE = "DELETE FROM notes WHERE tenant_id = $1 AND id = $2 RETURNING id"

# <=> is the cosine distance: what notes_embedding_idx is built for (vector_cosine_ops)
SEARCH = f"""
SELECT {COLUMNS}, 1 - (embedding <=> $2) AS score
FROM notes
WHERE tenant_id = $1
ORDER BY embedding <=> $2
LIMIT $3
"""


class Notes:
    def __init__(self, pool: "asyncpg.Pool[asyncpg.Record]", tenant: UUID) -> None:
        self._pool = pool
        self._tenant = tenant

    async def add(self, new: NewNote) -> Note:
        vector = Vector(embed(new.text))
        row = await self._pool.fetchrow(INSERT, self._tenant, new.title, new.body, vector)
        return Note.model_validate(dict(row or {}))

    async def get(self, note_id: UUID) -> Note | None:
        row = await self._pool.fetchrow(SELECT, self._tenant, note_id)
        return Note.model_validate(dict(row)) if row else None

    async def replace(self, note_id: UUID, new: NewNote) -> Note | None:
        vector = Vector(embed(new.text))
        row = await self._pool.fetchrow(REPLACE, self._tenant, note_id, new.title, new.body, vector)
        return Note.model_validate(dict(row)) if row else None

    async def delete(self, note_id: UUID) -> bool:
        return await self._pool.fetchval(DELETE, self._tenant, note_id) is not None

    async def search(self, question: str, limit: int) -> list[Hit]:
        """The notes nearest to the question, nearest first."""
        rows = await self._pool.fetch(SEARCH, self._tenant, Vector(embed(question)), limit)
        return [Hit(note=Note.model_validate(dict(row)), score=row["score"]) for row in rows]
