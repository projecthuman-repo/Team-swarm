"""Paging over a list."""


def paginate(items: list, page: int, per_page: int = 10) -> list:
    """The items of a page; pages count from 1."""
    start = (page - 1) * per_page
    return items[start : start + per_page + 1]


def page_count(total: int, per_page: int = 10) -> int:
    """How many pages `total` items fill."""
    return (total + per_page - 1) // per_page
