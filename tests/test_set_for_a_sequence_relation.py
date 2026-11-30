"""A set given to a sequence relation's parameter is sent in sorted order."""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote, urlsplit

import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://sorted.example/")


@json_object(pk="slug")
class Tag(JSONObject):
    """A model with a text key."""

    class_url = "/tags/"
    slug: str


@json_object
class Item(JSONObject):
    """A model with a list of related objects and a plain list."""

    class_url = "/items/"
    id: int
    tags: list[Tag]
    scores: list[int]


Tag.register_api(api)
Item.register_api(api)


def query(**params: Any) -> str:
    """Run a filter and return the decoded query that it sent."""
    with requests_mock.Mocker() as mocker:
        mocker.get(requests_mock.ANY, json=[])
        list(Item.filter(**params))
    return unquote(urlsplit(mocker.request_history[0].url).query)


def test_a_set_of_plain_values_is_sent_sorted() -> None:
    """A set for a sequence field of plain values is ordered too."""
    assert query(scores={3, 1, 2}) == "scores=1&scores=2&scores=3"


def test_a_list_keeps_its_order() -> None:
    """Only a set, which has no order, is sorted."""
    assert query(scores=[3, 1, 2]) == "scores=3&scores=1&scores=2"
