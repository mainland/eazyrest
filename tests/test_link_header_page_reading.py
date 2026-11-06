"""A page linked by ``Link`` headers is read by its relation types."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
import requests_mock

from eazyrest import (
    API,
    follow_link_headers,
)

BASE = "https://link-pages.example/v1/"
URL = BASE + "items/"
api = API(BASE)

READERS: dict[str, Callable[[Any], list[Any]]] = {
    "follow_link_headers": lambda resp: list(follow_link_headers(api, resp)),
}


def _first(body: Any, link: str | None = None) -> Any:
    """Return the response to a request of the first page."""
    headers = {} if link is None else {"Link": link}
    with requests_mock.Mocker() as mocker:
        mocker.get(URL, text=json.dumps(body), headers=headers)
        return api.get(URL)


@pytest.mark.parametrize("read", READERS.values(), ids=READERS)
def test_the_next_link_is_read_by_its_relation(
    read: Callable[[Any], list[Any]],
) -> None:
    """A link of another relation is no next page."""
    resp = _first([1], f'<{URL}?page=0>; rel="prev"')
    assert read(resp) == [1]
