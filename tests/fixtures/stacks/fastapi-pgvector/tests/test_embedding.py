import math

import pytest

from notesearch.embedding import DIMENSIONS, NothingToEmbed, embed


def cosine(one: str, other: str) -> float:
    return math.sumprod(embed(one), embed(other))


def test_a_vector_has_the_columns_width_and_length_1() -> None:
    vector = embed("Rotate the signing keys every ninety days, and the backup keys every year")
    assert len(vector) == DIMENSIONS
    assert math.hypot(*vector) == pytest.approx(1.0)


def test_it_is_the_vector_that_is_stored_already() -> None:
    """Another hash would leave every stored note where no question finds it."""
    places = {place: round(value, 4) for place, value in enumerate(embed("Key")) if value}
    assert places == {121: 0.3288, 162: 0.3288, 172: 0.3288, 245: 0.822}


@pytest.mark.parametrize("same", ["BACKUPS weekly", "weekly backups!", "  weekly\n\nbackups"])
def test_case_order_and_punctuation_do_not_count(same: str) -> None:
    assert cosine("weekly backups", same) == pytest.approx(1.0)


def test_nearer_is_what_shares_words_and_then_what_shares_their_pieces() -> None:
    question = "backup of the database"
    same_words = cosine(question, "the database and its backup")
    other_forms = cosine(question, "databases, backed up")
    something_else = cosine(question, "lunch menu for Friday")
    assert same_words > other_forms + 0.1
    assert other_forms > something_else + 0.1


@pytest.mark.parametrize("text", ["", "  \n", "?!", "___"])
def test_a_text_without_a_word(text: str) -> None:
    with pytest.raises(NothingToEmbed):
        embed(text)
