"""A write_options() block leaves the object as it found it."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import API, JSONObject, json_object

api = API("https://options.example/")
HEADERS = {"If-Match": "etag"}


@json_object
class Person(JSONObject):
    """A related model."""

    class_url = "/people/"
    id: int
    name: str


@json_object
class Item(JSONObject):
    """A model that relates to a person."""

    class_url = "/items/"
    id: int
    title: str
    owner: Person


Person.register_api(api)
Item.register_api(api)


def item() -> Item:
    """Return an item with its owner embedded."""
    return Item(json={"id": 1, "title": "t", "owner": {"id": 7, "name": "a"}})


def test_a_block_that_raises_leaves_no_write_options_on_the_object() -> None:
    """The options go also when the block fails."""
    obj = item()
    with pytest.raises(RuntimeError), obj.write_options(headers=HEADERS):
        raise RuntimeError
    assert "_write_options" not in vars(obj)


def hook(response: Any, **kwargs: Any) -> None:
    """Do nothing with a response."""


def state(obj: Item) -> tuple[Any, Any]:
    """Return what a block keeps on the object."""
    return vars(obj).get("_write_options"), vars(obj).get("_write_blocks")


def test_a_block_whose_options_cannot_be_merged_is_not_registered() -> None:
    """Two hooks mappings whose entries cannot be combined are refused."""
    obj = item()
    with obj.write_options(hooks={"response": [hook]}):
        before = state(obj)
        with (
            pytest.raises(TypeError),
            obj.write_options(hooks={"response": 5}),
        ):
            pytest.fail("the block was entered")
        assert state(obj) == before
    assert state(obj) == (None, None)
