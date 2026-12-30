from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, StringConstraints

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(max_length=20_000)]


class NewNote(BaseModel):
    title: Title
    body: Body = ""

    @property
    def text(self) -> str:
        """What the note is found by."""
        return f"{self.title}\n{self.body}"


class Note(NewNote):
    id: UUID
    created_at: datetime


class Hit(BaseModel):
    note: Note
    score: float
    """The cosine of the angle between the note and the question: 1 is the same direction."""
