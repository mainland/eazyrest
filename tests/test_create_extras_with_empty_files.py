"""An empty upload mapping leaves a creation body as JSON."""

from __future__ import annotations

import requests_mock

from eazyrest import API, JSONObject, json_object

BASE = "https://empty-files.example/"
api = API(BASE)


@json_object
class Item(JSONObject):
    """A model that is created with extras."""

    class_url = "/items/"
    id: int


Item.register_api(api)


def test_an_empty_files_sends_a_json_body() -> None:
    """The extras that JSON keeps are sent as JSON."""
    with requests_mock.Mocker() as mocker:
        mocker.post(BASE + "items/", json={"id": 7})
        Item.create(id=7, x=[1, "a", None], files={})
    assert mocker.last_request.json() == {"id": 7, "x": [1, "a", None]}
