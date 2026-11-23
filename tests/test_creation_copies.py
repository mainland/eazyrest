"""A creation keeps what it promises about the JSON it holds."""

from __future__ import annotations

from typing import Any

import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://copies.example/")


@json_object
class Basket(JSONObject):
    """A model whose field keeps any JSON, and whose hook changes its input."""

    class_url = "/baskets/"
    id: int
    items: Any

    def merge_response(  # type: ignore[no-untyped-def]
        self, resp, current, sent, **kwargs
    ):
        """Change the list that the creation sent, then merge."""
        sent["items"].append("added by the hook")
        return super().merge_response(resp, current, sent, **kwargs)


Basket.register_api(api)


def test_a_hook_that_changes_what_it_is_sent_leaves_the_callers_list() -> None:
    """The caller's own list is not the one that the hook gets."""
    mine = ["a"]
    with requests_mock.Mocker() as mocker:
        mocker.post("https://copies.example/baskets/", json={"id": 1})
        basket = Basket.create(items=mine)
    assert mine == ["a"]
    assert basket.items == ["a", "added by the hook"]
    mine.append("b")
    assert basket.items == ["a", "added by the hook"]
