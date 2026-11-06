"""Every traversal follows a page link by the same checks.

``filter()``, ``all()``, and the two ``follow_*`` helpers refuse a link to a
page already read, then a link to another origin unless the call allows it,
then a page past ``max_pages``, and record the URL that the response came from.
"""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import (
    API,
    LimitExceeded,
    PaginationError,
    follow_next_links,
)

BASE = "https://example.com/v1/"
ITEMS = BASE + "items/"
CDN = "https://cdn.test/items/"


def _body(number: int, link: str | None) -> dict[str, Any]:
    """Return a page of one item that links to link."""
    return {"results": [{"id": number}], "next": link, "previous": None}


def test_next_links_helper_follows_each_link_by_one_rule(
    requests_mock: Any,
) -> None:
    """The helpers refuse a loop, another origin, and ``max_pages``."""
    api = API(BASE)
    requests_mock.get(ITEMS + "?page=2", json=_body(2, ITEMS))

    with pytest.raises(PaginationError, match="already read"):
        list(
            follow_next_links(
                api, _body(1, "?page=2"), url=ITEMS, allow_other_origins=False
            )
        )
    api.max_pages = 1
    with pytest.raises(LimitExceeded, match="more than 1 pages"):
        list(follow_next_links(api, _body(1, "?page=2"), url=ITEMS))
    api.max_pages = 1000
    other = requests_mock.get(CDN, json=_body(2, None))
    with pytest.raises(PaginationError, match="different origin"):
        list(follow_next_links(api, _body(1, CDN), url=ITEMS))
    assert not other.called
    assert list(
        follow_next_links(
            api, _body(1, CDN), url=ITEMS, allow_other_origins=True
        )
    ) == [{"id": 1}, {"id": 2}]
