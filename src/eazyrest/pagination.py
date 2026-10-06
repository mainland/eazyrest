"""Helpers for collection endpoints that split their results into pages."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from ._errors import PaginationError, ResponseShapeError
from ._protocols import Client
from ._results import Results, _valid_count

__all__ = ["follow_next_links"]


def _page_results(page: Any, results_key: str) -> list[Any] | None:
    """Return a page's items, checking the page's shape.

    Args:
        page: Decoded JSON payload of a page.
        results_key: Member of a page mapping that holds its items.

    Returns:
        The items of a page mapping, or ``None`` for a list payload, which is
        an unpaginated collection.

    Raises:
        ResponseShapeError: If the payload is neither a list nor a mapping, or
            its ``results_key`` member is missing or is not a list.
    """
    if isinstance(page, list):
        return None
    if not isinstance(page, Mapping):
        raise ResponseShapeError(
            "Collection responses must be lists or page mappings, "
            f"got {type(page).__name__}"
        )
    if results_key not in page:
        raise ResponseShapeError(
            f"Collection page has no {results_key!r} member"
        )
    results = page[results_key]
    # A string would yield its characters, and a mapping its keys.
    if not isinstance(results, list):
        raise ResponseShapeError(
            f"The {results_key!r} member of a collection page must be a list, "
            f"got {type(results).__name__}"
        )
    return results


def _count_of(payload: Any, count_key: str) -> int | None:
    """Return the collection size that a page reports.

    Args:
        payload: Decoded JSON payload of a page.
        count_key: Member of a page that holds the collection's size.

    Returns:
        The member's value, if the payload is a mapping and the value is a
        valid size as ``_valid_count()`` reads it, and ``None`` otherwise.
    """
    if not isinstance(payload, Mapping):
        return None
    return _valid_count(payload.get(count_key))


def follow_next_links(
    api: Client,
    payload: Any,
    *,
    results_key: str = "results",
    next_key: str = "next",
) -> Results[Any]:
    """Iterate the items of a collection response that is one page.

    A list payload is an unpaginated collection, so its items are yielded
    directly. A mapping payload is one page. Its ``results_key`` member holds
    the page's items, and its ``next_key`` member holds the URL of the next
    page. On the last page, that member is ``None``, an empty string, or
    absent. A page that links to a next page raises ``PaginationError`` before
    it yields an item, since this function reads only the page it is given and
    would otherwise end the collection silently after the first page.

    The defaults match the responses of Django REST Framework's
    ``PageNumberPagination``, ``LimitOffsetPagination``, and
    ``CursorPagination``. Return the iterator from ``collection_items()`` to
    read a collection that has one page.

    The returned iterator's ``count`` is the page's ``count`` member, the
    number of items in the whole collection that ``PageNumberPagination`` and
    ``LimitOffsetPagination`` report, or ``None`` if the page has none or an
    invalid one. ``filter()`` passes it on.

    Args:
        api: Client of the query that the payload answers.
        payload: Decoded JSON payload of the response.
        results_key: Member of a page that holds the page's items.
        next_key: Member of a page that holds the next page's URL.

    Returns:
        Iterator over the JSON items of the page, in order.

    Raises:
        ResponseShapeError: If the payload is neither a list nor a mapping, or
            its ``results_key`` member is missing or is not a list.
        PaginationError: If the page's ``next_key`` member holds a link. The
            message does not quote it, since the server chose it.
    """
    del api
    count = _count_of(payload, "count")

    def items() -> Iterator[Any]:
        """Yield the items of the page.

        Yields:
            JSON items from the page, in order.

        Raises:
            PaginationError: If the page links to a next page.
        """
        results = _page_results(payload, results_key)
        if results is None:
            yield from payload
            return
        link = payload.get(next_key)
        if link is not None and link != "":
            raise PaginationError(
                f"The {next_key!r} member of a collection page links to a "
                "next page, which is not read"
            )
        yield from results

    return Results(items(), count)
