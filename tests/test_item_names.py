"""An item whose names are no strings is refused where it is read.

A hook that returns items, and a collection hook all give JSON objects
that the library builds objects from. One rule says that the names of such an
object are strings, checked before an object is built, so that no later write
sends a request and then fails on the same item.
"""

from __future__ import annotations

from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, ResponseShapeError, json_object

BASE = "https://item-names.example/"
api = API(BASE)

ITEMS: list[Any] = []
"""The items that the hooks of the models below return."""


class _Base(JSONObject):
    """A model whose three item hooks give the chosen items."""


@json_object
class ByItems(_Base):
    """A model whose collection hook gives the chosen items."""

    class_url = "/by-items/"
    id: int
    name: str

    @classmethod
    def collection_items(  # type: ignore[no-untyped-def]
        cls, payload, *, api, **kwargs
    ):
        """Return the chosen items."""
        return list(ITEMS)


for model in (ByItems,):
    model.register_api(api)

BAD_ITEMS: dict[str, dict[Any, Any]] = {
    "an integer name": {"id": 1, "name": "a", 5: "five"},
    "a None name": {"id": 1, "name": "a", None: "none"},
}


@pytest.fixture(autouse=True)
def served() -> Any:
    """Serve every resource, and reset the chosen items afterwards."""
    with requests_mock.Mocker() as mocker:
        for path in ("by-items", "by-response", "by-page", "owned"):
            mocker.get(BASE + path + "/", json=[{"id": 1, "name": "a"}])
            mocker.patch(BASE + path + "/1/", json={})
        yield mocker
    ITEMS.clear()


def test_an_item_after_a_good_one_is_refused_at_its_own_position() -> None:
    """The message names the position of the item that is refused."""
    ITEMS[:] = [{"id": 1, "name": "a"}, BAD_ITEMS["an integer name"]]
    results = ByItems.filter()
    assert next(results).name == "a"
    with pytest.raises(ResponseShapeError, match=r"Item \[1\]"):
        next(results)


def test_a_response_item_with_string_names_is_taken() -> None:
    """The check refuses only a name that is no string."""
    ITEMS[:] = [{"id": 1, "name": "a", "extra": 2}]
    assert [obj.name for obj in ByItems.filter()] == ["a"]
