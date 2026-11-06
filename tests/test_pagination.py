"""Tests for reading a collection response that is one page."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import (
    API,
    Client,
    JSONObject,
    PaginationError,
    Response,
    Results,
    follow_next_links,
    json_object,
)


@json_object
class Item(JSONObject):
    """Model whose collection endpoint may answer with a page."""

    class_url = "/items/"

    id: int


Item.register_api(API("https://example.com/v1/"))


def test_list_payload_is_one_unpaginated_page(requests_mock: Any) -> None:
    """A list payload yields its items without further requests."""
    api = API("https://example.com/v1/")

    items = list(follow_next_links(api, [{"id": 1}, {"id": 2}]))

    assert items == [{"id": 1}, {"id": 2}]
    assert requests_mock.call_count == 0


def test_custom_page_keys() -> None:
    """Pages may name their items and next link differently."""
    api = API("https://example.com/v1/")

    items = list(
        follow_next_links(
            api,
            {"data": [{"id": 1}], "links": None},
            results_key="data",
            next_key="links",
        )
    )

    assert items == [{"id": 1}]


def test_a_page_with_a_next_link_raises_pagination_error() -> None:
    """A page that links to a next page is refused, not cut short.

    The error does not quote the link, which the server chose.
    """
    api = API("https://example.com/v1/")
    page = {"results": [{"id": 1}], "next": "https://example.com/v1/?p=SECRET"}

    items = follow_next_links(api, page)

    with pytest.raises(PaginationError, match="'next'") as info:
        next(items)
    assert "SECRET" not in str(info.value)


def test_a_page_with_a_next_link_under_another_key_raises() -> None:
    """The next link is read from the member that ``next_key`` names."""
    api = API("https://example.com/v1/")
    page = {"data": [], "links": "/v1/items/?cursor=b"}

    with pytest.raises(PaginationError, match="'links'"):
        list(
            follow_next_links(api, page, results_key="data", next_key="links")
        )


@pytest.mark.parametrize("last", [None, ""])
def test_empty_next_link_ends_iteration(
    requests_mock: Any, last: str | None
) -> None:
    """A null or empty next link marks the last page.

    Args:
        last: Value of the first page's ``"next"`` key, ``None`` or the empty
            string.
    """
    api = API("https://example.com/v1/")

    items = list(follow_next_links(api, {"results": [1], "next": last}))

    assert items == [1]
    assert requests_mock.call_count == 0


def test_absent_next_link_ends_iteration() -> None:
    """A page without a next member is the last page."""
    api = API("https://example.com/v1/")

    assert list(follow_next_links(api, {"results": [1]})) == [1]


def test_page_without_results_raises_value_error() -> None:
    """A page mapping must hold its items under the results key."""
    api = API("https://example.com/v1/")

    with pytest.raises(ValueError, match="'results'"):
        list(follow_next_links(api, {"next": None}))


@pytest.mark.parametrize("results", ["abc", {"name": 1}, None, 3])
def test_page_results_must_be_a_list(results: Any) -> None:
    """A page whose results are not a list raises before yielding items.

    Args:
        results: Malformed value of the page's ``results`` member.
    """
    api = API("https://example.com/v1/")

    with pytest.raises(TypeError, match="'results' member"):
        list(follow_next_links(api, {"next": None, "results": results}))


def test_other_payload_raises_type_error() -> None:
    """Only lists and page mappings are collection responses."""
    api = API("https://example.com/v1/")

    with pytest.raises(TypeError, match="str"):
        list(follow_next_links(api, "items"))


def test_filter_reports_the_collection_count(requests_mock: Any) -> None:
    """``filter()`` passes on the page's ``count``, and stays lazy."""
    requests_mock.get(
        "https://example.com/v1/items/",
        json={
            "count": 3,
            "next": None,
            "results": [{"id": 1}, {"id": 2}, {"id": 3}],
        },
    )

    items = Item.filter()

    assert isinstance(items, Results)
    assert items.count == 3
    assert [item.id for item in items] == [1, 2, 3]


def test_filter_refuses_a_page_with_a_next_link(requests_mock: Any) -> None:
    """The default hook raises for a link rather than ending the collection."""
    requests_mock.get(
        "https://example.com/v1/items/",
        json={
            "count": 3,
            "next": "https://example.com/v1/items/?page=2",
            "results": [{"id": 1}, {"id": 2}],
        },
    )

    items = Item.filter()

    assert items.count == 3
    with pytest.raises(PaginationError):
        next(items)
    assert requests_mock.call_count == 1


@pytest.mark.parametrize(
    "payload",
    [
        [{"id": 1}],
        {"next": None, "results": []},
        {"count": "3"},
        {"count": -1},
        {"count": -5, "results": []},
    ],
    ids=[
        "a list",
        "no count",
        "a text",
        "minus one",
        "a negative count",
    ],
)
def test_count_is_none_when_the_response_has_none(payload: Any) -> None:
    """A list, a page without ``count``, or no size gives None.

    A size is an integer that is not negative.

    Args:
        payload: First response of the collection.
    """
    api = API("https://example.com/v1/")

    assert follow_next_links(api, payload).count is None


@pytest.mark.parametrize("count", [0, 1, 10**6])
def test_a_count_that_is_not_negative_is_kept(count: int) -> None:
    """A collection that has no item has a size of zero."""
    api = API("https://example.com/v1/")

    page = follow_next_links(api, {"count": count, "results": []})

    assert page.count == count


def test_collection_items_override_still_receives_the_payload(
    requests_mock: Any,
) -> None:
    """A class that overrides ``collection_items()`` keeps its override."""
    payloads: list[Any] = []

    @json_object
    class Wrapped(JSONObject):
        class_url = "/wrapped/"

        id: int

        @classmethod
        def collection_items(
            cls, payload: Any, *, api: Client, **kwargs: Any
        ) -> Any:
            payloads.append(payload)
            return payload["rows"]

    Wrapped.register_api(API("https://example.com/v1/"))
    requests_mock.get(
        "https://example.com/v1/wrapped/", json={"rows": [{"id": 1}]}
    )

    assert [item.id for item in Wrapped.filter()] == [1]
    assert payloads == [{"rows": [{"id": 1}]}]


def test_collection_items_from_response_override_still_replaces_the_default(
    requests_mock: Any,
) -> None:
    """A class that overrides the response hook is read through it alone."""

    @json_object
    class Custom(JSONObject):
        class_url = "/custom/"

        id: int

        @classmethod
        def collection_items_from_response(
            cls, resp: Response, *, api: Client, **kwargs: Any
        ) -> Any:
            return api.json(resp)["rows"]

    Custom.register_api(API("https://example.com/v1/"))
    requests_mock.get(
        "https://example.com/v1/custom/", json={"rows": [{"id": 1}]}
    )

    assert [item.id for item in Custom.filter()] == [1]
