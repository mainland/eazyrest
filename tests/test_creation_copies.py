"""A creation and a load keep what they promise about the JSON they hold."""

from __future__ import annotations

import uuid

import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://copies.example/")
SPELLING = "ABCDEF12-1234-5678-1234-567812345ABC"


@json_object
class Doc(JSONObject):
    """A model keyed by a UUID."""

    class_url = "/docs/"
    id: uuid.UUID
    title: str


Doc.register_api(api)


def test_a_load_keeps_the_spelling_of_the_key_that_the_server_gave() -> None:
    """A created object's JSON keeps the key as the response spelled it."""
    with requests_mock.Mocker() as mocker:
        mocker.post("https://copies.example/docs/", json={"id": SPELLING})
        doc = Doc.create()
        assert doc.json == {"id": SPELLING}
        mocker.get(
            "https://copies.example/docs/" + SPELLING.lower() + "/",
            json={"title": "t"},
        )
        assert doc.title == "t"
    assert doc.json == {"id": SPELLING, "title": "t"}
    assert doc.pk == uuid.UUID(SPELLING)
