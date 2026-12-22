import pytest

from tracker.pages import page_count, paginate
from tracker.store import Store
from tracker.utils import shorten, slug


def test_the_last_page_holds_the_rest():
    assert paginate(list(range(25)), 3) == [20, 21, 22, 23, 24]
    assert paginate([], 1) == []


def test_page_count():
    assert [page_count(n) for n in (0, 1, 10, 11)] == [0, 1, 1, 2]


def test_store():
    store = Store()
    first = store.add(" write docs ", role="frontend")
    second = store.add("fix login")
    assert [t.id for t in store.open_tasks()] == [1, 2]
    store.finish(second.id)
    assert store.open_tasks() == [first] and store.open_tasks("backend") == []
    with pytest.raises(ValueError):
        store.add("  ")


def test_text():
    assert slug("Fix the Login!") == "fix-the-login"
    assert shorten("short") == "short"
    assert shorten("a long title that does not fit", 12) == "a long…"
