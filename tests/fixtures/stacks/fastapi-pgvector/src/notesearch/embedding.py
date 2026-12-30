"""A text as a vector: its words and their pieces, hashed into a fixed number of places.

Nothing is learnt and nothing downloaded: a text has the same vector on every machine. That
finds the same words in other forms and other orders, not synonyms. A model can take this
function's place; the column's width and every stored vector then change with it.
"""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from hashlib import blake2b

DIMENSIONS = 256  # of the column notes.embedding, too
PIECE = 0.4  # what three letters of a word weigh beside the whole word


class NothingToEmbed(ValueError):
    """A text without a word has no direction, and so no distance to any other."""


def _features(text: str) -> Iterator[tuple[str, float]]:
    for word in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()):
        yield word, 1.0
        framed = f"<{word}>"
        for start in range(len(framed) - 2):
            yield f"piece:{framed[start : start + 3]}", PIECE


def embed(text: str) -> list[float]:
    """A vector of length 1."""
    weights: dict[str, float] = {}
    counts: Counter[str] = Counter()
    for feature, weight in _features(text):
        weights[feature] = weight
        counts[feature] += 1
    vector = [0.0] * DIMENSIONS
    for feature, count in counts.items():
        digest = int.from_bytes(blake2b(feature.encode(), digest_size=8).digest())
        sign = 1.0 if digest >> 63 else -1.0  # two features in one place cancel out on average
        vector[digest % DIMENSIONS] += sign * weights[feature] * (1.0 + math.log(count))
    length = math.hypot(*vector)
    if length == 0.0:
        raise NothingToEmbed("there is no word in it")
    return [value / length for value in vector]
