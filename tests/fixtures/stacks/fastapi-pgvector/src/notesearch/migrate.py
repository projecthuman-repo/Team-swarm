"""Brings the database up to date: `python -m notesearch.migrate`.

Runs each file of migrations/ that has not run yet, in the order of their names and in one
transaction. Of two that start at once, the second waits and finds nothing left to do.
"""

import asyncio
from importlib import resources

import asyncpg

from notesearch.settings import Settings

LOCK = 7_316_402_118  # any number, as long as nothing else in this database takes the same


async def migrate(url: str) -> list[str]:
    """The names of the files that ran."""
    connection = await asyncpg.connect(url)
    try:
        async with connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock($1)", LOCK)
            await connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            rows = await connection.fetch("SELECT name FROM schema_migrations")
            done = {row["name"] for row in rows}
            ran = []
            files = (resources.files("notesearch") / "migrations").iterdir()
            for file in sorted(files, key=lambda file: file.name):
                if file.name.endswith(".sql") and file.name not in done:
                    await connection.execute(file.read_text(encoding="utf-8"))
                    await connection.execute(
                        "INSERT INTO schema_migrations (name) VALUES ($1)", file.name
                    )
                    ran.append(file.name)
            return ran
    finally:
        await connection.close()


if __name__ == "__main__":
    for name in asyncio.run(migrate(str(Settings().database_url))):
        print(name)
