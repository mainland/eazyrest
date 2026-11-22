"""Assigning an equal related object sends nothing, in any spelling."""

from __future__ import annotations

import uuid
from typing import Any

import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://assign.example/")
TARGET = uuid.UUID("abcdef12-1234-5678-1234-567812345abc")
LOWER = str(TARGET)
UPPER = LOWER.upper()


@json_object
class Doc(JSONObject):
    """A related model with a UUID key."""

    class_url = "/docs/"
    id: uuid.UUID


@json_object
class Holder(JSONObject):
    """A model that relates to documents by key."""

    class_url = "/holders/"
    id: int
    doc: Doc | None
    docs: list[Doc]
    docset: set[Doc]


Doc.register_api(api)
Holder.register_api(api)


def holder(spelling: str, mode: Any = "lazy") -> Holder:
    """Return a holder whose server spells each key as given."""
    return Holder(
        json={
            "id": 1,
            "doc": spelling,
            "docs": [spelling],
            "docset": [spelling],
        },
        write_mode=mode,
    )


def sent(assign: Any, mode: Any) -> list[Any]:
    """Return the bodies of the writes that an assignment and a save send."""
    with requests_mock.Mocker() as mocker:
        mocker.patch(requests_mock.ANY, json={})
        assign(mode)
        return [r.json() for r in mocker.request_history]


def test_reassigning_the_field_that_was_read_sends_nothing() -> None:
    """The object that the field returns equals the stored key."""
    obj = holder(UPPER)

    def assign(_: Any) -> None:
        obj.doc = obj.doc
        obj.docs = obj.docs
        obj.docset = obj.docset
        obj.save()

    assert sent(assign, "lazy") == []
