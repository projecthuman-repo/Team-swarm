import asyncio
from importlib import resources

from notesearch.migrate import migrate


async def test_two_that_start_at_once_run_each_file_once(empty_database: str) -> None:
    files = (resources.files("notesearch") / "migrations").iterdir()
    ran = await asyncio.gather(migrate(empty_database), migrate(empty_database))
    assert sorted(ran, key=len) == [[], sorted(file.name for file in files)]
    assert await migrate(empty_database) == []
