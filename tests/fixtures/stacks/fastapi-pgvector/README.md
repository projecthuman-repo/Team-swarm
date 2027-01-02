# notesearch

A service that finds each tenant's notes by meaning: FastAPI, and PostgreSQL with pgvector.

- `POST /notes`, and `GET`, `PUT` and `DELETE /notes/<id>` keep them.
- `GET /search?q=…&limit=10` gives the nearest notes first, each with its score: the cosine of
  the angle between note and question.
- Whose notes: the header `X-Tenant-ID`, set by the gateway in front. Without it nobody is served.

A note's vector is made by `embed()` in `src/notesearch/embedding.py`, from its words and their
pieces. No model is downloaded. It is stored in `notes.embedding`, which has an HNSW index for the
cosine distance (`<=>`); a statement with another operator does not use it.

## Set up and check

```sh
cp .env.example .env
docker compose up -d --wait          # PostgreSQL 16 with pgvector
uv sync
uv run python -m notesearch.migrate
uv run uvicorn --factory notesearch.app:create_app --reload

uv run ruff check .
uv run mypy .
uv run pytest                        # needs the database; makes, and drops, ones of its own
```

A migration is a file in `src/notesearch/migrations/`, run once, in the order of the names. One
that has run stays as it is. `DIMENSIONS` and the column's width change together, and then every
vector has to be made again.
