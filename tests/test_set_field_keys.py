"""A set field's keys are distinct as stored."""

from __future__ import annotations

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://sets.example/")


@json_object(pk="slug")
class Tag(JSONObject):
    """A model with a text key."""

    class_url = "/tags/"
    slug: str


@json_object
class Item(JSONObject):
    """A model with sets of related objects and of plain values."""

    class_url = "/items/"
    id: int
    tags: set[Tag]
    frozen: frozenset[Tag]
    numbers: set[int]


Tag.register_api(api)
Item.register_api(api)


@pytest.mark.parametrize("field", ["tags", "frozen", "numbers"])
def test_a_repeated_stored_key_is_not_a_change(field: str) -> None:
    """Assigning a set field its own value sends nothing."""
    stored = [1, 1] if field == "numbers" else ["a", "a"]
    item = Item(json={"id": 1, field: stored})
    setattr(item, field, getattr(item, field))
    with requests_mock.Mocker() as mocker:
        item.save()
    assert mocker.call_count == 0


def test_another_set_is_still_a_change() -> None:
    """A set that differs from the distinct stored keys is sent."""
    item = Item(json={"id": 1, "tags": ["a", "a"]})
    item.tags = {Tag(slug="b")}
    with requests_mock.Mocker() as mocker:
        mocker.patch("https://sets.example/items/1/", json={})
        item.save()
    assert mocker.request_history[0].json() == {"tags": ["b"]}
